import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from threading import RLock

from dominio.modelo import CalendarioRecurso, Franja, Reserva


class RepositorioMemoria:
    def __init__(self):
        self._reservas = {}
        self._bloqueos = []
        self._lock = RLock()
        self.lecturas_disponibilidad = 0

    def _calendario(self, recurso):
        reservas = [r for r in self._reservas.values() if recurso in r.ocupados]
        bloqueos = [b.franja for b in self._bloqueos if b.recurso == recurso]
        return CalendarioRecurso(recurso, reservas, bloqueos)

    def confirmar(self, reservas):
        with self._lock:
            ids = [reserva.id for reserva in reservas]
            if len(ids) != len(set(ids)) or any(identificador in self._reservas for identificador in ids):
                raise ValueError("Identificador de reserva repetido")
            calendarios = {}
            for semana, reserva in enumerate(reservas, 1):
                for recurso in reserva.ocupados:
                    calendario = calendarios.setdefault(recurso, self._calendario(recurso))
                    try:
                        calendario.agregar(reserva)
                    except ValueError as exc:
                        if len(reservas) > 1:
                            raise ValueError(f"Semana {semana}: {exc}") from exc
                        raise
            for reserva in reservas:
                self._reservas[reserva.id] = reserva
        return tuple(reservas)

    def validar(self, reservas):
        with self._lock:
            ids = [reserva.id for reserva in reservas]
            if len(ids) != len(set(ids)) or any(identificador in self._reservas for identificador in ids):
                raise ValueError("Identificador de reserva repetido")
            calendarios = {}
            for reserva in reservas:
                for recurso in reserva.ocupados:
                    calendarios.setdefault(recurso, self._calendario(recurso)).agregar(reserva)

    def disponible(self, recursos, franja):
        with self._lock:
            self.lecturas_disponibilidad += 1
            return all(self._calendario(r).disponible(franja) for r in recursos)

    def obtener(self, identificador):
        with self._lock:
            return self._reservas.get(identificador)

    def listar_estudiante(self, estudiante):
        with self._lock:
            return tuple(r for r in self._reservas.values() if r.estudiante == estudiante)

    def cambiar_estado(self, identificador, estado, instante):
        with self._lock:
            reserva = self._reservas.get(identificador)
            if reserva is None or reserva.estado != "ACTIVA":
                raise ValueError("La reserva no está activa")
            nueva = replace(reserva, estado=estado, cerrada_en=instante)
            self._reservas[identificador] = nueva
            return nueva

    def bloquear(self, bloqueos):
        with self._lock:
            self._bloqueos.extend(bloqueos)
            afectados = []
            for reserva in list(self._reservas.values()):
                if reserva.estado == "ACTIVA" and any(
                    b.recurso in reserva.ocupados and b.franja.se_solapa(reserva.franja)
                    for b in bloqueos):
                    nueva = replace(reserva, estado="ANULADA", cerrada_en=bloqueos[0].aplicado_en)
                    self._reservas[reserva.id] = nueva
                    afectados.append(nueva)
            return tuple(afectados)

    def historial(self, sede, inicio, fin):
        with self._lock:
            return tuple(r for r in self._reservas.values()
                         if r.recurso.startswith(sede) and inicio <= r.franja.inicio < fin)


