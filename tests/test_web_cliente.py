"""Pruebas unitarias del cliente HTTP /v2/ con dobles de transporte."""

import urllib.error

from web.cliente import (
    ClienteReservaU,
    _mensaje_error,
    generar_clave_idempotencia,
)


def test_409_con_traza_no_expone_texto_tecnico():
    traza = (
        "Traceback (most recent call last):\n"
        '  File "adaptadores/http.py", line 120, in crear_v2\n'
        "RuntimeError: fallo interno de prueba"
    )

    def transporte(metodo, url, cabeceras, cuerpo, timeout):
        return 409, {"error": traza}

    cliente = ClienteReservaU("http://localhost:8000/", transporte=transporte)
    respuesta = cliente.crear_reserva(
        "tok", "Norte-sala1", "2026-12-19", "18:30", 90, generar_clave_idempotencia()
    )

    assert not respuesta.ok
    assert respuesta.estado == 409
    assert respuesta.datos is None
    assert respuesta.error
    for fragmento in ("Traceback", "http.py", "RuntimeError", "fallo interno"):
        assert fragmento not in respuesta.error


def test_422_con_traza_no_expone_texto_tecnico():
    traza = (
        "Traceback (most recent call last):\n"
        '  File "adaptadores/infraestructura.py", line 182, in cobrar\n'
        "ValueError: detalle interno confidencial"
    )

    def transporte(metodo, url, cabeceras, cuerpo, timeout):
        return 422, {"detail": traza}

    cliente = ClienteReservaU("http://localhost:8000", transporte=transporte)
    respuesta = cliente.cobrar_pago(
        "tok", "r1", "5.00", generar_clave_idempotencia()
    )

    assert not respuesta.ok
    assert respuesta.estado == 422
    assert respuesta.datos is None
    assert respuesta.error
    for fragmento in ("Traceback", "infraestructura.py", "ValueError", "confidencial"):
        assert fragmento not in respuesta.error


def test_mensaje_error_ignora_texto_tecnico_directo():
    mensaje = _mensaje_error(409, {"error": "psycopg.OperationalError: password failed"})
    assert "psycopg" not in mensaje
    assert "OperationalError" not in mensaje
    assert "password" not in mensaje

    mensaje_desconocido = _mensaje_error(500, {"error": "ZeroDivisionError: division by zero"})
    assert "ZeroDivisionError" not in mensaje_desconocido
    assert "HTTP 500" in mensaje_desconocido


def test_timeout_devuelve_503_sin_traza_ni_excepcion():
    def transporte_caido(metodo, url, cabeceras, cuerpo, timeout):
        raise TimeoutError("timed out interno")

    respuesta = ClienteReservaU(
        "http://localhost:8000", transporte=transporte_caido
    ).listar_reservas("tok")

    assert not respuesta.ok
    assert respuesta.estado == 503
    assert respuesta.datos is None
    assert "timed out interno" not in respuesta.error
    assert "No se pudo conectar" in respuesta.error


def test_crear_reserva_normaliza_url_y_envia_idempotency_key():
    llamadas = []

    def transporte(metodo, url, cabeceras, cuerpo, timeout):
        llamadas.append((metodo, url, cabeceras, cuerpo))
        return 201, {"id": "r1"}

    clave = generar_clave_idempotencia()
    respuesta = ClienteReservaU(
        "http://localhost:8000/", transporte=transporte
    ).crear_reserva("tok", "Norte-sala1", "2026-12-19", "18:30", 90, clave)

    assert respuesta.ok
    assert respuesta.estado == 201
    assert respuesta.datos == {"id": "r1"}
    assert llamadas[0][1] == "http://localhost:8000/v2/reservas"
    assert llamadas[0][2]["Idempotency-Key"] == clave


