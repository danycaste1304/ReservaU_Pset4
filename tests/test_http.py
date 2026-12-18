"""Contratos HTTP de la API FastAPI con adaptadores en memoria."""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from adaptadores.bootstrap import construir_servicio
from adaptadores.http import crear_app


@pytest.fixture
def api(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("ENTORNO", raising=False)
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


def _capitan(servicio, email="cap@example.com"):
    from dominio.modelo import Usuario
    servicio.usuarios.agregar(Usuario(email, "clave123"))
    servicio.usuarios.agregar(Usuario("admin-rec@example.com", "clave123", "admin"))
    app = TestClient(crear_app(servicio))
    admin = app.post(
        "/v2/sesiones", json={"email": "admin-rec@example.com", "clave": "clave123"}
    ).json()["token"]
    assert app.post(
        "/v2/prioridades",
        json={"email": email, "equipo": "Cóndores"},
        headers={"Authorization": admin},
    ).status_code == 200
    token = app.post(
        "/v2/sesiones", json={"email": email, "clave": "clave123"}
    ).json()["token"]
    return {"Authorization": token}


def test_recurrente_recupera_respuesta_no_guardada(api):
    from adaptadores.infraestructura import AlmacenIdempotencia
    _, servicio, _ = api
    almacen = AlmacenIdempotencia()
    cliente = TestClient(crear_app(servicio, almacen))
    cabeceras = {**_capitan(servicio), "Idempotency-Key": "serie-perdida"}
    cuerpo = {
        "recurso": "Norte-principal",
        "inicio": "2026-12-20T18:00:00",
        "fin": "2026-12-20T19:00:00",
        "semanas": 2,
        "equipos": ["Norte-balon"],
    }
    creada = cliente.post("/v2/reservas-recurrentes", json=cuerpo, headers=cabeceras)
    assert creada.status_code == 201 and len(creada.json()["reservas"]) == 2
    repetida = cliente.post("/v2/reservas-recurrentes", json=cuerpo, headers=cabeceras)
    assert repetida.status_code == 201 and repetida.json() == creada.json()

    # Simula que la serie quedó persistida pero la respuesta no se guardó.
    llave = ("/v2/reservas-recurrentes:" + cabeceras["Authorization"], "serie-perdida")
    guardado, _ = almacen._datos[llave]
    almacen._datos[llave] = (guardado, None)

    recuperada = cliente.post("/v2/reservas-recurrentes", json=cuerpo, headers=cabeceras)
    assert recuperada.status_code == 201
    assert recuperada.json() == creada.json()
    assert len(servicio.repo.listar_estudiante("cap@example.com")) == 2

    assert cliente.post(
        "/v2/reservas-recurrentes", json={**cuerpo, "semanas": 3}, headers=cabeceras
    ).status_code == 422

    # Una serie nueva con otra clave sobre las mismas franjas sigue rechazándose.
    otra = cliente.post(
        "/v2/reservas-recurrentes", json=cuerpo,
        headers={**cabeceras, "Idempotency-Key": "serie-nueva"},
    )
    assert otra.status_code == 409
    assert len(servicio.repo.listar_estudiante("cap@example.com")) == 2


def _series_en_avisos(servicio, email):
    return [
        aviso["datos"]["texto"].split()[1]
        for aviso in servicio.avisos.pendientes
        if aviso["datos"].get("destinatario") == email
        and aviso["datos"].get("texto", "").startswith("Serie ")
        and "confirmada" in aviso["datos"]["texto"]
    ]


def test_recurrente_misma_serie_en_bd_respuesta_y_aviso(api):
    from adaptadores.infraestructura import AlmacenIdempotencia
    _, servicio, _ = api
    almacen = AlmacenIdempotencia()
    cliente = TestClient(crear_app(servicio, almacen))
    cabeceras = _capitan(servicio)
    admin = cliente.post(
        "/v2/sesiones", json={"email": "admin-rec@example.com", "clave": "clave123"}
    ).json()["token"]
    cuerpo = {
        "recurso": "Norte-principal",
        "inicio": "2026-12-20T18:00:00",
        "fin": "2026-12-20T19:00:00",
        "semanas": 2,
    }
    con_clave = {**cabeceras, "Idempotency-Key": "serie-aviso"}
    creada = cliente.post("/v2/reservas-recurrentes", json=cuerpo, headers=con_clave)
    assert creada.status_code == 201

    en_bd = {r.serie for r in servicio.repo.listar_estudiante("cap@example.com")}
    assert len(en_bd) == 1
    serie_bd = en_bd.pop()
    admin_reservas = cliente.get(
        "/v2/admin/reservas", headers={"Authorization": admin}
    ).json()["reservas"]
    series_http = {r["serie"] for r in admin_reservas if r["estudiante"] == "cap@example.com"}
    assert series_http == {serie_bd}
    assert _series_en_avisos(servicio, "cap@example.com") == [serie_bd]

    # El reintento idempotente no cambia la serie ni publica otro aviso.
    repetida = cliente.post("/v2/reservas-recurrentes", json=cuerpo, headers=con_clave)
    assert repetida.status_code == 201 and repetida.json() == creada.json()
    llave = ("/v2/reservas-recurrentes:" + cabeceras["Authorization"], "serie-aviso")
    guardado, _ = almacen._datos[llave]
    almacen._datos[llave] = (guardado, None)
    recuperada = cliente.post("/v2/reservas-recurrentes", json=cuerpo, headers=con_clave)
    assert recuperada.status_code == 201 and recuperada.json() == creada.json()
    assert {r.serie for r in servicio.repo.listar_estudiante("cap@example.com")} == {serie_bd}
    assert _series_en_avisos(servicio, "cap@example.com") == [serie_bd]

    # Sin Idempotency-Key la serie sigue siendo la aleatoria del caso de uso,
    # igual en BD y en el aviso.
    otra = {**cuerpo, "inicio": "2026-12-22T18:00:00", "fin": "2026-12-22T19:00:00"}
    assert cliente.post(
        "/v2/reservas-recurrentes", json=otra, headers=cabeceras
    ).status_code == 201
    series = {r.serie for r in servicio.repo.listar_estudiante("cap@example.com")}
    assert len(series) == 2
    assert sorted(_series_en_avisos(servicio, "cap@example.com")) == sorted(series)


def test_selector_sin_login_respeta_usuario_y_rol(api):
    from dominio.modelo import Usuario

    cliente, servicio, _ = api
    servicio.usuarios.agregar(Usuario("admin-demo@example.com", "clave123", "admin"))
    publicos = cliente.get("/v2/usuarios")
    assert publicos.status_code == 200
    assert all(set(u) == {"email", "rol", "equipo"} for u in publicos.json()["usuarios"])

    estudiante = cliente.post(
        "/v2/sesiones/seleccion", json={"email": "ana@usfq.edu.ec"}
    )
    assert estudiante.status_code == 200
    token_estudiante = estudiante.json()["token"]
    assert cliente.get("/v2/reservas", headers={"Authorization": token_estudiante}).status_code == 200
    creada = cliente.post(
        "/v2/reservas",
        json={"recurso": "Norte-sala2", "fecha": "2026-12-18",
              "inicio": "18:00", "duracion_min": 60},
        headers={"Authorization": token_estudiante, "Idempotency-Key": "selector-reserva"},
    )
    assert creada.status_code == 201
    assert cliente.get(
        "/v2/admin/reservas", headers={"Authorization": token_estudiante}
    ).status_code == 403

    admin = cliente.post(
        "/v2/sesiones/seleccion", json={"email": "admin-demo@example.com"}
    )
    assert admin.status_code == 200
    assert cliente.get(
        "/v2/admin/reservas", headers={"Authorization": admin.json()["token"]}
    ).status_code == 200
    assert cliente.post(
        "/v2/sesiones/seleccion", json={"email": "nadie@example.com"}
    ).status_code == 409
    assert cliente.post("/v2/sesiones/seleccion", json={}).status_code == 409
