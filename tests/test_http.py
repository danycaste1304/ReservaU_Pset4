"""Contratos HTTP de la API FastAPI con adaptadores en memoria."""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from adaptadores.bootstrap import construir_servicio
from adaptadores.http import crear_app


@pytest.fixture
def api():
    servicio = construir_servicio()
    servicio.reloj.fijar(datetime(2026, 12, 6, 8))
    cliente = TestClient(crear_app(servicio))
    registro = cliente.post(
        "/v2/usuarios",
        json={"email": "ana@usfq.edu.ec", "clave": "clave123"},
    )
    assert registro.status_code == 201
    sesion = cliente.post(
        "/v2/sesiones",
        json={"email": "ana@usfq.edu.ec", "clave": "clave123"},
    )
    assert sesion.status_code == 200
    return cliente, servicio, {"Authorization": sesion.json()["token"]}


def test_v1_y_v2_comparten_reservas_con_formatos_distintos(api):
    cliente, _, cabeceras = api
    v1 = cliente.post(
        "/v1/reservas",
        json={"recurso": "Norte-cancha2", "fecha": "2026-12-16", "hora": 18},
        headers=cabeceras,
    )
    assert v1.status_code == 201
    consulta_v2 = cliente.get(
        f"/v2/reservas/{v1.json()['id']}", headers=cabeceras,
    )
    assert consulta_v2.status_code == 200
    assert consulta_v2.json()["inicio"] == "18:00"
    assert consulta_v2.json()["duracion_min"] == 60

    v2 = cliente.post(
        "/v2/reservas",
        json={"recurso": "Norte-sala2", "fecha": "2026-12-17",
              "inicio": "18:30", "duracion_min": 90},
        headers={**cabeceras, "Idempotency-Key": "formato-v2"},
    )
    assert v2.status_code == 201
    consulta_v1 = cliente.get(
        f"/v1/reservas/{v2.json()['id']}", headers=cabeceras,
    )
    assert consulta_v1.status_code == 200
    assert consulta_v1.json()["hora"] == 18
    assert consulta_v1.json()["minuto"] == 30
    assert consulta_v1.json()["duracion_min"] == 90
    assert len(cliente.get("/v2/reservas", headers=cabeceras).json()["reservas"]) == 2


def test_reserva_v2_reintenta_sin_duplicar_y_respeta_409_422(api):
    cliente, _, cabeceras = api
    cuerpo = {"recurso": "Norte-cancha2", "fecha": "2026-12-16",
              "inicio": "18:00", "duracion_min": 60}
    con_clave = {**cabeceras, "Idempotency-Key": "misma-reserva"}
    primera = cliente.post("/v2/reservas", json=cuerpo, headers=con_clave)
    repetida = cliente.post("/v2/reservas", json=cuerpo, headers=con_clave)
    assert primera.status_code == repetida.status_code == 201
    assert primera.json() == repetida.json()
    assert len(cliente.get("/v2/reservas", headers=cabeceras).json()["reservas"]) == 1
    cambiada = cliente.post(
        "/v2/reservas", json={**cuerpo, "inicio": "19:00"}, headers=con_clave,
    )
    assert cambiada.status_code == 422
    assert "error" in cambiada.json()
    assert cliente.post("/v2/reservas", json=cuerpo, headers=cabeceras).status_code == 409
    for ruta in ("/v1/reservas", "/v2/reservas"):
        sin_cuerpo = cliente.post(ruta, headers=con_clave)
        assert sin_cuerpo.status_code == 409
        assert set(sin_cuerpo.json()) == {"error"}


def test_cancelacion_repetida_no_genera_otra_franja(api):
    cliente, servicio, cabeceras = api
    creada = cliente.post(
        "/v2/reservas",
        json={"recurso": "Norte-cancha2", "fecha": "2026-12-16",
              "inicio": "18:00", "duracion_min": 60},
        headers={**cabeceras, "Idempotency-Key": "cancelar-una"},
    )
    assert creada.status_code == 201
    ruta = f"/v2/reservas/{creada.json()['id']}/cancelacion"
    primera = cliente.post(ruta, json={}, headers=cabeceras)
    pendientes = len(servicio.franjas_liberadas.pendientes)
    repetida = cliente.post(ruta, json={}, headers=cabeceras)
    assert primera.status_code == repetida.status_code == 200
    assert primera.json() == repetida.json()
    assert primera.json()["estado"] == "CANCELADA"
    assert len(servicio.franjas_liberadas.pendientes) == pendientes
    assert cliente.post(ruta, json={}).status_code == 403


def test_pago_recupera_respuesta_perdida_sin_cobrar_dos_veces(api):
    cliente, servicio, cabeceras = api
    pasarela = servicio.pagos.pasarela
    pasarela.perder_proximas_respuestas = 1
    cuerpo = {"idReserva": "reserva-pago", "monto": "5.00"}
    con_clave = {**cabeceras, "Idempotency-Key": "pago-una-vez"}
    perdido = cliente.post("/v2/pagos", json=cuerpo, headers=con_clave)
    recuperado = cliente.post("/v2/pagos", json=cuerpo, headers=con_clave)
    assert perdido.status_code == 503
    assert recuperado.status_code == 200
    assert len(pasarela.cargos) == 1
    cambiado = cliente.post(
        "/v2/pagos", json={**cuerpo, "monto": "7.00"}, headers=con_clave,
    )
    assert cambiado.status_code == 422
    assert cliente.post("/v2/pagos", json=cuerpo, headers=cabeceras).status_code == 409
    sin_cuerpo = cliente.post("/v2/pagos", headers=con_clave)
    assert sin_cuerpo.status_code == 409
    assert set(sin_cuerpo.json()) == {"error"}
    monto_invalido = cliente.post(
        "/v2/pagos",
        json={**cuerpo, "monto": "no-es-un-numero"},
        headers={**cabeceras, "Idempotency-Key": "monto-invalido"},
    )
    assert monto_invalido.status_code == 409


def test_registro_no_permite_admin_y_sesion_requiere_clave(api):
    cliente, servicio, cabeceras = api
    intento_admin = cliente.post(
        "/v2/usuarios",
        json={"email": "intruso@usfq.edu.ec", "clave": "clave123", "rol": "admin"},
    )
    assert intento_admin.status_code == 409
    assert servicio.usuarios.obtener("intruso@usfq.edu.ec") is None
    incorrecta = cliente.post(
        "/v2/sesiones", json={"email": "ana@usfq.edu.ec", "clave": "incorrecta"},
    )
    assert incorrecta.status_code == 409
    nueva = cliente.post(
        "/v2/sesiones", json={"email": "ana@usfq.edu.ec", "clave": "clave123"},
    )
    assert nueva.status_code == 200
    assert nueva.json()["token"] != cabeceras["Authorization"]
    assert cliente.get(
        "/v2/reservas", headers={"Authorization": "sesion:ana@usfq.edu.ec"},
    ).status_code == 403
