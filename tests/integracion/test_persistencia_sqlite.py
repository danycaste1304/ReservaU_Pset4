from dataclasses import replace
from datetime import datetime

from adaptadores.repositorios import RepositorioSQLite


def test_sqlite_conserva_reserva_y_ocupaciones(tmp_path, crear_reserva):
    ruta = tmp_path / "reservas.sqlite"
    reserva = crear_reserva(
        ocupados=("Norte-sala", "Norte-proyector"),
        notas="Sesión de diseño",
        serie="serie-1",
    )
    RepositorioSQLite(ruta).confirmar([reserva])

    reabierto = RepositorioSQLite(ruta)
    assert reabierto.obtener(reserva.id) == reserva
    for recurso in reserva.ocupados:
        assert not reabierto.disponible([recurso], reserva.franja)


def test_sqlite_conserva_cancelacion(tmp_path, crear_reserva):
    ruta = tmp_path / "reservas.sqlite"
    original = RepositorioSQLite(ruta)
    reserva = crear_reserva()
    original.confirmar([reserva])
    instante = datetime(2026, 12, 7, 10)
    original.cambiar_estado(reserva.id, "CANCELADA", instante)

    reabierto = RepositorioSQLite(ruta)
    assert reabierto.obtener(reserva.id) == replace(
        reserva, estado="CANCELADA", cerrada_en=instante
    )
    assert reabierto.disponible(reserva.ocupados, reserva.franja)


def test_sqlite_conserva_bloqueo_y_anulacion(tmp_path, crear_reserva, crear_bloqueo):
    ruta = tmp_path / "reservas.sqlite"
    original = RepositorioSQLite(ruta)
    reserva = crear_reserva()
    original.confirmar([reserva])
    bloqueo = crear_bloqueo()
    original.bloquear([bloqueo])

    reabierto = RepositorioSQLite(ruta)
    assert reabierto.obtener(reserva.id) == replace(
        reserva, estado="ANULADA", cerrada_en=bloqueo.aplicado_en
    )
    assert not reabierto.disponible(reserva.ocupados, reserva.franja)
