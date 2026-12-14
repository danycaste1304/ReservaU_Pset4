# PSet 3 — ReservaU

Esta entrega continúa el modelo de dominio, los casos de uso y los flujos del PSet 2. La implementación usa Python estándar y conserva el código del PSet 2 intacto.

## Entregables

| Parte | Archivo |
|---|---|
| Requisitos modificados y nuevos | `Requerimientos_ReservaU_PSet3.pdf` |
| Modelo de dominio y mapa de contextos | `Modelo_Dominio_y_Contextos_PSet3.pdf` |
| Diagrama de casos de uso, precondiciones y 23 flujos | `Casos_de_Uso_y_Flujos_PSet3.pdf` |
| Arquitectura de producción | `Arquitectura_produccion_Pset3.pdf` |
| Arquitectura hexagonal | `Arquitectura_hexagonal_Pset3.pdf` |
| Secuencia de cancelar una reserva | `Secuencia_cancelar_reserva_Pset3.pdf` |
| Estados de una oferta | `Estados_oferta_Pset3.pdf` |
| Código y simulación | `implementacion/` |

Esta carpeta contiene los siete PDF finales, el código y la simulación. Las decisiones del punto 5 explican la arquitectura propuesta; la simulación representa esas decisiones sin desplegar infraestructura real.

## Ejecución

Desde `psets/pset-03/implementacion`:

```bash
python3 simulacion.py
docker build -t reservau-v3 .
docker run --rm reservau-v3
```

La simulación imprime `[n.m]` cuando ocurre cada paso y termina con `SIMULACIÓN COMPLETA`. No usa dependencias Python externas. El reloj, la pasarela, la red, los avisos y los trabajadores están simulados; las solicitudes operativas pasan por `Balanceador.enviar` y una de tres instancias `ApiInstancia`.

## Decisiones y trazabilidad

| Decisión | Requerimiento que la justifica | Alternativa que descartaste | Qué se rompe sin ella | Clases y métodos |
|---|---|---|---|---|
| Arquitectura hexagonal | RF-47; cambiar almacenamiento sin cambiar reglas | Casos de uso acoplados a HTTP y SQLite | La misma regla tendría implementaciones distintas en memoria y SQLite | `ServicioReservaU`, `casos_de_uso/puertos.py`, `adaptadores/api.py` |
| Agregado del árbol de espacios por sede | RF-21, RF-28, RF-29 | Catálogo plano de recursos con horarios duplicados | Una cancha puede quedar en la sede equivocada o admitir una reserva fuera del horario de esa sede | `Espacio.agregar`, `ServicioReservaU._indexar`, `_validar` |
| Agregado `CalendarioRecurso` por recurso | RF-31, RNF-05, RNF-17, RNF-22 | Comprobar disponibilidad y luego escribir sin transacción | Se confirman solapamientos, una tercera reserva o una serie parcial | `CalendarioRecurso.puede_confirmar`, `RepositorioMemoria.confirmar`, `RepositorioSQLite.confirmar` |
| Agregado `ListaEspera` por recurso y franja | RF-36, RF-37 | Fila y oferta modificadas por separado | Dos estudiantes podrían recibir una oferta activa para la misma franja | `ListaEspera.inscribir`, `ofrecer_siguiente`, `cerrar_por_ocupacion`, `vencer` |
| Agregado `Usuario` para no-shows y suspensión | Regla de tres no-shows; RNF-09 | Contador de no-shows sin sincronizar con suspensión | Dos registros simultáneos pueden omitir o duplicar la suspensión | `Usuario.registrar_no_show`, `puede_reservar` |
| Agregado `Garantia` en Pagos, identificado por reserva | RF-39 a RF-42 | Cambiar el cobro desde el agregado de Reserva | Reservas decidiría retenciones y podría reembolsar dos veces | `Garantia.resolver`, `ContabilidadPagos.aplicar_resultado` |
| Composite del árbol de espacios | RF-28, RF-29, RF-31 | Una búsqueda distinta para cada nivel | No se puede buscar con la misma operación desde sede, piso o sala; las mitades pierden la regla de ocupación conjunta | `Espacio.buscar_disponibles`, `Recurso.buscar_disponibles`, `CanchaPrincipal.ids_ocupacion` |
| Observer dentro del proceso para caché y lista de espera | RF-36, RF-37, RNF-04, RNF-27 | Invocar caché y lista desde cada ruta HTTP por separado | Una ruta nueva podría omitir la invalidación o dejar una oferta abierta al ocuparse la franja | `CalendarioRecurso.avisar`, `ServicioReservaU._avisar`, `_cerrar_oferta_al_ocupar`, `_encolar_franja_liberada` |
| Caché compartida cache-aside, TTL 20 s e invalidación | RNF-04, RNF-27 | Leer la primaria en cada búsqueda | La carga de consultas repetidas crece; sin invalidación, el TTL deja ver un estado anterior tras reservar | `CacheDisponibilidad.consultar`, `invalidar`; `ServicioReservaU.buscar` |
| Cola durable para franja liberada, avisos y resultados de pago | RF-36, RF-42, RF-46, RNF-19, RNF-20 | Observer entre servidores o envío síncrono | La caída de un receptor pierde ofertas o avisos, o convierte una reserva confirmada en error | `ColaMemoria.publicar`, `procesar_uno`, `ServicioReservaU.procesar_franja_liberada`; outbox de producción propuesto |
| Idempotencia de POST v2 y cancelación repetida | RF-45, RNF-09, RNF-23 | Reejecutar cada POST tras un timeout | Se repiten cargos, avisos u ofertas; la misma clave con otro cuerpo se acepta indebidamente | `AlmacenIdempotencia.ejecutar`, `PasarelaSimulada.cobrar`, `ServicioReservaU.cancelar` |
| Versionado REST v1/v2 | RF-32, RF-43, RF-44, RNF-24 | Cambiar `hora` en v1 para aceptar medias horas | La app anterior interpreta mal las reservas; una reserva deja de ser visible entre versiones | `ApiInstancia._despachar`, `franja_del_cuerpo`, `presentar` |
| Tres instancias y Round Robin con health checks; dos balanceadores activo/pasivo | RNF-21, RNF-23 y mínimo de tres API del enunciado | Una API y un balanceador únicos | Una caída detiene ReservaU; el balanceador sigue siendo punto único de fallo | `Balanceador.enviar`, `desactivar`, `ApiInstancia.atender`; segundo balanceador propuesto |
| Clave de partición `sede_id` | RNF-05, RNF-22, RNF-26 | Particionar por estudiante | El calendario de un mismo recurso se dispersa y necesita coordinar shards para confirmar sin doble ocupación | `Recurso.sede`, `RepositorioSQLite.confirmar`; enrutador de shards propuesto |
| Primaria para disponibilidad, reservas propias y confirmación; réplica para reporte semanal | RNF-04, RNF-22, RF-47 | Leer todo desde réplicas | Una réplica atrasada puede permitir doble reserva o esconder una reserva recién creada | `ServicioReservaU.buscar`, `mis_reservas`, `reporte`, `RepositorioSQLite.confirmar`; réplica propuesta |

