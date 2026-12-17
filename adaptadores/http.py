import hashlib
from decimal import InvalidOperation
import json
import os
from typing import Optional

from fastapi import Body, FastAPI, Header, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from adaptadores.api import fecha_hora, franja_del_cuerpo, presentar
from dominio.modelo import Dinero
from adaptadores.infraestructura import (
    AlmacenIdempotencia,
    ErrorClaveReutilizada,
    RespuestaPerdida,
)


def crear_app(servicio, idempotencia=None):
    if idempotencia is None:
        idempotencia = AlmacenIdempotencia()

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

            def accion():
                franja = franja_del_cuerpo(cuerpo, version)
                identificador = None
                if idempotency_key:
                    datos_clave = f"{ruta}:{authorization}:{idempotency_key}"
                    identificador = hashlib.sha256(
                        datos_clave.encode()
                    ).hexdigest()[:12]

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
                estado, datos = idempotencia.ejecutar(
                    ruta + ":" + authorization,
                    idempotency_key,
                    texto,
                    accion,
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

    return app