import json
from io import BytesIO
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

import pytest

from web.cliente import (
    _TIMEOUT_POR_DEFECTO,
    ClienteReservaU,
    RespuestaAPI,
    generar_clave_idempotencia,
)


BASE = "https://api.example.org"
JSON = {"Accept": "application/json", "Content-Type": "application/json"}
AUTORIZADO = {**JSON, "Authorization": "token"}


@pytest.fixture
def transporte():
    return Mock(return_value=(200, {"id": "r1"}))


@pytest.fixture
def cliente(transporte):
    return ClienteReservaU(BASE, transporte=transporte)


@pytest.mark.parametrize("url", [None, "", "   ", "ftp://api.example.org"])
def test_configuracion_invalida(monkeypatch, url):
    if url is None:
        monkeypatch.delenv("API_URL", raising=False)
    else:
        monkeypatch.setenv("API_URL", url)
    with pytest.raises(ValueError, match="API_URL"):
        ClienteReservaU.desde_entorno()


def test_listar_desde_entorno_con_timeout_personalizado(monkeypatch, transporte):
    monkeypatch.setenv("API_URL", f" {BASE}/ ")
    cliente = ClienteReservaU.desde_entorno(timeout=4.5, transporte=transporte)
    transporte.return_value = (200, [{"id": "r1"}])
    respuesta = cliente.listar_reservas("token")
    transporte.assert_called_once_with(
        "GET",
        f"{BASE}/v2/reservas",
        {"Accept": "application/json", "Authorization": "token"},
        None,
        4.5,
    )
    assert respuesta == RespuestaAPI(True, 200, [{"id": "r1"}])


@pytest.mark.parametrize(
    "operacion,ruta,estado,datos",
    [
        ("registrar_usuario", "usuarios", 201, {"email": "ana@example.org"}),
        ("iniciar_sesion", "sesiones", 200, {"token": "sesion"}),
    ],
)
def test_credenciales_sin_autorizacion_previa(
    cliente, transporte, operacion, ruta, estado, datos
):
    transporte.return_value = (estado, datos)
    respuesta = getattr(cliente, operacion)("ana@example.org", "prueba")
    transporte.assert_called_once_with(
        "POST",
        f"{BASE}/v2/{ruta}",
        JSON,
        {"email": "ana@example.org", "clave": "prueba"},
        _TIMEOUT_POR_DEFECTO,
    )
    assert respuesta == RespuestaAPI(True, estado, datos)


def test_rechaza_rutas_v1_antes_de_enviar(cliente, transporte):
    with pytest.raises(ValueError, match="/v2/"):
        cliente._solicitar("GET", "/v1/reservas")
    transporte.assert_not_called()


def test_obtener_codifica_identificador_como_un_segmento(cliente, transporte):
    cliente.obtener_reserva("token", "r/1 ?#")
    transporte.assert_called_once_with(
        "GET",
        f"{BASE}/v2/reservas/r%2F1%20%3F%23",
        {"Accept": "application/json", "Authorization": "token"},
        None,
        _TIMEOUT_POR_DEFECTO,
    )


@pytest.mark.parametrize(
    "administrativo,cuerpo", [(False, {}), (True, {"administrativo": True})]
)
def test_cancelacion_regular_y_administrativa(
    cliente, transporte, administrativo, cuerpo
):
    transporte.return_value = (204, None)
    respuesta = cliente.cancelar_reserva("token", "r/1", administrativo=administrativo)
    transporte.assert_called_once_with(
        "POST",
        f"{BASE}/v2/reservas/r%2F1/cancelacion",
        AUTORIZADO,
        cuerpo,
        _TIMEOUT_POR_DEFECTO,
    )
    assert respuesta == RespuestaAPI(True, 204)


@pytest.mark.parametrize(
    "opciones,esperadas",
    [
        ({}, {}),
        (
            {
                "parte": "A",
                "equipos": ("balon",),
                "seleccion_en": "2026-12-06T09:00:00",
            },
            {"parte": "A", "equipos": ["balon"], "seleccion_en": "2026-12-06T09:00:00"},
        ),
    ],
)
def test_reserva_solo_envia_opciones_presentes(
    cliente, transporte, opciones, esperadas
):
    cliente.crear_reserva(
        "token", "principal", "2026-12-08", "18:00", 60, "clave", **opciones
    )
    transporte.assert_called_once_with(
        "POST",
        f"{BASE}/v2/reservas",
        {**AUTORIZADO, "Idempotency-Key": "clave"},
        {
            "recurso": "principal",
            "fecha": "2026-12-08",
            "inicio": "18:00",
            "duracion_min": 60,
            **esperadas,
        },
        _TIMEOUT_POR_DEFECTO,
    )


def test_operaciones_distintas_generan_claves_distintas():
    primera = generar_clave_idempotencia()
    segunda = generar_clave_idempotencia()
    assert primera and segunda and primera != segunda


def test_reintento_de_pago_conserva_clave_y_cuerpo(cliente, transporte):
    transporte.side_effect = [
        URLError("conexión perdida"),
        (200, {"estado": "COBRADA"}),
    ]
    fallo = cliente.cobrar_pago("token", "r1", "5.00", "pago-1")
    assert not fallo.ok and fallo.estado == 503 and fallo.datos is None
    assert fallo.error and "conexión perdida" not in fallo.error
    exito = cliente.cobrar_pago("token", "r1", "5.00", "pago-1")
    assert exito == RespuestaAPI(True, 200, {"estado": "COBRADA"})
    assert transporte.call_count == 2
    assert transporte.call_args_list[0] == transporte.call_args_list[1]
    transporte.assert_called_with(
        "POST",
        f"{BASE}/v2/pagos",
        {**AUTORIZADO, "Idempotency-Key": "pago-1"},
        {"idReserva": "r1", "monto": "5.00"},
        _TIMEOUT_POR_DEFECTO,
    )


@pytest.mark.parametrize(
    "estado,mensaje", [(403, "permisos"), (404, "no existe"), (500, "HTTP 500")]
)
def test_error_http_no_expone_detalles(monkeypatch, estado, mensaje):
    cuerpo = BytesIO(b'{"detalle":"traza interna"}')
    error = HTTPError(BASE, estado, "error", {}, cuerpo)
    monkeypatch.setattr("urllib.request.urlopen", Mock(side_effect=error))
    respuesta = ClienteReservaU(BASE).listar_reservas("token")
    assert not respuesta.ok and respuesta.estado == estado
    assert respuesta.datos is None
    assert mensaje in respuesta.error and "traza interna" not in respuesta.error
    assert cuerpo.closed


@pytest.mark.parametrize(
    "crudo,datos",
    [
        (b'{"token":"sesion"}', {"token": "sesion"}),
        (b"", None),
        (b"  ", None),
        (b"<html>error</html>", None),
    ],
)
def test_transporte_serializa_y_decodifica_sin_red(monkeypatch, crudo, datos):
    flujo = BytesIO(crudo)
    flujo.status = 200
    abrir = Mock(return_value=flujo)
    monkeypatch.setattr("urllib.request.urlopen", abrir)
    respuesta = ClienteReservaU(BASE).iniciar_sesion("ana@example.org", "prueba")
    solicitud = abrir.call_args.args[0]
    assert json.loads(solicitud.data) == {"email": "ana@example.org", "clave": "prueba"}
    assert respuesta == RespuestaAPI(True, 200, datos)
    assert flujo.closed
