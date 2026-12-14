"""Escenarios reproducibles de PSet 3. Las acciones pasan por el balanceador."""

from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from adaptadores.api import ApiInstancia, Balanceador
from adaptadores.infraestructura import (
    AlmacenIdempotencia, CacheDisponibilidad, ColaMemoria, ContabilidadPagos,
    NotificadorSede, PasarelaSimulada, RegistroUsuarios, RelojSimulado,
)
from adaptadores.repositorios import RepositorioMemoria, RepositorioSQLite
from casos_de_uso.servicios import ServicioReservaU
from dominio.modelo import CanchaPrincipal, Espacio, ListaEspera, Recurso, Usuario


def construir_arbol():
    campus = Espacio("Norte-campus", "Campus Norte", "Norte")
    deportivo = campus.agregar(Espacio("Norte-deportivo", "Complejo deportivo", "Norte"))
    deportivo.agregar(CanchaPrincipal("Norte-principal", "Cancha principal", "Norte"))
    deportivo.agregar(Recurso("Norte-cancha2", "Cancha secundaria", "Norte", "cancha"))
    biblio = campus.agregar(Espacio("Norte-biblio", "Biblioteca", "Norte"))
    piso1 = biblio.agregar(Espacio("Norte-piso1", "Piso 1", "Norte"))
    sala1 = piso1.agregar(Recurso("Norte-sala1", "Sala 1", "Norte", "sala"))
    sala1.agregar(Recurso("Norte-proyector", "Proyector de Sala 1", "Norte", "equipo",
                          asociado_a="Norte-sala1"))
    piso1.agregar(Recurso("Norte-sala2", "Sala 2", "Norte", "sala"))
    piso2 = biblio.agregar(Espacio("Norte-piso2", "Piso 2", "Norte"))
    ala = piso2.agregar(Espacio("Norte-ala", "Ala del piso 2", "Norte"))
    ala.agregar(Recurso("Norte-sala3", "Sala 3", "Norte", "sala"))
    deportivo.agregar(Recurso("Norte-balon", "Balón", "Norte", "equipo"))
    sur = Espacio("Sur-campus", "Campus Sur", "Sur")
    sur.agregar(Recurso("Sur-cancha1", "Cancha Sur", "Sur", "cancha"))
    return campus, sur


def entorno(tipo="memoria", ruta_sqlite=None):
    norte, sur = construir_arbol()
    raiz = Espacio("universidad", "ReservaU", "Norte", [norte, sur])
    repo = RepositorioSQLite(ruta_sqlite) if tipo == "sqlite" else RepositorioMemoria()
    reloj = RelojSimulado(datetime(2026, 12, 6, 8))
    usuarios = RegistroUsuarios()
    usuarios.agregar(Usuario("admin@usfq.edu.ec", "admin123", "admin"))
    franjas, avisos, resultados = ColaMemoria(), ColaMemoria(), ColaMemoria()
    pasarela = PasarelaSimulada()
    pagos = ContabilidadPagos(pasarela)
    servicio = ServicioReservaU(repo, usuarios, reloj, CacheDisponibilidad(reloj),
                                ListaEspera(), franjas, avisos, resultados, pagos, raiz)
    claves = AlmacenIdempotencia()
    proveedor = NotificadorSede()
    instancias = [ApiInstancia(f"api-{i}", servicio, claves, reloj, proveedor,
                              avisos, resultados, pagos) for i in range(1, 4)]
    return Balanceador(instancias)


def pedir(balanceador, metodo, ruta, cuerpo=None, token=None, clave=None):
    cabeceras = {}
    if token:
        cabeceras["Authorization"] = token
    if clave:
        cabeceras["Idempotency-Key"] = clave
    return balanceador.enviar(metodo, ruta, cuerpo or {}, cabeceras)


def paso(numero, texto, respuesta=None):
    if respuesta is None:
        print(f"[{numero}] {texto}")
    else:
        instancia, estado, datos = respuesta
        print(f"[{numero}] {texto} -> {estado} ({instancia}): {datos}")


