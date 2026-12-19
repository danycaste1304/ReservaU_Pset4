import pytest


@pytest.mark.e2e
def test_reintentos_y_cambio_de_cuerpo(
    crear_reserva, estudiante, clave_idempotencia, listar
):
    original = crear_reserva(estudiante, clave=clave_idempotencia)
    for _ in range(3):
        assert crear_reserva(estudiante, clave=clave_idempotencia) == original
    crear_reserva(estudiante, clave=clave_idempotencia, inicio="19:00", esperado=422)
    assert listar(estudiante) == [original]


@pytest.mark.e2e
def test_claves_independientes_por_usuario(
    crear_reserva, estudiante, crear_usuario, clave_idempotencia, listar
):
    otra = crear_usuario()[1]
    primera = crear_reserva(estudiante, clave=clave_idempotencia)
    segunda = crear_reserva(otra, clave=clave_idempotencia, inicio="19:00")
    assert primera["id"] != segunda["id"]
    assert listar(estudiante) == [primera]
    assert listar(otra) == [segunda]


@pytest.mark.e2e
def test_cancelacion_repetida(cliente_http, crear_reserva, estudiante, listar):
    reserva = crear_reserva(estudiante)
    ruta = f"/v2/reservas/{reserva['id']}/cancelacion"
    primera = cliente_http.post(ruta, headers=estudiante, json={}).raise_for_status()
    segunda = cliente_http.post(ruta, headers=estudiante, json={}).raise_for_status()
    assert primera.json()["estado"] == "CANCELADA"
    assert segunda.json() == primera.json()
    assert listar(estudiante) == [primera.json()]
