import hashlib
import json
from datetime import datetime, timedelta
from threading import Lock

from dominio.modelo import Dinero, Franja
from adaptadores.infraestructura import ErrorClaveReutilizada, RespuestaPerdida


def fecha_hora(texto):
    return datetime.fromisoformat(texto)


def franja_del_cuerpo(cuerpo, version):
    fecha = cuerpo["fecha"]
    if version == "v1":
        hora = cuerpo["hora"]
        if type(hora) is not int or not 0 <= hora <= 23:
            raise ValueError("v1 requiere hora entera")
        inicio = datetime.fromisoformat(f"{fecha}T{hora:02}:00")
        duracion = 60
    else:
        inicio = datetime.fromisoformat(f"{fecha}T{cuerpo['inicio']}")
        duracion = cuerpo["duracion_min"]
    return Franja(inicio, inicio + timedelta(minutes=duracion))


def presentar(reserva, version):
    datos = {"id": reserva.id, "recurso": reserva.recurso, "estado": reserva.estado}
    if version == "v1":
        datos.update({"fecha": reserva.franja.inicio.date().isoformat(),
                      "hora": reserva.franja.inicio.hour})
        if reserva.franja.inicio.minute:
            datos["minuto"] = reserva.franja.inicio.minute
        duracion = int((reserva.franja.fin - reserva.franja.inicio).total_seconds() / 60)
        if duracion != 60:
            datos["duracion_min"] = duracion
    else:
        datos.update({"fecha": reserva.franja.inicio.date().isoformat(),
                      "inicio": reserva.franja.inicio.strftime("%H:%M"),
                      "duracion_min": int((reserva.franja.fin - reserva.franja.inicio).total_seconds() / 60)})
        if reserva.cerrada_en:
            datos["cerrada_en"] = reserva.cerrada_en.isoformat()
    return datos


