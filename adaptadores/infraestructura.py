import secrets
from collections import deque
from datetime import datetime, timedelta, timezone
from threading import RLock

from dominio.modelo import Garantia


class RelojSimulado:
    def __init__(self, inicio):
        self._ahora = inicio

    def ahora(self):
        return self._ahora

    def avanzar(self, minutos):
        self._ahora += timedelta(minutes=minutos)
        return self._ahora

    def fijar(self, momento):
        self._ahora = momento


class RelojSistema:
    """Hora continental de Ecuador para la API desplegada."""

    def ahora(self):
        return datetime.now(timezone(timedelta(hours=-5))).replace(tzinfo=None)


class ColaMemoria:
    def __init__(self):
        self.pendientes = deque()
        self.muertos = []
        self._lock = RLock()

    def publicar(self, tipo, datos):
        with self._lock:
            self.pendientes.append({"tipo": tipo, "datos": dict(datos), "intentos": 0})

    def procesar_uno(self, trabajador):
        with self._lock:
            if not self.pendientes:
                return "cola vacía"
            mensaje = self.pendientes.popleft()
        try:
            trabajador(mensaje["tipo"], mensaje["datos"])
            return "confirmado después del envío"
        except RuntimeError as exc:
            mensaje["intentos"] += 1
            if mensaje["intentos"] >= 3:
                mensaje["motivo"] = str(exc)
                with self._lock:
                    self.muertos.append(mensaje)
                return "cola muerta tras 3 intentos"
            with self._lock:
                self.pendientes.append(mensaje)
            return f"pendiente; intento {mensaje['intentos']}"


class NotificadorCorreo:
    def __init__(self):
        self.entregados = []

    def enviar(self, destinatario, mensaje):
        self.entregados.append(("correo institucional", destinatario, mensaje))
        return "correo institucional"


class NotificadorSMS:
    def __init__(self):
        self.disponible = True
        self.entregados = []

    def enviar(self, destinatario, mensaje):
        if not self.disponible:
            raise RuntimeError("Proveedor SMS de Campus Sur caído")
        self.entregados.append(("SMS", destinatario, mensaje))
        return "SMS"


class FabricaSedeNorte:
    def crear_notificador(self):
        return NotificadorCorreo()


class FabricaSedeSur:
    def crear_notificador(self):
        return NotificadorSMS()


class NotificadorSede:
    """Adaptador compuesto del puerto; conserva la fábrica por sede de PSet 2."""

    def __init__(self):
        self.norte = FabricaSedeNorte().crear_notificador()
        self.sur = FabricaSedeSur().crear_notificador()

    @property
    def sur_disponible(self):
        return self.sur.disponible

    @sur_disponible.setter
    def sur_disponible(self, valor):
        self.sur.disponible = valor

    @property
    def entregados(self):
        return tuple(self.norte.entregados + self.sur.entregados)

    def enviar(self, sede, destinatario, mensaje):
        return (self.sur if sede == "Sur" else self.norte).enviar(destinatario, mensaje)


class CacheDisponibilidad:
    def __init__(self, reloj, vida_segundos=20):
        self.reloj = reloj
        self.vida = timedelta(seconds=vida_segundos)
        self.datos = {}

    def consultar(self, clave, cargar):
        valor = self.datos.get(clave)
        if valor and self.reloj.ahora() - valor[1] < self.vida:
            return valor[0]
        resultado = cargar()
        self.datos[clave] = (resultado, self.reloj.ahora())
        return resultado

    def invalidar(self, recurso, franja):
        # Una mitad también afecta la búsqueda de la cancha completa y del campus.
        self.datos.clear()


class ErrorClaveReutilizada(ValueError):
    pass


class RespuestaPerdida(RuntimeError):
    pass


