"""Escenario 10: caída del proceso entre el cobro y la confirmación."""

import json
import multiprocessing
import os
from datetime import datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from adaptadores.bootstrap import construir_servicio
from adaptadores.http import crear_app

RUTA = "/v2/reservas"
CAIDA_TRAS_COBRO = 73
CUERPO = {
    "recurso": "Norte-cancha2",
    "fecha": "2026-12-16",
    "inicio": "18:00",
    "duracion_min": 60,
}


def _servicio():
    servicio = construir_servicio()
    servicio.reloj.fijar(datetime(2026, 12, 6, 8))
    return servicio


def _primera_instancia(cabeceras):
    servicio = _servicio()
    pasarela = servicio.pagos.pasarela
    cobrar = pasarela.cobrar

    def cobrar_y_caer(*args, **kwargs):
        cobrar(*args, **kwargs)
        # La pasarela ya confirmó su transacción. Solo se termina el proceso hijo.
        os._exit(CAIDA_TRAS_COBRO)

    pasarela.cobrar = cobrar_y_caer
    with TestClient(crear_app(servicio)) as cliente:
        cliente.post(RUTA, headers=cabeceras, json=CUERPO)


def _provocar_caida(cabeceras):
    proceso = multiprocessing.get_context("spawn").Process(
        target=_primera_instancia, args=(cabeceras,)
    )
    proceso.start()
    try:
        proceso.join(timeout=30)
        assert proceso.exitcode == CAIDA_TRAS_COBRO
    finally:
        if proceso.is_alive():
            proceso.kill()
            proceso.join(timeout=5)
        proceso.close()


def _verificar_base(base, cabeceras, respuesta=None):
    with base.conectar() as conexion:
        cobros = conexion.execute("SELECT clave, respuesta FROM cobros").fetchall()
        reservas = conexion.execute("SELECT id, estado FROM reservas").fetchall()
        registros = conexion.execute(
            "SELECT ruta, clave, cuerpo, respuesta FROM idempotencia"
        ).fetchall()

    assert len(cobros) == 1
    cargo = json.loads(cobros[0]["respuesta"])
    identificador = cargo["idReserva"]
    assert cobros[0]["clave"] == f"reserva:{identificador}"
    assert cargo["monto"] == "5.00"
    assert cargo["estado"] == "COBRADA"
    assert len(registros) == 1
    registro = registros[0]
    assert registro["ruta"] == RUTA + ":" + cabeceras["Authorization"]
    assert registro["clave"] == cabeceras["Idempotency-Key"]
    assert json.loads(registro["cuerpo"]) == CUERPO
    if respuesta is None:
        assert reservas == []
        assert registro["respuesta"] is None
    else:
        assert respuesta["id"] == identificador
        assert reservas == [{"id": identificador, "estado": "ACTIVA"}]
        assert json.loads(registro["respuesta"]) == [201, respuesta]
    return identificador


@pytest.fixture
def operacion_pendiente(base, monkeypatch):
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    opciones = conninfo_to_dict(base.url)["options"]
    url = make_conninfo(
        base.url, options=f"{opciones} -c lock_timeout=5000", connect_timeout=5
    )
    monkeypatch.setenv("DATABASE_URL", url)
    for variable in ("ENTORNO", "ADMIN_EMAIL", "ADMIN_CLAVE"):
        monkeypatch.delenv(variable, raising=False)

    with TestClient(crear_app(_servicio())) as segunda:
        usuario = {"email": "ana@example.org", "clave": "prueba"}
        assert segunda.post("/v2/usuarios", json=usuario).status_code == 201
        sesion = segunda.post("/v2/sesiones", json=usuario)
        assert sesion.status_code == 200
        cabeceras = {
            "Authorization": sesion.json()["token"],
            "Idempotency-Key": uuid4().hex,
        }
        _provocar_caida(cabeceras)
        identificador = _verificar_base(base, cabeceras)
        yield segunda, cabeceras, identificador


def _recuperar(base, operacion):
    cliente, cabeceras, identificador = operacion
    respuesta = cliente.post(RUTA, headers=cabeceras, json=CUERPO)
    assert respuesta.status_code == 201
    datos = respuesta.json()
    assert _verificar_base(base, cabeceras, datos) == identificador
    return datos


def test_caida_durante_cobro_recupera_reserva_sin_duplicar(base, operacion_pendiente):
    cliente, cabeceras, identificador = operacion_pendiente
    datos = _recuperar(base, operacion_pendiente)
    consulta = cliente.get(f"{RUTA}/{identificador}", headers=cabeceras)
    assert consulta.status_code == 200
    assert consulta.json() == datos


def test_reintentos_posteriores_no_duplican_cobro_ni_reserva(base, operacion_pendiente):
    original = _recuperar(base, operacion_pendiente)
    for _ in range(3):
        assert _recuperar(base, operacion_pendiente) == original


def test_clave_pendiente_rechaza_cuerpo_diferente(base, operacion_pendiente):
    cliente, cabeceras, identificador = operacion_pendiente
    rechazo = cliente.post(RUTA, headers=cabeceras, json={**CUERPO, "inicio": "19:00"})
    assert rechazo.status_code == 422
    assert _verificar_base(base, cabeceras) == identificador
    _recuperar(base, operacion_pendiente)