### Escenarios impresos

| Etiquetas | Verificación |
|---|---|
| `[1]` | Búsqueda Composite en cuatro niveles |
| `[2]` | Mitad de cancha impide reservar la cancha completa; la otra mitad sigue libre |
| `[3]` | Tercera reserva del mismo estudiante, recurso y día rechazada |
| `[4]` | Repetir la cancelación devuelve el mismo cierre sin efectos adicionales. La franja se encola; un trabajador falla, otro reintenta y crea la oferta. La primera oferta vence a los 15 min; la segunda persona acepta sin aviso contradictorio |
| `[5]` | 50 búsquedas hacen una lectura; reserva invalida la caché |
| `[6]` | Proveedor SMS caído; reserva confirmada, aviso pendiente, recuperación y DLQ al tercer fallo |
| `[7]` | Dos respuestas de cobro perdidas, un cargo; cuerpo distinto con misma clave da 422 |
| `[8]` | Cancelación a tiempo reembolsa y no-show retiene, ambos por cola de Pagos; tres resultados repetidos no duplican el reembolso |
| `[9]` | Reserva v1 visible en v2 y viceversa; sala v2 de 90 minutos a las 18:30; consulta de reservas propias en ambas versiones |
| `[10]` | Cae la primera instancia y otra resuelve el reintento sin segundo cargo |
| `[11]` | El mismo límite diario produce `[201, 201, 409]` en memoria y SQLite |
| `[12]` | Capitán, serie de dos semanas con equipo, bloqueo parcial, reporte y auditoría administrativa |
| `[13]` | Prioridad antes de las 18:00, orden de llegada después y concurrencia de tres solicitudes |
| `[14]` | Reserva directa cierra una oferta; al liberarse de nuevo avanza a la siguiente persona |
| `[15]` | Tres no-shows en el mes suspenden siete días; después se permite reservar |
| `[16]` | Sala y proyector con calendarios propios; asociación correcta y búsqueda desde un nuevo nivel Ala |
| `[17]` | Serie recurrente rechazada con la semana exacta del conflicto y sin reservas parciales |

## Contrato REST v1/v2 usado por la simulación

