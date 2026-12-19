import hashlib
import json
import os
from dataclasses import replace
from datetime import datetime
from decimal import InvalidOperation
from threading import local
from typing import Optional

from fastapi import Body, FastAPI, Header, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from adaptadores.api import fecha_hora, franja_del_cuerpo, presentar
from adaptadores.infraestructura import (
    AlmacenIdempotencia,
    ErrorClaveReutilizada,
    RespuestaPerdida,
)
from dominio.modelo import CanchaPrincipal, Dinero, Franja, Recurso


class _RepositorioConSerieIdempotente:
    """Marca la serie creada por una reserva recurrente con la Idempotency-Key.

    La serie se deriva de la ruta, el token y la clave, así que un reintento
    puede encontrar las reservas ya persistidas aunque la respuesta no se haya
    guardado en el almacén de idempotencia. Sin clave, la serie sigue siendo
    aleatoria como en el caso de uso.
    """

    def __init__(self, repo):
        self._repo = repo
        self._local = local()

    def __getattr__(self, nombre):
        return getattr(self._repo, nombre)

    def confirmar(self, reservas):
        serie = getattr(self._local, "serie", None)
        if serie and reservas and all(r.serie for r in reservas):
            # Se registra la serie aleatoria del caso de uso para que el aviso
            # al usuario use la misma serie determinista que queda guardada.
            self._local.original = reservas[0].serie
            reservas = [replace(r, serie=serie) for r in reservas]
        return self._repo.confirmar(reservas)


class _AvisosConSerieIdempotente:
    """Publica el aviso de una serie recurrente con la serie guardada en el repositorio."""

    def __init__(self, avisos, repo):
        self._avisos = avisos
        self._repo = repo

    def __getattr__(self, nombre):
        return getattr(self._avisos, nombre)

    def publicar(self, tipo, datos):
        local_serie = getattr(self._repo, "_local", None)
        serie = getattr(local_serie, "serie", None)
        original = getattr(local_serie, "original", None)
        if serie and original and tipo == "aviso":
            prefijo = f"Serie {original} confirmada:"
            if str(datos.get("texto", "")).startswith(prefijo):
                datos = {**datos, "texto": datos["texto"].replace(
                    f"Serie {original} ", f"Serie {serie} ", 1)}
        return self._avisos.publicar(tipo, datos)


def _serie_idempotente(ruta, authorization, idempotency_key):
    datos = f"{ruta}:{authorization}:{idempotency_key}"
    return hashlib.sha256(datos.encode()).hexdigest()[:8]


