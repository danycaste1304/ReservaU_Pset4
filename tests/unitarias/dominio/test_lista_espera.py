import pytest

from dominio.modelo import ListaEspera, Oferta


@pytest.mark.parametrize("minutos", [14, 15, 16])
def test_vigencia_de_oferta(reloj, franja, minutos):
    oferta = Oferta("ana", "sala", franja, reloj.ahora())
    reloj.avanzar(minutos)
    if minutos < 15:
        oferta.aceptar(reloj.ahora(), True, True)
        assert oferta.estado == "ACEPTADA"
    else:
        with pytest.raises(ValueError, match="vencida"):
            oferta.aceptar(reloj.ahora(), True, True)
        assert oferta.vencer(reloj.ahora())
        assert oferta.estado == "VENCIDA"


@pytest.mark.parametrize(
    "libre,elegible,estado",
    [
        (False, True, "CERRADA_OCUPADA"),
        (True, False, "CERRADA_INELEGIBLE"),
    ],
)
def test_cierre_sin_aceptacion(reloj, franja, libre, elegible, estado):
    oferta = Oferta("ana", "sala", franja, reloj.ahora())
    with pytest.raises(ValueError):
        oferta.aceptar(reloj.ahora(), libre, elegible)
    assert oferta.estado == estado


def test_fila_sin_duplicados_respeta_orden_de_elegibles(reloj, franja):
    lista = ListaEspera()
    for posicion, nombre in enumerate(("ana", "bea", "carla"), 1):
        assert lista.inscribir("sala", franja, nombre) == posicion
    with pytest.raises(ValueError, match="ya está"):
        lista.inscribir("sala", franja, "ana")
    primera = lista.ofrecer_siguiente(
        "sala", franja, reloj.ahora(), lambda nombre: nombre != "ana"
    )
    assert primera.estudiante == "bea"
    nuevas = lista.vencer(
        reloj.avanzar(15), lambda nombre: True, lambda recurso, tramo: True
    )
    assert primera.estado == "VENCIDA"
    assert [oferta.estudiante for oferta in nuevas] == ["carla"]