class PasarelaSimulada:
    """Estado compartido: tres instancias de API consultan las mismas claves."""

    def __init__(self):
        self._respuestas = {}
        self._lock = RLock()
        self.cargos = []
        self.perder_proximas_respuestas = 0

    def cobrar(self, id_reserva, monto, clave, cuerpo):
        with self._lock:
            anterior = self._respuestas.get(clave)
            if anterior and anterior[0] != cuerpo:
                raise ErrorClaveReutilizada("Idempotency-Key reutilizada con otro cuerpo")
            if anterior:
                respuesta = anterior[1]
            else:
                respuesta = {"idReserva": id_reserva, "monto": str(monto.usd), "estado": "COBRADA"}
                self.cargos.append(respuesta)
                self._respuestas[clave] = (cuerpo, respuesta)
            if self.perder_proximas_respuestas:
                self.perder_proximas_respuestas -= 1
                raise RespuestaPerdida("La pasarela cobró, pero se perdió la respuesta")
            return dict(respuesta)


class ContabilidadPagos:
    """Pagos conserva solo idReserva y Garantia; Reservas nunca modifica este estado."""

    def __init__(self, pasarela):
        self.pasarela = pasarela
        self.garantias = {}
        self._lock = RLock()

    def cobrar(self, id_reserva, monto, clave, cuerpo):
        respuesta = self.pasarela.cobrar(id_reserva, monto, clave, cuerpo)
        with self._lock:
            self.garantias.setdefault(id_reserva, Garantia(id_reserva, monto))
        return respuesta

    def aplicar_resultado(self, id_reserva, resultado):
        with self._lock:
            garantia = self.garantias.get(id_reserva)
            return garantia.resolver(resultado) if garantia else "SIN_GARANTIA"


class RegistroUsuarios:
    def __init__(self):
        self._usuarios = {}
        self._sesiones = {}
        self._lock = RLock()

    def agregar(self, usuario):
        with self._lock:
            if usuario.email in self._usuarios:
                raise ValueError("El correo ya está registrado")
            self._usuarios[usuario.email] = usuario

    def listar_publicos(self):
        with self._lock:
            return tuple({"email": u.email, "rol": u.rol, "equipo": u.equipo}
                         for u in self._usuarios.values())

    def obtener(self, email):
        with self._lock:
            return self._usuarios.get(email)

    def iniciar(self, email, clave):
        with self._lock:
            usuario = self._usuarios.get(email)
            if usuario is None or not usuario.verificar(clave):
                raise ValueError("Credenciales inválidas")
            token = secrets.token_urlsafe(32)
            self._sesiones[token] = email
            return token

    def seleccionar(self, email):
        with self._lock:
            if email not in self._usuarios:
                raise ValueError("Usuario no encontrado")
            token = secrets.token_urlsafe(32)
            self._sesiones[token] = email
            return token

    def desde_token(self, token):
        with self._lock:
            email = self._sesiones.get(token)
            return self._usuarios.get(email) if email else None


class AlmacenIdempotencia:
    def __init__(self):
        self._datos = {}
        self._lock = RLock()

    def ejecutar(self, ruta, clave, cuerpo, accion, recuperar=None):
        with self._lock:
            llave = ruta, clave
            anterior = self._datos.get(llave)
            if anterior:
                if anterior[0] != cuerpo:
                    raise ErrorClaveReutilizada("La clave ya existe con otro cuerpo")
                if anterior[1] is not None:
                    return anterior[1]
                # Clave pendiente: la acción pudo confirmarse sin guardar respuesta.
                try:
                    respuesta = recuperar() if recuperar else None
                    if respuesta is None:
                        respuesta = accion()
                except RespuestaPerdida:
                    raise
                except Exception:
                    del self._datos[llave]
                    raise
                self._datos[llave] = (cuerpo, respuesta)
                return respuesta
            # Como en PostgreSQL, la clave queda pendiente antes de ejecutar la
            # acción. Si la respuesta se pierde, el reintento puede recuperarla.
            self._datos[llave] = (cuerpo, None)
            try:
                respuesta = recuperar() if recuperar else None
                if respuesta is None:
                    respuesta = accion()
            except RespuestaPerdida:
                raise
            except Exception:
                del self._datos[llave]
                raise
            self._datos[llave] = (cuerpo, respuesta)
            return respuesta
