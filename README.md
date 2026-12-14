# ReservaU — PSet 4

Trabajo grupal de Diseño de Sistemas. ReservaU permite consultar y reservar canchas, salas de estudio y equipos universitarios.

## Base elegida: PSet 3 de Daniela Castellanos

Partimos de la [implementación del PSet 3 de Daniela Castellanos](https://github.com/danycaste1304/diseno-de-sistemas/tree/3b585e9/psets/pset-03). La elegimos por estas razones:

- **Las capas ya están separadas.** `dominio/` y `casos_de_uso/` no importan nada de `adaptadores/`, así que FastAPI y PostgreSQL se pueden agregar como adaptadores nuevos.
- **El repositorio ya es intercambiable.** Hay una versión en memoria y otra en SQLite con las mismas operaciones. PostgreSQL será la tercera.
- **Los contratos de la API ya existen.** `/v1/` y `/v2/` están definidos y documentados, y `POST /v2/reservas` ya exige `Idempotency-Key`.
- **El reloj es simulado.** Las reglas que dependen del tiempo se pueden probar sin esperar.
- **Hay 17 escenarios con verificaciones** en `simulacion.py`, que sirven de punto de partida para las pruebas automatizadas.

El código se trasladó a la raíz del repositorio. El único cambio está en `adaptadores/repositorios.py`: el repositorio SQLite ahora cierra sus conexiones, porque en Windows las conexiones abiertas impedían terminar la simulación. `dominio/` y `casos_de_uso/` no se modificaron.

## Estructura

| Ruta | Contenido |
|---|---|
| `dominio/` | Reglas de negocio |
| `casos_de_uso/` | Operaciones de ReservaU y puertos |
| `adaptadores/` | API simulada, repositorios e infraestructura simulada |
| `simulacion.py` | Escenarios del PSet 3 |
| `docs/` | [Requerimientos del PSet 4](docs/requerimientos-pset4.md) |
| `pset-03/` | Documentación original del PSet 3 |

## Ejecutar la simulación del PSet 3

Requiere Python 3.12 y no usa dependencias externas:

```bash
python simulacion.py
```

## Variables de entorno

[`.env.example`](.env.example) contiene las variables del sistema, sin sus valores. Cópialo como `.env` para trabajar en tu computadora. Git ignora `.env`.
