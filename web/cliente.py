"""Cliente HTTP de la aplicación web de ReservaU.

Consume endpoints bajo /v2/ y GET /health (para mostrar ambiente y versión)
usando API_URL, sin importar nada de dominio/, casos_de_uso/ ni adaptadores/.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from typing import Any, Callable, Sequence
import urllib.error
from urllib.parse import quote, urlencode
import urllib.request
from uuid import uuid4


TransporteHTTP = Callable[
    [str, str, dict[str, str], dict[str, Any] | None, float],
    tuple[int, Any],
]

_TIMEOUT_POR_DEFECTO = 60.0

_MENSAJES_POR_ESTADO = {
    403: "No tienes permisos para realizar esta acción.",
    404: "El recurso o la ruta solicitada no existe en la API.",
    409: "La solicitud fue rechazada por un conflicto o dato inválido.",
    422: "La clave de idempotencia ya se usó con datos diferentes o la solicitud no es válida.",
    502: "La API todavía está iniciando o no está lista. Espera unos segundos e intenta de nuevo.",
    503: "El servicio no está disponible temporalmente. Si estuvo inactivo, puede estar despertando; intenta de nuevo en unos segundos.",
    504: "La API tardó demasiado en responder (posible arranque en frío). Espera unos segundos e intenta de nuevo.",
}

_MENSAJE_TIMEOUT = (
    "No se pudo conectar a tiempo con la API de ReservaU. "
    "Si está alojada en un plan gratuito (como Render), puede estar despertando tras inactividad; "
    "espera unos segundos e intenta de nuevo."
)
_MENSAJE_SIN_CONEXION = (
    "No se pudo conectar con la API de ReservaU. "
    "Verifica que el servicio esté activo e intenta de nuevo en unos segundos."
)


@dataclass(frozen=True)
class RespuestaAPI:
    ok: bool
    estado: int
    datos: Any = None
    error: str | None = None


def generar_clave_idempotencia() -> str:
    """Genera una clave única para enviar en la cabecera Idempotency-Key."""
    return uuid4().hex


def _decodificar_json(crudo: bytes) -> Any:
    if not crudo:
        return None
    texto = crudo.decode("utf-8", errors="replace").strip()
    if not texto:
        return None
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        # Evita mostrar HTML o trazas crudas si un proxy o servidor responde texto plano.
        return None


def _mensaje_error(estado: int, datos: Any = None) -> str:
    """Devuelve un mensaje controlado sin exponer texto técnico ni trazas de la API."""
    return _MENSAJES_POR_ESTADO.get(
        estado,
        f"La API no pudo completar la solicitud (HTTP {estado}).",
    )


def _es_timeout(exc: BaseException) -> bool:
    return isinstance(exc, TimeoutError) or (
        isinstance(exc, urllib.error.URLError)
        and isinstance(exc.reason, TimeoutError)
    )


def _transporte_urllib(
    metodo: str,
    url: str,
    cabeceras: dict[str, str],
    cuerpo: dict[str, Any] | None,
    timeout: float,
) -> tuple[int, Any]:
    carga = json.dumps(cuerpo).encode("utf-8") if cuerpo is not None else None
    solicitud = urllib.request.Request(
        url,
        data=carga,
        headers=cabeceras,
        method=metodo,
    )
    try:
        with urllib.request.urlopen(solicitud, timeout=timeout) as respuesta:
            return respuesta.status, _decodificar_json(respuesta.read())
    except urllib.error.HTTPError as exc:
        # HTTPError hereda de URLError; se captura primero para leer el JSON del backend.
        try:
            crudo = exc.read()
        finally:
            exc.close()
        return exc.code, _decodificar_json(crudo)


class ClienteReservaU:
    """Cliente HTTP desacoplado para operar ReservaU vía /v2/ y consultar /health."""

    def __init__(
        self,
        base_url: str,
        timeout: float = _TIMEOUT_POR_DEFECTO,
        transporte: TransporteHTTP | None = None,
    ) -> None:
        limpia = (base_url or "").strip().rstrip("/")
        if not limpia:
            raise ValueError("Falta configurar API_URL.")
        if not limpia.startswith(("http://", "https://")):
            raise ValueError("API_URL debe comenzar con http:// o https://.")
        self.base_url = limpia
        self.timeout = timeout
        self._transporte = transporte or _transporte_urllib

    @classmethod
    def desde_entorno(
        cls,
        timeout: float = _TIMEOUT_POR_DEFECTO,
        transporte: TransporteHTTP | None = None,
    ) -> ClienteReservaU:
        return cls(
            base_url=os.getenv("API_URL", ""),
            timeout=timeout,
            transporte=transporte,
        )

    def _ejecutar(
        self,
        metodo: str,
        ruta: str,
        cuerpo: dict[str, Any] | None = None,
        token: str | None = None,
        clave_idempotencia: str | None = None,
    ) -> RespuestaAPI:
        cabeceras = {"Accept": "application/json"}
        if cuerpo is not None:
            cabeceras["Content-Type"] = "application/json"
        if token:
            cabeceras["Authorization"] = token
        if clave_idempotencia:
            cabeceras["Idempotency-Key"] = clave_idempotencia

        url = f"{self.base_url}{ruta}"
        try:
            estado, datos = self._transporte(
                metodo, url, cabeceras, cuerpo, self.timeout
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            mensaje = _MENSAJE_TIMEOUT if _es_timeout(exc) else _MENSAJE_SIN_CONEXION
            return RespuestaAPI(
                ok=False,
                estado=503,
                datos=None,
                error=mensaje,
            )

        if 200 <= estado < 300:
            return RespuestaAPI(ok=True, estado=estado, datos=datos, error=None)
        return RespuestaAPI(
            ok=False,
            estado=estado,
            datos=None,
            error=_mensaje_error(estado, datos),
        )

    def _solicitar(
        self,
        metodo: str,
        ruta: str,
        cuerpo: dict[str, Any] | None = None,
        token: str | None = None,
        clave_idempotencia: str | None = None,
    ) -> RespuestaAPI:
        if not ruta.startswith("/v2/"):
            raise ValueError("La aplicación web solo puede consumir endpoints de /v2/.")
        return self._ejecutar(
            metodo,
            ruta,
            cuerpo=cuerpo,
            token=token,
            clave_idempotencia=clave_idempotencia,
        )

    def consultar_salud(self) -> RespuestaAPI:
        """Consulta GET /health para mostrar ambiente y versión desplegada."""
        return self._ejecutar("GET", "/health")

    def registrar_usuario(
        self,
        email: str,
        clave: str,
        equipo: str | None = None,
    ) -> RespuestaAPI:
        cuerpo: dict[str, Any] = {"email": email, "clave": clave}
        if equipo:
            cuerpo["equipo"] = equipo
        return self._solicitar("POST", "/v2/usuarios", cuerpo=cuerpo)

    def iniciar_sesion(self, email: str, clave: str) -> RespuestaAPI:
        return self._solicitar(
            "POST",
            "/v2/sesiones",
            cuerpo={"email": email, "clave": clave},
        )

    def listar_usuarios(self) -> RespuestaAPI:
        return self._solicitar("GET", "/v2/usuarios")

    def seleccionar_usuario(self, email: str) -> RespuestaAPI:
        return self._solicitar(
            "POST",
            "/v2/sesiones/seleccion",
            cuerpo={"email": email},
        )

    def listar_espacios(self, token: str) -> RespuestaAPI:
        return self._solicitar("GET", "/v2/espacios", token=token)

    def consultar_disponibilidad(
        self,
        token: str,
        nodo_id: str,
        inicio: str,
        fin: str,
    ) -> RespuestaAPI:
        consulta = urlencode({"nodo_id": nodo_id, "inicio": inicio, "fin": fin})
        return self._solicitar("GET", f"/v2/disponibilidad?{consulta}", token=token)

    def listar_reservas(self, token: str) -> RespuestaAPI:
        return self._solicitar("GET", "/v2/reservas", token=token)

    def obtener_reserva(self, token: str, id_reserva: str) -> RespuestaAPI:
        ruta = f"/v2/reservas/{quote(id_reserva, safe='')}"
        return self._solicitar("GET", ruta, token=token)

    def crear_reserva(
        self,
        token: str,
        recurso: str,
        fecha: str,
        inicio: str,
        duracion_min: int,
        clave_idempotencia: str,
        parte: str | None = None,
        equipos: Sequence[str] = (),
        seleccion_en: str | None = None,
    ) -> RespuestaAPI:
        cuerpo: dict[str, Any] = {
            "recurso": recurso,
            "fecha": fecha,
            "inicio": inicio,
            "duracion_min": duracion_min,
        }
        if parte is not None:
            cuerpo["parte"] = parte
        if equipos:
            cuerpo["equipos"] = list(equipos)
        if seleccion_en is not None:
            cuerpo["seleccion_en"] = seleccion_en

        return self._solicitar(
            "POST",
            "/v2/reservas",
            cuerpo=cuerpo,
            token=token,
            clave_idempotencia=clave_idempotencia,
        )

    def cancelar_reserva(
        self,
        token: str,
        id_reserva: str,
        administrativo: bool = False,
    ) -> RespuestaAPI:
        ruta = f"/v2/reservas/{quote(id_reserva, safe='')}/cancelacion"
        cuerpo = {"administrativo": True} if administrativo else {}
        return self._solicitar("POST", ruta, cuerpo=cuerpo, token=token)

    def cobrar_pago(
        self,
        token: str,
        id_reserva: str,
        monto: str,
        clave_idempotencia: str,
    ) -> RespuestaAPI:
        return self._solicitar(
            "POST",
            "/v2/pagos",
            cuerpo={"idReserva": id_reserva, "monto": str(monto)},
            token=token,
            clave_idempotencia=clave_idempotencia,
        )

    def unirse_lista_espera(
        self,
        token: str,
        recurso: str,
        inicio: str,
        fin: str,
    ) -> RespuestaAPI:
        return self._solicitar(
            "POST",
            "/v2/lista-espera",
            cuerpo={"recurso": recurso, "inicio": inicio, "fin": fin},
            token=token,
        )

    def listar_ofertas(self, token: str) -> RespuestaAPI:
        return self._solicitar("GET", "/v2/ofertas", token=token)

    def aceptar_oferta(
        self,
        token: str,
        id_oferta: str,
        clave_idempotencia: str,
    ) -> RespuestaAPI:
        ruta = f"/v2/ofertas/{quote(id_oferta, safe='')}/aceptar"
        return self._solicitar(
            "POST",
            ruta,
            token=token,
            clave_idempotencia=clave_idempotencia,
        )

    def crear_reserva_recurrente(
        self,
        token: str,
        recurso: str,
        inicio: str,
        fin: str,
        semanas: int,
        clave_idempotencia: str,
        equipos: Sequence[str] = (),
        notas: str = "",
    ) -> RespuestaAPI:
        cuerpo: dict[str, Any] = {
            "recurso": recurso,
            "inicio": inicio,
            "fin": fin,
            "semanas": semanas,
            "notas": notas,
        }
        if equipos:
            cuerpo["equipos"] = list(equipos)
        return self._solicitar(
            "POST",
            "/v2/reservas-recurrentes",
            cuerpo=cuerpo,
            token=token,
            clave_idempotencia=clave_idempotencia,
        )

    def listar_reservas_admin(
        self,
        token: str,
        sede: str | None = None,
        inicio: str | None = None,
        fin: str | None = None,
    ) -> RespuestaAPI:
        params: dict[str, str] = {}
        if sede:
            params["sede"] = sede
        if inicio:
            params["inicio"] = inicio
        if fin:
            params["fin"] = fin
        ruta = "/v2/admin/reservas"
        if params:
            ruta = f"{ruta}?{urlencode(params)}"
        return self._solicitar("GET", ruta, token=token)

    def crear_bloqueo(
        self,
        token: str,
        recursos: Sequence[str],
        franjas: Sequence[dict[str, str]],
        motivo: str,
        equipo_montaje: Sequence[str] = (),
    ) -> RespuestaAPI:
        cuerpo: dict[str, Any] = {
            "recursos": list(recursos),
            "franjas": list(franjas),
            "motivo": motivo,
            "equipo_montaje": list(equipo_montaje),
        }
        return self._solicitar("POST", "/v2/bloqueos", cuerpo=cuerpo, token=token)

    def gestionar_recurso(
        self,
        token: str,
        recurso_id: str,
        habilitado: bool | None = None,
        horario: dict[str, str] | None = None,
    ) -> RespuestaAPI:
        cuerpo: dict[str, Any] = {}
        if habilitado is not None:
            cuerpo["habilitado"] = habilitado
        if horario is not None:
            cuerpo["horario"] = horario
        ruta = f"/v2/recursos/{quote(recurso_id, safe='')}"
        return self._solicitar("PATCH", ruta, cuerpo=cuerpo, token=token)

    def asignar_prioridad(
        self,
        token: str,
        email: str,
        equipo: str,
    ) -> RespuestaAPI:
        return self._solicitar(
            "POST",
            "/v2/prioridades",
            cuerpo={"email": email, "equipo": equipo},
            token=token,
        )

    def obtener_reporte_ocupacion(
        self,
        token: str,
        sede: str,
        inicio: str,
        fin: str,
    ) -> RespuestaAPI:
        consulta = urlencode({"sede": sede, "inicio": inicio, "fin": fin})
        return self._solicitar(
            "GET", f"/v2/reportes/ocupacion?{consulta}", token=token
        )

    def listar_auditoria(self, token: str) -> RespuestaAPI:
        return self._solicitar("GET", "/v2/auditoria", token=token)