def test_rutas_v2_restantes_y_selector_sin_login():
    llamadas = []

    def transporte(metodo, url, cabeceras, cuerpo, timeout):
        llamadas.append((metodo, url, cabeceras, cuerpo))
        return 200, {"ok": True}

    c = ClienteReservaU("http://api:8000", transporte=transporte)

    assert c.listar_usuarios().ok
    assert c.seleccionar_usuario("ana@example.com").ok
    assert c.registrar_usuario("bea@example.com", "clave", equipo="Cóndores").ok
    assert c.listar_espacios("tok").ok
    assert c.consultar_disponibilidad(
        "tok", "Norte-piso1", "2026-12-19T18:00:00", "2026-12-19T19:00:00"
    ).ok
    assert c.unirse_lista_espera(
        "tok", "Norte-sala1", "2026-12-19T18:00:00", "2026-12-19T19:00:00"
    ).ok
    assert c.listar_ofertas("tok").ok
    assert c.aceptar_oferta("tok", "of 1", "k-of").ok
    assert c.crear_reserva_recurrente(
        "tok",
        "Norte-principal",
        "2026-12-20T18:00:00",
        "2026-12-20T19:00:00",
        2,
        "k-rec",
        equipos=["Norte-balon"],
        notas="Entrenamiento",
    ).ok
    assert c.listar_reservas_admin("tok", sede="Norte").ok
    assert c.crear_bloqueo(
        "tok",
        ["Norte-principal"],
        [{"inicio": "2026-12-20T18:00:00", "fin": "2026-12-20T19:00:00"}],
        "Torneo",
    ).ok
    assert c.gestionar_recurso("tok", "Norte-sala2", habilitado=False).ok
    assert c.asignar_prioridad("tok", "cap@example.com", "Cóndores").ok
    assert c.obtener_reporte_ocupacion(
        "tok", "Norte", "2026-12-20T00:00:00", "2026-12-27T00:00:00"
    ).ok
    assert c.listar_auditoria("tok").ok

    # Verificaciones puntuales de contrato
    assert llamadas[0][1] == "http://api:8000/v2/usuarios"
    assert llamadas[1][1] == "http://api:8000/v2/sesiones/seleccion"
    assert "rol" not in llamadas[2][3] and llamadas[2][3]["equipo"] == "Cóndores"
    assert "nodo_id=Norte-piso1" in llamadas[4][1]
    assert "18%3A00%3A00" in llamadas[4][1]
    assert llamadas[7][1] == "http://api:8000/v2/ofertas/of%201/aceptar"
    assert llamadas[7][2]["Idempotency-Key"] == "k-of"
    assert llamadas[8][2]["Idempotency-Key"] == "k-rec"
    assert llamadas[9][1] == "http://api:8000/v2/admin/reservas?sede=Norte"
    assert llamadas[11][0] == "PATCH"
    assert llamadas[11][3] == {"habilitado": False}
    assert all(
        url.startswith("http://api:8000/v2/") for _, url, _, _ in llamadas
    )


def test_timeout_por_defecto_es_60s_y_diferencia_red_vs_timeout():
    timeouts = []

    def transporte_timeout_envuelto(metodo, url, cabeceras, cuerpo, timeout):
        timeouts.append(timeout)
        raise urllib.error.URLError(TimeoutError("read timed out interno"))

    c_timeout = ClienteReservaU("http://localhost:8000", transporte=transporte_timeout_envuelto)
    r_timeout = c_timeout.listar_reservas("tok")
    assert timeouts == [60.0]
    assert not r_timeout.ok and r_timeout.estado == 503
    assert "No se pudo conectar" in r_timeout.error
    assert "despertando" in r_timeout.error
    assert "read timed out interno" not in r_timeout.error

    def transporte_sin_conexion(metodo, url, cabeceras, cuerpo, timeout):
        raise urllib.error.URLError(ConnectionRefusedError("Connection refused interno"))

    r_red = ClienteReservaU("http://localhost:8000", transporte=transporte_sin_conexion).listar_reservas("tok")
    assert not r_red.ok and r_red.estado == 503
    assert "No se pudo conectar" in r_red.error
    assert "Connection refused interno" not in r_red.error
    assert r_red.error != r_timeout.error


def test_502_y_504_devuelven_mensajes_de_arranque_sin_traza():
    for codigo in (502, 504):
        def transporte(metodo, url, cabeceras, cuerpo, timeout, _codigo=codigo):
            return _codigo, {"detail": "Bad Gateway internal stacktrace"}

        resp = ClienteReservaU("http://localhost:8000", transporte=transporte).listar_espacios("tok")
        assert not resp.ok
        assert resp.estado == codigo
        assert resp.datos is None
        assert "stacktrace" not in resp.error
        assert "Bad Gateway" not in resp.error


def test_consultar_salud_usa_get_health_y_solicitar_sigue_limitado_a_v2():
    llamadas = []

    def transporte(metodo, url, cabeceras, cuerpo, timeout):
        llamadas.append((metodo, url, cabeceras, cuerpo))
        return 200, {"estado": "ok", "entorno": "dev", "sha": "2225d85abcdef"}

    cliente = ClienteReservaU("http://api:8000/", transporte=transporte)
    resp = cliente.consultar_salud()
    assert resp.ok
    assert resp.datos == {"estado": "ok", "entorno": "dev", "sha": "2225d85abcdef"}
    assert llamadas == [("GET", "http://api:8000/health", {"Accept": "application/json"}, None)]

    try:
        cliente._solicitar("GET", "/v1/reservas")
    except ValueError:
        pass
    else:
        raise AssertionError("_solicitar debe rechazar rutas fuera de /v2/")