def registrar(balanceador, email):
    pedir(balanceador, "POST", "/sim/registro", {"email": email, "clave": "clave123"})
    _, estado, datos = pedir(balanceador, "POST", "/sim/sesion",
                             {"email": email, "clave": "clave123"})
    assert estado == 200
    return datos["token"]


def crear_reserva(balanceador, token, recurso, fecha, inicio, duracion=60, clave=None, **otros):
    cuerpo = {"recurso": recurso, "fecha": fecha, "inicio": inicio,
              "duracion_min": duracion, **otros}
    return pedir(balanceador, "POST", "/v2/reservas", cuerpo, token,
                 clave or f"{recurso}-{fecha}-{inicio}-{token}")


def buscar(balanceador, token, nodo, inicio="2026-12-08T18:00:00", fin="2026-12-08T19:00:00"):
    return pedir(balanceador, "POST", f"/sim/buscar/{nodo}",
                 {"inicio": inicio, "fin": fin}, token)


def drenar_avisos(balanceador):
    for _ in range(100):
        _, _, datos = pedir(balanceador, "POST", "/sim/avisos/procesar")
        if datos["resultado"] == "cola vacía":
            return
    raise AssertionError("La cola de avisos no se vació")


def drenar_pagos(balanceador):
    for _ in range(100):
        _, _, datos = pedir(balanceador, "POST", "/sim/pagos/procesar")
        if datos["resultado"] == "cola vacía":
            return
    raise AssertionError("La cola de pagos no se vació")


def escenario_limite(tipo, ruta_sqlite=None):
    b = entorno(tipo, ruta_sqlite)
    token = registrar(b, "limite@usfq.edu.ec")
    estados = []
    for hora in (18, 19, 20):
        _, estado, _ = crear_reserva(b, token, "Norte-cancha2", "2026-12-16",
                                      f"{hora:02}:00", clave=f"limite-{tipo}-{hora}")
        estados.append(estado)
    return estados


