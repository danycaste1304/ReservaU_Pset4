# Despliegue y flujo de desarrollo — PSet 4

## Diagrama de despliegue

Qué corre en cada lugar y dónde se guarda cada secreto. GitHub Actions construye las imágenes, las guarda en ghcr.io y Render las baja por SHA.

```mermaid
flowchart LR
    subgraph github["GitHub: danycaste1304/ReservaU_Pset4"]
        repo["Repositorio<br/>ramas dev y main<br/>sin secretos"]
        subgraph actions["GitHub Actions"]
            ci["ci.yml<br/>origen, calidad, punta_a_punta,<br/>publicar, desplegar, humo"]
            rb["rollback.yml<br/>validar, desplegar, humo"]
        end
        envdev["Ambiente dev (rama dev)<br/>Secretos: RENDER_DEPLOY_HOOK_API,<br/>RENDER_DEPLOY_HOOK_WEB<br/>Variables: URL_API, URL_WEB"]
        envprod["Ambiente prod (rama main)<br/>Secretos y variables con los mismos<br/>nombres y otros valores<br/>Aprobación de otro integrante"]
    end

    ghcr[("ghcr.io/danycaste1304<br/>reservau-api y reservau-web<br/>tags: SHA y dev o prod")]

    subgraph render["Render, plan Free"]
        subgraph rdev["Desarrollo"]
            webdev["reservau-web-dev<br/>Variables: API_URL, PORT"]
            apidev["reservau-api-dev<br/>Secretos: DATABASE_URL, ADMIN_CLAVE<br/>Variables: ENTORNO=dev, ADMIN_EMAIL, PORT"]
            dbdev[("PostgreSQL<br/>de desarrollo")]
        end
        subgraph rprod["Producción"]
            webprod["reservau-web-prod<br/>Variables: API_URL, PORT"]
            apiprod["reservau-api-prod<br/>Secretos: DATABASE_URL, ADMIN_CLAVE<br/>Variables: ENTORNO=prod, ADMIN_EMAIL, PORT"]
            dbprod[("PostgreSQL<br/>de producción<br/>en otra cuenta de Render")]
        end
    end

    repo --> ci
    ci -->|"publicar: sube las imágenes con GITHUB_TOKEN"| ghcr
    ci --> envdev
    ci --> envprod
    rb --> envprod
    envdev -->|"deploy hook + imgURL"| rdev
    envprod -->|"deploy hook + imgURL"| rprod
    ghcr -->|"imagen por SHA"| rdev
    ghcr -->|"imagen por SHA"| rprod
    webdev -->|"HTTP: /v2/ y /health"| apidev
    apidev --> dbdev
    webprod -->|"HTTP: /v2/ y /health"| apiprod
    apiprod --> dbprod
```

| Secreto | Dónde se guarda |
|---|---|
| `RENDER_DEPLOY_HOOK_API`, `RENDER_DEPLOY_HOOK_WEB` | Ambientes `dev` y `prod` de GitHub, cada uno con sus valores |
| `DATABASE_URL`, `ADMIN_CLAVE` | Variables de cada servicio de la API en Render |
| `GITHUB_TOKEN` | Lo crea GitHub Actions en cada ejecución y vence al terminar |

Ninguno está en el repositorio.

## Diagrama de flujo de desarrollo

Cómo llega un cambio desde una rama hasta producción, y cómo se vuelve atrás.

```mermaid
flowchart TD
    rama["Rama de trabajo creada desde dev<br/>feat/*, fix/*, test/*, ci/*, docs/*"] --> prdev["PR hacia dev<br/>con Closes #N"]
    prdev --> caldev{"calidad"}
    caldev -->|"falla"| rama
    caldev -->|"pasa"| e2edev{"punta_a_punta"}
    e2edev -->|"falla"| rama
    e2edev -->|"pasa"| revdev{"Aprobación de<br/>otro integrante"}
    revdev -->|"pide cambios"| rama
    revdev -->|"aprueba"| mergedev["Merge a dev"]

    mergedev --> pubdev["Push a dev: calidad, punta_a_punta<br/>y publicar con tags SHA y dev"]
    pubdev --> despdev["desplegar en dev<br/>automático"]
    despdev --> humodev{"humo en dev<br/>máximo 5 min"}
    humodev -->|"falla"| rama
    humodev -->|"pasa"| prmain["PR de dev hacia main"]

    prmain --> checksmain{"origen, calidad<br/>y punta_a_punta"}
    checksmain -->|"falla"| rama
    checksmain -->|"pasa"| revmain{"Aprobación de<br/>otro integrante"}
    revmain -->|"pide cambios"| rama
    revmain -->|"aprueba"| mergemain["Merge a main"]

    mergemain --> pubprod["Push a main: calidad, punta_a_punta<br/>y publicar con tags SHA y prod"]
    pubprod --> aprob{"Aprobación del ambiente prod<br/>por otro integrante"}
    aprob -->|"aprueba"| despprod["desplegar en prod"]
    despprod --> humoprod{"humo en prod<br/>máximo 5 min"}
    humoprod -->|"pasa"| listo["Producción con el SHA nuevo"]

    humoprod -->|"falla"| rollback["rollback.yml a mano desde main<br/>con el SHA anterior"]
    listo -.->|"incidente"| rollback
    rollback --> validar["validar<br/>el SHA y sus imágenes"]
    validar --> aprobrb{"Aprobación del<br/>ambiente prod"}
    aprobrb -->|"aprueba"| desprb["desplegar<br/>la imagen existente, sin reconstruir"]
    desprb --> humorb["humo<br/>/health devuelve el SHA pedido<br/>y se mide el tiempo"]
```
