# ReservaU — PSet 4

Trabajo grupal de Diseño de Sistemas. ReservaU permite consultar y reservar canchas, salas de estudio y equipos universitarios.

## Base elegida: PSet 3 de Daniela Castellanos

Partimos de la [implementación del PSet 3 de Daniela Castellanos](https://github.com/danycaste1304/diseno-de-sistemas/tree/3b585e9/psets/pset-03). La elegimos por estas razones:

- **Las capas ya están separadas.** `dominio/` y `casos_de_uso/` no importan nada de `adaptadores/`, así que FastAPI y PostgreSQL se pueden agregar como adaptadores nuevos.
- **El repositorio ya es intercambiable.** Hay una versión en memoria y otra en SQLite con las mismas operaciones. PostgreSQL será la tercera.
- **Los contratos de la API ya existen.** `/v1/` y `/v2/` están definidos y documentados, y `POST /v2/reservas` ya exige `Idempotency-Key`.
- **El reloj es simulado.** Las reglas que dependen del tiempo se pueden probar sin esperar.
- **Hay 17 escenarios con verificaciones** en `simulacion.py`, que sirven de punto de partida para las pruebas automatizadas.

El código se trasladó a la raíz del repositorio. Al trasladarlo, el único cambio fue en `adaptadores/repositorios.py`: el repositorio SQLite ahora cierra sus conexiones, porque en Windows las conexiones abiertas impedían terminar la simulación. FastAPI y PostgreSQL se agregaron sin tocar `dominio/` ni `casos_de_uso/`. Después, esas carpetas solo cambiaron para corregir el feedback del PSet 3 con TDD ([PR #20](https://github.com/danycaste1304/ReservaU_Pset4/pull/20)).

## Estructura

| Ruta | Contenido |
|---|---|
| `dominio/` | Reglas de negocio |
| `casos_de_uso/` | Operaciones de ReservaU y puertos |
| `adaptadores/` | API HTTP, repositorios en memoria, SQLite y PostgreSQL, e infraestructura simulada |
| `web/` | Aplicación web en Streamlit (`app.py`), cliente HTTP `/v2/` (`cliente.py`), `requirements.txt` y `Dockerfile` |
| `tests/` | Pruebas unitarias, de integración, de contrato y de PostgreSQL |
| `Dockerfile` | Imagen de la API FastAPI (recibe `ARG BUILD_SHA`) |
| `docker-compose.yml` | Levanta PostgreSQL, API y aplicación web |
| `simulacion.py` | Escenarios del PSet 3 |
| `docs/` | [Requerimientos del PSet 4](docs/requerimientos-pset4.md) y [diagramas de despliegue y flujo](docs/despliegue-pset4.md) |
| `pset-03/` | Documentación original del PSet 3 |

## Ejecutar la simulación del PSet 3

Requiere Python 3.12 y no usa dependencias externas:

```bash
python simulacion.py
```

## API HTTP local

La API usa adaptadores en memoria si `DATABASE_URL` está vacío. Si se configura,
usa PostgreSQL para reservas, usuarios, sesiones, claves de idempotencia y cobros
simulados. La mensajería sigue simulada; `dev` y `prod` usan la hora real de Ecuador y
las pruebas conservan el reloj simulado. Cada ambiente (`dev` y `prod`)
debe tener su propia base; no ejecutes pruebas contra la base de producción.
Requiere Python 3.12 y las dependencias de `requirements.txt`:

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

Para usar PostgreSQL local, crea una base vacía y coloca su conexión en
`DATABASE_URL` dentro de `.env`. Carga el archivo antes de iniciar Uvicorn.
Las tablas se crean al arrancar; no se cargan reservas ficticias:

```bash
set -a
source .env
set +a
python -m uvicorn adaptadores.servidor:app --reload
```

Para ejecutar las pruebas de PostgreSQL, configura `TEST_DATABASE_URL` con una
base efímera cuyo nombre contenga `test` o `prueba` y ejecuta
`python -m pytest -q`. En CI también puede usarse `DATABASE_URL` del servicio
PostgreSQL efímero; su nombre debe contener `test` o `prueba`. La API exige `DATABASE_URL` cuando `ENTORNO` es
`dev` o `prod`.

La documentación interactiva queda en `http://127.0.0.1:8000/docs`.
`GET /health` devuelve `estado`, `entorno` (valor de `ENTORNO`, por defecto `local`)
y `sha` (valor de `BUILD_SHA`, por defecto `desconocido`). El `Dockerfile` de la
API recibe `ARG BUILD_SHA` y lo expone como variable de entorno para que el
endpoint identifique la versión desplegada.
`POST /v2/usuarios` registra estudiantes y `POST /v2/sesiones` entrega un token
tras verificar correo y contraseña. Las rutas de reservas y pagos reciben ese
valor en la cabecera `Authorization`. Para crear un administrador local, configura
`ADMIN_EMAIL` y `ADMIN_CLAVE` en el entorno antes de iniciar Uvicorn; no hay una
contraseña administrativa predeterminada en el servidor.

Para la interfaz de este PSet, `GET /v2/usuarios` muestra las cuentas existentes y
`POST /v2/sesiones/seleccion` recibe `{"email": "..."}` y entrega un token sin pedir
contraseña. El cliente web usa ese token en `Authorization`. Esta selección es una
simplificación de la demostración: un sistema real exigiría iniciar sesión antes
de reservar o ejecutar acciones administrativas. La ruta no crea usuarios ni
reservas ficticias; la base de producción solo inicia con el administrador
configurado en el entorno. Para que aparezcan estudiantes en el selector, se
registran con `POST /v2/usuarios`; un administrador puede asignar el rol de
capitán mediante `POST /v2/prioridades`.

## Sistema completo con Docker Compose

Requiere Docker con Compose v2 (no necesita archivo `.env` para arrancar):

```bash
BUILD_SHA=$(git rev-parse HEAD) docker compose up --build --detach --wait
```

- Aplicación web (Streamlit): `http://localhost:8501`
- API y documentación interactiva: `http://localhost:8000/docs`
- Estado y versión: `http://localhost:8000/health`

En Compose, la API usa la base interna `postgresql://postgres@db:5432/reservau` y
la web se comunica con `http://api:8000`. Por defecto `ENTORNO` es `local` (usa
`RelojSimulado`); pasa `ENTORNO=dev` si quieres usar `RelojSistema` para probar
vencimientos en tiempo real. Para incluir una cuenta de administración en el
selector, define `ADMIN_EMAIL` y `ADMIN_CLAVE` en tu `.env` o en la shell antes
de levantar los contenedores.

Para detener el sistema conservando los datos usa `docker compose down`; para
borrar también la base local usa `docker compose down --volumes`.

Las imágenes también se pueden construir por separado desde la raíz del
repositorio:

```bash
docker build --build-arg BUILD_SHA=$(git rev-parse HEAD) -t reservau-api .
docker build -f web/Dockerfile -t reservau-web .
```

Para ejecutar la aplicación web sin Docker (con la API corriendo en `8000`),
instala `web/requirements.txt` y ejecuta:

```bash
PYTHONPATH=. API_URL=http://127.0.0.1:8000 streamlit run web/app.py
```

## Variables de entorno

[`.env.example`](.env.example) contiene las variables del sistema, sin sus valores. Cópialo como `.env` para trabajar en tu computadora. Git ignora `.env`.

## Checks de GitHub Actions

Cada PR y cada push a `dev` o `main` corre [`.github/workflows/ci.yml`](.github/workflows/ci.yml):

| Job | Qué revisa |
|---|---|
| `origen` | Solo en PRs hacia `main`: que vengan de `dev`. |
| `calidad` | `ruff` y las pruebas con una base PostgreSQL temporal. Falla si la cobertura de `dominio/` y `casos_de_uso/` baja del 80 %. |
| `punta_a_punta` | Después de `calidad`: levanta el sistema con Docker Compose y corre las pruebas marcadas con `@pytest.mark.e2e`. |
| `publicar` | Solo en push a `dev` o `main`, después de `punta_a_punta`: construye las imágenes, revisa que `/health` devuelva el SHA del commit y las sube a `ghcr.io/<dueño>/reservau-api` y `reservau-web` con dos etiquetas, el SHA y el ambiente (`dev` o `prod`). |
| `desplegar` | Después de `publicar`: le pide a Render que use las imágenes de ese commit. En `dev` es automático; en `main` espera la aprobación del ambiente `prod`. Un despliegue a la vez por ambiente. |
| `humo` | Después de `desplegar`, máximo 5 minutos: espera a que `/health` muestre el SHA del commit y el ambiente correcto, y revisa que la web responda 200. No crea datos. |

Para correr lo mismo que `calidad` en tu computadora:

```bash
python -m pip install -r requirements-dev.txt -r web/requirements.txt
ruff check .
pytest -m "not e2e" --cov --cov-report=term-missing
```

### Configuración de los ambientes

Cada ambiente de GitHub (`dev` y `prod`) necesita:

| Nombre | Tipo | Valor |
|---|---|---|
| `RENDER_DEPLOY_HOOK_API` | Secreto | Deploy hook del servicio de la API en Render |
| `RENDER_DEPLOY_HOOK_WEB` | Secreto | Deploy hook del servicio de la web en Render |
| `URL_API` | Variable | URL pública de la API, sin barra final |
| `URL_WEB` | Variable | URL pública de la web, sin barra final |

En `prod` además se activa *Required reviewers* con *Prevent self-review*.

Los diagramas de despliegue y de flujo están en [`docs/despliegue-pset4.md`](docs/despliegue-pset4.md).

## Rollback

[`.github/workflows/rollback.yml`](.github/workflows/rollback.yml) vuelve producción a una versión anterior sin reconstruir las imágenes:

1. En GitHub, entra a **Actions → Rollback → Run workflow** y elige la rama `main`. Desde otra rama falla, porque el ambiente `prod` solo acepta `main`.
2. Escribe el SHA completo del commit al que quieres volver.
3. Otra persona aprueba el despliegue en el ambiente `prod`.

El workflow revisa que existan las imágenes de ese SHA en ghcr.io y le pide a Render que las use. Después `humo` revisa que `/health` devuelva el SHA pedido. Al final, el resumen del run muestra cuánto tardó todo; si pasa de 10 minutos, el run falla (RNF-35).

Un rollback y un despliegue de `main` nunca corren a la vez: el segundo espera a que el primero termine, incluido `humo`. Si hay un despliegue de `main` en curso o esperando aprobación, recházalo o cancélalo para que el rollback pueda empezar.

Para saber qué SHA usar, mira el historial de `main`; `/health` dice cuál está corriendo ahora. Solo se puede volver a commits que pasaron por `publicar`. Para regresar a la última versión, se lanza otra vez con el último SHA de `main`.

## Decisiones de diseño — preguntas 2 y 3

### 2. Entrega continua o despliegue continuo

En `dev` hacemos **despliegue continuo**: todo lo que se fusiona pasa por `calidad`, `punta_a_punta`, `publicar`, `desplegar` y `humo` sin que nadie apruebe nada más.

En `prod` hacemos **entrega continua**: al fusionar en `main`, la imagen queda probada y publicada, pero `desplegar` espera a que otro integrante la apruebe en el ambiente `prod`.

La aprobación del PR decide si el código está bien: si cumple el requerimiento, si tiene pruebas y si puede entrar a la rama. La aprobación de `prod` decide si es buen momento para que lo usen los estudiantes. Por ejemplo, un cambio correcto puede esperar si es fin de semana, si hay un incidente abierto o si `dev` está fallando. Además, con *Prevent self-review*, quien inicia el despliegue no puede aprobarlo.

### 3. Versionado

Desplegamos por SHA porque un SHA siempre apunta al mismo commit. Los tags `prod` y `latest` se mueven: hoy son una imagen y mañana otra, así que no sirven para saber qué está corriendo ni a qué versión volver. En nuestro pipeline, `publicar` mueve `prod` **antes** de la aprobación, o sea que ese tag puede apuntar a una imagen que todavía no está en producción. Por eso lo dejamos solo como referencia.

Con el SHA, `humo` compara lo que devuelve `/health` con el commit que se quería desplegar, y `rollback.yml` puede pedir una versión exacta sin reconstruirla. Un ejemplo es el [merge del PR #26](https://github.com/danycaste1304/ReservaU_Pset4/actions/runs/50404721382), que publicó `reservau-api:d2ab93ca167ab5e17802eb69e8aa8c98d1eb19ee`.

Un PR no publica imágenes porque su código todavía no está aprobado y puede cambiar o cerrarse sin fusionar. Si publicara, en ghcr.io habría imágenes sin revisar que alguien podría desplegar, y el PR podría mover el tag `dev`. También tendríamos que darle permiso de escritura en el registro a código sin revisar. En los PRs las imágenes solo se construyen para `punta_a_punta` y se descartan, y `publicar` sale como omitido, como en la [ejecución del PR #37](https://github.com/danycaste1304/ReservaU_Pset4/actions/runs/50402642687).
