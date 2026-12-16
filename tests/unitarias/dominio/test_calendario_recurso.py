from dataclasses import replace

import pytest

from dominio.modelo import CalendarioRecurso, Reserva


@pytest.fixture
def reserva(franja):
    return Reserva("ana", "sala", ("sala",), franja)


def test_bloqueo_impide_confirmacion(reserva):
    calendario = CalendarioRecurso("sala", bloqueos=[reserva.franja])
    assert not calendario.disponible(reserva.franja)
    with pytest.raises(ValueError, match="bloqueada"):
        calendario.agregar(reserva)


def test_limite_por_estudiante_recurso_y_dia(reserva, crear_franja):
    calendario = CalendarioRecurso("sala")
    calendario.agregar(reserva)
    calendario.agregar(replace(reserva, id="segunda", franja=crear_franja(19)))
    tercera = replace(reserva, id="tercera", franja=crear_franja(20))
    with pytest.raises(ValueError, match="límite de dos"):
        calendario.agregar(tercera)
    assert len(calendario.reservas()) == 2
    calendario.agregar(replace(tercera, estudiante="bea"))
    calendario.agregar(replace(tercera, id="mañana", franja=crear_franja(dias=3)))
    CalendarioRecurso("otra").agregar(
        replace(reserva, recurso="otra", ocupados=("otra",))
    )


@pytest.mark.parametrize("estado", ["CANCELADA", "NO_SHOW", "ANULADA"])
def test_inactivas_no_ocupan_ni_cuentan_para_el_limite(reserva, crear_franja, estado):
    calendario = CalendarioRecurso("sala", [replace(reserva, estado=estado)])
    calendario.agregar(replace(reserva, id="nueva"))
    calendario.agregar(replace(reserva, id="segunda", franja=crear_franja(19)))
