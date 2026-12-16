import pytest


@pytest.fixture
def admin(iniciar_usuario):
    return iniciar_usuario("admin", "admin")


def test_bloqueo_anula_solo_la_semana_afectada(servicio, admin, ana, franja):
    servicio.asignar_prioridad(admin, "ana@example.org", "Equipo Norte")
    primera, segunda = servicio.reservar_recurrente(ana, "Norte-cancha", franja, 2)
    afectadas = servicio.bloquear(
        admin, ["Norte-cancha"], [segunda.franja], "Mantenimiento"
    )
    assert [r.id for r in afectadas] == [segunda.id]
    assert servicio.repo.obtener(primera.id).estado == "ACTIVA"
    assert servicio.repo.obtener(segunda.id).estado == "ANULADA"
    assert not servicio.buscar(ana, "Norte-cancha", segunda.franja)
    reporte = servicio.reporte(admin, "Norte", franja.inicio, segunda.franja.fin)
    assert reporte == {"sede": "Norte", "reservas": 2, "minutos": 60}
    assert [evento["accion"] for evento in servicio.registro_administrativo] == [
        "ASIGNAR_PRIORIDAD",
        "CREAR_BLOQUEO",
    ]


def test_estudiante_no_puede_asignarse_prioridad(servicio, ana):
    with pytest.raises(PermissionError):
        servicio.asignar_prioridad(ana, "ana@example.org", "Equipo Norte")
    assert not servicio.registro_administrativo


def test_deshabilitar_requiere_resolver_reservas_activas(servicio, admin, ana, franja):
    reserva = servicio.reservar(ana, "Norte-sala", franja)
    with pytest.raises(ValueError, match="reservas activas"):
        servicio.gestionar_recurso(admin, "Norte-sala", habilitado=False)
    cierre = servicio.cancelar(admin, reserva.id, administrativo=True)
    assert cierre.estado == "ANULADA"
    servicio.gestionar_recurso(admin, "Norte-sala", habilitado=False)
    with pytest.raises(ValueError, match="deshabilitado"):
        servicio.reservar(ana, "Norte-sala", franja)
