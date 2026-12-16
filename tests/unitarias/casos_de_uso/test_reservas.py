from datetime import timedelta

import pytest


def test_busqueda_jerarquica_actualiza_disponibilidad(servicio, ana, franja):
    for nodo in ("campus", "piso", "Norte-sala"):
        assert "Norte-sala" in servicio.buscar(ana, nodo, franja)
    reserva = servicio.reservar(ana, "Norte-sala", franja)
    assert "Norte-sala" not in servicio.buscar(ana, "piso", franja)
    servicio.cancelar(ana, reserva.id)
    assert "Norte-sala" in servicio.buscar(ana, "piso", franja)


def test_tercera_reserva_del_dia_se_rechaza_solo_en_el_mismo_recurso(
    servicio, ana, crear_franja
):
    for hora in (18, 19):
        servicio.reservar(ana, "Norte-sala", crear_franja(hora))
    with pytest.raises(ValueError, match="límite de dos"):
        servicio.reservar(ana, "Norte-sala", crear_franja(20))
    assert len(servicio.mis_reservas(ana)) == 2
    assert "Norte-sala" in servicio.buscar(ana, "Norte-sala", crear_franja(20))
    servicio.reservar(ana, "Norte-otra", crear_franja(20))


@pytest.mark.parametrize(
    "recurso,hora,minuto,duracion,error",
    [
        ("Norte-sala", 5, 30, 60, "horario"),
        ("Norte-sala", 21, 30, 60, "horario"),
        ("Norte-sala", 18, 15, 60, "sala requiere"),
        ("Norte-sala", 18, 0, 120, "sala requiere"),
        ("Norte-cancha", 18, 30, 60, "cancha requiere"),
        ("Norte-cancha", 18, 0, 90, "cancha requiere"),
    ],
)
def test_rechaza_franjas_invalidas(
    servicio, ana, crear_franja, recurso, hora, minuto, duracion, error
):
    with pytest.raises(ValueError, match=error):
        servicio.reservar(ana, recurso, crear_franja(hora, minuto, duracion))
    assert not servicio.mis_reservas(ana)


@pytest.mark.parametrize("minutos", [14, 15, 16])
def test_seleccion_valida_hasta_quince_minutos(servicio, reloj, ana, franja, minutos):
    seleccion = reloj.ahora()
    reloj.avanzar(minutos)
    if minutos <= 15:
        reserva = servicio.reservar(ana, "Norte-sala", franja, seleccion_en=seleccion)
        assert reserva.estado == "ACTIVA"
    else:
        with pytest.raises(ValueError, match="superó 15 minutos"):
            servicio.reservar(ana, "Norte-sala", franja, seleccion_en=seleccion)


def test_ocupar_mitad_impide_cancha_completa(servicio, ana, franja):
    servicio.reservar(ana, "Norte-principal", franja, parte="A")
    with pytest.raises(ValueError, match="ocupada"):
        servicio.reservar(ana, "Norte-principal", franja)
    assert servicio.buscar(ana, "Norte-principal", franja) == ["Norte-principal-B"]


def test_proyector_asociado_tiene_calendario_propio(
    servicio, ana, franja, crear_franja
):
    reserva = servicio.reservar(ana, "Norte-sala", franja, equipos=("Norte-proyector",))
    assert set(reserva.ocupados) == {"Norte-sala", "Norte-proyector"}
    with pytest.raises(ValueError, match="ocupada"):
        servicio.reservar(ana, "Norte-proyector", franja)
    with pytest.raises(ValueError, match="otra sala"):
        servicio.reservar(
            ana, "Norte-otra", crear_franja(19), equipos=("Norte-proyector",)
        )
    assert len(servicio.mis_reservas(ana)) == 1


def test_cancelacion_propia_idempotente(servicio, ana, capitan, franja, reloj):
    reserva = servicio.reservar(ana, "Norte-cancha", franja)
    with pytest.raises(PermissionError, match="propia"):
        servicio.cancelar(capitan, reserva.id)
    cierre = servicio.cancelar(ana, reserva.id)
    assert cierre.estado == "CANCELADA"
    assert cierre.cerrada_en == reloj.ahora()
    reloj.avanzar(5)
    assert servicio.cancelar(ana, reserva.id) == cierre
    assert len(servicio.franjas_liberadas.pendientes) == 1
    assert len(servicio.resultados_pago.pendientes) == 1
    assert servicio.resultados_pago.pendientes[0]["datos"]["resultado"] == "CANCELADA"


def test_capitan_no_puede_cancelar_con_solo_dos_horas_sin_penalizacion(
    servicio, capitan, franja, reloj
):
    reserva = servicio.reservar(capitan, "Norte-cancha", franja)
    reloj.fijar(franja.inicio - timedelta(hours=2))
    assert servicio.cancelar(capitan, reserva.id).estado == "NO_SHOW"


def test_tres_cancelaciones_tardias_suspenden_por_siete_dias(
    servicio, ana, reloj, crear_franja
):
    for dia in (2, 3, 4):
        tramo = crear_franja(dias=dia)
        reloj.fijar(tramo.inicio - timedelta(hours=1))
        reserva = servicio.reservar(ana, "Norte-sala", tramo)
        assert servicio.cancelar(ana, reserva.id).estado == "NO_SHOW"
        servicio.cancelar(ana, reserva.id)
    futura = crear_franja(dias=12)
    reloj.avanzar(7 * 1440 - 1)
    with pytest.raises(ValueError, match="suspendido"):
        servicio.reservar(ana, "Norte-sala", futura)
    reloj.avanzar(1)
    assert servicio.reservar(ana, "Norte-sala", futura).estado == "ACTIVA"
