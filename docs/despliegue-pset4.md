# Despliegue y flujo de cambios — PSet 4

## Diagrama de despliegue

Qué corre dónde y qué secreto usa cada parte. GitHub Actions construye las imágenes una sola vez, las guarda en ghcr.io y Render las baja según el SHA.

```mermaid
flowchart LR
    subgraph github["GitHub: danycaste1304/ReservaU_Pset4"]
        repo["Repositorio<br/>ramas dev y main"]
        actions["GitHub Actions<br/>ci.yml y rollback.yml"]
        envdev["Ambiente dev<br/>RENDER_DEPLOY_HOOK_API / WEB<br/>URL_API, URL_WEB"]
        envprod["Ambiente prod<br/>mismos nombres, otros valores<br/>pide aprobación"]
    end

    ghcr[("ghcr.io<br/>reservau-api:SHA / :dev / :prod<br/>reservau-web:SHA / :dev / :prod")]

    subgraph renderdev["Render: cuenta de dev"]
        webdev["reservau-web-dev<br/>Streamlit<br/>API_URL, PORT"]
        apidev["reservau-api-dev<br/>FastAPI<br/>DATABASE_URL, ENTORNO=dev, PORT"]
        dbdev[("PostgreSQL dev")]
    end

    subgraph renderprod["Render: cuenta de prod"]
        webprod["reservau-web-prod<br/>Streamlit<br/>API_URL, PORT"]
        apiprod["reservau-api-prod<br/>FastAPI<br/>DATABASE_URL, ENTORNO=prod, PORT"]
        dbprod[("PostgreSQL prod")]
    end

    repo --> actions
    actions -- "publicar: docker push" --> ghcr
    actions -- "desplegar dev: deploy hook + imgURL" --> envdev
    actions -- "desplegar prod: deploy hook + imgURL" --> envprod
    envdev -.-> apidev
    envdev -.-> webdev
    envprod -.-> apiprod
    envprod -.-> webprod
    ghcr -- "imagen por SHA" --> apidev
    ghcr -- "imagen por SHA" --> webdev
    ghcr -- "imagen por SHA" --> apiprod
    ghcr -- "imagen por SHA" --> webprod
    webdev -- "/v2/ y /health" --> apidev
    apidev --> dbdev
    webprod -- "/v2/ y /health" --> apiprod
    apiprod --> dbprod
```

Los deploy hooks y las URLs se guardan en los ambientes de GitHub. `DATABASE_URL` y las credenciales de admin están solo en las variables de cada servicio de Render. Ninguno de estos valores está en el repositorio.

## Diagrama de flujo

Cómo llega un cambio desde una rama hasta producción, y cómo se vuelve atrás.

```mermaid
flowchart TD
    rama["Rama feat/*, fix/*, test/*, ci/* o docs/*<br/>sale de dev"] --> prdev["PR hacia dev"]
    prdev --> checks1{"calidad y punta_a_punta<br/>+ 1 aprobación"}
    checks1 -- "falla" --> rama
    checks1 -- "pasa" --> mergedev["Merge a dev"]

    mergedev --> pubdev["publicar<br/>build, /health con docker run,<br/>push :sha y :dev"]
    pubdev --> despdev["desplegar dev<br/>automático"]
    despdev --> humodev{"humo dev<br/>máx. 5 min"}
    humodev -- "falla" --> rama

    humodev -- "pasa" --> prmain["PR de dev hacia main"]
    prmain --> checks2{"origen + calidad + punta_a_punta<br/>+ 1 aprobación"}
    checks2 -- "pasa" --> mergemain["Merge a main"]
    mergemain --> pubprod["publicar<br/>push :sha y :prod"]
    pubprod --> aprob{"Aprobación del ambiente prod<br/>otra persona"}
    aprob -- "aprobada" --> despprod["desplegar prod"]
    despprod --> humoprod{"humo prod<br/>máx. 5 min"}
    humoprod -- "pasa" --> listo["Producción con el SHA nuevo"]

    humoprod -- "falla o hay un incidente" --> rollback["rollback.yml a mano<br/>SHA anterior + ambiente"]
    listo -.->|"incidente después"| rollback
    rollback --> validar["validar<br/>SHA y que existan las imágenes"]
    validar --> aprobrb{"Aprobación de prod"}
    aprobrb --> desprb["desplegar<br/>mueve :prod al SHA y llama a Render<br/>sin reconstruir"]
    desprb --> humorb{"humo<br/>/health devuelve el SHA pedido"}
    humorb --> medir["Resumen con el tiempo total<br/>falla si pasa de 10 min"]
```
