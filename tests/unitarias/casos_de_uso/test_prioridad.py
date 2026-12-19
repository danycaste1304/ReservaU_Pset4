import pytest


@pytest.mark.parametrize(
    "hora,minuto,estados",
    [
        (17, 59, [409, 201]),
        (18, 0, [201, 409]),
        (18, 1, [201, 409]),
    ],
)
def test_prioridad_hasta_las_18(
    servicio, reloj, ana, capitan, franja, hora, minuto, estados
):
    reloj.fijar(reloj.ahora().replace(hour=hora, minute=minuto))
    respuestas = servicio.reservar_en_competencia(
        [
            (ana, "Norte-cancha", franja),
            (capitan, "Norte-cancha", franja),
        ]
    )
    assert [estado for estado, resultado in respuestas] == estados