def crear_app(servicio, idempotencia=None):
    if idempotencia is None:
        idempotencia = getattr(servicio, "idempotencia", None) or AlmacenIdempotencia()
    repo = getattr(servicio, "repo", None)
    if repo is not None and not isinstance(repo, _RepositorioConSerieIdempotente):
        servicio.repo = _RepositorioConSerieIdempotente(repo)
    avisos = getattr(servicio, "avisos", None)
    if (avisos is not None and isinstance(getattr(servicio, "repo", None), _RepositorioConSerieIdempotente)
            and not isinstance(avisos, _AvisosConSerieIdempotente)):
        servicio.avisos = _AvisosConSerieIdempotente(avisos, servicio.repo)

    app = FastAPI(title="ReservaU")
    entorno = os.getenv("ENTORNO") or "local"
    sha = os.getenv("BUILD_SHA") or "desconocido"

    @app.get("/health")
    def health():
        return {"estado": "ok", "entorno": entorno, "sha": sha}

    @app.exception_handler(RequestValidationError)
    async def solicitud_invalida(request: Request, error: RequestValidationError):
        if request.method == "POST" and request.url.path in {
            "/v1/reservas", "/v2/reservas", "/v2/pagos",
        }:
            return JSONResponse(
                status_code=409,
                content={"error": "Solicitud inválida"},
            )
        return await request_validation_exception_handler(request, error)

    def _procesar_franjas_liberadas():
        cola = getattr(servicio, "franjas_liberadas", None)
        pendientes = len(getattr(cola, "pendientes", ()))
        for _ in range(pendientes):
            try:
                cola.procesar_uno(servicio.procesar_franja_liberada)
            except Exception:
                break

    def listar(version: str, authorization: Optional[str]):
        try:
            reservas = servicio.mis_reservas(authorization)
            return {"reservas": [presentar(r, version) for r in reservas]}
        except PermissionError as exc:
            return JSONResponse(
                status_code=403,
                content={"error": str(exc)},
            )

    @app.get("/v1/reservas")
    def listar_v1(authorization: Optional[str] = Header(default=None)):
        return listar("v1", authorization)

    @app.get("/v2/reservas")
    def listar_v2(authorization: Optional[str] = Header(default=None)):
        return listar("v2", authorization)

    def detalle(version: str, identificador: str, authorization: Optional[str]):
        try:
            reservas = servicio.mis_reservas(authorization)
            reserva = next((r for r in reservas if r.id == identificador), None)
            if reserva is None:
                return JSONResponse(
                    status_code=409,
                    content={"error": "Reserva propia no encontrada"},
                )
            return presentar(reserva, version)
        except PermissionError as exc:
            return JSONResponse(
                status_code=403,
                content={"error": str(exc)},
            )

    @app.get("/v1/reservas/{identificador}")
    def detalle_v1(
        identificador: str,
        authorization: Optional[str] = Header(default=None),
    ):
        return detalle("v1", identificador, authorization)

    @app.get("/v2/reservas/{identificador}")
    def detalle_v2(
        identificador: str,
        authorization: Optional[str] = Header(default=None),
    ):
        return detalle("v2", identificador, authorization)

    def crear_reserva(version, cuerpo, authorization, idempotency_key):
        try:
            servicio._usuario(authorization)
            ruta = f"/{version}/reservas"

            if version == "v2" and not idempotency_key:
                raise ValueError("v2 requiere Idempotency-Key")

            texto = json.dumps(cuerpo, sort_keys=True)
            identificador = None
            if idempotency_key:
                datos_clave = f"{ruta}:{authorization}:{idempotency_key}"
                identificador = hashlib.sha256(datos_clave.encode()).hexdigest()[:12]

            def accion():
                franja = franja_del_cuerpo(cuerpo, version)
                reserva = servicio.reservar(
                    authorization,
                    cuerpo["recurso"],
                    franja,
                    parte=cuerpo.get("parte"),
                    equipos=cuerpo.get("equipos", ()),
                    seleccion_en=fecha_hora(cuerpo["seleccion_en"])
                    if cuerpo.get("seleccion_en") else None,
                    id_reserva=identificador,
                )
                return 201, presentar(reserva, version)

            if idempotency_key:
                def recuperar():
                    reserva = servicio.repo.obtener(identificador)
                    if reserva is None:
                        return None
                    if (reserva.estudiante != servicio._usuario(authorization).email or
                            reserva.recurso != cuerpo["recurso"] or
                            reserva.franja != franja_del_cuerpo(cuerpo, version)):
                        return None
                    original = replace(reserva, estado="ACTIVA", cerrada_en=None)
                    return 201, presentar(original, version)

                estado, datos = idempotencia.ejecutar(
                    ruta + ":" + authorization,
                    idempotency_key,
                    texto,
                    accion,
                    recuperar,
                )
            else:
                estado, datos = accion()

            return JSONResponse(status_code=estado, content=datos)

        except ErrorClaveReutilizada as exc:
            return JSONResponse(status_code=422, content={"error": str(exc)})
        except RespuestaPerdida as exc:
            return JSONResponse(status_code=503, content={"error": str(exc)})
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"error": str(exc)})
        except (ValueError, KeyError, TypeError) as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})

    @app.post("/v1/reservas")
    def crear_v1(
        cuerpo: dict,
        authorization: Optional[str] = Header(default=None),
        idempotency_key: Optional[str] = Header(default=None),
    ):
        return crear_reserva("v1", cuerpo, authorization, idempotency_key)

    @app.post("/v2/reservas")
    def crear_v2(
        cuerpo: dict,
        authorization: Optional[str] = Header(default=None),
        idempotency_key: Optional[str] = Header(default=None),
    ):
        return crear_reserva("v2", cuerpo, authorization, idempotency_key)

    @app.post("/v2/reservas/{identificador}/cancelacion")
    def cancelar_v2(
        identificador: str,
        cuerpo: Optional[dict] = Body(default=None),
        authorization: Optional[str] = Header(default=None),
    ):
        try:
            reserva = servicio.cancelar(
                authorization,
                identificador,
                (cuerpo or {}).get("administrativo", False),
            )
            _procesar_franjas_liberadas()
            return presentar(reserva, "v2")
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"error": str(exc)})
        except (ValueError, KeyError, TypeError) as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})

    @app.post("/v2/pagos")
    def cobrar_v2(
        cuerpo: dict,
        authorization: Optional[str] = Header(default=None),
        idempotency_key: Optional[str] = Header(default=None),
    ):
        try:
            servicio._usuario(authorization)
            if not idempotency_key:
                raise ValueError("Idempotency-Key requerida")
            texto_cuerpo = json.dumps(cuerpo, sort_keys=True)
            return servicio.pagos.cobrar(
                cuerpo["idReserva"],
                Dinero(cuerpo["monto"]),
                idempotency_key,
                texto_cuerpo,
            )
        except ErrorClaveReutilizada as exc:
            return JSONResponse(status_code=422, content={"error": str(exc)})
        except RespuestaPerdida as exc:
            return JSONResponse(status_code=503, content={"error": str(exc)})
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"error": str(exc)})
        except (ValueError, KeyError, TypeError, InvalidOperation) as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})

    @app.post("/v2/usuarios")
    def registrar_usuario_v2(cuerpo: dict):
        try:
            if "rol" in cuerpo:
                raise ValueError("El rol no se elige en el registro público")
            datos = servicio.registrar(
                cuerpo["email"],
                cuerpo["clave"],
                "estudiante",
                cuerpo.get("equipo"),
            )
            return JSONResponse(status_code=201, content=datos)
        except (ValueError, KeyError, TypeError) as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})

    @app.post("/v2/sesiones")
    def iniciar_sesion_v2(cuerpo: dict):
        try:
            return servicio.iniciar_sesion(cuerpo["email"], cuerpo["clave"])
        except (ValueError, KeyError, TypeError) as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})

    @app.post("/v2/sesiones/seleccion")
    def seleccionar_usuario_v2(cuerpo: dict):
        """Acceso de demostración: el PSet selecciona un usuario sin contraseña."""
        try:
            return {"token": servicio.usuarios.seleccionar(cuerpo["email"])}
        except (ValueError, KeyError, TypeError) as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})

    @app.get("/v2/usuarios")
    def listar_usuarios_v2():
        return {"usuarios": servicio.usuarios.listar_publicos()}

    @app.get("/v2/espacios")
    def listar_espacios_v2(authorization: Optional[str] = Header(default=None)):
        try:
            servicio._usuario(authorization)
            nodos = []
            for nodo in servicio.nodos.values():
                es_recurso = isinstance(nodo, Recurso)
                nodos.append({
                    "id": nodo.id,
                    "nombre": nodo.nombre,
                    "sede": nodo.sede,
                    "reservable": es_recurso,
                    "tipo": nodo.tipo if es_recurso else "espacio",
                    "asociado_a": nodo.asociado_a if es_recurso else None,
                    "habilitado": nodo.habilitado if es_recurso else True,
                    "tiene_mitades": isinstance(nodo, CanchaPrincipal),
                    "horarios_permitidos": [
                        {
                            "inicio": h.inicio.strftime("%H:%M"),
                            "fin": h.fin.strftime("%H:%M"),
                        }
                        for h in (nodo.horarios_permitidos if es_recurso else ())
                    ],
                    "hijos": [hijo.id for hijo in nodo.hijos],
                })
            return {"nodos": nodos}
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"error": str(exc)})

    @app.get("/v2/disponibilidad")
    def disponibilidad_v2(
        nodo_id: str,
        inicio: str,
        fin: str,
        authorization: Optional[str] = Header(default=None),
    ):
        try:
            franja = Franja(fecha_hora(inicio), fecha_hora(fin))
            return {"recursos": servicio.buscar(authorization, nodo_id, franja)}
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"error": str(exc)})
        except (ValueError, KeyError, TypeError) as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})

    @app.post("/v2/lista-espera")
    def unirse_espera_v2(
        cuerpo: dict,
        authorization: Optional[str] = Header(default=None),
    ):
        try:
            tramo = Franja(
                fecha_hora(cuerpo["inicio"]),
                fecha_hora(cuerpo["fin"]),
            )
            posicion = servicio.unirse_espera(
                authorization, cuerpo["recurso"], tramo
            )
            return JSONResponse(status_code=201, content={"posicion": posicion})
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"error": str(exc)})
        except (ValueError, KeyError, TypeError) as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})

    @app.get("/v2/ofertas")
    def listar_ofertas_v2(authorization: Optional[str] = Header(default=None)):
        try:
            usuario = servicio._usuario(authorization)
            servicio.vencer_ofertas()
            with servicio.lista._lock:
                ofertas = [
                    {
                        "id": o.id,
                        "recurso": o.recurso,
                        "inicio": o.franja.inicio.isoformat(),
                        "fin": o.franja.fin.isoformat(),
                        "emitida_en": o.emitida_en.isoformat(),
                        "vence_en": o.vence_en.isoformat(),
                        "estado": o.estado,
                    }
                    for o in servicio.lista._ofertas.values()
                    if o.estudiante == usuario.email and o.estado == "ABIERTA"
                ]
            return {"ofertas": ofertas}
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"error": str(exc)})

    @app.post("/v2/ofertas/{identificador}/aceptar")
    def aceptar_oferta_v2(
        identificador: str,
        authorization: Optional[str] = Header(default=None),
        idempotency_key: Optional[str] = Header(default=None),
    ):
        try:
            servicio._usuario(authorization)
            ruta_clave = f"/v2/ofertas/aceptar:{authorization}"
            texto = json.dumps({"oferta_id": identificador}, sort_keys=True)
            id_fijo = None
            if idempotency_key:
                datos_clave = (
                    f"/v2/ofertas/{identificador}/aceptar:"
                    f"{authorization}:{idempotency_key}"
                )
                id_fijo = hashlib.sha256(datos_clave.encode()).hexdigest()[:12]

            def accion():
                oferta = servicio.lista.obtener_oferta(identificador)
                if not oferta:
                    raise ValueError("Oferta no encontrada")
                reserva = servicio.reservar(
                    authorization,
                    oferta.recurso,
                    oferta.franja,
                    oferta_id=identificador,
                    id_reserva=id_fijo,
                )
                return 201, presentar(reserva, "v2")

            if idempotency_key:
                def recuperar():
                    reserva = servicio.repo.obtener(id_fijo)
                    if reserva and reserva.estudiante == servicio._usuario(authorization).email:
                        original = replace(reserva, estado="ACTIVA", cerrada_en=None)
                        return 201, presentar(original, "v2")
                    return None

                estado, datos = idempotencia.ejecutar(
                    ruta_clave,
                    idempotency_key,
                    texto,
                    accion,
                    recuperar,
                )
            else:
                estado, datos = accion()
            return JSONResponse(status_code=estado, content=datos)
        except ErrorClaveReutilizada as exc:
            return JSONResponse(status_code=422, content={"error": str(exc)})
        except RespuestaPerdida as exc:
            return JSONResponse(status_code=503, content={"error": str(exc)})
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"error": str(exc)})
        except (ValueError, KeyError, TypeError) as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})

    @app.post("/v2/reservas-recurrentes")
    def crear_recurrente_v2(
        cuerpo: dict,
        authorization: Optional[str] = Header(default=None),
        idempotency_key: Optional[str] = Header(default=None),
    ):
        try:
            servicio._usuario(authorization)
            texto = json.dumps(cuerpo, sort_keys=True)
            ruta = "/v2/reservas-recurrentes"
            serie = (_serie_idempotente(ruta, authorization, idempotency_key)
                     if idempotency_key else None)

            def accion():
                franja = Franja(
                    fecha_hora(cuerpo["inicio"]),
                    fecha_hora(cuerpo["fin"]),
                )
                repo = servicio.repo
                if serie and isinstance(repo, _RepositorioConSerieIdempotente):
                    repo._local.serie = serie
                    repo._local.original = None
                try:
                    reservas = servicio.reservar_recurrente(
                        authorization,
                        cuerpo["recurso"],
                        franja,
                        cuerpo["semanas"],
                        cuerpo.get("equipos", ()),
                        cuerpo.get("notas", ""),
                    )
                finally:
                    if isinstance(repo, _RepositorioConSerieIdempotente):
                        repo._local.serie = None
                        repo._local.original = None
                if serie:
                    # Los objetos devueltos conservan la serie aleatoria; se alinean
                    # con la serie guardada antes de construir la respuesta.
                    reservas = tuple(replace(r, serie=serie) for r in reservas)
                return 201, {"reservas": [presentar(r, "v2") for r in reservas]}

            if idempotency_key:
                def recuperar():
                    email = servicio._usuario(authorization).email
                    reservas = sorted(
                        (r for r in servicio.repo.listar_estudiante(email) if r.serie == serie),
                        key=lambda r: r.franja.inicio,
                    )
                    if not reservas:
                        return None
                    originales = [replace(r, estado="ACTIVA", cerrada_en=None) for r in reservas]
                    return 201, {"reservas": [presentar(r, "v2") for r in originales]}

                estado, datos = idempotencia.ejecutar(
                    ruta + ":" + authorization,
                    idempotency_key,
                    texto,
                    accion,
                    recuperar,
                )
            else:
                estado, datos = accion()
            return JSONResponse(status_code=estado, content=datos)
        except ErrorClaveReutilizada as exc:
            return JSONResponse(status_code=422, content={"error": str(exc)})
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"error": str(exc)})
        except (ValueError, KeyError, TypeError) as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})

    @app.get("/v2/admin/reservas")
    def listar_reservas_admin_v2(
        sede: Optional[str] = None,
        inicio: Optional[str] = None,
        fin: Optional[str] = None,
        authorization: Optional[str] = Header(default=None),
    ):
        try:
            servicio._usuario(authorization, admin=True)
            sedes = (
                (sede,)
                if sede
                else tuple(sorted({r.sede for r in servicio.recursos.values()}))
            )
            dt_inicio = fecha_hora(inicio) if inicio else datetime(2000, 1, 1)
            dt_fin = fecha_hora(fin) if fin else datetime(2100, 1, 1)
            reservas = []
            for s in sedes:
                for r in servicio.repo.historial(s, dt_inicio, dt_fin):
                    datos = presentar(r, "v2")
                    datos.update({
                        "estudiante": r.estudiante,
                        "tipo": r.tipo,
                        "serie": r.serie,
                        "notas": r.notas,
                    })
                    reservas.append(datos)
            return {"reservas": reservas}
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"error": str(exc)})
        except (ValueError, KeyError, TypeError) as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})

    @app.post("/v2/bloqueos")
    def crear_bloqueo_v2(
        cuerpo: dict,
        authorization: Optional[str] = Header(default=None),
    ):
        try:
            franjas = [
                Franja(fecha_hora(x["inicio"]), fecha_hora(x["fin"]))
                for x in cuerpo["franjas"]
            ]
            recursos_ids = cuerpo.get("recursos") or (
                [cuerpo["recurso"]] if cuerpo.get("recurso") else []
            )
            anuladas = servicio.bloquear(
                authorization,
                recursos_ids,
                franjas,
                cuerpo["motivo"],
                cuerpo.get("equipo_montaje", ()),
            )
            return {"anuladas": [r.id for r in anuladas]}
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"error": str(exc)})
        except (ValueError, KeyError, TypeError) as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})

    @app.patch("/v2/recursos/{recurso_id}")
    def gestionar_recurso_v2(
        recurso_id: str,
        cuerpo: dict,
        authorization: Optional[str] = Header(default=None),
    ):
        try:
            horario = (
                Franja(
                    fecha_hora(cuerpo["horario"]["inicio"]),
                    fecha_hora(cuerpo["horario"]["fin"]),
                )
                if cuerpo.get("horario")
                else None
            )
            return servicio.gestionar_recurso(
                authorization,
                recurso_id,
                cuerpo.get("habilitado"),
                horario,
            )
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"error": str(exc)})
        except (ValueError, KeyError, TypeError) as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})

    @app.post("/v2/prioridades")
    def asignar_prioridad_v2(
        cuerpo: dict,
        authorization: Optional[str] = Header(default=None),
    ):
        try:
            return servicio.asignar_prioridad(
                authorization, cuerpo["email"], cuerpo["equipo"]
            )
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"error": str(exc)})
        except (ValueError, KeyError, TypeError) as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})

    @app.get("/v2/reportes/ocupacion")
    def reporte_ocupacion_v2(
        sede: str,
        inicio: str,
        fin: str,
        authorization: Optional[str] = Header(default=None),
    ):
        try:
            return servicio.reporte(
                authorization, sede, fecha_hora(inicio), fecha_hora(fin)
            )
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"error": str(exc)})
        except (ValueError, KeyError, TypeError) as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})

    @app.get("/v2/auditoria")
    def auditoria_v2(authorization: Optional[str] = Header(default=None)):
        try:
            servicio._usuario(authorization, admin=True)
            return {"acciones": list(servicio.registro_administrativo)}
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"error": str(exc)})

    return app
