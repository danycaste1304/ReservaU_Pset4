"""La selección de mitades pertenece al recurso, no al tipo del llamador."""

import pytest

from dominio.modelo import CanchaPrincipal, Recurso


def test_solo_cancha_principal_acepta_seleccion_de_mitad():
    sala = Recurso("Norte-sala1", "Sala 1", "Norte", "sala")
    cancha = CanchaPrincipal("Norte-principal", "Cancha principal", "Norte")

    with pytest.raises(ValueError, match="Solo la cancha principal tiene mitades"):
        sala.ids_ocupacion("A")
    assert cancha.ids_ocupacion("A") == ("Norte-principal-A",)
