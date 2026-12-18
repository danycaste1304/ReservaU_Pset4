"""Pruebas de PostgreSQL contra una base efímera separada de dev y prod."""

import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

if not os.getenv("CI"):
    pytest.importorskip("psycopg")
from psycopg.conninfo import conninfo_to_dict

from adaptadores.bootstrap import construir_servicio
from adaptadores.http import crear_app
from adaptadores.infraestructura import ErrorClaveReutilizada
from adaptadores.postgres import (
    AlmacenIdempotenciaPostgreSQL,
    BasePostgreSQL,
    RegistroUsuariosPostgreSQL,
    RepositorioPostgreSQL,
)
from adaptadores.repositorios import RepositorioMemoria, RepositorioSQLite
from dominio.modelo import Bloqueo, Franja, Reserva, Usuario


def test_entorno_desplegado_usa_reloj_real(base, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", base.url)
    monkeypatch.setenv("ENTORNO", "dev")
    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("ADMIN_CLAVE", raising=False)
    reloj = construir_servicio().reloj
    antes = reloj.ahora()
    time.sleep(0.02)
    assert reloj.ahora() > antes


@pytest.fixture
def base():
    url = os.getenv("TEST_DATABASE_URL") or (os.getenv("DATABASE_URL") if os.getenv("CI") else None)
    if not url:
        if os.getenv("CI"):
            pytest.fail("CI requiere TEST_DATABASE_URL o DATABASE_URL de pruebas")
        pytest.skip("Configura TEST_DATABASE_URL para probar PostgreSQL")
    nombre = conninfo_to_dict(url).get("dbname", "")
    if not any(palabra in nombre.lower() for palabra in ("test", "prueba")):
        pytest.fail("La base PostgreSQL debe tener 'test' o 'prueba' en su nombre")
    base = BasePostgreSQL(url)  # crea las tablas si todavía no existen
    _limpiar_tablas(base)
    yield base
    _limpiar_tablas(base)


def _limpiar_tablas(base):
    """Deja vacías todas las tablas de prueba para aislar cada prueba.

    Así las pruebas son deterministas aunque se reutilice la misma base
    de pruebas en local o en CI. Solo se llama desde el fixture base,
    después de validar que el nombre de la base es de pruebas.
    """
    with base.conectar() as c:
        c.execute("TRUNCATE sesiones, usuarios, reservas, bloqueos, idempotencia, cobros")


def test_fallo_al_recuperar_conserva_clave_y_cuerpo(base):
    almacen = AlmacenIdempotenciaPostgreSQL(base)
    ruta, clave = "/v2/reservas:token", uuid4().hex
    cuerpo = '{"recurso":"Norte-sala1"}'
    with base.conectar() as c:
        c.execute("INSERT INTO idempotencia(ruta, clave, cuerpo) VALUES (%s,%s,%s)",
                  (ruta, clave, cuerpo))

    def recuperar_con_fallo():
        raise RuntimeError("Fallo temporal al recuperar")

    with pytest.raises(RuntimeError, match="Fallo temporal al recuperar"):
        almacen.ejecutar(ruta, clave, cuerpo, lambda: pytest.fail("No debe repetir la acción"),
                         recuperar_con_fallo)

    with base.conectar() as c:
        fila = c.execute("SELECT cuerpo, respuesta FROM idempotencia WHERE ruta=%s AND clave=%s",
                         (ruta, clave)).fetchone()
    assert fila == {"cuerpo": cuerpo, "respuesta": None}
    with pytest.raises(ErrorClaveReutilizada):
        almacen.ejecutar(ruta, clave, '{"recurso":"Norte-sala2"}',
                         lambda: pytest.fail("No debe repetir la acción"))

    respuesta = (201, {"id": "reserva-original"})
    assert almacen.ejecutar(ruta, clave, cuerpo,
                           lambda: pytest.fail("No debe repetir la acción"),
                           lambda: respuesta) == respuesta


def test_confirmaciones_concurrentes_comparten_calendario(base):
    recurso = "recurso-test-" + uuid4().hex
    inicio = datetime(2027, 1, 20, 18)
    def confirmar(numero):
        repo = RepositorioPostgreSQL(base)
        reserva = Reserva(
            "ana@example.com", recurso, (recurso,),
            Franja(inicio, inicio + timedelta(hours=1)),
            id=uuid4().hex[:12], creada_en=inicio - timedelta(days=1),
        )
        try:
            repo.confirmar([reserva])
            return 201
        except ValueError:
            return 409

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(confirmar, range(2))) == [201, 409]


