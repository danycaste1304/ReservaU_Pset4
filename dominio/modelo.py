from __future__ import annotations

import hashlib
import hmac
import secrets
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from threading import RLock
from uuid import uuid4


@dataclass(frozen=True)
class Franja:
    inicio: datetime
    fin: datetime

    def __post_init__(self):
        if self.fin <= self.inicio or self.inicio.date() != self.fin.date():
            raise ValueError("La franja debe tener duración positiva dentro de un día.")

    def se_solapa(self, otra):
        return self.inicio < otra.fin and otra.inicio < self.fin


@dataclass(frozen=True)
class Dinero:
    usd: Decimal

    def __post_init__(self):
        valor = Decimal(str(self.usd))
        if valor < 0 or valor.as_tuple().exponent < -2:
            raise ValueError("El dinero debe ser positivo y tener como máximo dos decimales.")
        object.__setattr__(self, "usd", valor)


GARANTIA_CANCHA = Dinero(Decimal("5.00"))


@dataclass(frozen=True)
class Reserva:
    estudiante: str
    recurso: str
    ocupados: tuple[str, ...]
    franja: Franja
    tipo: str = "regular"
    id: str = field(default_factory=lambda: uuid4().hex[:12])
    estado: str = "ACTIVA"
    creada_en: datetime | None = None
    serie: str | None = None
    notas: str = ""
    cerrada_en: datetime | None = None


class FabricaReservas:
    """Factory Method de PSet 2: selecciona el tipo sin repetirlo en los casos de uso."""

    @staticmethod
    def crear(usuario, recurso, ocupados, franja, creada_en, identificador=None,
              serie=None, notas=""):
        tipo = "equipo" if usuario.rol == "capitan" and recurso.tipo in (
            "cancha", "media_cancha") else "regular"
        return Reserva(usuario.email, recurso.id, tuple(dict.fromkeys(ocupados)), franja,
                       tipo=tipo, id=identificador or uuid4().hex[:12],
                       creada_en=creada_en, serie=serie, notas=notas)


@dataclass(frozen=True)
class SolicitudRecurrente:
    recurso: str
    franja: Franja
    semanas: int
    equipos: tuple[str, ...]
    notas: str


class ReservaRecurrenteBuilder:
    """Builder sencillo para conservar opciones de equipo y notas del PSet 2."""

    def __init__(self, recurso, franja):
        self.recurso, self.franja = recurso, franja
        self.semanas, self.equipos, self.notas = None, (), ""

    def por_semanas(self, semanas):
        self.semanas = semanas
        return self

    def con_equipos(self, equipos):
        self.equipos = tuple(equipos)
        return self

    def con_notas(self, notas):
        self.notas = notas
        return self

    def construir(self):
        if self.semanas is None or not 2 <= self.semanas <= 8:
            raise ValueError("La serie debe tener de 2 a 8 semanas")
        return SolicitudRecurrente(self.recurso, self.franja, self.semanas,
                                   self.equipos, self.notas)


@dataclass
class Bloqueo:
    recurso: str
    franja: Franja
    motivo: str
    equipo_montaje: list[str] = field(default_factory=list)
    aplicado_en: datetime | None = None

    def clonar_para(self, recurso, franja):
        clon = deepcopy(self)
        clon.recurso, clon.franja = recurso, franja
        return clon


class CalendarioRecurso:
    """Agregado: una escritura conserva solapamientos y límite por recurso/día."""

    def __init__(self, recurso, reservas=(), bloqueos=()):
        self.recurso = recurso
        self._reservas = list(reservas)
        self._bloqueos = list(bloqueos)
        self._observadores = {"ocupada": [], "liberada": []}

    def suscribir(self, evento, observador):
        if observador not in self._observadores[evento]:
            self._observadores[evento].append(observador)

    def avisar(self, evento, franja, destino=None):
        # Se invoca después de confirmar el cambio; el agregado no importa observadores.
        errores = []
        for observador in self._observadores[evento]:
            try:
                observador(destino or self.recurso, franja)
            except Exception as exc:
                errores.append(exc)
        if errores:
            raise RuntimeError(f"Fallaron {len(errores)} observadores") from errores[0]

    def disponible(self, franja):
        return not any(r.franja.se_solapa(franja) and r.estado == "ACTIVA"
                       for r in self._reservas) and not any(b.se_solapa(franja) for b in self._bloqueos)

    def puede_confirmar(self, reserva):
        if not self.disponible(reserva.franja):
            raise ValueError(f"{self.recurso}: franja ocupada o bloqueada")
        total = sum(r.estado == "ACTIVA" and r.estudiante == reserva.estudiante
                    and r.franja.inicio.date() == reserva.franja.inicio.date()
                    for r in self._reservas)
        if total >= 2:
            raise ValueError(f"{self.recurso}: límite de dos reservas por estudiante y día")

    def agregar(self, reserva):
        self.puede_confirmar(reserva)
        self._reservas.append(reserva)

    def cerrar(self, identificador, estado, instante):
        for indice, reserva in enumerate(self._reservas):
            if reserva.id == identificador and reserva.estado == "ACTIVA":
                nueva = replace(reserva, estado=estado, cerrada_en=instante)
                self._reservas[indice] = nueva
                return nueva
        raise ValueError("La reserva no está activa")

    def bloquear(self, franja, instante=None):
        self._bloqueos.append(franja)
        return tuple(
            self.cerrar(r.id, "ANULADA", instante) for r in self._reservas
            if r.estado == "ACTIVA" and r.franja.se_solapa(franja)
        )

    def reservas(self):
        return tuple(self._reservas)


