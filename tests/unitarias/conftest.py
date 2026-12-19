from datetime import datetime, timedelta

import pytest

from adaptadores.infraestructura import (
    CacheDisponibilidad,
    ColaMemoria,
    ContabilidadPagos,
    PasarelaSimulada,
    RegistroUsuarios,
    RelojSimulado,
)
from adaptadores.repositorios import RepositorioMemoria
from casos_de_uso.servicios import ServicioReservaU
from dominio.modelo import (
    CanchaPrincipal,
    Espacio,
    Franja,
    ListaEspera,
    Recurso,
    Usuario,
)


@pytest.fixture
def reloj():
    return RelojSimulado(datetime(2026, 12, 6, 8))


@pytest.fixture
def crear_franja(reloj):
    fecha = reloj.ahora()

    def crear(hora=18, minuto=0, duracion=60, dias=2):
        inicio = fecha.replace(hour=hora, minute=minuto) + timedelta(days=dias)
        return Franja(inicio, inicio + timedelta(minutes=duracion))

    return crear


@pytest.fixture
def franja(crear_franja):
    return crear_franja()


@pytest.fixture
def servicio(reloj):
    campus = Espacio("campus", "Campus", "Norte")
    campus.agregar(CanchaPrincipal("Norte-principal", "Principal", "Norte"))
    campus.agregar(Recurso("Norte-cancha", "Secundaria", "Norte", "cancha"))
    piso = campus.agregar(Espacio("piso", "Primer piso", "Norte"))
    sala = piso.agregar(Recurso("Norte-sala", "Sala 1", "Norte", "sala"))
    piso.agregar(Recurso("Norte-otra", "Sala 2", "Norte", "sala"))
    sala.agregar(
        Recurso(
            "Norte-proyector", "Proyector", "Norte", "equipo", asociado_a="Norte-sala"
        )
    )
    return ServicioReservaU(
        RepositorioMemoria(),
        RegistroUsuarios(),
        reloj,
        CacheDisponibilidad(reloj),
        ListaEspera(),
        ColaMemoria(),
        ColaMemoria(),
        ColaMemoria(),
        ContabilidadPagos(PasarelaSimulada()),
        campus,
    )


@pytest.fixture
def iniciar_usuario(servicio):
    def iniciar(nombre, rol="estudiante"):
        correo = f"{nombre}@example.org"
        servicio.usuarios.agregar(Usuario(correo, "prueba", rol))
        return servicio.iniciar_sesion(correo, "prueba")["token"]

    return iniciar


@pytest.fixture
def ana(iniciar_usuario):
    return iniciar_usuario("ana")


@pytest.fixture
def capitan(iniciar_usuario):
    return iniciar_usuario("capitan", "capitan")
