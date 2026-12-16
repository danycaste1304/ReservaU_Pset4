import pytest

from dominio.modelo import Usuario


def test_no_shows_se_cuentan_por_mes(reloj):
    usuario = Usuario("ana", "prueba")
    assert usuario.registrar_no_show(reloj.ahora()) == 1
    assert usuario.registrar_no_show(reloj.avanzar(60)) == 2
    assert usuario.registrar_no_show(reloj.avanzar(31 * 1440)) == 1
    assert usuario.puede_reservar(reloj.ahora())


@pytest.mark.parametrize("margen,permitido", [(-1, False), (0, True), (1, True)])
def test_suspension_de_siete_dias(reloj, margen, permitido):
    usuario = Usuario("ana", "prueba")
    for _ in range(3):
        usuario.registrar_no_show(reloj.avanzar(60))
    assert not usuario.puede_reservar(reloj.ahora())
    reloj.avanzar(7 * 1440 + margen)
    assert usuario.puede_reservar(reloj.ahora()) is permitido