def test_rechaza_id_repetido_como_memoria_y_sqlite(base):
    repo = RepositorioPostgreSQL(base)
    recurso = "recurso-test-" + uuid4().hex
    inicio = datetime(2027, 2, 20, 18)
    identificador = uuid4().hex[:12]
    def reserva(dia):
        franja = Franja(inicio + timedelta(days=dia),
                        inicio + timedelta(days=dia, hours=1))
        return Reserva("ana@example.com", recurso, (recurso,), franja,
                       id=identificador, creada_en=inicio)

    repo.confirmar([reserva(0)])
    with pytest.raises(ValueError, match="Identificador de reserva repetido"):
        repo.validar([reserva(1)])
    with pytest.raises(ValueError, match="Identificador de reserva repetido"):
        repo.confirmar([reserva(1)])


def test_contrato_reservar_cancelar_y_bloquear_igual_en_tres_repositorios(base, tmp_path):
    recurso = "Norte-recurso-" + uuid4().hex
    inicio = datetime(2027, 2, 20, 18)
    franja = Franja(inicio, inicio + timedelta(hours=1))
    reserva = Reserva("ana@example.com", recurso, (recurso,), franja,
                      id=uuid4().hex[:12], creada_en=inicio - timedelta(days=1))

    def ejecutar(repo):
        assert repo.disponible((recurso,), franja)
        repo.validar([reserva])
        repo.confirmar([reserva])
        assert repo.obtener(reserva.id).id == reserva.id
        assert not repo.disponible((recurso,), franja)
        assert [r.id for r in repo.listar_estudiante(reserva.estudiante)] == [reserva.id]
        cerrada = repo.cambiar_estado(reserva.id, "CANCELADA", inicio)
        assert cerrada.estado == "CANCELADA"
        assert repo.disponible((recurso,), franja)
        repo.bloquear([Bloqueo(recurso, franja, "mantenimiento")])
        assert not repo.disponible((recurso,), franja)
        return [(r.id, r.estado) for r in repo.historial(
            "Norte", inicio - timedelta(days=1), inicio + timedelta(days=1))]

    esperado = ejecutar(RepositorioMemoria())
    assert ejecutar(RepositorioSQLite(tmp_path / "reservas.db")) == esperado
    assert ejecutar(RepositorioPostgreSQL(base)) == esperado


def test_cambios_de_usuario_visibles_en_otra_instancia(base):
    primero = RegistroUsuariosPostgreSQL(base)
    segundo = RegistroUsuariosPostgreSQL(base)
    email = f"test-{uuid4().hex}@example.com"
    primero.agregar(Usuario(email, "clave123"))
    usuario = primero.obtener(email)
    usuario.rol, usuario.equipo = "capitan", "Cóndores"
    usuario.registrar_no_show(datetime(2027, 1, 2, 18))
    recuperado = segundo.obtener(email)
    assert (recuperado.rol, recuperado.equipo) == ("capitan", "Cóndores")
    assert recuperado.no_shows == [datetime(2027, 1, 2, 18)]

    def registrar(indice):
        registro = primero if indice == 0 else segundo
        registro.obtener(email).registrar_no_show(datetime(2027, 1, 3 + indice, 18))

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(registrar, range(2)))
    recuperado = segundo.obtener(email)
    assert len(recuperado.no_shows) == 3
    assert recuperado.suspendido_hasta is not None


