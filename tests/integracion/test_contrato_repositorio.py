"""Contrato común de RepositorioReservas para los adaptadores disponibles."""

from dataclasses import replace
from datetime import datetime
from sqlite3 import IntegrityError

import pytest


def test_validar_no_persiste_ni_ocupa(repositorio, crear_reserva):
    reserva = crear_reserva()
    repositorio.validar([reserva])
    assert repositorio.obtener(reserva.id) is None
    assert not repositorio.listar_estudiante(reserva.estudiante)
    assert repositorio.disponible(reserva.ocupados, reserva.franja)


def test_confirmar_recupera_todos_los_campos(repositorio, crear_reserva):
    reserva = crear_reserva(
        recurso="Norte-cancha",
        ocupados=("Norte-cancha", "Norte-balon"),
        tipo="equipo",
        serie="serie-1",
        notas="Práctica del capitán",
    )
    assert repositorio.confirmar([reserva]) == (reserva,)
    assert repositorio.obtener(reserva.id) == reserva


def test_listar_filtra_por_estudiante(repositorio, crear_reserva, crear_franja):
    tarde = crear_reserva()
    temprano = crear_reserva("r2", franja=crear_franja(10))
    otra = crear_reserva("r3", estudiante="bea", franja=crear_franja(12))
    repositorio.confirmar([tarde, temprano, otra])
    assert sorted(repositorio.listar_estudiante("ana"), key=lambda r: r.id) == [
        tarde,
        temprano,
    ]
    assert not repositorio.listar_estudiante("carla")


def test_historial_filtra_sede_e_intervalo_semiabierto(
    repositorio, crear_reserva, crear_franja
):
    antes, inicio, dentro, fin = [
        crear_reserva(str(h), estudiante=f"alumno-{h}", franja=crear_franja(h))
        for h in range(17, 21)
    ]
    sur = crear_reserva("sur", recurso="Sur-sala")
    repositorio.confirmar([antes, inicio, dentro, fin, sur])
    historial = repositorio.historial("Norte", inicio.franja.inicio, fin.franja.inicio)
    assert sorted(r.id for r in historial) == [inicio.id, dentro.id]


def test_franjas_adyacentes_y_solapadas(repositorio, crear_reserva, crear_franja):
    reserva = crear_reserva()
    repositorio.confirmar([reserva])
    assert repositorio.disponible(reserva.ocupados, crear_franja(17))
    assert repositorio.disponible(reserva.ocupados, crear_franja(19))
    assert not repositorio.disponible(reserva.ocupados, crear_franja(18, 30))


@pytest.mark.parametrize("operacion", ["validar", "confirmar"])
def test_conflicto_dentro_del_lote_no_escribe(
    repositorio, crear_reserva, crear_franja, operacion
):
    primera = crear_reserva()
    segunda = crear_reserva("r2", estudiante="bea", franja=crear_franja(18, 30))
    with pytest.raises(ValueError, match="ocupada"):
        getattr(repositorio, operacion)([primera, segunda])
    assert repositorio.obtener(primera.id) is None
    assert repositorio.obtener(segunda.id) is None
    assert repositorio.disponible(primera.ocupados, primera.franja)


# Escenarios 3 y 11
def test_limite_diario_por_estudiante_y_recurso(
    repositorio, crear_reserva, crear_franja
):
    primera = crear_reserva()
    segunda = crear_reserva("r2", franja=crear_franja(19))
    tercera = crear_reserva("r3", franja=crear_franja(20))
    repositorio.confirmar([primera])
    repositorio.confirmar([segunda])
    for operacion in (repositorio.validar, repositorio.confirmar):
        with pytest.raises(ValueError, match="límite de dos"):
            operacion([tercera])
        assert repositorio.obtener(tercera.id) is None
        assert repositorio.disponible(tercera.ocupados, tercera.franja)

    permitidas = [
        crear_reserva("r4", estudiante="bea", franja=tercera.franja),
        crear_reserva("r5", recurso="Norte-otra", franja=tercera.franja),
        crear_reserva("r6", franja=crear_franja(dias=1)),
    ]
    assert repositorio.confirmar(permitidas) == tuple(permitidas)


@pytest.mark.parametrize(
    "id_existente", [False, True], ids=["mismo_lote", "ya_guardado"]
)
def test_id_repetido_revierte_lote_completo(
    repositorio, crear_reserva, crear_franja, id_existente
):
    original = crear_reserva()
    if id_existente:
        repositorio.confirmar([original])
    nueva = crear_reserva("nueva", recurso="Sur-sala")
    duplicada = crear_reserva(original.id, franja=crear_franja(19))
    lote = [nueva, duplicada] if id_existente else [original, duplicada]
    # Memoria detecta el ID en la aplicación y SQLite al insertar la clave primaria.
    with pytest.raises(
        (ValueError, IntegrityError),
        match="Identificador de reserva repetido|UNIQUE constraint failed: reservas.id",
    ):
        repositorio.confirmar(lote)
    assert repositorio.obtener(original.id) == (original if id_existente else None)
    assert repositorio.obtener(nueva.id) is None
    assert repositorio.disponible(duplicada.ocupados, duplicada.franja)


