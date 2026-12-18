"""Mismo contrato de IDs para memoria y SQLite."""

from datetime import datetime, timedelta

import pytest

from adaptadores.repositorios import RepositorioMemoria, RepositorioSQLite
from dominio.modelo import Franja, Reserva


@pytest.fixture(params=("memoria", "sqlite"))
def repo(request, tmp_path):
    if request.param == "memoria":
        return RepositorioMemoria()
    return RepositorioSQLite(tmp_path / "reservas.db")


def reserva(identificador, dia):
    inicio = datetime(2026, 12, dia, 18)
    return Reserva(
        "ana@example.com", "Norte-cancha2", ("Norte-cancha2",),
        Franja(inicio, inicio + timedelta(hours=1)),
        id=identificador, creada_en=inicio - timedelta(days=1),
    )


def test_rechaza_id_existente_en_validar_y_confirmar(repo):
    repo.confirmar([reserva("igual", 16)])
    nueva = reserva("igual", 17)
    with pytest.raises(ValueError, match="Identificador de reserva repetido"):
        repo.validar([nueva])
    with pytest.raises(ValueError, match="Identificador de reserva repetido"):
        repo.confirmar([nueva])
    assert repo.obtener("igual").franja.inicio.day == 16


def test_rechaza_ids_repetidos_dentro_del_lote(repo):
    lote = [reserva("igual", 16), reserva("igual", 17)]
    with pytest.raises(ValueError, match="Identificador de reserva repetido"):
        repo.validar(lote)
    with pytest.raises(ValueError, match="Identificador de reserva repetido"):
        repo.confirmar(lote)
    assert repo.obtener("igual") is None
