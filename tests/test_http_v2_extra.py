"""Pruebas de integración de las rutas /v2/ agregadas para la app web."""

from datetime import datetime

from fastapi.testclient import TestClient

from adaptadores.catalogo import construir_arbol
from adaptadores.http import crear_app
from adaptadores.infraestructura import (
    CacheDisponibilidad,
    ColaMemoria,
    ContabilidadPagos,
    PasarelaSimulada,
    RegistroUsuarios,
    RelojSimulado,
)
from adaptadores.repositorios import RepositorioMemoria
from casos_de_uso.servicios import ServicioReservaU
from dominio.modelo import Espacio, ListaEspera, Usuario


def _cliente():
    norte, sur = construir_arbol()
    raiz = Espacio("universidad", "ReservaU", "Norte", [norte, sur])
    reloj = RelojSimulado(datetime(2026, 12, 6, 8))
    usuarios = RegistroUsuarios()
    usuarios.agregar(Usuario("admin@example.com", "clave-admin-test", "admin"))
    servicio = ServicioReservaU(
        RepositorioMemoria(),
        usuarios,
        reloj,
        CacheDisponibilidad(reloj),
        ListaEspera(),
        ColaMemoria(),
        ColaMemoria(),
        ColaMemoria(),
        ContabilidadPagos(PasarelaSimulada()),
        raiz,
    )
    return TestClient(crear_app(servicio))


def _token(client, email, clave):
    r = client.post("/v2/sesiones", json={"email": email, "clave": clave})
    assert r.status_code == 200
    return r.json()["token"]


def test_usuarios_espacios_y_disponibilidad():
    client = _cliente()
    assert client.post(
        "/v2/usuarios", json={"email": "ana@example.com", "clave": "clave-demo"}
    ).status_code == 201
    lista = client.get("/v2/usuarios")
    assert lista.status_code == 200
    emails = {u["email"] for u in lista.json()["usuarios"]}
    assert emails == {"admin@example.com", "ana@example.com"}
    assert all("clave" not in u and "_hash" not in u for u in lista.json()["usuarios"])

    tok = _token(client, "ana@example.com", "clave-demo")
    esp = client.get("/v2/espacios", headers={"Authorization": tok})
    assert esp.status_code == 200
    assert any(n["id"] == "Norte-sala1" for n in esp.json()["nodos"])

    disp = client.get(
        "/v2/disponibilidad",
        params={
            "nodo_id": "Norte-piso1",
            "inicio": "2026-12-08T18:00:00",
            "fin": "2026-12-08T19:00:00",
        },
        headers={"Authorization": tok},
    )
    assert disp.status_code == 200
    assert "Norte-sala1" in disp.json()["recursos"]


def test_lista_espera_cancelacion_crea_oferta_y_acepta_con_idempotencia():
    client = _cliente()
    client.post("/v2/usuarios", json={"email": "ana@example.com", "clave": "clave-demo"})
    client.post("/v2/usuarios", json={"email": "bea@example.com", "clave": "clave-demo"})
    tok_ana = _token(client, "ana@example.com", "clave-demo")
    tok_bea = _token(client, "bea@example.com", "clave-demo")

    res = client.post(
        "/v2/reservas",
        json={
            "recurso": "Norte-sala1",
            "fecha": "2026-12-10",
            "inicio": "18:00",
            "duracion_min": 60,
        },
        headers={"Authorization": tok_ana, "Idempotency-Key": "res-orig"},
    )
    assert res.status_code == 201
    id_res = res.json()["id"]

    # Franja libre rechaza lista de espera
    assert client.post(
        "/v2/lista-espera",
        json={
            "recurso": "Norte-sala2",
            "inicio": "2026-12-10T18:00:00",
            "fin": "2026-12-10T19:00:00",
        },
        headers={"Authorization": tok_bea},
    ).status_code == 409

    # Franja ocupada inscribe en lista
    esp = client.post(
        "/v2/lista-espera",
        json={
            "recurso": "Norte-sala1",
            "inicio": "2026-12-10T18:00:00",
            "fin": "2026-12-10T19:00:00",
        },
        headers={"Authorization": tok_bea},
    )
    assert esp.status_code == 201 and esp.json()["posicion"] == 1

    # Cancelar procesa franjas_liberadas y genera oferta para bea
    assert client.post(
        f"/v2/reservas/{id_res}/cancelacion",
        json={},
        headers={"Authorization": tok_ana},
    ).status_code == 200

    ofertas = client.get("/v2/ofertas", headers={"Authorization": tok_bea})
    assert ofertas.status_code == 200 and len(ofertas.json()["ofertas"]) == 1
    oferta_id = ofertas.json()["ofertas"][0]["id"]

    a1 = client.post(
        f"/v2/ofertas/{oferta_id}/aceptar",
        headers={"Authorization": tok_bea, "Idempotency-Key": "of-1"},
    )
    a2 = client.post(
        f"/v2/ofertas/{oferta_id}/aceptar",
        headers={"Authorization": tok_bea, "Idempotency-Key": "of-1"},
    )
    assert a1.status_code == 201 and a2.status_code == 201
    assert a1.json()["id"] == a2.json()["id"]

    # Misma clave con distinta oferta devuelve 422
    assert client.post(
        "/v2/ofertas/otra-oferta/aceptar",
        headers={"Authorization": tok_bea, "Idempotency-Key": "of-1"},
    ).status_code == 422