def test_dos_apps_comparten_sesion_reserva_y_cobro(base, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", base.url)
    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("ADMIN_CLAVE", raising=False)
    primero, segundo = construir_servicio(), construir_servicio()
    for servicio in (primero, segundo):
        servicio.reloj.fijar(datetime(2026, 12, 6, 8))
    app1 = TestClient(crear_app(primero))
    app2 = TestClient(crear_app(segundo))
    email = f"test-{uuid4().hex}@example.com"
    assert app1.post("/v2/usuarios", json={"email": email, "clave": "clave123"}).status_code == 201
    sesion = app1.post("/v2/sesiones", json={"email": email, "clave": "clave123"})
    assert sesion.status_code == 200
    assert email in {u["email"] for u in segundo.usuarios.listar_publicos()}
    lista = app2.get("/v2/usuarios")
    assert lista.status_code == 200
    assert email in {u["email"] for u in lista.json()["usuarios"]}
    assert all(set(u) == {"email", "rol", "equipo"} for u in lista.json()["usuarios"])
    cabeceras = {"Authorization": sesion.json()["token"],
                 "Idempotency-Key": uuid4().hex}
    fecha = date(2027, 1, 1) + timedelta(days=uuid4().int % (365 * 30))
    cuerpo = {"recurso": "Norte-sala2", "fecha": fecha.isoformat(),
              "inicio": "18:00", "duracion_min": 60}
    creada = app1.post("/v2/reservas", json=cuerpo, headers=cabeceras)
    repetida = app2.post("/v2/reservas", json=cuerpo, headers=cabeceras)
    assert creada.status_code == repetida.status_code == 201
    assert creada.json() == repetida.json()
    assert len(segundo.repo.listar_estudiante(email)) == 1
    cambiada = app2.post("/v2/reservas", json={**cuerpo, "inicio": "19:00"}, headers=cabeceras)
    assert cambiada.status_code == 422

    # Simula una caída tras confirmar la reserva y antes de guardar la respuesta.
    with base.conectar() as c:
        c.execute("""UPDATE idempotencia SET respuesta=NULL WHERE ruta=%s AND clave=%s""",
                  ("/v2/reservas:" + cabeceras["Authorization"],
                   cabeceras["Idempotency-Key"]))
    assert app2.post("/v2/reservas", json=cuerpo, headers=cabeceras).json() == creada.json()
    assert len(segundo.repo.listar_estudiante(email)) == 1

    pago = {"idReserva": creada.json()["id"], "monto": "5.00"}
    cabeceras["Idempotency-Key"] = uuid4().hex
    total_antes = len(primero.pagos.pasarela.cargos)
    primero.pagos.pasarela.perder_proximas_respuestas = 1
    perdida = app1.post("/v2/pagos", json=pago, headers=cabeceras)
    recuperada = app2.post("/v2/pagos", json=pago, headers=cabeceras)
    assert perdida.status_code == 503
    assert recuperada.status_code == 200
    assert len(segundo.pagos.pasarela.cargos) == total_antes + 1
    assert app2.post("/v2/pagos", json={**pago, "monto": "7.00"},
                     headers=cabeceras).status_code == 422

    # La garantía de una cancha se cobró antes de que se perdiera la respuesta.
    # La segunda instancia reintenta la reserva sin volver a cobrarla.
    cancha = {**cuerpo, "recurso": "Norte-cancha2"}
    cabeceras["Idempotency-Key"] = uuid4().hex
    total_antes = len(primero.pagos.pasarela.cargos)
    primero.pagos.pasarela.perder_proximas_respuestas = 1
    perdida = app1.post("/v2/reservas", json=cancha, headers=cabeceras)
    diferente = app2.post("/v2/reservas", json={**cancha, "inicio": "19:00"},
                          headers=cabeceras)
    recuperada = app2.post("/v2/reservas", json=cancha, headers=cabeceras)
    assert diferente.status_code == 422
    assert perdida.status_code == 503
    assert recuperada.status_code == 201
    assert len(segundo.pagos.pasarela.cargos) == total_antes + 1
    assert app1.post("/v2/reservas", json=cancha, headers=cabeceras).json() == recuperada.json()


def test_recurrente_recupera_respuesta_no_guardada_entre_instancias(base, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", base.url)
    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("ADMIN_CLAVE", raising=False)
    primero, segundo = construir_servicio(), construir_servicio()
    for servicio in (primero, segundo):
        servicio.reloj.fijar(datetime(2026, 12, 6, 8))
    app1 = TestClient(crear_app(primero))
    app2 = TestClient(crear_app(segundo))
    sufijo = uuid4().hex[:8]
    email = f"cap-{sufijo}@example.com"
    admin_email = f"admin-{sufijo}@example.com"
    assert app1.post("/v2/usuarios", json={"email": email, "clave": "clave123"}).status_code == 201
    primero.usuarios.agregar(Usuario(admin_email, "clave123", "admin"))
    admin = app1.post(
        "/v2/sesiones", json={"email": admin_email, "clave": "clave123"}
    ).json()["token"]
    assert app1.post(
        "/v2/prioridades", json={"email": email, "equipo": "Cóndores"},
        headers={"Authorization": admin},
    ).status_code == 200
    token = app1.post(
        "/v2/sesiones", json={"email": email, "clave": "clave123"}
    ).json()["token"]
    cabeceras = {"Authorization": token, "Idempotency-Key": uuid4().hex}
    fecha = date(2027, 1, 4) + timedelta(days=7 * (uuid4().int % 500))
    cuerpo = {
        "recurso": "Norte-principal",
        "inicio": f"{fecha.isoformat()}T18:00:00",
        "fin": f"{fecha.isoformat()}T19:00:00",
        "semanas": 2,
    }
    creada = app1.post("/v2/reservas-recurrentes", json=cuerpo, headers=cabeceras)
    assert creada.status_code == 201 and len(creada.json()["reservas"]) == 2
    repetida = app2.post("/v2/reservas-recurrentes", json=cuerpo, headers=cabeceras)
    assert repetida.status_code == 201 and repetida.json() == creada.json()

    # Simula una caída tras confirmar la serie y antes de guardar la respuesta.
    with base.conectar() as c:
        c.execute("UPDATE idempotencia SET respuesta=NULL WHERE ruta=%s AND clave=%s",
                  ("/v2/reservas-recurrentes:" + token, cabeceras["Idempotency-Key"]))
    recuperada = app2.post("/v2/reservas-recurrentes", json=cuerpo, headers=cabeceras)
    assert recuperada.status_code == 201
    assert recuperada.json() == creada.json()
    assert len(segundo.repo.listar_estudiante(email)) == 2
    assert app1.post("/v2/reservas-recurrentes", json=cuerpo,
                     headers=cabeceras).json() == creada.json()

    assert app2.post("/v2/reservas-recurrentes", json={**cuerpo, "semanas": 3},
                     headers=cabeceras).status_code == 422
    otra = app2.post("/v2/reservas-recurrentes", json=cuerpo,
                     headers={**cabeceras, "Idempotency-Key": uuid4().hex})
    assert otra.status_code == 409
    assert len(segundo.repo.listar_estudiante(email)) == 2


def test_recurrente_misma_serie_en_bd_respuesta_y_aviso(base, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", base.url)
    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("ADMIN_CLAVE", raising=False)
    servicio = construir_servicio()
    servicio.reloj.fijar(datetime(2026, 12, 6, 8))
    app = TestClient(crear_app(servicio))
    sufijo = uuid4().hex[:8]
    email = f"cap-{sufijo}@example.com"
    admin_email = f"admin-{sufijo}@example.com"
    assert app.post("/v2/usuarios", json={"email": email, "clave": "clave123"}).status_code == 201
    servicio.usuarios.agregar(Usuario(admin_email, "clave123", "admin"))
    admin = app.post(
        "/v2/sesiones", json={"email": admin_email, "clave": "clave123"}
    ).json()["token"]
    assert app.post(
        "/v2/prioridades", json={"email": email, "equipo": "Cóndores"},
        headers={"Authorization": admin},
    ).status_code == 200
    token = app.post(
        "/v2/sesiones", json={"email": email, "clave": "clave123"}
    ).json()["token"]
    cabeceras = {"Authorization": token, "Idempotency-Key": uuid4().hex}
    fecha = date(2027, 1, 4) + timedelta(days=7 * (uuid4().int % 500))
    cuerpo = {
        "recurso": "Norte-principal",
        "inicio": f"{fecha.isoformat()}T18:00:00",
        "fin": f"{fecha.isoformat()}T19:00:00",
        "semanas": 2,
    }
    creada = app.post("/v2/reservas-recurrentes", json=cuerpo, headers=cabeceras)
    assert creada.status_code == 201

    with base.conectar() as c:
        filas = c.execute("SELECT DISTINCT serie FROM reservas WHERE estudiante=%s",
                          (email,)).fetchall()
    assert len(filas) == 1
    serie_bd = filas[0]["serie"]
    admin_reservas = app.get(
        "/v2/admin/reservas", headers={"Authorization": admin}
    ).json()["reservas"]
    assert {r["serie"] for r in admin_reservas if r["estudiante"] == email} == {serie_bd}

    def series_avisos():
        return [
            a["datos"]["texto"].split()[1]
            for a in servicio.avisos.pendientes
            if a["datos"].get("destinatario") == email
            and a["datos"].get("texto", "").startswith("Serie ")
        ]

    assert series_avisos() == [serie_bd]
    repetida = app.post("/v2/reservas-recurrentes", json=cuerpo, headers=cabeceras)
    assert repetida.status_code == 201 and repetida.json() == creada.json()
    with base.conectar() as c:
        c.execute("UPDATE idempotencia SET respuesta=NULL WHERE ruta=%s AND clave=%s",
                  ("/v2/reservas-recurrentes:" + token, cabeceras["Idempotency-Key"]))
    recuperada = app.post("/v2/reservas-recurrentes", json=cuerpo, headers=cabeceras)
    assert recuperada.status_code == 201 and recuperada.json() == creada.json()
    assert series_avisos() == [serie_bd]

    sin_clave = {**cuerpo, "inicio": f"{(fecha + timedelta(days=1)).isoformat()}T18:00:00",
                 "fin": f"{(fecha + timedelta(days=1)).isoformat()}T19:00:00"}
    assert app.post(
        "/v2/reservas-recurrentes", json=sin_clave, headers={"Authorization": token}
    ).status_code == 201
    with base.conectar() as c:
        series = {f["serie"] for f in c.execute(
            "SELECT DISTINCT serie FROM reservas WHERE estudiante=%s", (email,))}
    assert len(series) == 2
    assert sorted(series_avisos()) == sorted(series)


def test_selector_sin_login_comparte_sesion_entre_apps(base, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", base.url)
    monkeypatch.delenv("ENTORNO", raising=False)
    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("ADMIN_CLAVE", raising=False)
    primero = construir_servicio()
    segundo = construir_servicio()
    app1, app2 = TestClient(crear_app(primero)), TestClient(crear_app(segundo))
    email = f"test-{uuid4().hex}@example.com"
    assert app1.post(
        "/v2/usuarios", json={"email": email, "clave": "clave123"}
    ).status_code == 201
    seleccion = app2.post("/v2/sesiones/seleccion", json={"email": email})
    assert seleccion.status_code == 200
    token = seleccion.json()["token"]
    assert app1.get("/v2/reservas", headers={"Authorization": token}).json() == {"reservas": []}
    assert app1.get(
        "/v2/admin/reservas", headers={"Authorization": token}
    ).status_code == 403
    assert app2.post(
        "/v2/sesiones/seleccion", json={"email": "nadie@example.com"}
    ).status_code == 409


def test_prod_inicia_solo_con_administrador_sin_reservas(base, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", base.url)
    monkeypatch.setenv("ENTORNO", "prod")
    monkeypatch.setenv("ADMIN_EMAIL", "admin-demo@example.com")
    monkeypatch.setenv("ADMIN_CLAVE", "clave-ficticia")
    servicio = construir_servicio()
    app = TestClient(crear_app(servicio))
    assert app.get("/v2/usuarios").json() == {
        "usuarios": [{"email": "admin-demo@example.com", "rol": "admin", "equipo": None}]
    }
    with base.conectar() as c:
        assert c.execute("SELECT COUNT(*) AS total FROM reservas").fetchone()["total"] == 0
