"""Adaptadores PostgreSQL. Las escrituras se serializan entre procesos en la base."""

import json
import secrets
from dataclasses import replace
from datetime import datetime

import psycopg
from psycopg.rows import dict_row

from adaptadores.infraestructura import ErrorClaveReutilizada, RespuestaPerdida
from dominio.modelo import CalendarioRecurso, Franja, Reserva, Usuario


class BasePostgreSQL:
    def __init__(self, url):
        self.url = url
        with self.conectar() as c:
            c.execute("""
                CREATE TABLE IF NOT EXISTS reservas (
                    id TEXT PRIMARY KEY, estudiante TEXT NOT NULL, recurso TEXT NOT NULL,
                    ocupados TEXT NOT NULL, inicio TEXT NOT NULL, fin TEXT NOT NULL,
                    tipo TEXT NOT NULL, estado TEXT NOT NULL, creada TEXT,
                    serie TEXT, notas TEXT NOT NULL, cerrada TEXT)
            """)
            c.execute("""
                CREATE TABLE IF NOT EXISTS bloqueos (
                    recurso TEXT NOT NULL, inicio TEXT NOT NULL, fin TEXT NOT NULL,
                    motivo TEXT NOT NULL, equipo_montaje TEXT NOT NULL)
            """)
            c.execute("CREATE INDEX IF NOT EXISTS idx_reservas_estudiante ON reservas(estudiante, inicio)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_reservas_recurso ON reservas(recurso, inicio)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_bloqueos_recurso ON bloqueos(recurso, inicio)")
            c.execute("""
                CREATE TABLE IF NOT EXISTS idempotencia (
                    ruta TEXT NOT NULL, clave TEXT NOT NULL, cuerpo TEXT NOT NULL,
                    respuesta TEXT, PRIMARY KEY (ruta, clave))
            """)
            c.execute("""
                CREATE TABLE IF NOT EXISTS cobros (
                    clave TEXT PRIMARY KEY, cuerpo TEXT NOT NULL, respuesta TEXT NOT NULL)
            """)
            c.execute("""
                CREATE TABLE IF NOT EXISTS usuarios (
                    email TEXT PRIMARY KEY, sal BYTEA NOT NULL, clave_hash BYTEA NOT NULL,
                    rol TEXT NOT NULL, equipo TEXT, no_shows TEXT NOT NULL DEFAULT '[]',
                    suspendido_hasta TEXT)
            """)
            c.execute("""
                CREATE TABLE IF NOT EXISTS sesiones (
                    token TEXT PRIMARY KEY, email TEXT NOT NULL REFERENCES usuarios(email))
            """)

    def conectar(self, autocommit=False):
        return psycopg.connect(self.url, row_factory=dict_row, autocommit=autocommit)