class Espacio:
    """Composite: todos los nodos responden a la misma búsqueda."""

    def __init__(self, identificador, nombre, sede, hijos=()):
        self.id = identificador
        self.nombre = nombre
        self.sede = sede
        self.hijos = list(hijos)

    def agregar(self, hijo):
        self.hijos.append(hijo)
        return hijo

    def buscar_disponibles(self, franja, disponibilidad):
        encontrados = []
        for hijo in self.hijos:
            encontrados.extend(hijo.buscar_disponibles(franja, disponibilidad))
        return encontrados


class Recurso(Espacio):
    def __init__(self, identificador, nombre, sede, tipo, hijos=(), asociado_a=None):
        super().__init__(identificador, nombre, sede, hijos)
        self.tipo = tipo
        self.asociado_a = asociado_a
        self.habilitado = True
        self.horarios_permitidos = []

    def ids_ocupacion(self, parte=None):
        if parte is not None:
            raise ValueError("Solo la cancha principal tiene mitades")
        return (self.id,)

    def buscar_disponibles(self, franja, disponibilidad):
        encontrados = super().buscar_disponibles(franja, disponibilidad)
        if self.habilitado and disponibilidad(self.ids_ocupacion(), franja):
            encontrados.insert(0, self)
        return encontrados


class CanchaPrincipal(Recurso):
    def __init__(self, identificador, nombre, sede):
        super().__init__(identificador, nombre, sede, "cancha")
        self.mitad_a = Recurso(f"{identificador}-A", "Mitad A", sede, "media_cancha")
        self.mitad_b = Recurso(f"{identificador}-B", "Mitad B", sede, "media_cancha")
        self.hijos = [self.mitad_a, self.mitad_b]

    def ids_ocupacion(self, parte=None):
        if parte == "A":
            return (self.mitad_a.id,)
        if parte == "B":
            return (self.mitad_b.id,)
        if parte is not None:
            raise ValueError("La mitad debe ser A o B.")
        return (self.id, self.mitad_a.id, self.mitad_b.id)


@dataclass
class Oferta:
    estudiante: str
    recurso: str
    franja: Franja
    emitida_en: datetime
    id: str = field(default_factory=lambda: uuid4().hex[:10])
    estado: str = "ABIERTA"

    @property
    def vence_en(self):
        return self.emitida_en + timedelta(minutes=15)

    def aceptar(self, ahora, libre, elegible):
        if self.estado != "ABIERTA" or ahora >= self.vence_en:
            raise ValueError("Oferta cerrada o vencida")
        if not libre:
            self.estado = "CERRADA_OCUPADA"
            raise ValueError("La franja ya está ocupada")
        if not elegible:
            self.estado = "CERRADA_INELEGIBLE"
            raise ValueError("El estudiante ya no cumple las reglas")
        self.estado = "ACEPTADA"

    def vencer(self, ahora):
        if self.estado == "ABIERTA" and ahora >= self.vence_en:
            self.estado = "VENCIDA"
            return True
        return False


@dataclass
class Garantia:
    id_reserva: str
    monto: Dinero = GARANTIA_CANCHA
    estado: str = "COBRADA"

    def resolver(self, resultado):
        if self.estado != "COBRADA":
            return self.estado
        self.estado = "RETENIDA" if resultado == "NO_SHOW" else "REEMBOLSADA"
        return self.estado


