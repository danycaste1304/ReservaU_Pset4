import pytest


@pytest.mark.parametrize(
    "hora,minuto,solapa",
    [
        (16, 0, False),
        (17, 0, False),
        (17, 30, True),
        (18, 0, True),
        (18, 30, True),
        (19, 0, False),
    ],
)
def test_solapamiento_simetrico(franja, crear_franja, hora, minuto, solapa):
    otra = crear_franja(hora, minuto)
    assert franja.se_solapa(otra) is solapa
    assert otra.se_solapa(franja) is solapa


@pytest.mark.parametrize("duracion", [-1, 0, 360])
def test_rechaza_duracion_invalida_o_cambio_de_dia(crear_franja, duracion):
    with pytest.raises(ValueError, match="duración positiva"):
        crear_franja(duracion=duracion)
