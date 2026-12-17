"""Composición inicial de adaptadores para la API HTTP."""

import os
from datetime import datetime

from adaptadores.catalogo import construir_arbol
from adaptadores.infraestructura import (
    CacheDisponibilidad, ColaMemoria, ContabilidadPagos,
    PasarelaSimulada, RegistroUsuarios, RelojSimulado,
)
from adaptadores.repositorios import RepositorioMemoria
from casos_de_uso.servicios import ServicioReservaU
from dominio.modelo import Espacio, ListaEspera, Usuario


def construir_servicio():
    norte, sur = construir_arbol()
    raiz = Espacio("universidad", "ReservaU", "Norte", [norte, sur])
    repo = RepositorioMemoria()
    reloj = RelojSimulado(datetime.now())
    usuarios = RegistroUsuarios()
    admin_email = os.getenv("ADMIN_EMAIL")
    admin_clave = os.getenv("ADMIN_CLAVE")
    if bool(admin_email) != bool(admin_clave):
        raise ValueError("ADMIN_EMAIL y ADMIN_CLAVE deben configurarse juntos")
    if admin_email:
        usuarios.agregar(Usuario(admin_email, admin_clave, "admin"))
    franjas, avisos, resultados = ColaMemoria(), ColaMemoria(), ColaMemoria()
    pagos = ContabilidadPagos(PasarelaSimulada())
    return ServicioReservaU(
        repo, usuarios, reloj, CacheDisponibilidad(reloj),
        ListaEspera(), franjas, avisos, resultados, pagos, raiz,
    )
