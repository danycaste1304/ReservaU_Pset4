"""Regresión del patrón Observer al confirmar y liberar reservas."""

from datetime import datetime
from unittest.mock import Mock

import pytest

from adaptadores.bootstrap import construir_servicio
from dominio.modelo import CalendarioRecurso, Franja


SALA = "Norte-sala2"
FRANJA = Franja(datetime(2026, 12, 8, 18), datetime(2026, 12, 8, 19))


@pytest.fixture
def servicio(monkeypatch):
    for variable in ("DATABASE_URL", "ENTORNO", "ADMIN_EMAIL", "ADMIN_CLAVE"):
        monkeypatch.delenv(variable, raising=False)
    servicio = construir_servicio()
    servicio.reloj.fijar(datetime(2026, 12, 6, 8))
    return servicio


@pytest.fixture
def token(servicio):
    servicio.registrar("ana@example.org", "prueba")
    return servicio.iniciar_sesion("ana@example.org", "prueba")["token"]


def test_observador_recibe_ocupacion_del_calendario_confirmado(
    servicio, token, monkeypatch
):
    confirmar = servicio.repo.confirmar
    agregar = CalendarioRecurso.agregar
    suscripciones = []
    eventos = []

    def agregar_con_observador(calendario, reserva):
        def registrar(recurso, franja):
            # El cambio ya debe ser visible cuando se ejecuta el observador.
            eventos.append((recurso, franja, servicio.repo.obtener(reserva.id)))

        calendario.suscribir("ocupada", registrar)
        suscripciones.append(calendario)
        return agregar(calendario, reserva)

    def confirmar_con_observador(reservas):
        # Instrumentar solo la escritura, sin intervenir en repo.validar().
        with monkeypatch.context() as contexto:
            contexto.setattr(CalendarioRecurso, "agregar", agregar_con_observador)
            return confirmar(reservas)

    monkeypatch.setattr(servicio.repo, "confirmar", confirmar_con_observador)
    reserva = servicio.reservar(token, SALA, FRANJA)
    assert len(suscripciones) == 1
    assert reserva in suscripciones[0].reservas()
    assert servicio.repo.obtener(reserva.id) == reserva
    assert eventos == [(SALA, FRANJA, reserva)]


def test_reserva_rechazada_no_emite_ocupacion(servicio, token, monkeypatch):
    servicio.reservar(token, SALA, FRANJA)
    invalidar = Mock(wraps=servicio.cache.invalidar)
    monkeypatch.setattr(servicio.cache, "invalidar", invalidar)
    with pytest.raises(ValueError, match="ocupada"):
        servicio.reservar(token, SALA, FRANJA)
    invalidar.assert_not_called()


def test_cancelacion_no_duplica_liberacion(servicio, token):
    reserva = servicio.reservar(token, SALA, FRANJA)
    cierre = servicio.cancelar(token, reserva.id)
    assert servicio.cancelar(token, reserva.id) == cierre
    mensajes = servicio.franjas_liberadas.pendientes
    assert len(mensajes) == 1
    assert mensajes[0]["datos"] == {"recurso": SALA, "franja": FRANJA}


def test_observadores_no_se_duplican(servicio, token, monkeypatch):
    invalidar = Mock(wraps=servicio.cache.invalidar)
    monkeypatch.setattr(servicio.cache, "invalidar", invalidar)
    for tramo in (FRANJA, Franja(FRANJA.fin, datetime(2026, 12, 8, 20))):
        servicio.reservar(token, SALA, tramo)
        invalidar.assert_called_once_with(SALA, tramo)
        invalidar.reset_mock()


def test_fallo_observador_no_revierte_reserva(servicio, token, monkeypatch):
    reserva = servicio.reservar(token, SALA, FRANJA)
    monkeypatch.setattr(servicio.cache, "invalidar", Mock(side_effect=RuntimeError))
    cierre = servicio.cancelar(token, reserva.id)
    assert cierre.estado == "CANCELADA"
    assert servicio.repo.obtener(reserva.id) == cierre
    assert len(servicio.fallos_observer) == 1
    assert len(servicio.franjas_liberadas.pendientes) == 1
