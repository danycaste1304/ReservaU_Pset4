# Arquitectura hexagonal de ReservaU — PSet 4

El borde del recuadro **Interior** separa las reglas de negocio de las tecnologías. FastAPI y la aplicación web están fuera: pueden cambiar sin modificar `dominio/` ni `casos_de_uso/`. `ServicioReservaU` recibe las operaciones; los protocolos de `casos_de_uso/puertos.py` describen las salidas que implementan los adaptadores. Las cajas azules punteadas son colaboradores usados directamente por el servicio, pero no están declarados como `Protocol`.

![Diagrama hexagonal de ReservaU PSet 4, con interior y exterior separados](arquitectura-hexagonal-pset4.svg)

[Abrir el diagrama editable en draw.io](arquitectura-hexagonal-pset4.drawio) · [Ver el PDF](arquitectura-hexagonal-pset4.pdf).

Streamlit y PostgreSQL ya están integrados en `dev`. El enlace punteado indica la conexión con PostgreSQL. `web/cliente.py` llama a la API por `/v2/` para los casos de uso y a `/health` para mostrar el estado; no importa el dominio ni los casos de uso. El adaptador PostgreSQL implementa el contrato de `RepositorioReservas`; `adaptadores/bootstrap.py` selecciona memoria para la API local sin `DATABASE_URL` y PostgreSQL cuando se configura esa variable. SQLite queda disponible para la simulación y las pruebas. La pasarela de pagos, la mensajería y las colas siguen siendo adaptadores simulados. Las pruebas usan un reloj controlable; `dev` y `prod` usan el reloj del sistema.

La caché de disponibilidad y el registro de usuarios se conectan al caso de uso en `adaptadores/bootstrap.py`; no están en `casos_de_uso/puertos.py`. `Notificador` se usa al procesar la cola de avisos y `PasarelaPagos` detrás de `ContabilidadPagos`. La idempotencia de las peticiones HTTP se resuelve en el adaptador de entrada. Sus claves y respuestas, junto con las reservas, usuarios y sesiones, se almacenan en PostgreSQL. La aplicación web no accede directamente a la base: llama a la API por `/v2/` para los casos de uso y por `/health` para consultar su estado.

Este diagrama describe la arquitectura de código. Los servicios, entornos, secretos y despliegues se representan en el diagrama de despliegue del grupo.
