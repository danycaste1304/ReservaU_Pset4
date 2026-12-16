import pytest


def test_serie_semanal(servicio, capitan, franja, crear_franja):
    reservas = servicio.reservar_recurrente(capitan, "Norte-cancha", franja, 2)
    assert [r.franja for r in reservas] == [franja, crear_franja(dias=9)]
    assert reservas[0].serie and reservas[0].serie == reservas[1].serie
    assert all(r.tipo == "equipo" for r in reservas)


def test_conflicto_segunda_semana_no_deja_reservas_parciales(
    servicio, ana, capitan, franja, crear_franja
):
    servicio.reservar(ana, "Norte-cancha", crear_franja(dias=9))
    with pytest.raises(ValueError, match="Semana 2"):
        servicio.reservar_recurrente(capitan, "Norte-cancha", franja, 3)
    assert not servicio.mis_reservas(capitan)
    assert servicio.buscar(ana, "Norte-cancha", franja) == ["Norte-cancha"]


def test_solo_capitan_puede_crear_serie(servicio, ana, franja):
    with pytest.raises(ValueError, match="Solo capitanes"):
        servicio.reservar_recurrente(ana, "Norte-cancha", franja, 2)
