# Requerimientos del PSet 4

Continúan la numeración de [los requerimientos del PSet 3](../pset-03/Requerimientos_ReservaU_PSet3.pdf), que terminan en RF-47 y RNF-29. Los nuevos requerimientos funcionales empiezan en RF-48.

## Requerimientos no funcionales por incidente

Cada incidente de Operaciones de Tecnología tiene un número reservado.

| Incidente | Requerimiento | Redacta |
|---|---|---|
| 1. Push directo a producción | RNF-30 | Integrante 4 |
| 2. Ramas de tres semanas sin pruebas | RNF-31 | Integrante 3 |
| 3. Versiones distintas de Python | RNF-32 | Integrante 1 |
| 4. Reservas ficticias en producción | RNF-33 | Integrante 2 |
| 5. Credenciales en el historial | RNF-34 | Integrante 4 |
| 6. Rollback de dos horas | RNF-35 | Integrante 4 |
| 7. Versión en producción desconocida | RNF-36 | Integrante 1 |

### RNF-30: cambios revisados y probados

Todo cambio en `dev` y `main` debe entrar por un pull request con al menos una aprobación de otro integrante y los checks `calidad` y `punta_a_punta` en verde. `main` solo debe aceptar pull requests desde `dev`. Se debe rechazar el 100 % de los push directos y forzados, incluidos los de administradores.

**Verificación:** un push directo a cada rama es rechazado, y todos los commits de `dev` y `main` posteriores al inicial pertenecen a un pull request fusionado.

### RNF-31: integración frecuente y detección de regresiones

Cada rama de trabajo debe partir de `dev` y limitarse a un cambio que pueda integrarse y probarse de forma independiente. El equipo debe abrir un pull request en cuanto tenga una primera versión comprobable y mantener la rama actualizada con `dev` antes de fusionarla. Cada actualización del pull request debe ejecutar las pruebas automáticas sobre el cambio integrado con la rama de destino. Si falla una prueba, se debe bloquear la fusión.

**Verificación:** revisar en GitHub Actions que los checks del último cambio se ejecutaron con la versión vigente de `dev`. En una copia local, permitir temporalmente una tercera reserva del mismo estudiante para el mismo recurso y día. Al ejecutar `python -m pytest tests/unitarias/casos_de_uso/test_reservas.py -k tercera_reserva`, la prueba debe fallar con la regresión y pasar al restaurar el límite de dos reservas.

### RNF-32: misma versión de Python en desarrollo, pruebas y despliegue

La API y la aplicación web deben ejecutarse con Python 3.12 en todos los entornos: en la máquina de cada integrante, en el pipeline de GitHub Actions y en los servicios desplegados. En local, el entorno virtual se crea con `python3.12 -m venv`. En CI, el job `calidad` fija la versión con `setup-python` en `3.12`. Cuando se definan las imágenes de contenedor de la API y de la web, deben partir de una imagen base de Python 3.12. Ningún entorno debe usar otra versión menor de Python.

**Verificación:** `python --version` informa `3.12.x` en el entorno virtual local, en el job `calidad` y, cuando existan, dentro de las imágenes de contenedor construidas; la configuración de `setup-python` del job `calidad` indica `3.12`.

### RNF-33 aislamiento de entornos y cero reservas ficticias en producción

Los entornos `dev` y `prod` deben utilizar bases de datos PostgreSQL independientes, alojadas en cuentas distintas de Render y configuradas con valores distintos de `DATABASE_URL` y `ENTORNO`. Ninguna prueba manual, prueba automatizada ni script de arranque puede insertar reservas ficticias en producción; la inicialización de `prod` solo puede cargar el catálogo de espacios y la cuenta administrativa definida mediante `ADMIN_EMAIL` y `ADMIN_CLAVE`.

**Verificación:** comprobar en Render que `reservau-api-dev` y `reservau-api-prod` apuntan a hosts de PostgreSQL distintos, verificar en los workflows de CI y en `docker-compose.yml` que las pruebas automatizadas solo se ejecutan contra memoria, SQLite o el servicio PostgreSQL efímero del entorno de pruebas, y consultar la tabla `reservas` de producción tras un despliegue para confirmar `0` reservas de prueba.

### RNF-34: secretos fuera del repositorio

Ningún commit, en ninguna rama, debe contener contraseñas, tokens, deploy hooks ni URLs de conexión con credenciales reales. Esos valores solo deben guardarse en los GitHub Environments y en las variables de cada servicio de Render.

**Verificación:** un escaneo de todo el historial encuentra cero credenciales reales, y `.env.example` contiene los nombres de las variables sin sus valores.

### RNF-35: rollback de producción

El sistema debe permitir que producción vuelva a una versión anterior, identificada por el SHA de su commit, en menos de 10 minutos y sin reconstruir las imágenes.

**Verificación:** el tiempo entre el inicio de `rollback.yml` y el final correcto del job `humo` es menor a 10 minutos, y `/health` devuelve el SHA solicitado.

### RNF-36: versión desplegada identificable

La API debe informar en `GET /health` el SHA del commit con el que se construyó la imagen en ejecución, recibido como argumento de construcción de Docker en la variable `BUILD_SHA`, junto con `estado` y `entorno`. Durante un incidente, debe ser posible saber qué commit está desplegado en `dev` o en `prod` consultando ese endpoint, sin revisar el servidor.

**Verificación:** en `dev` y en `prod`, la respuesta de `GET /health` contiene un campo `sha` igual al SHA del commit con el que se construyó la imagen actualmente desplegada (también tras un rollback), y el job `humo` falla si no coinciden.

## Requerimientos funcionales de la aplicación web

Continúan la numeración del PSet 3 a partir de RF-48.

### RF-48: operación de casos de uso desde el navegador

El sistema debe ofrecer una aplicación web construida con Streamlit que permita a estudiantes, capitanes y administradores ejecutar cada caso de uso interactivo del PSet 3 desde el navegador, seleccionando el usuario activo en la barra lateral sin autenticación.

**Nota de alcance:** la selección sin login es una simplificación solicitada para este PSet. En un sistema real se exigiría iniciar sesión antes de reservar o realizar acciones administrativas, como establecen RNF-07 y RNF-08 del PSet 3.

### RF-49: separación entre interfaz web y cliente HTTP

La aplicación web debe separar la interfaz (`app.py`) del cliente HTTP (`cliente.py`), consumir únicamente los endpoints bajo `/v2/` mediante la URL definida en `API_URL` (sin barra final) y no importar clases de `dominio/` ni de `casos_de_uso/`.

### RF-50: presentación legible de rechazos y errores

Cuando la API responda con rechazos de negocio (`409` o `422`), errores de autorización (`403`) o fallos de disponibilidad o red (`503`), la aplicación web debe mostrar un mensaje comprensible para el usuario y nunca exponer trazas de error.

### RF-51: idempotencia ante reenvíos desde la interfaz web

La aplicación web debe generar y conservar la cabecera `Idempotency-Key` en `st.session_state` para las operaciones de creación de reservas y cobros en `/v2/`, de modo que reenviar la misma solicitud no cree reservas ni cobros duplicados.
