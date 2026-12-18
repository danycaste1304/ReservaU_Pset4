"""Punto de entrada para Uvicorn."""

from adaptadores.bootstrap import construir_servicio
from adaptadores.http import crear_app


app = crear_app(construir_servicio())
