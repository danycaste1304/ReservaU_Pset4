from datetime import datetime
from unittest.mock import Mock

import pytest

from adaptadores.bootstrap import construir_servicio
from adaptadores.infraestructura import NotificadorSede
from adaptadores.repositorios import RepositorioSQLite
from dominio.modelo import Franja


TRAMO = Franja(datetime(2026, 12, 8, 18), datetime(2026, 12, 8, 19))


@pytest.fixture
def servicio_local(monkeypatch):
    for variable in ("DATABASE_URL", "ENTORNO", "ADMIN_EMAIL", "ADMIN_CLAVE"):
        monkeypatch.delenv(variable, raising=False)
    servicio = construir_servicio()
    servicio.reloj.fijar(datetime(2026, 12, 6, 8))
    servicio.registrar("ana@example.org", "prueba")
    token = servicio.iniciar_sesion("ana@example.org", "prueba")["token"]
    return servicio, token


@pytest.fixture(params=["memoria", "sqlite", "postgresql"])
def entorno(request, servicio_local, tmp_path):
    servicio, token = servicio_local
    if request.param == "sqlite":
        servicio.repo = RepositorioSQLite(tmp_path / "eventos.sqlite")
    elif request.param == "postgresql":
        base = request.getfixturevalue("base")
        from adaptadores.postgres import RepositorioPostgreSQL

        servicio.repo = RepositorioPostgreSQL(base)
    return servicio, token


def test_mitad_notifica_una_vez_y_rechazo_no_notifica(entorno, monkeypatch):
    servicio, token = entorno
    invalidar = Mock(wraps=servicio.cache.invalidar)
    monkeypatch.setattr(servicio.cache, "invalidar", invalidar)
    cancha = "Norte-principal"

    def verificar_destinos():
        assert sorted(llamada.args for llamada in invalidar.call_args_list) == [
            (cancha, TRAMO),
            (cancha + "-A", TRAMO),
        ]
        invalidar.reset_mock()

    reserva = servicio.reservar(token, cancha, TRAMO, parte="A")
    verificar_destinos()
    with pytest.raises(ValueError, match="ocupada"):
        servicio.reservar(token, cancha, TRAMO)
    invalidar.assert_not_called()
    servicio.cancelar(token, reserva.id)
    verificar_destinos()
    assert sorted(
        m["datos"]["recurso"] for m in servicio.franjas_liberadas.pendientes
    ) == [cancha, cancha + "-A"]


def test_cache_se_invalida_al_ocupar_y_liberar(entorno):
    servicio, token = entorno
    sala = "Norte-sala2"
    inicial = servicio.repo.lecturas_disponibilidad
    for _ in range(50):
        assert servicio.buscar(token, sala, TRAMO) == [sala]
    assert servicio.repo.lecturas_disponibilidad == inicial + 1
    reserva = servicio.reservar(token, sala, TRAMO)
    assert servicio.buscar(token, sala, TRAMO) == []
    servicio.cancelar(token, reserva.id)
    assert servicio.buscar(token, sala, TRAMO) == [sala]


def test_caida_sms_reintenta_y_aisla_avisos_agotados(servicio_local):
    servicio, token = servicio_local
    proveedor = NotificadorSede()
    proveedor.sur_disponible = False

    def enviar(tipo, datos):
        assert tipo == "aviso"
        proveedor.enviar(datos["sede"], datos["destinatario"], datos["texto"])

    reserva = servicio.reservar(token, "Sur-cancha1", TRAMO)
    cola = servicio.avisos
    cola.procesar_uno(enviar)
    assert len(cola.pendientes) == 1
    assert not proveedor.entregados
    proveedor.sur_disponible = True
    cola.procesar_uno(enviar)
    assert len(proveedor.entregados) == 1
    assert not cola.pendientes

    proveedor.sur_disponible = False
    otra = servicio.reservar(
        token, "Sur-cancha1", Franja(TRAMO.fin, datetime(2026, 12, 8, 20))
    )
    for _ in range(3):
        cola.procesar_uno(enviar)
    assert not cola.pendientes
    assert [m["datos"]["idReserva"] for m in cola.muertos] == [otra.id]
    for identificador in (reserva.id, otra.id):
        assert servicio.repo.obtener(identificador).estado == "ACTIVA"


@pytest.mark.parametrize("horas,resultado", [(2, "REEMBOLSADA"), (1, "RETENIDA")])
def test_cancelacion_resuelve_garantia_una_vez(servicio_local, horas, resultado):
    servicio, token = servicio_local
    reserva = servicio.reservar(token, "Norte-cancha2", TRAMO)
    servicio.reloj.fijar(TRAMO.inicio.replace(hour=18 - horas))
    servicio.cancelar(token, reserva.id)
    (mensaje,) = servicio.resultados_pago.pendientes
    datos = mensaje["datos"]
    assert datos["idReserva"] == reserva.id
    for _ in range(4):
        assert (
            servicio.pagos.aplicar_resultado(reserva.id, datos["resultado"])
            == resultado
        )
    assert len(servicio.pagos.pasarela.cargos) == 1
