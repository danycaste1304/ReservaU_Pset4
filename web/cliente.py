"""Cliente HTTP de la aplicación web de ReservaU.

Consume únicamente endpoints bajo /v2/ usando API_URL y no importa nada de
dominio/, casos_de_uso/ ni adaptadores/.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from typing import Any, Callable, Sequence
import urllib.error
from urllib.parse import quote
import urllib.request
from uuid import uuid4


TransporteHTTP = Callable[
    [str, str, dict[str, str], dict[str, Any] | None, float],
    tuple[int, Any],
]

_MENSAJES_POR_ESTADO = {
    403: "No tienes permisos para realizar esta acción.",
    404: "El recurso o la ruta solicitada no existe en la API.",
    409: "La solicitud fue rechazada por un conflicto o dato inválido.",
    422: "La clave de idempotencia ya se usó con datos diferentes o la solicitud no es válida.",
    503: "El servicio no está disponible temporalmente. Intenta de nuevo en unos segundos.",
}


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
    """Cliente HTTP desacoplado para operar ReservaU exclusivamente vía /v2/."""

    def __init__(
        self,
        base_url: str,
        timeout: float = 30.0,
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
        timeout: float = 30.0,
        transporte: TransporteHTTP | None = None,
    ) -> ClienteReservaU:
        return cls(
            base_url=os.getenv("API_URL", ""),
            timeout=timeout,
            transporte=transporte,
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
        except (urllib.error.URLError, TimeoutError, OSError):
            return RespuestaAPI(
                ok=False,
                estado=503,
                datos=None,
                error="No se pudo conectar con la API de ReservaU. Intenta de nuevo en unos segundos.",
            )

        if 200 <= estado < 300:
            return RespuestaAPI(ok=True, estado=estado, datos=datos, error=None)
        return RespuestaAPI(
            ok=False,
            estado=estado,
            datos=None,
            error=_mensaje_error(estado, datos),
        )

    def registrar_usuario(self, email: str, clave: str) -> RespuestaAPI:
        return self._solicitar(
            "POST",
            "/v2/usuarios",
            cuerpo={"email": email, "clave": clave},
        )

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
            "POST", "/v2/sesiones/seleccion", cuerpo={"email": email},
        )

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