@pytest.mark.parametrize("estado", ["CANCELADA", "NO_SHOW", "ANULADA"])
def test_cierre_libera_recursos_y_no_se_sobrescribe(repositorio, crear_reserva, estado):
    reserva = crear_reserva(ocupados=("Norte-sala", "Norte-proyector"))
    repositorio.confirmar([reserva])
    instante = datetime(2026, 12, 7, 9)
    esperada = replace(reserva, estado=estado, cerrada_en=instante)
    assert repositorio.cambiar_estado(reserva.id, estado, instante) == esperada
    assert repositorio.disponible(reserva.ocupados, reserva.franja)
    with pytest.raises(ValueError, match="no está activa"):
        repositorio.cambiar_estado(reserva.id, "ANULADA", datetime(2026, 12, 7, 10))
    assert repositorio.obtener(reserva.id) == esperada


def test_cierre_de_reserva_inexistente(repositorio):
    with pytest.raises(ValueError, match="no está activa"):
        repositorio.cambiar_estado("ausente", "CANCELADA", datetime(2026, 12, 7, 9))
    assert repositorio.obtener("ausente") is None


# Escenario 2
def test_media_cancha_impide_reserva_completa(repositorio, crear_reserva):
    mitad = crear_reserva(recurso="Norte-principal", ocupados=("Norte-A",))
    completa = crear_reserva(
        "r2", recurso=mitad.recurso, ocupados=(mitad.recurso, "Norte-A", "Norte-B")
    )
    repositorio.confirmar([mitad])
    assert not repositorio.disponible(completa.ocupados, completa.franja)
    with pytest.raises(ValueError, match="ocupada"):
        repositorio.confirmar([completa])
    assert repositorio.disponible(["Norte-B"], completa.franja)
    assert repositorio.obtener(completa.id) is None


# Escenario 16
def test_equipo_asociado_impide_otro_prestamo(repositorio, crear_reserva):
    conjunta = crear_reserva(ocupados=("Norte-sala", "Norte-proyector"))
    equipo = crear_reserva("r2", recurso="Norte-proyector")
    repositorio.confirmar([conjunta])
    for recurso in conjunta.ocupados:
        assert not repositorio.disponible([recurso], conjunta.franja)
    with pytest.raises(ValueError, match="ocupada"):
        repositorio.confirmar([equipo])
    assert repositorio.obtener(equipo.id) is None


# Escenario 12
def test_bloqueo_anula_solo_ocurrencia_en_conflicto(
    repositorio, crear_reserva, crear_franja, crear_bloqueo
):
    primera = crear_reserva(serie="serie")
    segunda = crear_reserva("r2", serie="serie", franja=crear_franja(dias=7))
    otra = crear_reserva("r3", recurso="Norte-otra", franja=segunda.franja)
    repositorio.confirmar([primera, segunda, otra])
    bloqueo = crear_bloqueo(franja=segunda.franja)
    anulada = replace(segunda, estado="ANULADA", cerrada_en=bloqueo.aplicado_en)
    assert repositorio.bloquear([bloqueo]) == (anulada,)
    assert repositorio.obtener(primera.id) == primera
    assert repositorio.obtener(segunda.id) == anulada
    assert repositorio.obtener(otra.id) == otra
    assert not repositorio.disponible(segunda.ocupados, segunda.franja)
    with pytest.raises(ValueError, match="bloqueada"):
        repositorio.confirmar([replace(segunda, id="nueva")])


# Escenario 17
def test_conflicto_segunda_semana_no_deja_serie_parcial(
    repositorio, crear_reserva, crear_franja
):
    previa = crear_reserva("previa", estudiante="bea", franja=crear_franja(dias=7))
    repositorio.confirmar([previa])
    serie = [
        crear_reserva(f"r{i}", serie="serie", franja=crear_franja(dias=i * 7))
        for i in range(3)
    ]
    with pytest.raises(ValueError, match="ocupada"):
        repositorio.validar(serie)
    with pytest.raises(ValueError, match="Semana 2"):
        repositorio.confirmar(serie)
    assert repositorio.obtener(previa.id) == previa
    assert not repositorio.listar_estudiante("ana")
    assert repositorio.disponible(serie[0].ocupados, serie[0].franja)
