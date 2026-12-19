from datetime import datetime, timedelta

import pytest

from adaptadores.repositorios import RepositorioMemoria, RepositorioSQLite
from dominio.modelo import Bloqueo, Franja, Reserva


@pytest.fixture(params=["memoria", "sqlite", "postgresql"])
def repositorio(request, tmp_path):
    if request.param == "memoria":
        return RepositorioMemoria()
    if request.param == "sqlite":
        return RepositorioSQLite(tmp_path / "reservas.sqlite")
    base = request.getfixturevalue("base")
    from adaptadores.postgres import RepositorioPostgreSQL

    return RepositorioPostgreSQL(base)


@pytest.fixture
def crear_franja():
    def crear(hora=18, minuto=0, duracion=60, dias=0):
        inicio = datetime(2026, 12, 8, hora, minuto) + timedelta(days=dias)
        return Franja(inicio, inicio + timedelta(minutes=duracion))

    return crear


@pytest.fixture
def crear_reserva(crear_franja):
    def crear(
        identificador="r1",
        *,
        estudiante="ana",
        recurso="Norte-sala",
        ocupados=None,
        franja=None,
        serie=None,
        notas="",
        tipo="regular",
    ):
        return Reserva(
            estudiante=estudiante,
            recurso=recurso,
            ocupados=ocupados or (recurso,),
            franja=franja or crear_franja(),
            id=identificador,
            tipo=tipo,
            creada_en=datetime(2026, 12, 6, 8, 30),
            serie=serie,
            notas=notas,
        )

    return crear


@pytest.fixture
def crear_bloqueo(crear_franja):
    def crear(recurso="Norte-sala", franja=None):
        return Bloqueo(
            recurso,
            franja or crear_franja(),
            "Mantenimiento",
            aplicado_en=datetime(2026, 12, 7, 9),
        )

    return crear
