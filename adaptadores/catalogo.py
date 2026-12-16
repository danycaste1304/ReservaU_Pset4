"""Catálogo inicial de espacios de ReservaU."""

from dominio.modelo import CanchaPrincipal, Espacio, Recurso


def construir_arbol():
    campus = Espacio("Norte-campus", "Campus Norte", "Norte")
    deportivo = campus.agregar(Espacio("Norte-deportivo", "Complejo deportivo", "Norte"))
    deportivo.agregar(CanchaPrincipal("Norte-principal", "Cancha principal", "Norte"))
    deportivo.agregar(Recurso("Norte-cancha2", "Cancha secundaria", "Norte", "cancha"))
    biblio = campus.agregar(Espacio("Norte-biblio", "Biblioteca", "Norte"))
    piso1 = biblio.agregar(Espacio("Norte-piso1", "Piso 1", "Norte"))
    sala1 = piso1.agregar(Recurso("Norte-sala1", "Sala 1", "Norte", "sala"))
    sala1.agregar(Recurso("Norte-proyector", "Proyector de Sala 1", "Norte", "equipo",
                          asociado_a="Norte-sala1"))
    piso1.agregar(Recurso("Norte-sala2", "Sala 2", "Norte", "sala"))
    piso2 = biblio.agregar(Espacio("Norte-piso2", "Piso 2", "Norte"))
    ala = piso2.agregar(Espacio("Norte-ala", "Ala del piso 2", "Norte"))
    ala.agregar(Recurso("Norte-sala3", "Sala 3", "Norte", "sala"))
    deportivo.agregar(Recurso("Norte-balon", "Balón", "Norte", "equipo"))
    sur = Espacio("Sur-campus", "Campus Sur", "Sur")
    sur.agregar(Recurso("Sur-cancha1", "Cancha Sur", "Sur", "cancha"))
    return campus, sur
