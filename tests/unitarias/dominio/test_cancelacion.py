from datetime import timedelta

import pytest

from dominio.modelo import politica_cancelacion


@pytest.mark.parametrize("tipo,horas", [("regular", 2), ("equipo", 24)])
@pytest.mark.parametrize(
    "margen,estado", [(-1, "NO_SHOW"), (0, "CANCELADA"), (1, "CANCELADA")]
)
def test_ventana_de_cancelacion(reloj, tipo, horas, margen, estado):
    inicio = reloj.ahora() + timedelta(hours=horas, minutes=margen)
    assert politica_cancelacion(tipo).resultado(inicio, reloj.ahora()) == estado


@pytest.mark.parametrize("minutos", [0, 1])
def test_reserva_ya_iniciada(reloj, minutos):
    inicio = reloj.ahora()
    reloj.avanzar(minutos)
    with pytest.raises(ValueError, match="ya comenzó"):
        politica_cancelacion("regular").resultado(inicio, reloj.ahora())