class Usuario:
    def __init__(self, email, contrasena, rol="estudiante", equipo=None):
        self.email = email
        self.rol = rol
        self.equipo = equipo
        self._sal = secrets.token_bytes(16)
        self._hash = hashlib.pbkdf2_hmac("sha256", contrasena.encode(), self._sal, 100_000)
        self.no_shows = []
        self.suspendido_hasta = None
        self._candado = RLock()

    def verificar(self, contrasena):
        intento = hashlib.pbkdf2_hmac("sha256", contrasena.encode(), self._sal, 100_000)
        return hmac.compare_digest(self._hash, intento)

    def registrar_no_show(self, ahora):
        with self._candado:
            self.no_shows.append(ahora)
            c = ConfiguracionReglas()
            total = sum(d.year == ahora.year and d.month == ahora.month for d in self.no_shows)
            if total == c.no_shows_mes:
                self.suspendido_hasta = ahora + timedelta(days=c.dias_suspension)
            return total

    def puede_reservar(self, ahora):
        with self._candado:
            return self.suspendido_hasta is None or ahora >= self.suspendido_hasta


class ListaEspera:
    def __init__(self):
        self._filas = {}
        self._ofertas = {}
        self._lock = RLock()

    @staticmethod
    def clave(recurso, franja):
        return recurso, franja.inicio.isoformat(), franja.fin.isoformat()

    def inscribir(self, recurso, franja, estudiante):
        with self._lock:
            fila = self._filas.setdefault(self.clave(recurso, franja), [])
            if estudiante in fila:
                raise ValueError("El estudiante ya está en la lista")
            fila.append(estudiante)
            return len(fila)

    def oferta_activa(self, recurso, franja):
        with self._lock:
            oferta = self._ofertas.get(self.clave(recurso, franja))
            return oferta if oferta and oferta.estado == "ABIERTA" else None

    def ofrecer_siguiente(self, recurso, franja, ahora, elegible):
        with self._lock:
            clave = self.clave(recurso, franja)
            activa = self.oferta_activa(recurso, franja)
            if activa:
                return activa
            fila = self._filas.get(clave, [])
            while fila:
                estudiante = fila.pop(0)
                if elegible(estudiante):
                    oferta = Oferta(estudiante, recurso, franja, ahora)
                    self._ofertas[clave] = oferta
                    return oferta
            return None

    def cerrar_por_ocupacion(self, recurso, franja):
        with self._lock:
            oferta = self.oferta_activa(recurso, franja)
            if oferta:
                oferta.estado = "CERRADA_OCUPADA"
            return oferta

    def vencer(self, ahora, elegible, libre):
        nuevas = []
        with self._lock:
            for clave, oferta in list(self._ofertas.items()):
                if oferta.vencer(ahora):
                    if libre(oferta.recurso, oferta.franja):
                        siguiente = self.ofrecer_siguiente(oferta.recurso, oferta.franja, ahora, elegible)
                        if siguiente:
                            nuevas.append(siguiente)
        return tuple(nuevas)

    def obtener_oferta(self, identificador):
        with self._lock:
            return next((o for o in self._ofertas.values() if o.id == identificador), None)

    def aceptar_con_confirmacion(self, identificador, estudiante, recurso, franja,
                                 ahora, validar, confirmar):
        """Protege la oferta mientras se confirma la reserva en la simulación."""
        with self._lock:
            oferta = self.obtener_oferta(identificador)
            if (not oferta or oferta.estudiante != estudiante or
                    oferta.recurso != recurso or oferta.franja != franja):
                raise ValueError("Oferta vencida, cerrada o ajena")
            if oferta.estado != "ABIERTA" or ahora >= oferta.vence_en:
                raise ValueError("Oferta vencida, cerrada o ajena")
            try:
                validar()
            except ValueError:
                oferta.estado = "CERRADA_INELEGIBLE"
                raise
            resultado = confirmar()
            oferta.aceptar(ahora, True, True)
            return resultado


class ConfiguracionReglas:
    """Configuración única de las políticas heredadas de PSet 2."""

    _instancia = None
    _candado = RLock()

    def __new__(cls):
        with cls._candado:
            if cls._instancia is None:
                obj = super().__new__(cls)
                obj.hora_prioridad = 18
                obj.horas_cancelacion_regular = 2
                obj.horas_cancelacion_capitan = 24
                obj.no_shows_mes = 3
                obj.dias_suspension = 7
                cls._instancia = obj
            return cls._instancia


class PoliticaCancelacion:
    def __init__(self, horas):
        self.horas = horas

    def resultado(self, inicio, ahora):
        if ahora >= inicio:
            raise ValueError("La reserva ya comenzó")
        return "CANCELADA" if inicio - ahora >= timedelta(hours=self.horas) else "NO_SHOW"


def politica_cancelacion(tipo):
    c = ConfiguracionReglas()
    return PoliticaCancelacion(c.horas_cancelacion_capitan if tipo == "equipo" else
                               c.horas_cancelacion_regular)