def test_admin_recurrentes_bloqueos_recursos_reporte_y_auditoria():
    client = _cliente()
    client.post("/v2/usuarios", json={"email": "cap@example.com", "clave": "clave-demo"})
    tok_cap = _token(client, "cap@example.com", "clave-demo")
    tok_admin = _token(client, "admin@example.com", "clave-admin-test")

    # Estudiante no puede usar endpoints admin
    assert client.get("/v2/admin/reservas", headers={"Authorization": tok_cap}).status_code == 403
    assert client.get("/v2/auditoria", headers={"Authorization": tok_cap}).status_code == 403
    assert client.post(
        "/v2/prioridades",
        json={"email": "cap@example.com", "equipo": "Cóndores"},
        headers={"Authorization": tok_cap},
    ).status_code == 403

    # Admin asigna prioridad de capitán
    assert client.post(
        "/v2/prioridades",
        json={"email": "cap@example.com", "equipo": "Cóndores"},
        headers={"Authorization": tok_admin},
    ).status_code == 200

    # Capitán crea serie recurrente de 2 semanas
    rec = client.post(
        "/v2/reservas-recurrentes",
        json={
            "recurso": "Norte-principal",
            "inicio": "2026-12-20T18:00:00",
            "fin": "2026-12-20T19:00:00",
            "semanas": 2,
            "equipos": ["Norte-balon"],
        },
        headers={"Authorization": tok_cap, "Idempotency-Key": "serie-1"},
    )
    assert rec.status_code == 201 and len(rec.json()["reservas"]) == 2

    # Admin lista reservas, bloquea una ocurrencia, gestiona recurso, consulta reporte y auditoría
    assert len(
        client.get("/v2/admin/reservas", headers={"Authorization": tok_admin}).json()["reservas"]
    ) == 2

    bloq = client.post(
        "/v2/bloqueos",
        json={
            "recurso": "Norte-principal",
            "motivo": "Evento",
            "franjas": [{"inicio": "2026-12-20T18:00:00", "fin": "2026-12-20T19:00:00"}],
        },
        headers={"Authorization": tok_admin},
    )
    assert bloq.status_code == 200 and len(bloq.json()["anuladas"]) == 1

    assert client.patch(
        "/v2/recursos/Norte-sala2",
        json={"habilitado": False},
        headers={"Authorization": tok_admin},
    ).status_code == 200

    rep = client.get(
        "/v2/reportes/ocupacion",
        params={
            "sede": "Norte",
            "inicio": "2026-12-20T00:00:00",
            "fin": "2026-12-28T00:00:00",
        },
        headers={"Authorization": tok_admin},
    )
    assert rep.status_code == 200 and rep.json()["reservas"] == 2

    aud = client.get("/v2/auditoria", headers={"Authorization": tok_admin})
    assert aud.status_code == 200 and len(aud.json()["acciones"]) >= 3
