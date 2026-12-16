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

### RNF-34: secretos fuera del repositorio

Ningún commit, en ninguna rama, debe contener contraseñas, tokens, deploy hooks ni URLs de conexión con credenciales reales. Esos valores solo deben guardarse en los GitHub Environments y en las variables de cada servicio de Render.

**Verificación:** un escaneo de todo el historial encuentra cero credenciales reales, y `.env.example` contiene los nombres de las variables sin sus valores.

### RNF-35: rollback de producción

El sistema debe permitir que producción vuelva a una versión anterior, identificada por el SHA de su commit, en menos de 10 minutos y sin reconstruir las imágenes.

**Verificación:** el tiempo entre el inicio de `rollback.yml` y el final correcto del job `humo` es menor a 10 minutos, y `/health` devuelve el SHA solicitado.
