# ReservaU — PSet 4

Trabajo grupal de Diseño de Sistemas. ReservaU permite consultar y reservar canchas, salas de estudio y equipos universitarios.

## Base elegida: PSet 3 de Daniela Castellanos

Partimos de la [implementación del PSet 3 de Daniela Castellanos](https://github.com/danycaste1304/diseno-de-sistemas/tree/3b585e9/psets/pset-03). La elegimos por estas razones:

- **Las capas ya están separadas.** `dominio/` y `casos_de_uso/` no importan nada de `adaptadores/`, lo que permitió agregar FastAPI y PostgreSQL como adaptadores.
- **El repositorio ya es intercambiable.** Hay una versión en memoria y otra en SQLite con las mismas operaciones. PostgreSQL se incorporó como tercera implementación.
- **Los contratos de la API ya existen.** `/v1/` y `/v2/` están definidos y documentados, y `POST /v2/reservas` ya exige `Idempotency-Key`.
- **La simulación usa un reloj controlable.** Las reglas que dependen del tiempo se pueden probar sin esperar; en los entornos desplegados se usa el reloj del sistema.
- **Hay 17 escenarios con verificaciones** en `simulacion.py`, que sirven de punto de partida para las pruebas automatizadas.

El código se trasladó a la raíz del repositorio. Al trasladarlo, el único cambio fue en `adaptadores/repositorios.py`: el repositorio SQLite ahora cierra sus conexiones, porque en Windows las conexiones abiertas impedían terminar la simulación. FastAPI y PostgreSQL se agregaron sin tocar `dominio/` ni `casos_de_uso/`. Después, esas carpetas solo cambiaron para corregir el feedback del PSet 3 con TDD ([PR #20](https://github.com/danycaste1304/ReservaU_Pset4/pull/20) y [corrección de observadores](#tdd-y-observadores-del-calendario)).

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
| `docs/` | [Requerimientos del PSet 4](docs/requerimientos-pset4.md), [diagrama hexagonal actualizado](docs/arquitectura-hexagonal-pset4.md) y [diagramas de despliegue y flujo](docs/despliegue-pset4.md) |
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
`python -m pytest -q -m "not e2e"`. En CI también puede usarse `DATABASE_URL` del servicio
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

## Decisiones de diseño — preguntas 6 y 7

### 6. Disponibilidad sin recargar la página

Si dos estudiantes consultan la misma sala y uno la reserva, el otro se entera cuando su cliente vuelve a consultar `GET /v2/disponibilidad`. Los endpoints actuales no envían eventos en vivo. En la simulación, la reserva invalida la caché compartida; con instancias que mantengan cachés independientes, otra instancia podría conservar la respuesta anterior hasta que venza su TTL de 20 segundos. La confirmación consulta el repositorio y valida de nuevo la disponibilidad, por lo que una vista atrasada no autoriza una segunda reserva.

Para actualizar la vista sin que el estudiante recargue la página, la aplicación web podría consultar `/v2/disponibilidad` periódicamente y refrescar el resultado. Si se requiere aviso inmediato, una futura ruta `/v2/` con Server-Sent Events podría enviar un evento de cambio y el cliente consultaría otra vez el estado. Con varias instancias, el evento y la invalidación de caché tendrían que distribuirse mediante un mecanismo compartido; un Observer dentro de una sola instancia no informa a las demás. Esto es una propuesta de diseño, no una función implementada en este PSet.

### 7. Feed de actividad de equipos oficiales

Elegimos **fan-out on write** como punto de partida: al confirmarse una reserva de un equipo oficial, un trabajador prepararía una entrada para el feed de sus seguidores; leer el feed sería una consulta sencilla de entradas recientes. El [cálculo de demanda del PSet 3](pset-03/README.md#punto-5--decisiones-de-escalabilidad-acordadas) estima 20 consultas y 1,5 reservas por estudiante en la hora de inscripción: aproximadamente **13 consultas por reserva**. Esa relación favorece optimizar las lecturas, aunque corresponde a consultas de ReservaU en general y **no mide todavía las visitas al feed**.

El costo sería escribir una entrada por seguidor, incluso para quien no abra el feed. Antes de implementarlo mediríamos las lecturas reales del feed y cuántos seguidores tiene cada equipo. Si algunos equipos generan demasiadas copias, podríamos calcular sus entradas al leer y combinar ambos enfoques. El feed es solo una decisión de diseño: no se implementa en el PSet 4.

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

### Pruebas de punta a punta con Docker Compose

Desde la raíz del repositorio, instala las dependencias de desarrollo y deja libres los puertos 8000 y 8501. Usa Docker Compose con el proyecto exclusivo `reservau-e2e`. Su volumen de PostgreSQL es desechable y está separado de la base de desarrollo y de `TEST_DATABASE_URL`.

En PowerShell, ejecuta en una terminal nueva:

```powershell
python -m pip install -r requirements-dev.txt
$env:COMPOSE_PROJECT_NAME = "reservau-e2e"
$env:ENTORNO = "e2e"
$env:BUILD_SHA = git rev-parse HEAD
try {
    docker compose up --build --detach --wait
    if ($LASTEXITCODE) { throw "Falló el arranque de Compose" }
    python -m pytest -m e2e -v
    if ($LASTEXITCODE) { throw "Falló la ejecución E2E" }
} finally {
    docker compose -p reservau-e2e down --volumes
}
```

Las pruebas verifican `/health` antes de crear datos, usan HTTP contra la API local y comprueban la salud de Streamlit. El job `punta_a_punta` falla si pytest no encuentra pruebas E2E. El job `calidad` excluye esas pruebas y exige una cobertura conjunta mínima del 80 % para `dominio/` y `casos_de_uso/`.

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

## Decisiones del proyecto

| Decisión | Requerimiento que la justifica | Alternativa descartada | Qué se rompe sin ella | Dónde está configurada |
|---|---|---|---|---|
| Estrategia de ramas: `feat/*` y `fix/*` salen de `dev`, y `dev` pasa a `main` | RNF-30, RNF-31 | Trabajar directo en `main` o en ramas largas | Los cambios se juntan tarde y las reglas se rompen sin que nadie lo note | Ramas del repositorio y job `origen` en [`ci.yml`](.github/workflows/ci.yml) |
| Protección de ramas: PR, una aprobación y checks en verde | RNF-30 | Confiar en que nadie haga push directo | Cualquiera puede cambiar producción sin revisión | GitHub, *Settings → Branches*, para `dev` y `main` |
| Etapas del pipeline: `calidad`, `punta_a_punta`, `publicar`, `desplegar` y `humo`, en ese orden | RNF-30, RNF-31, RNF-36 | Un solo job con todo | Se podría publicar o desplegar algo que no pasó las pruebas | `needs` de cada job en [`ci.yml`](.github/workflows/ci.yml) |
| Versionado de imágenes por SHA, con `dev` y `prod` solo como referencia | RNF-35, RNF-36 | Desplegar con `latest` o `prod` | No se sabe qué versión corre ni a cuál volver | Job `publicar` y `ARG BUILD_SHA` del [`Dockerfile`](Dockerfile) |
| Dos ambientes, `dev` y `prod` | RNF-33 | Un solo ambiente para todo | Las pruebas manuales llegan a los estudiantes | GitHub, *Settings → Environments*, y servicios de Render |
| Aprobación de producción por otra persona | RNF-30 | Desplegar `main` automáticamente | Quien hizo el cambio lo pone en producción sin que nadie más decida | Ambiente `prod`: *Required reviewers* y *Prevent self-review* |
| Una base de datos por ambiente, en cuentas distintas de Render | RNF-33 | Una base compartida | Los datos de prueba aparecen en producción | `DATABASE_URL` de cada servicio de Render |
| Secretos en GitHub Environments y en Render | RNF-34 | Guardarlos en el código o en un `.env` subido | Las credenciales quedan en el historial | *Environments* de GitHub y variables de Render; [`.env.example`](.env.example) solo tiene los nombres |
| Rollback por SHA, sin reconstruir | RNF-35 | Hacer `git revert` y esperar todo el pipeline | Volver atrás tarda más y depende de construir otra vez | [`rollback.yml`](.github/workflows/rollback.yml) |
| La web habla con la API solo por HTTP | RF-49, RNF-25 del PSet 3 | Importar `dominio/` y `casos_de_uso/` desde Streamlit | Las reglas se duplican y la web se salta los contratos | [`web/cliente.py`](web/cliente.py) y `API_URL` |

## Recorrido de los incidentes

### Cancelación del capitán de 24 a 2 horas

- **Qué requerimiento lo define:** RF-23 del PSet 3 dice que el capitán cancela con al menos 24 horas. RNF-30 dice cómo debe entrar un cambio a `main`.
- **Qué prueba lo detecta:** dos pruebas unitarias, `test_ventana_de_cancelacion` en [`test_cancelacion.py`](tests/unitarias/dominio/test_cancelacion.py) y `test_capitan_no_puede_cancelar_con_solo_dos_horas_sin_penalizacion` en [`test_reservas.py`](tests/unitarias/casos_de_uso/test_reservas.py). Son unitarias porque usan el reloj simulado.
- **Qué impide que llegue a producción:** el check `calidad` falla, y la protección de `dev` y `main` no deja fusionar sin ese check y sin una aprobación (ver [Evidencias](#evidencias)).
- **Dónde está la evidencia:** en el job `calidad` de cada PR. Para comprobarlo en una copia local, cambia `horas_cancelacion_capitan` de 24 a 2 en `dominio/modelo.py` y ejecuta `python -m pytest tests/unitarias -k "cancel"`. Lo hicimos en la [revisión del PR #23](https://github.com/danycaste1304/ReservaU_Pset4/pull/23#pullrequestreview-6420630268) y fallaron las dos.
- **Cómo se recupera:** con [`rollback.yml`](#rollback) y el SHA anterior de `main`. El límite es de 10 minutos (RNF-35). El tiempo real se anota en [Evidencias](#evidencias).

### Todos los incidentes

| Incidente | Requerimiento | Qué lo detecta | Qué lo impide | Cómo se recupera |
|---|---|---|---|---|
| 1. Push directo a producción | RNF-30 | `calidad` y `punta_a_punta` | Protección de `main` y job `origen` | Rollback al SHA anterior |
| 2. Ramas de tres semanas | RNF-31 | Pruebas del límite de dos reservas: unitarias, de contrato y por HTTP | PRs pequeños hacia `dev`, con las pruebas sobre el código ya mezclado | Corregir en una rama `fix/*`, o rollback si llegó a `main` |
| 3. Otra versión de Python | RNF-32 | `punta_a_punta` corre las mismas imágenes que se construyen para desplegar | Python 3.12 en `setup-python` y en los dos `Dockerfile` | Rollback a la imagen anterior, que trae su propio Python |
| 4. 40 reservas ficticias | RNF-33 | Las pruebas e2e se detienen si el entorno no es `e2e`, y las de PostgreSQL si la base no se llama `test` o `prueba` | Bases separadas por ambiente; `humo` no crea datos | Anular las reservas como administrador |
| 5. Credenciales en el historial | RNF-34 | Revisión del PR y lista de la plantilla | Secretos solo en GitHub Environments y Render; `.env` está en `.gitignore` | Cambiar la credencial; borrar el commit no basta |
| 6. Rollback de dos horas | RNF-35 | `rollback.yml` mide el tiempo y falla si llega a 10 minutos | Imágenes guardadas por SHA | `rollback.yml` con el SHA elegido |
| 7. No se sabía qué versión corría | RNF-36 | `humo` falla si `/health` no devuelve el SHA esperado | `BUILD_SHA` se fija al construir la imagen | Consultar `/health` y comparar con el historial de `main` |

## Evidencias

| Evidencia | Enlace |
|---|---|
| TDD 1 | [PR #20](https://github.com/danycaste1304/ReservaU_Pset4/pull/20). Las capturas del rojo y el verde están en la descripción, porque el repositorio todavía no tenía pipeline |
| TDD 2 | [PR #44](https://github.com/danycaste1304/ReservaU_Pset4/pull/44). Rojo: [commit `0a03ece`](https://github.com/danycaste1304/ReservaU_Pset4/actions/runs/50438126867), ejecutado después en el [PR #45](https://github.com/danycaste1304/ReservaU_Pset4/pull/45), que se cerró sin fusionar. Verde: [ejecución del PR #44](https://github.com/danycaste1304/ReservaU_Pset4/actions/runs/50435750508) |
| Pipeline en rojo | [Ejecución del PR #23](https://github.com/danycaste1304/ReservaU_Pset4/actions/runs/50426081407): `calidad` falló por 8 pruebas del cliente HTTP |
| Pipeline en verde | [Ejecución del mismo PR después de corregirlo](https://github.com/danycaste1304/ReservaU_Pset4/actions/runs/50426467186) |
| Imágenes | [`ghcr.io/danycaste1304/reservau-api`](https://ghcr.io/danycaste1304/reservau-api) y [`ghcr.io/danycaste1304/reservau-web`](https://ghcr.io/danycaste1304/reservau-web) |
| Checks obligatorios en `dev` y `main` | Activados en *Settings → Branches*: `calidad` y `punta_a_punta` en `dev`; `origen`, `calidad` y `punta_a_punta` en `main`, con 1 aprobación y sin bypass |
| Revisor obligatorio en `prod` | Activado en *Settings → Environments* para el ambiente `prod` (solo rama `main`) |
| API y web de `dev` | [API](https://reservau-api-dev.onrender.com/health) y [web](https://reservau-web-dev.onrender.com). [Ejecución en la que pasaron `desplegar` y `humo`](https://github.com/danycaste1304/ReservaU_Pset4/actions/runs/50446385755) |
| API y web de `prod` | [API](https://reservau-api-prod.onrender.com/health) y [web](https://reservau-web-prod.onrender.com). [Ejecución en la que pasaron `desplegar` y `humo`](https://github.com/danycaste1304/ReservaU_Pset4/actions/runs/50445836052) |
| Aprobación de producción | [Ejecución en `main` aprobada en *Deployment protection rules*](https://github.com/danycaste1304/ReservaU_Pset4/actions/runs/50445836052) |
| Rollback y cuánto tardó | [Ejecución del rollback](https://github.com/danycaste1304/ReservaU_Pset4/actions/runs/50454577243) al commit `3a05000`: tardó 2 min 12 s (límite de 10 min, RNF-35) |

## Contribuciones

| Integrante | PRs fusionados en `dev` | Revisiones con comentarios |
|---|---|---|
| Daniela Castellanos ([@danycaste1304](https://github.com/danycaste1304)) | [#4](https://github.com/danycaste1304/ReservaU_Pset4/pull/4), [#10](https://github.com/danycaste1304/ReservaU_Pset4/pull/10), [#18](https://github.com/danycaste1304/ReservaU_Pset4/pull/18), [#20](https://github.com/danycaste1304/ReservaU_Pset4/pull/20), [#22](https://github.com/danycaste1304/ReservaU_Pset4/pull/22) | [#2](https://github.com/danycaste1304/ReservaU_Pset4/pull/2#pullrequestreview-6364047640), [#8](https://github.com/danycaste1304/ReservaU_Pset4/pull/8#pullrequestreview-6385082581), [#12](https://github.com/danycaste1304/ReservaU_Pset4/pull/12#pullrequestreview-6385257960), [#15](https://github.com/danycaste1304/ReservaU_Pset4/pull/15#pullrequestreview-6385402714), [#24](https://github.com/danycaste1304/ReservaU_Pset4/pull/24#pullrequestreview-6419269149), [#26](https://github.com/danycaste1304/ReservaU_Pset4/pull/26#pullrequestreview-6419279483), [#31](https://github.com/danycaste1304/ReservaU_Pset4/pull/31#pullrequestreview-6418402878) |
| Carlos Quitigüiña ([@CARLQUITI](https://github.com/CARLQUITI)) | [#8](https://github.com/danycaste1304/ReservaU_Pset4/pull/8), [#12](https://github.com/danycaste1304/ReservaU_Pset4/pull/12), [#15](https://github.com/danycaste1304/ReservaU_Pset4/pull/15), [#29](https://github.com/danycaste1304/ReservaU_Pset4/pull/29), [#31](https://github.com/danycaste1304/ReservaU_Pset4/pull/31), [#35](https://github.com/danycaste1304/ReservaU_Pset4/pull/35) | [#4](https://github.com/danycaste1304/ReservaU_Pset4/pull/4#pullrequestreview-6384535861), [#10](https://github.com/danycaste1304/ReservaU_Pset4/pull/10#pullrequestreview-6384979408), [#33](https://github.com/danycaste1304/ReservaU_Pset4/pull/33#pullrequestreview-6418961768), [#37](https://github.com/danycaste1304/ReservaU_Pset4/pull/37#pullrequestreview-6419076603) |
| Juan David Burgos ([@JLwuw](https://github.com/JLwuw)) | [#23](https://github.com/danycaste1304/ReservaU_Pset4/pull/23), [#24](https://github.com/danycaste1304/ReservaU_Pset4/pull/24), [#26](https://github.com/danycaste1304/ReservaU_Pset4/pull/26), [#41](https://github.com/danycaste1304/ReservaU_Pset4/pull/41), [#44](https://github.com/danycaste1304/ReservaU_Pset4/pull/44) | [#17](https://github.com/danycaste1304/ReservaU_Pset4/pull/17#pullrequestreview-6415998316), [#18](https://github.com/danycaste1304/ReservaU_Pset4/pull/18#pullrequestreview-6416107129), [#20](https://github.com/danycaste1304/ReservaU_Pset4/pull/20#pullrequestreview-6416132535), [#40](https://github.com/danycaste1304/ReservaU_Pset4/pull/40#pullrequestreview-6419933853), [#43](https://github.com/danycaste1304/ReservaU_Pset4/pull/43#pullrequestreview-6421210587) |
| Erick Torres ([@etorress1](https://github.com/etorress1)) | [#2](https://github.com/danycaste1304/ReservaU_Pset4/pull/2), [#17](https://github.com/danycaste1304/ReservaU_Pset4/pull/17), [#33](https://github.com/danycaste1304/ReservaU_Pset4/pull/33), [#37](https://github.com/danycaste1304/ReservaU_Pset4/pull/37), [#40](https://github.com/danycaste1304/ReservaU_Pset4/pull/40), [#43](https://github.com/danycaste1304/ReservaU_Pset4/pull/43), [#47](https://github.com/danycaste1304/ReservaU_Pset4/pull/47) | [#22](https://github.com/danycaste1304/ReservaU_Pset4/pull/22#pullrequestreview-6418986298), [#23](https://github.com/danycaste1304/ReservaU_Pset4/pull/23#pullrequestreview-6420630268), [#35](https://github.com/danycaste1304/ReservaU_Pset4/pull/35#pullrequestreview-6418984265), [#41](https://github.com/danycaste1304/ReservaU_Pset4/pull/41#pullrequestreview-6420630445), [#44](https://github.com/danycaste1304/ReservaU_Pset4/pull/44#pullrequestreview-6421297022) |

## Decisiones de diseño — preguntas 4 y 5

### 4. Pruebas intermitentes

La arreglamos. Se puede volver a correr una vez para no frenar un cambio urgente, pero antes se abre un issue con el enlace a la ejecución que falló y alguien queda a cargo. No la quitamos del pipeline, porque ese recorrido quedaría sin prueba y nadie se acordaría de devolverla.

Como la causa es ajena a ReservaU, el arreglo casi siempre está en la prueba: esperar a que el servicio esté listo en vez de esperar un tiempo fijo, o no depender de datos de otra prueba. Por eso `punta_a_punta` usa `docker compose up --wait`, y cada prueba crea su propio usuario y busca una fecha libre.

Una de cada cien parece poco, pero se acumula: si hubiera 13 pruebas así, fallaría cerca del 12 % de las ejecuciones. Un equipo que reintenta hasta ver el verde deja de creerle al rojo. El día que el fallo sea real, por ejemplo la regla de las 24 horas del capitán, también le va a dar a reintentar.

### 5. Disponibilidad en Render Free

Después de 15 minutos sin tráfico, el servicio se apaga. La primera solicitud tiene que esperar a que arranque otra vez, y eso puede tardar cerca de un minuto. Si la web y la API están dormidas, se suman las dos esperas. Por eso el cliente web espera hasta 60 segundos y, si no alcanza, muestra un mensaje y un botón para reintentar.

A `humo` lo afecta menos, porque corre justo después de desplegar. Igual no falla con la primera respuesta mala: vuelve a preguntar cada 10 segundos hasta que `/health` muestre el SHA esperado, con un máximo de 5 minutos para todo el job. Si Render tarda más, `humo` falla aunque el código esté bien.

El requisito del PSet 3 que no se cumple es **RNF-21**: pide seguir atendiendo durante un pico de 430 solicitudes por segundo aunque se caiga una instancia. Aquí hay una sola instancia por servicio, que además se apaga sola. Tampoco se cumple del todo **RNF-19**, porque la cola de avisos vive en memoria y se pierde al apagarse el servicio.

Para cumplirlos usaríamos un plan que no se suspenda, con al menos dos instancias de la API detrás del balanceador y el health check en `/health`. Las reservas, los cobros y las claves de idempotencia ya están en PostgreSQL, así que las instancias los compartirían. Faltaría pasar a un almacén compartido la caché, la lista de espera y las colas, y hacer una prueba de carga con 430 solicitudes por segundo.

## Decisiones de diseño — preguntas 2 y 3

### 2. Entrega continua o despliegue continuo

En `dev` hacemos **despliegue continuo**: todo lo que se fusiona pasa por `calidad`, `punta_a_punta`, `publicar`, `desplegar` y `humo` sin que nadie apruebe nada más.

En `prod` hacemos **entrega continua**: al fusionar en `main`, la imagen queda probada y publicada, pero `desplegar` espera a que otro integrante la apruebe en el ambiente `prod`.

La aprobación del PR decide si el código está bien: si cumple el requerimiento, si tiene pruebas y si puede entrar a la rama. La aprobación de `prod` decide si es buen momento para que lo usen los estudiantes. Por ejemplo, un cambio correcto puede esperar si es fin de semana, si hay un incidente abierto o si `dev` está fallando. Además, con *Prevent self-review*, quien inicia el despliegue no puede aprobarlo.

### 3. Versionado

Desplegamos por SHA porque un SHA siempre apunta al mismo commit. Los tags `prod` y `latest` se mueven: hoy son una imagen y mañana otra, así que no sirven para saber qué está corriendo ni a qué versión volver. En nuestro pipeline, `publicar` mueve `prod` **antes** de la aprobación, o sea que ese tag puede apuntar a una imagen que todavía no está en producción. Por eso lo dejamos solo como referencia.

Con el SHA, `humo` compara lo que devuelve `/health` con el commit que se quería desplegar, y `rollback.yml` puede pedir una versión exacta sin reconstruirla. Un ejemplo es el [merge del PR #26](https://github.com/danycaste1304/ReservaU_Pset4/actions/runs/50404721382), que publicó `reservau-api:d2ab93ca167ab5e17802eb69e8aa8c98d1eb19ee`.

Un PR no publica imágenes porque su código todavía no está aprobado y puede cambiar o cerrarse sin fusionar. Si publicara, en ghcr.io habría imágenes sin revisar que alguien podría desplegar, y el PR podría mover el tag `dev`. También tendríamos que darle permiso de escritura en el registro a código sin revisar. En los PRs las imágenes solo se construyen para `punta_a_punta` y se descartan, y `publicar` sale como omitido, como en la [ejecución del PR #37](https://github.com/danycaste1304/ReservaU_Pset4/actions/runs/50402642687).

## Pruebas automatizadas

### TDD y observadores del calendario

El [primer ejercicio de TDD](https://github.com/danycaste1304/ReservaU_Pset4/pull/20) delegó la selección de mitades al recurso. En el [segundo ejercicio](https://github.com/danycaste1304/ReservaU_Pset4/issues/27), el calendario que confirmaba la reserva no recibía el evento de ocupación. El servicio creaba otro calendario solo para notificar.

Para reproducir el cambio, ejecuta `python -m pytest tests/test_observadores_calendario.py -v` en cada revisión. Se reprodujeron ambas ejecuciones con Python 3.12.16 en copias aisladas de los commits indicados.

- [Rojo, 0a03ece](https://github.com/danycaste1304/ReservaU_Pset4/commit/0a03ece16829a8d640faee2d37a49037f304d0cb). Pasaron cuatro pruebas y falló una. El observador del calendario que confirmó la reserva recibió una lista vacía de eventos.
- [Verde, 7256418](https://github.com/danycaste1304/ReservaU_Pset4/commit/72564189877d5f49491a7c7daf5240ed24fcf6c2). Pasaron las mismas cinco pruebas. Cada escritura conserva sus calendarios durante la operación y el servicio notifica después de que el repositorio confirma el cambio.

### Escenarios del PSet 3

Las rutas son relativas a `tests/`. Las pruebas unitarias de la tabla están en `unitarias/casos_de_uso/`. La columna de prueba identifica una verificación representativa de cada escenario.

| N.º | Comportamiento | Nivel y motivo | Archivo y prueba |
|---|---|---|---|
| 1 | Búsqueda por jerarquía | Unitaria, recorre el árbol de espacios | `test_reservas.py::test_busqueda_jerarquica_actualiza_disponibilidad` |
| 2 | Mitad de cancha y cancha completa | Integración, verifica conflictos por HTTP | `integracion/test_api_reservas.py::test_conflicto_cancha_completa_deja_libre_otra_mitad` · E2E en `e2e/test_conflictos.py::test_cancha_divisible` |
| 3 | Dos reservas por día | Integración, ambas versiones comparten el límite | `integracion/test_api_reservas.py::test_limite_diario_compartido_entre_versiones` · E2E en `e2e/test_conflictos.py::test_limite_diario` |
| 4 | Vencimiento y reasignación de oferta | Unitaria, adelanta el reloj simulado 15 minutos | `test_ofertas.py::test_vence_y_acepta_la_segunda` |
| 5 | Caché de disponibilidad | Integración, cuenta lecturas y verifica invalidaciones | `integracion/test_eventos_calendario.py::test_cache_se_invalida_al_ocupar_y_liberar` · E2E en `e2e/test_flujo_reservas.py::test_disponibilidad_reserva_y_liberacion` |
| 6 | Caída del proveedor SMS | Integración, comprueba reintentos y cola muerta | `integracion/test_eventos_calendario.py::test_caida_sms_reintenta_y_aisla_avisos_agotados` |
| 7 | Respuesta de pago perdida | Integración, reenvía la solicitud por HTTP | `test_http.py::test_pago_recupera_respuesta_perdida_sin_cobrar_dos_veces` |
| 8 | Reembolso y retención de garantía | Integración, combina reloj simulado, cancelación y pagos | `integracion/test_eventos_calendario.py::test_cancelacion_resuelve_garantia_una_vez` |
| 9 | Compatibilidad entre versiones | Integración, verifica formatos v1 y v2 | `test_http.py::test_v1_y_v2_comparten_reservas_con_formatos_distintos` |
| 10 | Caída después del cobro | Integración, dos instancias comparten PostgreSQL | `integracion/test_caida_dos_instancias.py::test_caida_durante_cobro_recupera_reserva_sin_duplicar` |
| 11 | Equivalencia de repositorios | Integración, ejecuta el mismo contrato en tres adaptadores | `integracion/test_contrato_repositorio.py::test_limite_diario_por_estudiante_y_recurso` |
| 12 | Bloqueo de una serie y reporte | Unitaria, verifica la semana afectada y los minutos activos | `test_administracion.py::test_bloqueo_anula_solo_la_semana_afectada` |
| 13 | Prioridad del capitán | Unitaria, compara solicitudes antes y después de las 18:00 | `test_prioridad.py::test_prioridad_hasta_las_18` |
| 14 | Reserva directa durante una oferta | Unitaria, comprueba el cierre y el turno siguiente | `test_ofertas.py::test_reserva_directa_cierra_oferta_y_conserva_fila` |
| 15 | Suspensión por tres ausencias | Unitaria, adelanta siete días el reloj simulado | `test_reservas.py::test_tres_cancelaciones_tardias_suspenden_por_siete_dias` |
| 16 | Sala y proyector asociado | Unitaria, verifica ocupaciones y restricciones de préstamo | `test_reservas.py::test_proyector_asociado_tiene_calendario_propio` · E2E en `e2e/test_conflictos.py::test_equipo_asociado_ocupado` |
| 17 | Conflicto en la segunda semana | Integración, verifica que la API no guarde una serie parcial | `integracion/test_api_reservas.py::test_serie_rechazada_no_deja_reservas_parciales` |

### Mediciones por nivel

Medición del árbol `47b01a5` (commit `caaa099`) con Python 3.12.16, PostgreSQL 16 y Docker Compose. Cada fila corresponde a una ejecución de pytest sin cobertura. Los tiempos excluyen la construcción y el arranque de los contenedores.

| Nivel | Pruebas aprobadas | Tiempo |
|---|---:|---:|
| Unitarias | 91 | 2,29 s |
| Integración | 115 | 19,36 s |
| Punta a punta | 13 | 9,56 s |

Para reproducir la clasificación desde la raíz, usa estos comandos con una base de pruebas exclusiva en `TEST_DATABASE_URL` y el entorno E2E descrito arriba.

```bash
python -m pytest tests/unitarias tests/test_web_cliente.py tests/test_polimorfismo_recursos.py
python -m pytest tests/integracion tests/test*.py -k "not test_web_cliente and not test_polimorfismo_recursos"
python -m pytest -m e2e
```

En una ejecución adicional con `python -m pytest -m "not e2e" --cov` pasaron las 206 pruebas y la cobertura conjunta de `dominio/` y `casos_de_uso/` fue **93,64 %** (mínimo exigido del 80 %). Los 17 escenarios de `simulacion.py` también pasaron.

### 1. Integración continua

Al 18 de diciembre de 2026, la mediana entre apertura y fusión de los 20 PR fusionados hasta el [#23](https://github.com/danycaste1304/ReservaU_Pset4/pull/23) fue de **2 h 31 min 7 s** (2,52 h). Ordenamos las diferencias entre `merged_at` y `created_at` de GitHub y promediamos las dos duraciones centrales, 7519 s del [#41](https://github.com/danycaste1304/ReservaU_Pset4/pull/41) y 10 615 s del [#40](https://github.com/danycaste1304/ReservaU_Pset4/pull/40).

El [PR #2](https://github.com/danycaste1304/ReservaU_Pset4/pull/2) tardó 48 h 51 min 43 s. Sus tres commits ya existían al abrirlo. Casi todo el tiempo transcurrió hasta la aprobación, que llegó 52 segundos antes de la fusión. La revisión incluyó comparar la base con el PSet 3 y ejecutar los 17 escenarios. El historial no indica por qué se demoró la revisión.

Si un cambio supera un día, lo dividiríamos en PR pequeños que mantengan la compatibilidad. Por ejemplo, integraríamos primero el adaptador con sus pruebas, después la conexión con la API y por último la interfaz. Una bandera de funcionalidad desactivada por defecto permitiría probar el flujo en `dev` y mantenerlo inactivo en producción hasta validar el recorrido completo.
