"""Composición inicial de adaptadores para la API HTTP."""

import os
from datetime import datetime

from adaptadores.catalogo import construir_arbol
from adaptadores.infraestructura import (
    CacheDisponibilidad,
    ColaMemoria,
    ContabilidadPagos,
    PasarelaSimulada,
    RegistroUsuarios,
    RelojSimulado,
    RelojSistema,
)
from adaptadores.repositorios import RepositorioMemoria
from casos_de_uso.servicios import ServicioReservaU
from dominio.modelo import Espacio, ListaEspera, Usuario


def construir_servicio():
    norte, sur = construir_arbol()
    raiz = Espacio("universidad", "ReservaU", "Norte", [norte, sur])
    url = os.getenv("DATABASE_URL")
    if os.getenv("ENTORNO") in ("dev", "prod") and not url:
        raise ValueError("DATABASE_URL es obligatoria en dev y prod")
    if url:
        from adaptadores.postgres import (
            AlmacenIdempotenciaPostgreSQL,
            BasePostgreSQL,
            PasarelaPostgreSQL,
            RegistroUsuariosPostgreSQL,
            RepositorioPostgreSQL,
        )
        base = BasePostgreSQL(url)
        repo = RepositorioPostgreSQL(base)
        usuarios = RegistroUsuariosPostgreSQL(base)
        pasarela = PasarelaPostgreSQL(base)
        idempotencia = AlmacenIdempotenciaPostgreSQL(base)
    else:
        repo = RepositorioMemoria()
        usuarios = RegistroUsuarios()
        pasarela = PasarelaSimulada()
        idempotencia = None
    reloj = (RelojSistema() if os.getenv("ENTORNO") in ("dev", "prod")
             else RelojSimulado(datetime.now()))
    admin_email = os.getenv("ADMIN_EMAIL")
    admin_clave = os.getenv("ADMIN_CLAVE")
    if bool(admin_email) != bool(admin_clave):
        raise ValueError("ADMIN_EMAIL y ADMIN_CLAVE deben configurarse juntos")
    if admin_email and not usuarios.obtener(admin_email):
        usuarios.agregar(Usuario(admin_email, admin_clave, "admin"))
    franjas, avisos, resultados = ColaMemoria(), ColaMemoria(), ColaMemoria()
    pagos = ContabilidadPagos(pasarela)
    servicio = ServicioReservaU(
        repo, usuarios, reloj, CacheDisponibilidad(reloj),
        ListaEspera(), franjas, avisos, resultados, pagos, raiz,
    )
    servicio.idempotencia = idempotencia
    return servicio
