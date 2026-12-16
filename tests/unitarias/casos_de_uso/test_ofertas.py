import pytest


@pytest.fixture
def fila(servicio, ana, franja, iniciar_usuario):
    bea = iniciar_usuario("bea")
    carla = iniciar_usuario("carla")
    reserva = servicio.reservar(ana, "Norte-sala", franja)
    servicio.unirse_espera(bea, "Norte-sala", franja)
    servicio.unirse_espera(carla, "Norte-sala", franja)
    servicio.cancelar(ana, reserva.id)
    assert servicio.lista.oferta_activa("Norte-sala", franja) is None
    servicio.franjas_liberadas.procesar_uno(servicio.procesar_franja_liberada)
    primera = servicio.lista.oferta_activa("Norte-sala", franja)
    assert primera.estudiante == "bea@example.org"
    return bea, carla, primera


def test_vence_y_acepta_la_segunda(servicio, reloj, fila, franja):
    bea, carla, primera = fila
    reloj.avanzar(14)
    assert not servicio.vencer_ofertas()
    reloj.avanzar(1)
    (segunda,) = servicio.vencer_ofertas()
    assert primera.estado == "VENCIDA"
    assert segunda.estudiante == "carla@example.org"
    with pytest.raises(ValueError, match="ajena"):
        servicio.reservar(bea, "Norte-sala", franja, oferta_id=segunda.id)
    reserva = servicio.reservar(carla, "Norte-sala", franja, oferta_id=segunda.id)
    assert reserva.estudiante == segunda.estudiante
    assert segunda.estado == "ACEPTADA"


def test_reserva_directa_cierra_oferta_y_conserva_fila(servicio, ana, fila, franja):
    bea, _, primera = fila
    directa = servicio.reservar(ana, "Norte-sala", franja)
    assert primera.estado == "CERRADA_OCUPADA"
    with pytest.raises(ValueError, match="cerrada"):
        servicio.reservar(bea, "Norte-sala", franja, oferta_id=primera.id)
    servicio.cancelar(ana, directa.id)
    servicio.franjas_liberadas.procesar_uno(servicio.procesar_franja_liberada)
    assert (
        servicio.lista.oferta_activa("Norte-sala", franja).estudiante
        == "carla@example.org"
    )