| Método | Ruta | Cuerpo | Respuestas posibles con código | ¿Idempotente? |
|---|---|---|---|---|
| POST | `/v1/reservas` | `recurso`, `fecha` ISO, `hora` entera; opcionales `parte`, `equipos`, `seleccion_en` | **201** reserva creada con `id`, `fecha`, `hora`, `estado`; **403** sesión no autorizada; **409** solicitud inválida o conflicto; **503** respuesta de pago perdida | **No**: v1 no exige clave y un reintento puede crear otra reserva. |
| GET | `/v1/reservas` | Ninguno | **200** lista de reservas propias con `hora`; **403** sesión no autorizada | **Sí**. |
| GET | `/v1/reservas/{id}` | Ninguno | **200** reserva propia con `hora` entera; si procede, `minuto` y `duracion_min` adicionales para una reserva v2; **403** sesión no autorizada; **409** reserva propia no encontrada | **Sí**. |
| POST | `/v2/reservas` | `recurso`, `fecha` ISO, `inicio` HH:MM, `duracion_min`; opcionales `parte`, `equipos`, `seleccion_en`; cabecera `Idempotency-Key` obligatoria | **201** reserva creada, también en reintento idéntico; **403** sesión no autorizada; **409** clave ausente, solicitud inválida o conflicto; **422** misma clave con otro cuerpo; **503** respuesta de pago perdida | **Sí**, con la misma clave y cuerpo. |
| GET | `/v2/reservas` | Ninguno | **200** lista de reservas propias con `inicio` y `duracion_min`; **403** sesión no autorizada | **Sí**. |
| GET | `/v2/reservas/{id}` | Ninguno | **200** reserva propia con `inicio`, `duracion_min`, `estado` y `cerrada_en` si terminó; **403** sesión no autorizada; **409** reserva propia no encontrada | **Sí**. |
| POST | `/v2/reservas/{id}/cancelacion` | Vacío; `administrativo: true` solo para un administrador | **200** estado `CANCELADA`, `ANULADA` o `NO_SHOW`, también si el mismo cierre se repite; **403** sin autorización o reserva ajena; **409** reserva inexistente o cerrada por otra operación | **Sí** para el mismo actor y cierre: el reintento no repite avisos, oferta ni resultado de pago. |
| POST | `/v2/pagos` | `idReserva`, `monto`; cabecera `Idempotency-Key` obligatoria | **200** cargo registrado o respuesta guardada; **403** sesión no autorizada; **409** clave ausente o solicitud inválida; **422** misma clave con otro cuerpo; **503** respuesta de la pasarela perdida | **Sí**, con la misma clave y cuerpo. |

El cambio que exige `/v2/` es la **interpretación de la hora**: v1 recibe `hora: 18` como entero y reserva una hora; v2 recibe, por ejemplo, `inicio: "18:30"` y `duracion_min: 90`, necesarios para salas con inicio a la media hora y duración variable. Cambiar el significado de `hora` dentro de v1 rompería a la app anterior. Ambas versiones consultan el mismo registro de reserva y lo presentan con su propio contrato. Las rutas `/sim/*` solo controlan la demostración y no son endpoints públicos propuestos para producción.

## Punto 5 — decisiones de escalabilidad acordadas

La demanda estimada es `12 000 × (20 consultas + 1,5 reservas) = 258 000 solicitudes` en la hora de inscripción. Si 10 % llega en el minuto pico: `25 800 / 60 = 430 solicitudes/s`. Con 500 solicitudes/s por servidor, el mínimo matemático para tolerar una caída es **dos servidores en total**: `(2 − 1) × 500 = 500 ≥ 430`. Para la arquitectura se eligieron **tres servidores de aplicación, cada uno con una instancia de API**: `(3 − 1) × 500 = 1 000 ≥ 430`. Esto también cumple el mínimo de tres instancias de API exigido para la implementación. Se eligió **Round Robin entre instancias sanas**, porque los tres servidores tienen igual capacidad y no hay evidencia de una diferencia considerable entre el costo de las solicitudes; los health checks excluyen una instancia caída. Para evitar que el balanceador sea un punto único de fallo, se eligieron **dos balanceadores en hosts separados, uno activo y otro pasivo**, con una IP virtual transferida automáticamente al respaldo al fallar el activo. Ambos deben tener la misma configuración y comprobar la salud de las API. La simulación ejecuta un balanceador lógico con tres instancias; no implementa la conmutación de la IP virtual.

La tabla de reservas se particiona lógicamente por `sede_id`: Campus Norte y Campus Sur tienen un shard cada uno; las dos sedes nuevas tendrán otros dos. El catálogo de recursos permite resolver `recurso_id → sede_id` antes de enrutar. Los identificadores y datos históricos de las sedes existentes no cambian al añadir las nuevas: cada sede nueva recibe su propio shard. Esta clave mantiene en una partición las reservas que compiten por el mismo recurso. No garantiza un reparto parejo: si Norte concentra más reservas que Sur, su shard tendrá más datos y carga. Con cuatro sedes habrá cuatro particiones, pero una sede popular puede seguir siendo el punto de mayor carga. La simulación implementa memoria y SQLite; no despliega particiones.

