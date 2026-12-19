from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from adaptadores.bootstrap import construir_servicio
from adaptadores.http import crear_app
from dominio.modelo import Usuario


@pytest.fixture
def api(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("ENTORNO", raising=False)
    servicio = construir_servicio()
    servicio.reloj.fijar(datetime(2026, 12, 6, 8))
    for nombre, rol in (
        ("ana", "estudiante"),
        ("bea", "estudiante"),
        ("capitan", "capitan"),
    ):
        servicio.usuarios.agregar(Usuario(f"{nombre}@example.org", "prueba", rol))
    with TestClient(crear_app(servicio)) as cliente:
        yield cliente


def sesion(api, nombre):
    respuesta = api.post(
        "/v2/sesiones/seleccion", json={"email": f"{nombre}@example.org"}
    )
    assert respuesta.status_code == 200
    return {"Authorization": respuesta.json()["token"]}


def reservar(api, usuario, clave, **opciones):
    return api.post(
        "/v2/reservas",
        headers={**usuario, "Idempotency-Key": clave},
        json={
            "recurso": "Norte-sala2",
            "fecha": "2026-12-16",
            "inicio": "18:00",
            "duracion_min": 60,
            **opciones,
        },
    )


def listar(api, usuario, version="v2"):
    respuesta = api.get(f"/{version}/reservas", headers=usuario)
    assert respuesta.status_code == 200
    return respuesta.json()["reservas"]


@pytest.mark.parametrize("version", ["v1", "v2"])
@pytest.mark.parametrize(
    "cabeceras",
    [{}, {"Authorization": "invalida"}],
    ids=["sin_token", "token_invalido"],
)
def test_consultas_exigen_sesion(api, version, cabeceras):
    for ruta in ("reservas", "reservas/ajena"):
        respuesta = api.get(f"/{version}/{ruta}", headers=cabeceras)
        assert respuesta.status_code == 403
        assert "error" in respuesta.json()


def test_otra_estudiante_no_puede_consultar_ni_cancelar(api):
    ana, bea = sesion(api, "ana"), sesion(api, "bea")
    creada = reservar(api, ana, "privada")
    assert creada.status_code == 201
    identificador = creada.json()["id"]
    for version in ("v1", "v2"):
        assert listar(api, bea, version) == []
        detalle = api.get(f"/{version}/reservas/{identificador}", headers=bea)
        assert detalle.status_code == 409
        assert set(detalle.json()) == {"error"}
    cancelacion = api.post(
        f"/v2/reservas/{identificador}/cancelacion", headers=bea, json={}
    )
    assert cancelacion.status_code == 403
    assert listar(api, ana) == [creada.json()]


@pytest.mark.parametrize("primera_version", ["v1", "v2"])
def test_limite_diario_compartido_entre_versiones(api, primera_version):
    ana = sesion(api, "ana")
    if primera_version == "v1":
        primera = api.post(
            "/v1/reservas",
            headers=ana,
            json={"recurso": "Norte-sala2", "fecha": "2026-12-16", "hora": 18},
        )
    else:
        primera = reservar(api, ana, "primera")
    segunda = reservar(api, ana, "segunda", inicio="19:00")
    assert primera.status_code == segunda.status_code == 201
    tercera = reservar(api, ana, "tercera", inicio="20:00")
    assert tercera.status_code == 409
    assert "límite" in tercera.json()["error"]
    for version in ("v1", "v2"):
        assert sorted(r["id"] for r in listar(api, ana, version)) == sorted(
            [primera.json()["id"], segunda.json()["id"]]
        )


def test_clave_independiente_por_usuario(api):
    ana, bea = sesion(api, "ana"), sesion(api, "bea")
    primera = reservar(api, ana, "misma")
    segunda = reservar(api, bea, "misma", inicio="19:00")
    assert primera.status_code == segunda.status_code == 201
    assert primera.json()["id"] != segunda.json()["id"]
    assert listar(api, ana) == [primera.json()]
    assert listar(api, bea) == [segunda.json()]


def test_conflicto_cancha_completa_deja_libre_otra_mitad(api):
    ana = sesion(api, "ana")
    cancha = "Norte-principal"
    assert reservar(api, ana, "mitad-a", recurso=cancha, parte="A").status_code == 201
    assert reservar(api, ana, "completa", recurso=cancha).status_code == 409
    assert reservar(api, ana, "mitad-b", recurso=cancha, parte="B").status_code == 201
    assert len(listar(api, ana)) == 2


def test_serie_rechazada_no_deja_reservas_parciales(api):
    ana, capitan = sesion(api, "ana"), sesion(api, "capitan")
    previa = reservar(api, ana, "previa", recurso="Norte-cancha2", fecha="2026-12-23")
    assert previa.status_code == 201
    serie = api.post(
        "/v2/reservas-recurrentes",
        headers={**capitan, "Idempotency-Key": "serie"},
        json={
            "recurso": "Norte-cancha2",
            "inicio": "2026-12-16T18:00:00",
            "fin": "2026-12-16T19:00:00",
            "semanas": 3,
        },
    )
    assert serie.status_code == 409
    assert "Semana 2" in serie.json()["error"]
    assert listar(api, capitan) == []
    assert listar(api, ana) == [previa.json()]