def ejecutar():
    b = entorno()
    ana = registrar(b, "ana@usfq.edu.ec")
    bea = registrar(b, "bea@usfq.edu.ec")
    carla = registrar(b, "carla@usfq.edu.ec")
    admin = pedir(b, "POST", "/sim/sesion",
                  {"email": "admin@usfq.edu.ec", "clave": "admin123"})[2]["token"]

    paso("1.1", "Buscar 18:00–19:00 desde el campus, biblioteca, piso y sala")
    resultados = []
    for i, nodo in enumerate(("Norte-campus", "Norte-biblio", "Norte-piso1", "Norte-sala1"), 2):
        respuesta = buscar(b, ana, nodo)
        resultados.append(tuple(respuesta[2]["recursos"]))
        paso(f"1.{i}", nodo, respuesta)
    assert len(set(resultados)) == 4

    paso("2.1", "Reservar la mitad A de la cancha principal")
    mitad = crear_reserva(b, ana, "Norte-principal-A", "2026-12-08", "18:00", clave="mitad-A")
    paso("2.2", "Mitad A confirmada", mitad)
    completo = crear_reserva(b, bea, "Norte-principal", "2026-12-08", "18:00", clave="completa")
    paso("2.3", "La cancha completa se rechaza sin tocar ninguna mitad", completo)
    assert mitad[1] == 201 and completo[1] == 409
    assert buscar(b, ana, "Norte-principal-B")[2]["recursos"] == ["Norte-principal-B"]

    paso("3.1", "Tres solicitudes del mismo estudiante y recurso en un día")
    estados = []
    for i, hora in enumerate((18, 19, 20), 2):
        respuesta = crear_reserva(b, ana, "Norte-cancha2", "2026-12-08",
                                  f"{hora:02}:00", clave=f"limite-principal-{hora}")
        paso(f"3.{i}", f"Solicitud {i-1}", respuesta)
        estados.append(respuesta[1])
    assert estados == [201, 201, 409]

    paso("4.1", "Crear reserva y dos entradas de espera para la misma franja")
    origen = crear_reserva(b, ana, "Norte-cancha2", "2026-12-10", "18:00", clave="origen-espera")
    id_origen = origen[2]["id"]
    tramo = {"recurso": "Norte-cancha2", "inicio": "2026-12-10T18:00:00",
             "fin": "2026-12-10T19:00:00"}
    paso("4.2", "Primera persona se inscribe", pedir(b, "POST", "/sim/lista", tramo, bea))
    paso("4.3", "Segunda persona se inscribe", pedir(b, "POST", "/sim/lista", tramo, carla))
    cancelacion4 = pedir(b, "POST", f"/v2/reservas/{id_origen}/cancelacion", {}, ana)
    paso("4.4", "Cancelar guarda fecha de cierre y encola la franja liberada",
         cancelacion4)
    assert "cerrada_en" in cancelacion4[2]
    antes_reintento = pedir(b, "GET", "/sim/metricas")[2]
    assert antes_reintento["franjas_pendientes"] >= 1
    repetida4 = pedir(b, "POST", f"/v2/reservas/{id_origen}/cancelacion", {}, ana)
    paso("4.4a", "Repetir la cancelación devuelve el mismo cierre", repetida4)
    despues_reintento = pedir(b, "GET", "/sim/metricas")[2]
    assert repetida4[1:] == cancelacion4[1:]
    assert all(despues_reintento[k] == antes_reintento[k] for k in
               ("franjas_pendientes", "avisos_pendientes", "pagos_pendientes"))
    fallo_espera = pedir(b, "POST", "/sim/espera/procesar", {"simular_fallo": True})
    paso("4.4b", "El trabajador falla; la franja sigue pendiente", fallo_espera)
    assert fallo_espera[2]["pendientes"] >= 1
    assert pedir(b, "POST", "/sim/ofertas/activas", tramo)[2]["oferta"] is None
    paso("4.4c", "Otro intento procesa la franja y crea la primera oferta",
         pedir(b, "POST", "/sim/espera/procesar"))
    primera = pedir(b, "POST", "/sim/ofertas/activas", tramo)[2]["oferta"]
    assert primera["estudiante"] == "bea@usfq.edu.ec"
    paso("4.5", "Primera oferta emitida", ("balanceador", 200, primera))
    pedir(b, "POST", "/sim/reloj", {"minutos": 15})
    paso("4.6", "A los 15 minutos vence y se ofrece a la segunda",
         pedir(b, "POST", "/sim/ofertas/vencer"))
    segunda = pedir(b, "POST", "/sim/ofertas/activas", tramo)[2]["oferta"]
    assert segunda["estudiante"] == "carla@usfq.edu.ec"
    aceptada = pedir(b, "POST", f"/sim/ofertas/{segunda['id']}/aceptar", {}, carla)
    paso("4.7", "La segunda persona acepta y reserva", aceptada)
    assert aceptada[1] == 201
    drenar_avisos(b)
    entregados = pedir(b, "GET", "/sim/avisos/entregados")
    assert not any(a["destinatario"] == "carla@usfq.edu.ec" and
                   "ya no está disponible" in a["texto"] for a in entregados[2]["avisos"])
    paso("4.8", "La aceptante no recibió aviso de franja no disponible",
         ("balanceador", 200, {"avisos_indebidos": 0}))

    paso("5.1", "50 consultas iguales usan cache-aside")
    base = pedir(b, "GET", "/sim/metricas")[2]["lecturas_disponibilidad"]
    for _ in range(50):
        respuesta = buscar(b, ana, "Norte-sala2", "2026-12-11T18:30:00", "2026-12-11T19:30:00")
        assert respuesta[1] == 200
    despues = pedir(b, "GET", "/sim/metricas")[2]["lecturas_disponibilidad"]
    paso("5.2", f"Lecturas al repositorio: {despues - base} de 50 consultas")
    assert despues - base == 1
    paso("5.3", "Una reserva invalida la cache",
         crear_reserva(b, ana, "Norte-sala2", "2026-12-11", "18:30", clave="cache-reserva"))
    paso("5.4", "La consulta posterior ya no muestra la sala",
         buscar(b, ana, "Norte-sala2", "2026-12-11T18:30:00", "2026-12-11T19:30:00"))

    drenar_avisos(b)
    paso("6.1", "El proveedor SMS del Sur cae",
         pedir(b, "POST", "/sim/proveedor", {"sur_disponible": False}))
    sur1 = crear_reserva(b, ana, "Sur-cancha1", "2026-12-12", "18:00", clave="sms-1")
    paso("6.2", "La reserva se confirma aunque SMS esté caído", sur1)
    paso("6.3", "El aviso queda pendiente", pedir(b, "POST", "/sim/avisos/procesar"))
    paso("6.4", "Vuelve el proveedor", pedir(b, "POST", "/sim/proveedor", {"sur_disponible": True}))
    paso("6.5", "Se entrega y confirma el aviso", pedir(b, "POST", "/sim/avisos/procesar"))
    pedir(b, "POST", "/sim/proveedor", {"sur_disponible": False})
    sur2 = crear_reserva(b, bea, "Sur-cancha1", "2026-12-12", "19:00", clave="sms-2")
    paso("6.6", "Otra reserva también queda confirmada", sur2)
    for i in range(3):
        paso(f"6.{7+i}", "Intento fallido de entrega", pedir(b, "POST", "/sim/avisos/procesar"))
    assert pedir(b, "GET", "/sim/metricas")[2]["avisos_muertos"] == 1
    pedir(b, "POST", "/sim/proveedor", {"sur_disponible": True})

    paso("7.1", "Se pierden dos respuestas de la pasarela",
         pedir(b, "POST", "/sim/pagos/perder", {"veces": 2}))
    pago = {"idReserva": "manual-7", "monto": "5.00"}
    estados = []
    for i in range(3):
        respuesta = pedir(b, "POST", "/v2/pagos", pago, ana, "misma-clave-7")
        paso(f"7.{i+2}", "Reintento con la misma clave y cuerpo", respuesta)
        estados.append(respuesta[1])
    assert estados == [503, 503, 200]
    paso("7.5", "Misma clave y otro monto devuelve 422",
         pedir(b, "POST", "/v2/pagos", {"idReserva": "manual-7", "monto": "7.00"},
               ana, "misma-clave-7"))
    assert pedir(b, "POST", "/sim/pagos/estado", {"idReserva": "manual-7"})[2]["estado"] == "COBRADA"

    paso("8.1", "Pagos recibe por cola la cancelación a tiempo de la reserva original")
    drenar_pagos(b)
    paso("8.2", "Garantía reembolsada",
         pedir(b, "POST", "/sim/pagos/estado", {"idReserva": id_origen}))
    assert pedir(b, "POST", "/sim/pagos/estado", {"idReserva": id_origen})[2]["estado"] == "REEMBOLSADA"
    paso("8.2a", "El mismo resultado llega tres veces más a Pagos",
         pedir(b, "POST", "/sim/pagos/repetir-resultado",
               {"idReserva": id_origen, "resultado": "CANCELADA", "veces": 3}))
    drenar_pagos(b)
    assert pedir(b, "POST", "/sim/pagos/estado", {"idReserva": id_origen})[2]["estado"] == "REEMBOLSADA"
    pedir(b, "POST", "/sim/reloj/fijar", {"ahora": "2026-12-10T19:00:00"})
    tarde = crear_reserva(b, ana, "Norte-cancha2", "2026-12-10", "20:00", clave="no-show-8")
    paso("8.3", "Reserva individual confirmada antes de una cancelación tardía", tarde)
    id_tarde = tarde[2]["id"]
    paso("8.4", "La cancelación tardía es no-show",
         pedir(b, "POST", f"/v2/reservas/{id_tarde}/cancelacion", {}, ana))
    drenar_pagos(b)
    paso("8.5", "Pagos retiene la garantía",
         pedir(b, "POST", "/sim/pagos/estado", {"idReserva": id_tarde}))
    assert pedir(b, "POST", "/sim/pagos/estado", {"idReserva": id_tarde})[2]["estado"] == "RETENIDA"

    paso("9.1", "La app v1 reserva con hora entera")
    v1 = pedir(b, "POST", "/v1/reservas",
               {"recurso": "Norte-cancha2", "fecha": "2026-12-13", "hora": 11}, ana)
    paso("9.2", "Reserva v1", v1)
    v2 = crear_reserva(b, bea, "Norte-sala2", "2026-12-13", "18:30", 90, clave="sala-v2")
    paso("9.3", "La app v2 reserva sala por 90 minutos", v2)
    paso("9.4", "v2 consulta la reserva creada por v1",
         pedir(b, "GET", f"/v2/reservas/{v1[2]['id']}", token=ana))
    vista_v1 = pedir(b, "GET", f"/v1/reservas/{v2[2]['id']}", token=bea)
    paso("9.5", "v1 consulta la reserva creada por v2 sin perder la media hora", vista_v1)
    assert vista_v1[2]["hora"] == 18 and vista_v1[2]["minuto"] == 30
    assert vista_v1[2]["duracion_min"] == 90
    propias_v1 = pedir(b, "GET", "/v1/reservas", token=ana)
    propias_v2 = pedir(b, "GET", "/v2/reservas", token=ana)
    paso("9.6", "La estudiante consulta su lista de reservas en ambas versiones",
         ("balanceador", 200, {"v1": len(propias_v1[2]["reservas"]),
                               "v2": len(propias_v2[2]["reservas"])}))
    assert propias_v1[1] == propias_v2[1] == 200
    assert {r["id"] for r in propias_v1[2]["reservas"]} == {r["id"] for r in propias_v2[2]["reservas"]}
    assert v2[2]["id"] not in {r["id"] for r in propias_v2[2]["reservas"]}

    paso("10.1", "La primera respuesta del cobro se pierde")
    cargos_antes = pedir(b, "GET", "/sim/metricas")[2]["cargos"]
    pedir(b, "POST", "/sim/pagos/perder", {"veces": 1})
    pago10 = {"idReserva": "manual-10", "monto": "5.00"}
    primera10 = pedir(b, "POST", "/v2/pagos", pago10, ana, "misma-clave-10")
    paso("10.2", "Primer intento", primera10)
    pedir(b, "POST", "/sim/infra/caer", {"instancia": primera10[0]})
    paso("10.3", f"El health check excluye {primera10[0]}")
    reintento10 = pedir(b, "POST", "/v2/pagos", pago10, ana, "misma-clave-10")
    paso("10.4", "Reintento llega a otra instancia sin segundo cargo", reintento10)
    assert primera10[1] == 503 and reintento10[1] == 200 and reintento10[0] != primera10[0]
    assert pedir(b, "GET", "/sim/metricas")[2]["cargos"] == cargos_antes + 1

    paso("11.1", "Ejecutar el límite diario con repositorio en memoria")
    memoria = escenario_limite("memoria")
    with TemporaryDirectory() as temporal:
        paso("11.2", "Ejecutar el mismo caso con SQLite")
        sqlite = escenario_limite("sqlite", Path(temporal) / "reservau.sqlite")
    paso("11.3", f"Misma salida memoria={memoria}; SQLite={sqlite}")
    assert memoria == sqlite == [201, 201, 409]

    paso("12.1", "El administrador asigna prioridad de capitán",
         pedir(b, "POST", "/sim/prioridad", {"email": "bea@usfq.edu.ec", "equipo": "Cóndores"}, admin))
    recurrente = pedir(b, "POST", "/sim/recurrentes",
                       {"recurso": "Norte-principal", "inicio": "2026-12-20T18:00:00",
                        "fin": "2026-12-20T19:00:00", "semanas": 2,
                        "equipos": ["Norte-balon"]}, bea)
    paso("12.2", "Serie recurrente con equipo independiente", recurrente)
    assert recurrente[1] == 201 and len(recurrente[2]["reservas"]) == 2
    bloqueo = pedir(b, "POST", "/sim/bloqueos",
                    {"recurso": "Norte-principal", "motivo": "Evento universitario",
                     "franjas": [{"inicio": "2026-12-20T18:00:00",
                                  "fin": "2026-12-20T19:00:00"}]}, admin)
    paso("12.3", "Bloqueo anula solo la ocurrencia en conflicto", bloqueo)
    paso("12.4", "Reporte semanal por sede",
         pedir(b, "POST", "/sim/reporte",
               {"sede": "Norte", "inicio": "2026-12-20T00:00:00",
                "fin": "2026-12-27T00:00:00"}, admin))
    assert len(bloqueo[2]["anuladas"]) == 1
    auditoria = pedir(b, "GET", "/sim/auditoria", token=admin)
    paso("12.5", "Registro administrativo de prioridad y bloqueo", auditoria)
    assert auditoria[1] == 200 and len(auditoria[2]["acciones"]) >= 2

    pedir(b, "POST", "/sim/reloj/fijar", {"ahora": "2026-12-15T10:00:00"})
    competencia = pedir(b, "POST", "/sim/competencia",
                       {"recurso": "Norte-cancha2", "inicio": "2026-12-21T18:00:00",
                        "fin": "2026-12-21T19:00:00",
                        "solicitudes": [{"token": ana}, {"token": bea}]})
    paso("13.1", "Antes de las 18:00, capitán gana la competencia aunque llegó segundo",
         competencia)
    assert [x["estado"] for x in competencia[2]["resultados"]] == [409, 201]
    pedir(b, "POST", "/sim/reloj/fijar", {"ahora": "2026-12-15T19:00:00"})
    igualdad = pedir(b, "POST", "/sim/competencia",
                    {"recurso": "Norte-cancha2", "inicio": "2026-12-22T18:00:00",
                     "fin": "2026-12-22T19:00:00",
                     "solicitudes": [{"token": ana}, {"token": bea}]})
    paso("13.2", "Después de las 18:00, gana la primera solicitud válida", igualdad)
    assert [x["estado"] for x in igualdad[2]["resultados"]] == [201, 409]
    with ThreadPoolExecutor(max_workers=3) as grupo:
        concurrentes = list(grupo.map(
            lambda hora: crear_reserva(b, carla, "Norte-cancha2", "2026-12-23",
                                       f"{hora:02}:00", clave=f"concurrente-{hora}"),
            (18, 19, 20)))
    paso("13.3", "Tres instancias compiten; el agregado confirma solo dos",
         ("balanceador", 200, {"estados": sorted(x[1] for x in concurrentes)}))
    assert sorted(x[1] for x in concurrentes) == [201, 201, 409]

    b2 = entorno()
    uno = registrar(b2, "uno@usfq.edu.ec")
    dos = registrar(b2, "dos@usfq.edu.ec")
    tres = registrar(b2, "tres@usfq.edu.ec")
    cuatro = registrar(b2, "cuatro@usfq.edu.ec")
    tramo14 = {"recurso": "Norte-sala1", "inicio": "2026-12-19T18:00:00",
               "fin": "2026-12-19T19:00:00"}
    original14 = crear_reserva(b2, uno, "Norte-sala1", "2026-12-19", "18:00", clave="origen-14")
    pedir(b2, "POST", "/sim/lista", tramo14, dos)
    pedir(b2, "POST", "/sim/lista", tramo14, tres)
    pedir(b2, "POST", f"/v2/reservas/{original14[2]['id']}/cancelacion", {}, uno)
    pedir(b2, "POST", "/sim/espera/procesar")
    oferta14 = pedir(b2, "POST", "/sim/ofertas/activas", tramo14)[2]["oferta"]
    directa14 = crear_reserva(b2, cuatro, "Norte-sala1", "2026-12-19", "18:00", clave="directa-14")
    paso("14.1", "Una reserva directa cierra la oferta abierta", directa14)
    cerrada14 = pedir(b2, "POST", f"/sim/ofertas/{oferta14['id']}/aceptar", {}, dos)
    paso("14.2", "La oferta cerrada no puede aceptarse", cerrada14)
    assert cerrada14[1] == 409
    pedir(b2, "POST", f"/v2/reservas/{directa14[2]['id']}/cancelacion", {}, cuatro)
    pedir(b2, "POST", "/sim/espera/procesar")
    siguiente14 = pedir(b2, "POST", "/sim/ofertas/activas", tramo14)[2]["oferta"]
    paso("14.3", "Al liberarse de nuevo se ofrece a la siguiente persona",
         ("balanceador", 200, siguiente14))
    assert siguiente14["estudiante"] == "tres@usfq.edu.ec"

    b3 = entorno()
    sancionado = registrar(b3, "sancionado@usfq.edu.ec")
    ids15 = [crear_reserva(b3, sancionado, "Norte-sala3", f"2026-12-{dia:02}",
                         "18:00", clave=f"no-show-{dia}")[2]["id"]
             for dia in (11, 12, 13)]
    for dia, identificador in zip((11, 12, 13), ids15):
        pedir(b3, "POST", "/sim/reloj/fijar", {"ahora": f"2026-12-{dia:02}T17:00:00"})
        cancelada = pedir(b3, "POST", f"/v2/reservas/{identificador}/cancelacion", {}, sancionado)
        paso(f"15.{dia-10}", "Cancelación tardía registrada como no-show", cancelada)
        assert cancelada[2]["estado"] == "NO_SHOW"
    rechazada15 = crear_reserva(b3, sancionado, "Norte-sala3", "2026-12-21",
                                "18:00", clave="suspendido")
    paso("15.4", "Tercer no-show suspende nuevas reservas durante siete días", rechazada15)
    assert rechazada15[1] == 409
    pedir(b3, "POST", "/sim/reloj/fijar", {"ahora": "2026-12-20T17:00:00"})
    recuperada15 = crear_reserva(b3, sancionado, "Norte-sala3", "2026-12-21",
                                  "18:00", clave="fin-suspension")
    paso("15.5", "Después de siete días puede reservar de nuevo", recuperada15)
    assert recuperada15[1] == 201

    b4 = entorno()
    usuario16 = registrar(b4, "equipo@usfq.edu.ec")
    sala_equipo = crear_reserva(b4, usuario16, "Norte-sala1", "2026-12-19", "18:30",
                               90, clave="sala-proyector",
                               equipos=["Norte-proyector"])
    paso("16.1", "Sala y proyector se confirman juntos", sala_equipo)
    proyector_duplicado = crear_reserva(b4, usuario16, "Norte-proyector", "2026-12-19",
                                        "19:00", clave="proyector-duplicado")
    paso("16.2", "Calendario independiente del proyector rechaza solapamiento",
         proyector_duplicado)
    ajeno = crear_reserva(b4, usuario16, "Norte-sala2", "2026-12-20", "18:30", 90,
                          clave="proyector-ajeno", equipos=["Norte-proyector"])
    paso("16.3", "El proyector asociado no se presta con otra sala", ajeno)
    ala = buscar(b4, usuario16, "Norte-ala")
    paso("16.4", "La búsqueda funciona desde el nuevo nivel Ala", ala)
    assert sala_equipo[1] == 201 and proyector_duplicado[1] == 409
    assert ajeno[1] == 409 and "Norte-sala3" in ala[2]["recursos"]

    b5 = entorno()
    cap17 = registrar(b5, "cap17@usfq.edu.ec")
    otro17 = registrar(b5, "otro17@usfq.edu.ec")
    admin17 = pedir(b5, "POST", "/sim/sesion",
                    {"email": "admin@usfq.edu.ec", "clave": "admin123"})[2]["token"]
    pedir(b5, "POST", "/sim/prioridad",
          {"email": "cap17@usfq.edu.ec", "equipo": "Cóndores"}, admin17)
    crear_reserva(b5, otro17, "Norte-cancha2", "2026-12-27", "18:00", clave="conflicto17")
    serie17 = pedir(b5, "POST", "/sim/recurrentes",
                   {"recurso": "Norte-cancha2", "inicio": "2026-12-20T18:00:00",
                    "fin": "2026-12-20T19:00:00", "semanas": 2}, cap17)
    paso("17.1", "Serie rechazada indicando la semana en conflicto", serie17)
    assert serie17[1] == 409 and "Semana 2" in serie17[2]["error"]
    primera17 = buscar(b5, cap17, "Norte-cancha2", "2026-12-20T18:00:00",
                       "2026-12-20T19:00:00")
    paso("17.2", "La primera semana sigue libre: no hubo reserva parcial", primera17)
    assert "Norte-cancha2" in primera17[2]["recursos"]

    print("SIMULACIÓN COMPLETA: 17 escenarios y verificaciones superadas.")


if __name__ == "__main__":
    ejecutar()