class RepositorioPostgreSQL:
    """Mismo contrato que memoria y SQLite, con bloqueo transaccional compartido."""

    def __init__(self, base):
        self.base = base
        self.lecturas_disponibilidad = 0

    @staticmethod
    def _bloquear_escrituras(c):
        c.execute("SELECT pg_advisory_xact_lock(20261216)")

    @staticmethod
    def _reserva(fila):
        return Reserva(
            fila["estudiante"], fila["recurso"], tuple(json.loads(fila["ocupados"])),
            Franja(datetime.fromisoformat(fila["inicio"]), datetime.fromisoformat(fila["fin"])),
            fila["tipo"], fila["id"], fila["estado"],
            datetime.fromisoformat(fila["creada"]) if fila["creada"] else None,
            fila["serie"], fila["notas"],
            datetime.fromisoformat(fila["cerrada"]) if fila["cerrada"] else None,
        )

    def _calendario(self, c, recurso):
        reservas = [self._reserva(fila) for fila in c.execute("SELECT * FROM reservas")
                    if recurso in json.loads(fila["ocupados"])]
        bloqueos = [Franja(datetime.fromisoformat(fila["inicio"]),
                           datetime.fromisoformat(fila["fin"]))
                    for fila in c.execute("SELECT inicio, fin FROM bloqueos WHERE recurso=%s", (recurso,))]
        return CalendarioRecurso(recurso, reservas, bloqueos)

    @staticmethod
    def _validar_ids(c, reservas):
        ids = [r.id for r in reservas]
        if len(ids) != len(set(ids)) or any(
            c.execute("SELECT 1 FROM reservas WHERE id=%s", (identificador,)).fetchone()
            for identificador in ids
        ):
            raise ValueError("Identificador de reserva repetido")

    def _validar(self, c, reservas, numerar=False):
        self._validar_ids(c, reservas)
        calendarios = {}
        for semana, reserva in enumerate(reservas, 1):
            for recurso in reserva.ocupados:
                calendario = calendarios.setdefault(recurso, self._calendario(c, recurso))
                try:
                    calendario.agregar(reserva)
                except ValueError as exc:
                    if numerar and len(reservas) > 1:
                        raise ValueError(f"Semana {semana}: {exc}") from exc
                    raise

    def validar(self, reservas):
        with self.base.conectar() as c:
            self._bloquear_escrituras(c)
            self._validar(c, reservas)

    def confirmar(self, reservas):
        with self.base.conectar() as c:
            self._bloquear_escrituras(c)
            self._validar(c, reservas, numerar=True)
            for r in reservas:
                c.execute("""INSERT INTO reservas VALUES
                    (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (r.id, r.estudiante, r.recurso, json.dumps(r.ocupados),
                     r.franja.inicio.isoformat(), r.franja.fin.isoformat(),
                     r.tipo, r.estado, r.creada_en.isoformat() if r.creada_en else None,
                     r.serie, r.notas,
                     r.cerrada_en.isoformat() if r.cerrada_en else None))
        return tuple(reservas)

    def disponible(self, recursos, franja):
        self.lecturas_disponibilidad += 1
        with self.base.conectar() as c:
            return all(self._calendario(c, recurso).disponible(franja) for recurso in recursos)

    def obtener(self, identificador):
        with self.base.conectar() as c:
            fila = c.execute("SELECT * FROM reservas WHERE id=%s", (identificador,)).fetchone()
            return self._reserva(fila) if fila else None

    def listar_estudiante(self, estudiante):
        with self.base.conectar() as c:
            return tuple(self._reserva(fila) for fila in c.execute(
                "SELECT * FROM reservas WHERE estudiante=%s ORDER BY inicio", (estudiante,)))

    def cambiar_estado(self, identificador, estado, instante):
        with self.base.conectar() as c:
            self._bloquear_escrituras(c)
            fila = c.execute("SELECT * FROM reservas WHERE id=%s", (identificador,)).fetchone()
            if fila is None or fila["estado"] != "ACTIVA":
                raise ValueError("La reserva no está activa")
            c.execute("UPDATE reservas SET estado=%s, cerrada=%s WHERE id=%s",
                      (estado, instante.isoformat(), identificador))
        return replace(self._reserva(fila), estado=estado, cerrada_en=instante)

    def bloquear(self, bloqueos):
        with self.base.conectar() as c:
            self._bloquear_escrituras(c)
            for b in bloqueos:
                c.execute("INSERT INTO bloqueos VALUES (%s,%s,%s,%s,%s)",
                          (b.recurso, b.franja.inicio.isoformat(), b.franja.fin.isoformat(),
                           b.motivo, json.dumps(b.equipo_montaje)))
            afectados = []
            for fila in c.execute("SELECT * FROM reservas WHERE estado='ACTIVA'"):
                reserva = self._reserva(fila)
                if any(b.recurso in reserva.ocupados and b.franja.se_solapa(reserva.franja)
                       for b in bloqueos):
                    instante = bloqueos[0].aplicado_en
                    c.execute("UPDATE reservas SET estado='ANULADA', cerrada=%s WHERE id=%s",
                              (instante.isoformat() if instante else None, reserva.id))
                    afectados.append(replace(reserva, estado="ANULADA", cerrada_en=instante))
        return tuple(afectados)

    def historial(self, sede, inicio, fin):
        with self.base.conectar() as c:
            return tuple(self._reserva(fila) for fila in c.execute(
                "SELECT * FROM reservas WHERE recurso LIKE %s AND inicio >= %s AND inicio < %s",
                (sede + '%', inicio.isoformat(), fin.isoformat())))


class AlmacenIdempotenciaPostgreSQL:
    def __init__(self, base):
        self.base = base

    def ejecutar(self, ruta, clave, cuerpo, accion, recuperar=None):
        # El bloqueo de sesión cubre la acción, que escribe en otra conexión.
        with self.base.conectar(autocommit=True) as c:
            c.execute("SELECT pg_advisory_lock(hashtext(%s), hashtext(%s))", (ruta, clave))
            try:
                c.execute("""INSERT INTO idempotencia(ruta, clave, cuerpo)
                             VALUES (%s,%s,%s) ON CONFLICT DO NOTHING""", (ruta, clave, cuerpo))
                fila = c.execute("SELECT cuerpo, respuesta FROM idempotencia WHERE ruta=%s AND clave=%s",
                                 (ruta, clave)).fetchone()
                if fila["cuerpo"] != cuerpo:
                    raise ErrorClaveReutilizada("La clave ya existe con otro cuerpo")
                if fila["respuesta"] is not None:
                    return tuple(json.loads(fila["respuesta"]))
                # Una recuperación fallida no demuestra que la operación anterior
                # no se confirmó; la clave pendiente debe conservarse.
                respuesta = recuperar() if recuperar else None
                if respuesta is None:
                    try:
                        respuesta = accion()
                    except RespuestaPerdida:
                        # El cobro pudo confirmarse antes de perder la respuesta.
                        raise
                    except (ValueError, PermissionError):
                        # Un rechazo de negocio sí permite reutilizar la clave.
                        c.execute("""DELETE FROM idempotencia WHERE ruta=%s AND clave=%s
                                     AND respuesta IS NULL""", (ruta, clave))
                        raise
                c.execute("""UPDATE idempotencia SET respuesta=%s
                             WHERE ruta=%s AND clave=%s""",
                          (json.dumps(respuesta), ruta, clave))
                return respuesta
            finally:
                c.execute("SELECT pg_advisory_unlock(hashtext(%s), hashtext(%s))", (ruta, clave))


class PasarelaPostgreSQL:
    """Cobro simulado persistente: la clave evita repetir el cargo en otra instancia."""

    def __init__(self, base):
        self.base = base
        self.perder_proximas_respuestas = 0

    @property
    def cargos(self):
        with self.base.conectar() as c:
            return [json.loads(fila["respuesta"]) for fila in c.execute("SELECT respuesta FROM cobros")]

    def cobrar(self, id_reserva, monto, clave, cuerpo):
        respuesta = {"idReserva": id_reserva, "monto": str(monto.usd), "estado": "COBRADA"}
        with self.base.conectar() as c:
            c.execute("INSERT INTO cobros VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                      (clave, cuerpo, json.dumps(respuesta)))
            fila = c.execute("SELECT cuerpo, respuesta FROM cobros WHERE clave=%s", (clave,)).fetchone()
            if fila["cuerpo"] != cuerpo:
                raise ErrorClaveReutilizada("Idempotency-Key reutilizada con otro cuerpo")
            respuesta = json.loads(fila["respuesta"])
        if self.perder_proximas_respuestas:
            self.perder_proximas_respuestas -= 1
            raise RespuestaPerdida("La pasarela cobró, pero se perdió la respuesta")
        return respuesta


class UsuarioPostgreSQL(Usuario):
    """Conserva en PostgreSQL los cambios hechos por los casos de uso existentes."""

    def __setattr__(self, nombre, valor):
        super().__setattr__(nombre, valor)
        if nombre in ("rol", "equipo") and "_base" in self.__dict__:
            with self._base.conectar() as c:
                c.execute(f"UPDATE usuarios SET {nombre}=%s WHERE email=%s",
                          (valor, self.email))

    def registrar_no_show(self, ahora):
        with self._base.conectar() as c:
            fila = c.execute("""SELECT no_shows, suspendido_hasta FROM usuarios
                              WHERE email=%s FOR UPDATE""", (self.email,)).fetchone()
            self.no_shows = [datetime.fromisoformat(x) for x in json.loads(fila["no_shows"])]
            self.suspendido_hasta = (datetime.fromisoformat(fila["suspendido_hasta"])
                                       if fila["suspendido_hasta"] else None)
            resultado = super().registrar_no_show(ahora)
            c.execute("""UPDATE usuarios SET no_shows=%s, suspendido_hasta=%s
                         WHERE email=%s""",
                      (json.dumps([x.isoformat() for x in self.no_shows]),
                       self.suspendido_hasta.isoformat() if self.suspendido_hasta else None,
                       self.email))
        return resultado


class RegistroUsuariosPostgreSQL:
    def __init__(self, base):
        self.base = base

    def _usuario(self, fila):
        if fila is None:
            return None
        usuario = UsuarioPostgreSQL(fila["email"], "temporal", fila["rol"], fila["equipo"])
        usuario._sal, usuario._hash = bytes(fila["sal"]), bytes(fila["clave_hash"])
        usuario.no_shows = [datetime.fromisoformat(x) for x in json.loads(fila["no_shows"])]
        usuario.suspendido_hasta = (datetime.fromisoformat(fila["suspendido_hasta"])
                                   if fila["suspendido_hasta"] else None)
        usuario._base = self.base
        return usuario

    def agregar(self, usuario):
        try:
            with self.base.conectar() as c:
                c.execute("""INSERT INTO usuarios(email,sal,clave_hash,rol,equipo)
                             VALUES (%s,%s,%s,%s,%s)""",
                          (usuario.email, usuario._sal, usuario._hash, usuario.rol, usuario.equipo))
        except psycopg.errors.UniqueViolation as exc:
            raise ValueError("El correo ya está registrado") from exc

    def listar_publicos(self):
        with self.base.conectar() as c:
            return tuple(c.execute(
                "SELECT email, rol, equipo FROM usuarios ORDER BY email").fetchall())

    def obtener(self, email):
        with self.base.conectar() as c:
            fila = c.execute("SELECT * FROM usuarios WHERE email=%s", (email,)).fetchone()
            return self._usuario(fila)

    def iniciar(self, email, clave):
        usuario = self.obtener(email)
        if usuario is None or not usuario.verificar(clave):
            raise ValueError("Credenciales inválidas")
        token = secrets.token_urlsafe(32)
        with self.base.conectar() as c:
            c.execute("INSERT INTO sesiones VALUES (%s,%s)", (token, email))
        return token

    def seleccionar(self, email):
        with self.base.conectar() as c:
            if c.execute("SELECT 1 FROM usuarios WHERE email=%s", (email,)).fetchone() is None:
                raise ValueError("Usuario no encontrado")
            token = secrets.token_urlsafe(32)
            c.execute("INSERT INTO sesiones VALUES (%s,%s)", (token, email))
        return token

    def desde_token(self, token):
        with self.base.conectar() as c:
            fila = c.execute("""SELECT u.* FROM usuarios u JOIN sesiones s ON s.email=u.email
                              WHERE s.token=%s""", (token,)).fetchone()
            return self._usuario(fila)
