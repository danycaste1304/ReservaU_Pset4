import pytest


@pytest.mark.e2e
def test_solapamiento_entre_estudiantes(
    crear_reserva, estudiante, crear_usuario, listar
):
    otra = crear_usuario()[1]
    primera = crear_reserva(estudiante)
    crear_reserva(otra, inicio="18:30", esperado=409)
    assert listar(otra) == []
    assert listar(estudiante) == [primera]


@pytest.mark.e2e
def test_limite_diario(crear_reserva, estudiante, listar):
    ids = {crear_reserva(estudiante, inicio=hora)["id"] for hora in ("18:00", "19:00")}
    rechazo = crear_reserva(estudiante, inicio="20:00", esperado=409)
    assert "límite" in rechazo["error"]
    assert len(ids) == 2
    assert {r["id"] for r in listar(estudiante)} == ids


@pytest.mark.e2e
def test_cancha_divisible(crear_reserva, estudiante, listar):
    cancha = "Norte-principal"
    crear_reserva(estudiante, recurso=cancha, parte="A")
    crear_reserva(estudiante, recurso=cancha, esperado=409)
    crear_reserva(estudiante, recurso=cancha, parte="B")
    assert len(listar(estudiante)) == 2


@pytest.mark.e2e
def test_equipo_asociado_ocupado(crear_reserva, estudiante, crear_usuario, listar):
    otra = crear_usuario()[1]
    crear_reserva(estudiante, recurso="Norte-sala1", equipos=["Norte-proyector"])
    rechazo = crear_reserva(otra, recurso="Norte-proyector", esperado=409)
    assert "ocupada" in rechazo["error"]
    assert listar(otra) == []


@pytest.mark.e2e
def test_privacidad_y_cancelacion_ajena(
    cliente_http, crear_reserva, estudiante, crear_usuario, listar
):
    otra = crear_usuario()[1]
    reserva = crear_reserva(estudiante)
    ruta = f"/v2/reservas/{reserva['id']}"
    assert listar(otra) == []
    detalle = cliente_http.get(ruta, headers=otra)
    assert detalle.status_code == 409
    assert set(detalle.json()) == {"error"}
    assert (
        cliente_http.post(ruta + "/cancelacion", headers=otra, json={}).status_code
        == 403
    )
    assert listar(estudiante) == [reserva]


@pytest.mark.e2e
def test_espera_y_aceptacion_inmediata(
    cliente_http,
    crear_reserva,
    estudiante,
    crear_usuario,
    fecha_reserva,
    clave_idempotencia,
    listar,
):
    otra = crear_usuario()[1]
    reserva = crear_reserva(estudiante)
    espera = cliente_http.post(
        "/v2/lista-espera",
        headers=otra,
        json={
            "recurso": reserva["recurso"],
            "inicio": f"{fecha_reserva}T18:00:00",
            "fin": f"{fecha_reserva}T19:00:00",
        },
    )
    assert espera.status_code == 201
    assert espera.json()["posicion"] == 1
    cierre = cliente_http.post(
        f"/v2/reservas/{reserva['id']}/cancelacion", headers=estudiante, json={}
    )
    assert cierre.status_code == 200
    ofertas = cliente_http.get("/v2/ofertas", headers=otra).raise_for_status()
    (oferta,) = ofertas.json()["ofertas"]
    nueva = cliente_http.post(
        f"/v2/ofertas/{oferta['id']}/aceptar",
        headers={**otra, "Idempotency-Key": clave_idempotencia},
    )
    assert nueva.status_code == 201
    assert nueva.json()["recurso"] == reserva["recurso"]
    assert listar(otra) == [nueva.json()]