| Consulta del enunciado | Shards consultados | Lectura y motivo |
|---|---|---|
| Disponibilidad de un recurso en una fecha | Uno: el catálogo identifica la sede del recurso | Caché compartida; si falta o vence la entrada, primaria. La disponibilidad recién modificada debe reflejarse tras invalidar. |
| Mis reservas de un estudiante | Scatter-gather: dos shards hoy, cuatro al abrir las nuevas sedes | Primarias de todas las sedes. Así ve su propia reserva inmediatamente después de confirmarla. |
| Ocupación semanal de una sede | Uno: el shard de esa sede | Réplica. El reporte tolera un atraso breve y no decide si se puede reservar. |
| Verificación previa a confirmar | Uno: el shard de la sede del recurso | Primaria dentro de la transacción de confirmación. La caché y la réplica no autorizan escrituras. |

En producción, si falla una primaria, se promociona una réplica sincronizada antes de reabrir escrituras en ese shard; durante la promoción se suspenden confirmaciones para evitar dos primarias activas. La replicación y la promoción no se implementan en la simulación.

Las fotos de espacios y los mapas de edificios se sirven desde un CDN porque son archivos estáticos iguales para todos. La disponibilidad usa una caché compartida con estrategia cache-aside y TTL de **20 segundos**: en un fallo de caché se lee la primaria. Tras confirmar una reserva, cancelación o bloqueo se invalida la entrada para no esperar hasta 20 segundos para mostrar el cambio; el TTL limita la antigüedad si falla esa invalidación y deja margen frente al máximo de 30 segundos de RNF-04. El CDN no sirve disponibilidad, porque esa información cambia con el calendario y requiere invalidación coordinada. Las claves de idempotencia y las sesiones se guardan fuera de cada instancia. La simulación no despliega réplicas ni CDN.

| Evento | Distribución | Si falla el receptor o está en otro servidor |
|---|---|---|
| Franja `ocupada` por reserva o bloqueo | Observer local invalida la caché y cierra una oferta abierta en ListaEspera | Cada observador se intenta por separado después de confirmar el cambio. Si falla la invalidación, el TTL limita el atraso a 20 segundos. |
| Franja `liberada` por cancelación o anulación administrativa | Observer local invalida la caché y entrega `franja_liberada` al adaptador de cola | El trabajador puede estar en otro servidor; la cola conserva el evento para reintento. Antes de ofrecer, consulta de nuevo si la franja sigue libre. Una anulación causada por un bloqueo no libera la franja. |
| Aviso de reserva, cancelación, anulación u oferta | Cola de avisos hacia el trabajador de correo o SMS | Si el proveedor falla, se reintenta; tras tres fallos va a la DLQ sin deshacer la reserva. |
| Resultado de cancelación, anulación o no-show para Pagos | Cola de resultados hacia el trabajador de Pagos | Pagos puede estar en otro servidor y procesar más tarde. El resultado repetido no duplica el reembolso ni la retención. |

Observer solo conecta objetos del mismo proceso y no cruza servidores. Los mensajes destinados a trabajadores o a Pagos viajan por cola.

La simulación usa `ColaMemoria` y demuestra el procesamiento diferido de la oferta, reintentos de avisos y DLQ. En producción, las colas y ListaEspera deben persistir fuera de las API. Para no perder `franja_liberada` si el proceso cae entre el commit y la publicación, se necesita un **outbox transaccional** en el shard de la sede, con un relay que publique a la cola. Este outbox no está implementado en la simulación local.

## Correspondencia entre diagramas y código

La `ReservaFacade` del PSet 2 dejó de concentrar reglas e infraestructura. Su punto de entrada se conserva conceptualmente en `ServicioReservaU`: coordina casos de uso mediante puertos, mientras `ApiInstancia` adapta HTTP y los repositorios, notificadores, reloj y pasarela viven en `adaptadores/`. Las reglas de franja, calendario, lista de espera, usuario y garantía residen en el dominio. Así, cambiar de memoria a SQLite o de proveedor de mensajes no obliga a reescribir los casos de uso.

El diagrama de secuencia sigue el caso de uso 07: valida titularidad y plazo; cambia estado y libera la franja en una operación; invalida caché mediante Observer; encola `franja_liberada`, aviso y resultado para Pagos. Un trabajador crea la oferta de ListaEspera si la franja sigue libre después de responder a la API. El diagrama de estados de oferta usa las transiciones reales de `Oferta` y `ListaEspera`: abierta, aceptada, vencida, cerrada por ocupación o cerrada por pérdida de elegibilidad. Después de vencer o perder elegibilidad, solo se ofrece al siguiente si la franja aún está libre.
