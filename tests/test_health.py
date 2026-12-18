"""Contrato mínimo de salud para identificar la versión desplegada."""

from fastapi.testclient import TestClient

from adaptadores.http import crear_app


def test_health_informa_entorno_y_sha_de_build(monkeypatch):
    monkeypatch.setenv("ENTORNO", "dev")
    monkeypatch.setenv("BUILD_SHA", "abc123def456")
    respuesta = TestClient(crear_app(object())).get("/health")
    assert respuesta.status_code == 200
    assert respuesta.json() == {
        "estado": "ok", "entorno": "dev", "sha": "abc123def456",
    }


def test_health_local_sin_variables(monkeypatch):
    monkeypatch.delenv("ENTORNO", raising=False)
    monkeypatch.delenv("BUILD_SHA", raising=False)
    respuesta = TestClient(crear_app(object())).get("/health")
    assert respuesta.status_code == 200
    assert respuesta.json() == {
        "estado": "ok", "entorno": "local", "sha": "desconocido",
    }
