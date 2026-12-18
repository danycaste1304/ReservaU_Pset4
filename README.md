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

## API HTTP local

La API usa los adaptadores en memoria hasta integrar PostgreSQL en el PR-1.3.
Requiere Python y las dependencias de `requirements.txt`:

```bash
python -m pip install -r requirements.txt
python -m uvicorn adaptadores.servidor:app --reload
```

Para verificar los contratos HTTP y la simulación desde un clon limpio:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q tests/test_http.py
python simulacion.py
```

La documentación interactiva queda en `http://127.0.0.1:8000/docs`.
`GET /health` devuelve `estado`, `entorno` (valor de `ENTORNO`, por defecto `local`)
y `sha` (valor de `BUILD_SHA`, por defecto `desconocido`). El Dockerfile de
PR-2.4 debe pasar el SHA del commit al contenedor como `BUILD_SHA` para que
el endpoint identifique la versión desplegada.
`POST /v2/usuarios` registra estudiantes y `POST /v2/sesiones` entrega un token
tras verificar correo y contraseña. Las rutas de reservas y pagos reciben ese
valor en la cabecera `Authorization`. Para crear un administrador local, configura
`ADMIN_EMAIL` y `ADMIN_CLAVE` en el entorno antes de iniciar Uvicorn; no hay una
contraseña administrativa predeterminada en el servidor.

## Variables de entorno

[`.env.example`](.env.example) contiene las variables del sistema, sin sus valores. Cópialo como `.env` para trabajar en tu computadora. Git ignora `.env`.

## Checks de GitHub Actions

Cada PR hacia `dev` o `main` corre [`.github/workflows/ci.yml`](.github/workflows/ci.yml):

| Job | Qué revisa |
|---|---|
| `origen` | Solo en PRs hacia `main`: que vengan de `dev`. |
| `calidad` | `ruff` y las pruebas con una base PostgreSQL temporal. Falla si la cobertura de `dominio/` y `casos_de_uso/` baja del 80 %. |
| `punta_a_punta` | Levanta el sistema con Docker Compose y corre las pruebas marcadas con `@pytest.mark.e2e`. |

Para correr lo mismo que `calidad` en tu computadora:

```bash
python -m pip install -r requirements-dev.txt
ruff check .
pytest -m "not e2e" --cov --cov-report=term-missing
```