class ApiInstancia:
    """Adaptador de entrada sin usuarios ni claves guardados en la instancia."""

    def __init__(self, nombre, servicio, idempotencia, reloj, notificador, cola_avisos,
                 cola_pagos, pagos):
        self.nombre = nombre
        self.servicio = servicio
        self.idempotencia = idempotencia
        self.reloj = reloj
        self.notificador = notificador
        self.cola_avisos = cola_avisos
        self.cola_pagos = cola_pagos
        self.pagos = pagos
        self.saludable = True

    def atender(self, metodo, ruta, cuerpo=None, cabeceras=None):
        if not self.saludable:
            return 503, {"error": "Instancia no saludable"}
        cuerpo, cabeceras = cuerpo or {}, cabeceras or {}
        token = cabeceras.get("Authorization")
        try:
            return self._despachar(metodo, ruta, cuerpo, cabeceras, token)
        except ErrorClaveReutilizada as exc:
            return 422, {"error": str(exc)}
        except RespuestaPerdida as exc:
            return 503, {"error": str(exc)}
        except PermissionError as exc:
            return 403, {"error": str(exc)}
        except (ValueError, KeyError, TypeError) as exc:
            return 409, {"error": str(exc)}

    def _despachar(self, metodo, ruta, cuerpo, cabeceras, token):
        s = self.servicio
        if ruta == "/sim/registro" and metodo == "POST":
            return 201, s.registrar(cuerpo["email"], cuerpo["clave"],
                                   cuerpo.get("rol", "estudiante"), cuerpo.get("equipo"))
        if ruta == "/sim/sesion" and metodo == "POST":
            return 200, s.iniciar_sesion(cuerpo["email"], cuerpo["clave"])
        if ruta.startswith("/sim/buscar/") and metodo == "POST":
            franja = Franja(fecha_hora(cuerpo["inicio"]), fecha_hora(cuerpo["fin"]))
            return 200, {"recursos": s.buscar(token, ruta.rsplit("/", 1)[-1], franja)}
        if ruta in ("/v1/reservas", "/v2/reservas") and metodo == "GET":
            version = ruta.split("/")[1]
            return 200, {"reservas": [presentar(reserva, version)
                                       for reserva in s.mis_reservas(token)]}
        if ruta in ("/v1/reservas", "/v2/reservas") and metodo == "POST":
            s._usuario(token)
            version = ruta.split("/")[1]
            clave = cabeceras.get("Idempotency-Key")
            if version == "v2" and not clave:
                raise ValueError("v2 requiere Idempotency-Key")
            texto = json.dumps(cuerpo, sort_keys=True)

            def accion():
                franja = franja_del_cuerpo(cuerpo, version)
                id_fijo = hashlib.sha256((ruta + ":" + token + ":" + clave).encode()).hexdigest()[:12] if clave else None
                reserva = s.reservar(token, cuerpo["recurso"], franja,
                                    parte=cuerpo.get("parte"), equipos=cuerpo.get("equipos", ()),
                                    seleccion_en=fecha_hora(cuerpo["seleccion_en"])
                                    if cuerpo.get("seleccion_en") else None,
                                    id_reserva=id_fijo)
                return 201, presentar(reserva, version)

            return self.idempotencia.ejecutar(ruta + ":" + token, clave, texto, accion) if clave else accion()
        if ruta.startswith(("/v1/reservas/", "/v2/reservas/")) and metodo == "GET":
            version = ruta.split("/")[1]
            identificador = ruta.rsplit("/", 1)[-1]
            reserva = next((r for r in s.mis_reservas(token) if r.id == identificador), None)
            if reserva is None:
                raise ValueError("Reserva propia no encontrada")
            return 200, presentar(reserva, version)
        if ruta == "/v2/pagos" and metodo == "POST":
            s._usuario(token)
            clave = cabeceras.get("Idempotency-Key")
            if not clave:
                raise ValueError("Idempotency-Key requerida")
            texto = json.dumps(cuerpo, sort_keys=True)
            respuesta = self.pagos.cobrar(cuerpo["idReserva"], Dinero(cuerpo["monto"]),
                                         clave, texto)
            return 200, respuesta
        if ruta.startswith("/v2/reservas/") and ruta.endswith("/cancelacion") and metodo == "POST":
            identificador = ruta.split("/")[3]
            return 200, presentar(s.cancelar(token, identificador,
                                             cuerpo.get("administrativo", False)), "v2")
        if ruta == "/sim/lista" and metodo == "POST":
            tramo = Franja(fecha_hora(cuerpo["inicio"]), fecha_hora(cuerpo["fin"]))
            return 201, {"posicion": s.unirse_espera(token, cuerpo["recurso"], tramo)}
        if ruta.startswith("/sim/ofertas/") and ruta.endswith("/aceptar") and metodo == "POST":
            identificador = ruta.split("/")[3]
            oferta = s.lista.obtener_oferta(identificador)
            if not oferta:
                raise ValueError("Oferta no encontrada")
            reserva = s.reservar(token, oferta.recurso, oferta.franja, oferta_id=identificador)
            return 201, presentar(reserva, "v2")
        if ruta == "/sim/ofertas/vencer" and metodo == "POST":
            nuevas = s.vencer_ofertas()
            return 200, {"nuevas": [{"id": o.id, "estudiante": o.estudiante} for o in nuevas]}
        if ruta == "/sim/ofertas/activas" and metodo == "POST":
            tramo = Franja(fecha_hora(cuerpo["inicio"]), fecha_hora(cuerpo["fin"]))
            oferta = s.lista.oferta_activa(cuerpo["recurso"], tramo)
            return 200, {"oferta": {"id": oferta.id, "estudiante": oferta.estudiante} if oferta else None}
        if ruta == "/sim/reloj" and metodo == "POST":
            return 200, {"ahora": self.reloj.avanzar(cuerpo["minutos"]).isoformat()}
        if ruta == "/sim/reloj/fijar" and metodo == "POST":
            self.reloj.fijar(fecha_hora(cuerpo["ahora"]))
            return 200, {"ahora": self.reloj.ahora().isoformat()}
        if ruta == "/sim/proveedor" and metodo == "POST":
            self.notificador.sur_disponible = cuerpo["sur_disponible"]
            return 200, {"sur_disponible": self.notificador.sur_disponible}
        if ruta == "/sim/avisos/procesar" and metodo == "POST":
            resultado = self.cola_avisos.procesar_uno(
                lambda tipo, datos: self.notificador.enviar(datos["sede"], datos["destinatario"],
                                                             datos["texto"]))
            return 200, {"resultado": resultado, "pendientes": len(self.cola_avisos.pendientes),
                         "muertos": len(self.cola_avisos.muertos)}
        if ruta == "/sim/espera/procesar" and metodo == "POST":
            def trabajador(tipo, datos):
                if cuerpo.get("simular_fallo"):
                    raise RuntimeError("Trabajador ListaEspera no disponible")
                s.procesar_franja_liberada(tipo, datos)

            resultado = s.franjas_liberadas.procesar_uno(trabajador)
            return 200, {"resultado": resultado,
                         "pendientes": len(s.franjas_liberadas.pendientes)}
        if ruta == "/sim/avisos/entregados" and metodo == "GET":
            return 200, {"avisos": [{"canal": x[0], "destinatario": x[1], "texto": x[2]}
                                    for x in self.notificador.entregados]}
        if ruta == "/sim/pagos/procesar" and metodo == "POST":
            resultado = self.cola_pagos.procesar_uno(
                lambda tipo, datos: self.pagos.aplicar_resultado(datos["idReserva"],
                                                                  datos["resultado"]))
            return 200, {"resultado": resultado, "pendientes": len(self.cola_pagos.pendientes)}
        if ruta == "/sim/pagos/estado" and metodo == "POST":
            garantia = self.pagos.garantias.get(cuerpo["idReserva"])
            return 200, {"estado": garantia.estado if garantia else "SIN_GARANTIA",
                         "cargos": len(self.pagos.pasarela.cargos)}
        if ruta == "/sim/pagos/repetir-resultado" and metodo == "POST":
            for _ in range(cuerpo["veces"]):
                self.cola_pagos.publicar("resultado", {"idReserva": cuerpo["idReserva"],
                                                       "resultado": cuerpo["resultado"]})
            return 200, {"encolados": cuerpo["veces"]}
        if ruta == "/sim/pagos/perder" and metodo == "POST":
            self.pagos.pasarela.perder_proximas_respuestas = cuerpo["veces"]
            return 200, {"veces": cuerpo["veces"]}
        if ruta == "/sim/bloqueos" and metodo == "POST":
            franjas = [Franja(fecha_hora(x["inicio"]), fecha_hora(x["fin"]))
                       for x in cuerpo["franjas"]]
            anuladas = s.bloquear(token, cuerpo.get("recursos", [cuerpo.get("recurso")]),
                                 franjas, cuerpo["motivo"], cuerpo.get("equipo_montaje", ()))
            return 200, {"anuladas": [r.id for r in anuladas]}
        if ruta == "/sim/recursos" and metodo == "POST":
            horario = Franja(fecha_hora(cuerpo["horario"]["inicio"]),
                             fecha_hora(cuerpo["horario"]["fin"])) if cuerpo.get("horario") else None
            return 200, s.gestionar_recurso(token, cuerpo["recurso"],
                                            cuerpo.get("habilitado"), horario)
        if ruta == "/sim/recurrentes" and metodo == "POST":
            tramo = Franja(fecha_hora(cuerpo["inicio"]), fecha_hora(cuerpo["fin"]))
            reservas = s.reservar_recurrente(token, cuerpo["recurso"], tramo,
                                             cuerpo["semanas"], cuerpo.get("equipos", ()),
                                             cuerpo.get("notas", ""))
            return 201, {"reservas": [r.id for r in reservas]}
        if ruta == "/sim/competencia" and metodo == "POST":
            tramo = Franja(fecha_hora(cuerpo["inicio"]), fecha_hora(cuerpo["fin"]))
            solicitudes = [(x["token"], cuerpo["recurso"], tramo) for x in cuerpo["solicitudes"]]
            resultados = s.reservar_en_competencia(solicitudes)
            return 200, {"resultados": [{"estado": codigo,
                                          "reserva": valor.id if codigo == 201 else valor}
                                         for codigo, valor in resultados]}
        if ruta == "/sim/prioridad" and metodo == "POST":
            return 200, s.asignar_prioridad(token, cuerpo["email"], cuerpo["equipo"])
        if ruta == "/sim/reporte" and metodo == "POST":
            return 200, s.reporte(token, cuerpo["sede"], fecha_hora(cuerpo["inicio"]),
                                  fecha_hora(cuerpo["fin"]))
        if ruta == "/sim/auditoria" and metodo == "GET":
            s._usuario(token, admin=True)
            return 200, {"acciones": tuple(s.registro_administrativo)}
        if ruta == "/sim/metricas" and metodo == "GET":
            return 200, {"lecturas_disponibilidad": s.repo.lecturas_disponibilidad,
                         "fallos_observer": len(s.fallos_observer),
                         "franjas_pendientes": len(s.franjas_liberadas.pendientes),
                         "avisos_pendientes": len(self.cola_avisos.pendientes),
                         "avisos_muertos": len(self.cola_avisos.muertos),
                         "pagos_pendientes": len(self.cola_pagos.pendientes),
                         "cargos": len(self.pagos.pasarela.cargos)}
        return 404, {"error": "Ruta inexistente"}


class Balanceador:
    def __init__(self, instancias):
        self.instancias = list(instancias)
        self._siguiente = 0
        self._lock = Lock()

    def enviar(self, metodo, ruta, cuerpo=None, cabeceras=None):
        if metodo == "POST" and ruta == "/sim/infra/caer":
            self.desactivar(cuerpo["instancia"])
            return "balanceador", 200, {"desactivada": cuerpo["instancia"]}
        with self._lock:
            elegida = None
            for _ in range(len(self.instancias)):
                instancia = self.instancias[self._siguiente % len(self.instancias)]
                self._siguiente += 1
                if instancia.saludable:
                    elegida = instancia
                    break
        if elegida:
            estado, respuesta = elegida.atender(metodo, ruta, cuerpo, cabeceras)
            return elegida.nombre, estado, respuesta
        return "balanceador", 503, {"error": "No hay instancias sanas"}

    def desactivar(self, nombre):
        next(i for i in self.instancias if i.nombre == nombre).saludable = False
