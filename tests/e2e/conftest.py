"""Datos de prueba exclusivos del proyecto local de Compose."""

import os
from datetime import date, timedelta
from itertools import count
from uuid import uuid4

import httpx
import pytest


@pytest.fixture
def cliente_http():
    with httpx.Client(
        base_url="http://127.0.0.1:8000", timeout=10, trust_env=False
    ) as cliente:
        try:
            salud = cliente.get("/health").raise_for_status().json()
        except httpx.HTTPError as error:
            pytest.fail(f"No se pudo verificar la API de Docker Compose: {error}")
        if salud.get("entorno") != "e2e" or salud.get("estado") != "ok":
            pytest.fail("Se requiere una API local saludable con ENTORNO=e2e")
        if os.getenv("BUILD_SHA"):
            assert salud["sha"] == os.environ["BUILD_SHA"]
        yield cliente


@pytest.fixture
def crear_usuario(cliente_http):
    def crear():
        email = f"e2e-{uuid4().hex}@example.org"
        registro = cliente_http.post(
            "/v2/usuarios", json={"email": email, "clave": uuid4().hex}
        )
        assert registro.status_code == 201, registro.text
        seleccion = cliente_http.post("/v2/sesiones/seleccion", json={"email": email})
        assert seleccion.status_code == 200
        return email, {"Authorization": seleccion.json()["token"]}

    return crear


@pytest.fixture
def estudiante(crear_usuario):
    return crear_usuario()[1]


@pytest.fixture(scope="session")
def dias():
    return count(7)


@pytest.fixture
def fecha_reserva(cliente_http, estudiante, dias):
    # En ejecuciones repetidas el volumen puede conservar reservas de otra sesión.
    for _ in range(365):
        fecha = (date.today() + timedelta(days=next(dias))).isoformat()
        respuesta = cliente_http.get(
            "/v2/disponibilidad",
            headers=estudiante,
            params={
                "nodo_id": "Norte-campus",
                "inicio": f"{fecha}T18:00:00",
                "fin": f"{fecha}T21:00:00",
            },
        )
        assert respuesta.status_code == 200
        if {
            "Norte-sala1",
            "Norte-sala2",
            "Norte-proyector",
            "Norte-principal",
        }.issubset(respuesta.json()["recursos"]):
            return fecha
    pytest.fail("No hay fechas libres en el entorno de pruebas")


@pytest.fixture
def clave_idempotencia():
    return uuid4().hex


@pytest.fixture
def crear_reserva(cliente_http, fecha_reserva):
    def crear(usuario, *, clave=None, esperado=201, **opciones):
        respuesta = cliente_http.post(
            "/v2/reservas",
            headers={**usuario, "Idempotency-Key": clave or uuid4().hex},
            json={
                "recurso": "Norte-sala2",
                "fecha": fecha_reserva,
                "inicio": "18:00",
                "duracion_min": 60,
                **opciones,
            },
        )
        assert respuesta.status_code == esperado, respuesta.text
        if esperado == 201:
            assert respuesta.json()["estado"] == "ACTIVA"
        else:
            assert respuesta.json()["error"]
        return respuesta.json()

    return crear


@pytest.fixture
def listar(cliente_http):
    def reservas(usuario):
        return (
            cliente_http.get("/v2/reservas", headers=usuario)
            .raise_for_status()
            .json()["reservas"]
        )

    return reservas