class RepositorioSQLite:
    """BEGIN IMMEDIATE serializa confirmaciones de varias instancias sobre el mismo archivo."""

    def __init__(self, ruta):
        self.ruta = str(Path(ruta))
        self.lecturas_disponibilidad = 0
        with closing(self._conexion()) as c, c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS reservas (
                    id TEXT PRIMARY KEY, estudiante TEXT, recurso TEXT, ocupados TEXT,
                    inicio TEXT, fin TEXT, tipo TEXT, estado TEXT, creada TEXT, serie TEXT,
                    notas TEXT, cerrada TEXT);
                CREATE TABLE IF NOT EXISTS bloqueos (
                    recurso TEXT, inicio TEXT, fin TEXT, motivo TEXT, equipo_montaje TEXT);
                CREATE INDEX IF NOT EXISTS idx_recurso_fecha ON reservas(recurso, inicio);
                CREATE INDEX IF NOT EXISTS idx_estudiante_fecha ON reservas(estudiante, inicio);
                CREATE INDEX IF NOT EXISTS idx_bloqueo_recurso ON bloqueos(recurso, inicio);
            """)

    def _conexion(self):
        c = sqlite3.connect(self.ruta, timeout=20)
        c.row_factory = sqlite3.Row
        return c

    @staticmethod
    def _reserva(fila):
        return Reserva(fila["estudiante"], fila["recurso"], tuple(json.loads(fila["ocupados"])),
                       Franja(datetime.fromisoformat(fila["inicio"]), datetime.fromisoformat(fila["fin"])),
                       fila["tipo"], fila["id"], fila["estado"],
                       datetime.fromisoformat(fila["creada"]) if fila["creada"] else None,
                       fila["serie"], fila["notas"],
                       datetime.fromisoformat(fila["cerrada"]) if fila["cerrada"] else None)

    def _calendario(self, c, recurso):
        reservas = [self._reserva(row) for row in c.execute("SELECT * FROM reservas")
                    if recurso in json.loads(row["ocupados"])]
        bloqueos = [Franja(datetime.fromisoformat(row["inicio"]), datetime.fromisoformat(row["fin"]))
                    for row in c.execute("SELECT inicio, fin FROM bloqueos WHERE recurso=?", (recurso,))]
        return CalendarioRecurso(recurso, reservas, bloqueos)

    @staticmethod
    def _validar_ids(c, reservas):
        ids = [reserva.id for reserva in reservas]
        if len(ids) != len(set(ids)) or any(
            c.execute("SELECT 1 FROM reservas WHERE id=?", (identificador,)).fetchone()
            for identificador in ids
        ):
            raise ValueError("Identificador de reserva repetido")

    def confirmar(self, reservas):
        c = self._conexion()
        try:
            c.execute("BEGIN IMMEDIATE")
            self._validar_ids(c, reservas)
            calendarios = {}
            for semana, reserva in enumerate(reservas, 1):
                for recurso in reserva.ocupados:
                    calendario = calendarios.setdefault(recurso, self._calendario(c, recurso))
                    try:
                        calendario.agregar(reserva)
                    except ValueError as exc:
                        if len(reservas) > 1:
                            raise ValueError(f"Semana {semana}: {exc}") from exc
                        raise
            for r in reservas:
                c.execute("INSERT INTO reservas VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                          (r.id, r.estudiante, r.recurso, json.dumps(r.ocupados),
                           r.franja.inicio.isoformat(), r.franja.fin.isoformat(),
                           r.tipo, r.estado, r.creada_en.isoformat() if r.creada_en else None,
                           r.serie, r.notas,
                           r.cerrada_en.isoformat() if r.cerrada_en else None))
            c.commit()
            return tuple(reservas)
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def validar(self, reservas):
        c = self._conexion()
        try:
            c.execute("BEGIN IMMEDIATE")
            self._validar_ids(c, reservas)
            calendarios = {}
            for reserva in reservas:
                for recurso in reserva.ocupados:
                    calendarios.setdefault(recurso, self._calendario(c, recurso)).agregar(reserva)
        finally:
            c.rollback()
            c.close()

    def disponible(self, recursos, franja):
        self.lecturas_disponibilidad += 1
        with closing(self._conexion()) as c, c:
            return all(self._calendario(c, recurso).disponible(franja) for recurso in recursos)

    def obtener(self, identificador):
        with closing(self._conexion()) as c, c:
            fila = c.execute("SELECT * FROM reservas WHERE id=?", (identificador,)).fetchone()
            return self._reserva(fila) if fila else None

    def listar_estudiante(self, estudiante):
        with closing(self._conexion()) as c, c:
            return tuple(self._reserva(row) for row in c.execute(
                "SELECT * FROM reservas WHERE estudiante=? ORDER BY inicio", (estudiante,)))

    def cambiar_estado(self, identificador, estado, instante):
        c = self._conexion()
        try:
            c.execute("BEGIN IMMEDIATE")
            fila = c.execute("SELECT * FROM reservas WHERE id=?", (identificador,)).fetchone()
            if fila is None or fila["estado"] != "ACTIVA":
                raise ValueError("La reserva no está activa")
            c.execute("UPDATE reservas SET estado=?, cerrada=? WHERE id=?",
                      (estado, instante.isoformat(), identificador))
            c.commit()
            return replace(self._reserva(fila), estado=estado, cerrada_en=instante)
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def bloquear(self, bloqueos):
        c = self._conexion()
        try:
            c.execute("BEGIN IMMEDIATE")
            for b in bloqueos:
                c.execute("INSERT INTO bloqueos VALUES (?,?,?,?,?)",
                          (b.recurso, b.franja.inicio.isoformat(), b.franja.fin.isoformat(),
                           b.motivo, json.dumps(b.equipo_montaje)))
            afectados = []
            for fila in c.execute("SELECT * FROM reservas WHERE estado='ACTIVA'"):
                reserva = self._reserva(fila)
                if any(b.recurso in reserva.ocupados and b.franja.se_solapa(reserva.franja)
                       for b in bloqueos):
                    instante = bloqueos[0].aplicado_en
                    c.execute("UPDATE reservas SET estado='ANULADA', cerrada=? WHERE id=?",
                              (instante.isoformat() if instante else None, reserva.id))
                    afectados.append(replace(reserva, estado="ANULADA", cerrada_en=instante))
            c.commit()
            return tuple(afectados)
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def historial(self, sede, inicio, fin):
        with closing(self._conexion()) as c, c:
            return tuple(self._reserva(row) for row in c.execute(
                "SELECT * FROM reservas WHERE recurso LIKE ? AND inicio>=? AND inicio<?",
                (sede + '%', inicio.isoformat(), fin.isoformat())))
