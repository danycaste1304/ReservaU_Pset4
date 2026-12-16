from datetime import datetime, timedelta
from uuid import uuid4

from dominio.modelo import (
    Bloqueo, CalendarioRecurso, CanchaPrincipal, ConfiguracionReglas, FabricaReservas,
    Franja, GARANTIA_CANCHA, ListaEspera, Recurso, ReservaRecurrenteBuilder,
    Usuario, politica_cancelacion,
)


class ServicioReservaU:
    """La Facade de PSet 2 se separa aquí en casos de uso y puertos."""

    def __init__(self, repositorio, usuarios, reloj, cache, lista_espera,
                 cola_franjas, cola_avisos, cola_pagos, pagos, raiz):
        self.repo = repositorio
        self.usuarios = usuarios
        self.reloj = reloj
        self.cache = cache
        self.lista = lista_espera
        self.franjas_liberadas = cola_franjas
        self.avisos = cola_avisos
        self.resultados_pago = cola_pagos
        self.pagos = pagos
        self.registro_administrativo = []
        self.fallos_observer = []
        self.raiz = raiz
        self.recursos = {}
        self.nodos = {}
        self._indexar(raiz)

    def _indexar(self, nodo):
        self.nodos[nodo.id] = nodo
        if isinstance(nodo, Recurso):
            self.recursos[nodo.id] = nodo
        for hijo in nodo.hijos:
            self._indexar(hijo)

    def _usuario(self, token, admin=False):
        usuario = self.usuarios.desde_token(token)
        if not usuario or (admin and usuario.rol != "admin"):
            raise PermissionError("Se requiere una sesión autorizada")
        return usuario

    def _registrar_administracion(self, usuario, accion, detalle):
        self.registro_administrativo.append({"fechaHora": self.reloj.ahora().isoformat(),
                                             "administrador": usuario.email,
                                             "accion": accion, "detalle": detalle})

    def registrar(self, email, clave, rol="estudiante", equipo=None):
        if "@" not in email or len(clave) < 4:
            raise ValueError("Correo o contraseña inválidos")
        if rol != "estudiante":
            raise PermissionError("El registro público solo crea estudiantes")
        usuario = Usuario(email, clave, rol, equipo)
        self.usuarios.agregar(usuario)
        return {"email": email, "rol": rol}

    def iniciar_sesion(self, email, clave):
        return {"token": self.usuarios.iniciar(email, clave)}

    def buscar(self, token, nodo_id, franja):
        self._usuario(token)
        nodo = self.nodos[nodo_id]

        def disponible(ids, tramo):
            clave = (ids[0], tramo.inicio.isoformat(), tramo.fin.isoformat())
            return self.cache.consultar(clave, lambda: self.repo.disponible(ids, tramo))

        return [r.id for r in nodo.buscar_disponibles(franja, disponible)]

    def _validar(self, usuario, recurso, franja, seleccion_en=None, parte=None):
        ahora = self.reloj.ahora()
        if not usuario.puede_reservar(ahora):
            raise ValueError("Estudiante suspendido")
        if not recurso.habilitado:
            raise ValueError("Recurso deshabilitado")
        if seleccion_en and ahora - seleccion_en > timedelta(minutes=15):
            raise ValueError("La selección superó 15 minutos")
        apertura, cierre = (6, 22) if recurso.sede == "Norte" else (7, 23)
        if (franja.inicio.hour < apertura or franja.fin.hour > cierre or
                (franja.fin.hour == cierre and franja.fin.minute > 0)):
            raise ValueError("Fuera del horario de la sede")
        minutos = int((franja.fin - franja.inicio).total_seconds() / 60)
        if recurso.tipo in ("cancha", "media_cancha"):
            if franja.inicio.minute != 0 or minutos % 60 or minutos == 0:
                raise ValueError("La cancha requiere inicio en punto y horas completas")
        elif recurso.tipo == "sala":
            if franja.inicio.minute not in (0, 30) or minutos not in (30, 60, 90):
                raise ValueError("La sala requiere inicio en punto/media hora y 30, 60 o 90 minutos")
        if parte and not isinstance(recurso, CanchaPrincipal):
            raise ValueError("Solo la cancha principal tiene mitades")
        if recurso.horarios_permitidos and not any(
            h.inicio.time() <= franja.inicio.time() and franja.fin.time() <= h.fin.time()
            for h in recurso.horarios_permitidos):
            raise ValueError("La franja no pertenece al horario configurado del recurso")

    def _cerrar_oferta_al_ocupar(self, recurso, franja, aceptada=None):
        oferta = self.lista.cerrar_por_ocupacion(recurso, franja)
        if oferta and oferta.id != aceptada:
            self.avisos.publicar("aviso", {"sede": self.recursos[recurso].sede,
                                           "destinatario": oferta.estudiante,
                                           "texto": "La franja ya no está disponible"})

    def _encolar_franja_liberada(self, recurso, franja):
        self.franjas_liberadas.publicar("franja_liberada", {"recurso": recurso,
                                                            "franja": franja})

    def _avisar(self, evento, recurso, franja, aceptada=None):
        calendario = CalendarioRecurso(recurso)
        # ListaEspera escucha los cambios del calendario. La oferta se crea
        # después mediante un trabajador para poder reintentar en otro servidor.
        calendario.suscribir(evento, self.cache.invalidar)
        if evento == "ocupada":
            calendario.suscribir(evento, lambda r, f: self._cerrar_oferta_al_ocupar(r, f, aceptada))
        else:
            calendario.suscribir(evento, self._encolar_franja_liberada)
        try:
            calendario.avisar(evento, franja)
        except Exception as exc:
            # El cambio ya se confirmó: un observador fallido no cambia la respuesta.
            self.fallos_observer.append(str(exc))

    def procesar_franja_liberada(self, tipo, datos):
        if tipo != "franja_liberada":
            raise ValueError("Evento de franja desconocido")
        self._ofrecer_al_liberar(datos["recurso"], datos["franja"])

    def _ofrecer_al_liberar(self, recurso, franja):
        objeto = self.recursos.get(recurso)
        ids = objeto.ids_ocupacion() if objeto else (recurso,)
        if not self.repo.disponible(ids, franja) or self.lista.oferta_activa(recurso, franja):
            return
        oferta = self.lista.ofrecer_siguiente(
            recurso, franja, self.reloj.ahora(),
            lambda email: bool(self.usuarios.obtener(email) and
                               self.usuarios.obtener(email).puede_reservar(self.reloj.ahora())))
        if oferta:
            self.avisos.publicar("aviso", {"sede": objeto.sede, "destinatario": oferta.estudiante,
                                           "texto": f"Oferta {oferta.id}: vence en 15 minutos"})

    def _emitir_ocupacion(self, reserva, aceptada=None):
        candidatos = {reserva.recurso, *reserva.ocupados}
        for recurso in list(self.recursos.values()):
            if isinstance(recurso, CanchaPrincipal) and set(recurso.ids_ocupacion()) & candidatos:
                candidatos.add(recurso.id)
        for recurso in candidatos:
            self._avisar("ocupada", recurso, reserva.franja, aceptada)

    def _emitir_liberacion(self, reserva):
        # Los eventos salen solo después del commit del repositorio.
        candidatos = {reserva.recurso, *reserva.ocupados}
        for recurso in list(self.recursos.values()):
            if isinstance(recurso, CanchaPrincipal) and set(recurso.ids_ocupacion()) & candidatos:
                candidatos.add(recurso.id)
        for recurso in candidatos:
            self._avisar("liberada", recurso, reserva.franja)

    def reservar(self, token, recurso_id, franja, parte=None, equipos=(),
                seleccion_en=None, oferta_id=None, serie=None, id_reserva=None):
        usuario = self._usuario(token)
        recurso = self.recursos[recurso_id]
        if not oferta_id:
            self._validar(usuario, recurso, franja, seleccion_en, parte)
        ocupados = list(recurso.ids_ocupacion(parte))
        for equipo_id in equipos:
            equipo = self.recursos[equipo_id]
            if equipo.tipo != "equipo" or not equipo.habilitado:
                raise ValueError("Equipo no reservable")
            if equipo.asociado_a and equipo.asociado_a != recurso_id:
                raise ValueError("El equipo pertenece a otra sala")
            ocupados.extend(equipo.ids_ocupacion())
        reserva = FabricaReservas.crear(usuario, recurso, ocupados, franja,
                                       self.reloj.ahora(), id_reserva, serie)
        requiere_garantia = recurso.tipo in ("cancha", "media_cancha") and reserva.tipo == "regular"

        def confirmar():
            # La caché nunca decide una confirmación. El repositorio consulta el agregado.
            self.repo.validar([reserva])
            if requiere_garantia:
                cuerpo = f"{reserva.id}:5.00"
                # Un reintento reutiliza la misma clave; si la red falla, la reserva no se confirma.
                self.pagos.cobrar(reserva.id, GARANTIA_CANCHA, f"reserva:{reserva.id}", cuerpo)
            try:
                self.repo.confirmar([reserva])
            except Exception:
                if requiere_garantia:
                    self.resultados_pago.publicar("resultado", {"idReserva": reserva.id,
                                                                 "resultado": "ANULADA"})
                raise

        if oferta_id:
            try:
                self.lista.aceptar_con_confirmacion(
                    oferta_id, usuario.email, recurso_id, franja, self.reloj.ahora(),
                    lambda: self._validar(usuario, recurso, franja, seleccion_en, parte),
                    confirmar)
            except ValueError:
                oferta = self.lista.obtener_oferta(oferta_id)
                if oferta and oferta.estado == "CERRADA_INELEGIBLE":
                    self._encolar_franja_liberada(recurso_id, franja)
                raise
        else:
            confirmar()
        self._emitir_ocupacion(reserva, aceptada=oferta_id)
        self.avisos.publicar("aviso", {"sede": recurso.sede, "destinatario": usuario.email,
                                       "idReserva": reserva.id,
                                       "texto": f"Reserva {reserva.id} confirmada"})
        return reserva

    def reservar_recurrente(self, token, recurso_id, franja, semanas, equipos=(), notas=""):
        usuario = self._usuario(token)
        if usuario.rol != "capitan":
            raise ValueError("Solo capitanes pueden pedir series de 2 a 8 semanas")
        solicitud = (ReservaRecurrenteBuilder(recurso_id, franja).por_semanas(semanas)
                     .con_equipos(equipos).con_notas(notas).construir())
        recurso = self.recursos[recurso_id]
        serie = uuid4().hex[:8]
        reservas = []
        for indice in range(solicitud.semanas):
            tramo = Franja(franja.inicio + timedelta(weeks=indice),
                           franja.fin + timedelta(weeks=indice))
            self._validar(usuario, recurso, tramo)
            ocupados = list(recurso.ids_ocupacion())
            for equipo_id in solicitud.equipos:
                equipo = self.recursos[equipo_id]
                if equipo.tipo != "equipo" or not equipo.habilitado:
                    raise ValueError(f"Equipo inválido en semana {indice + 1}")
                ocupados.extend(equipo.ids_ocupacion())
            reservas.append(FabricaReservas.crear(usuario, recurso, ocupados, tramo,
                                                   self.reloj.ahora(), serie=serie,
                                                   notas=solicitud.notas))
        try:
            self.repo.confirmar(reservas)
        except ValueError as exc:
            raise ValueError(f"Serie rechazada sin reservas parciales: {exc}") from exc
        for reserva in reservas:
            self._emitir_ocupacion(reserva)
        self.avisos.publicar("aviso", {"sede": recurso.sede, "destinatario": usuario.email,
                                       "idReserva": reservas[0].id,
                                       "texto": f"Serie {serie} confirmada: {semanas} semanas"})
        return tuple(reservas)

    def cancelar(self, token, identificador, administrativo=False):
        usuario = self._usuario(token, admin=administrativo)
        reserva = self.repo.obtener(identificador)
        if not reserva:
            raise ValueError("Reserva no encontrada")
        if not administrativo and reserva.estudiante != usuario.email:
            raise PermissionError("Solo puede cancelar una reserva propia")
        def mismo_cierre(actual):
            return actual and ((administrativo and actual.estado == "ANULADA") or
                               (not administrativo and actual.estado in ("CANCELADA", "NO_SHOW")))

        if reserva.estado != "ACTIVA":
            if mismo_cierre(reserva):
                return reserva
            raise ValueError("Reserva no activa")
        estado = "ANULADA" if administrativo else politica_cancelacion(reserva.tipo).resultado(
            reserva.franja.inicio, self.reloj.ahora())
        try:
            nueva = self.repo.cambiar_estado(identificador, estado, self.reloj.ahora())
        except ValueError:
            # Un reintento concurrente puede llegar después del cierre original.
            actual = self.repo.obtener(identificador)
            if mismo_cierre(actual):
                return actual
            raise
        if estado == "NO_SHOW":
            self.usuarios.obtener(reserva.estudiante).registrar_no_show(self.reloj.ahora())
        self._emitir_liberacion(nueva)
        sede = self.recursos[reserva.recurso].sede
        self.avisos.publicar("aviso", {"sede": sede, "destinatario": reserva.estudiante,
                                       "idReserva": identificador,
                                       "texto": f"Reserva {identificador}: {estado}"})
        self.resultados_pago.publicar("resultado", {"idReserva": identificador,
                                                   "resultado": estado})
        if administrativo:
            self._registrar_administracion(usuario, "ANULAR_RESERVA", identificador)
        return nueva

    def bloquear(self, token, recursos_ids, franjas, motivo, equipo_montaje=()):
        usuario = self._usuario(token, admin=True)
        if not recursos_ids or not franjas:
            raise ValueError("El bloqueo requiere recursos y fechas")
        plantilla = Bloqueo(recursos_ids[0], franjas[0], motivo, list(equipo_montaje),
                            self.reloj.ahora())
        clones = []
        cambios = set()
        for recurso_id in recursos_ids:
            recurso = self.recursos[recurso_id]
            for franja in franjas:
                for ocupado in recurso.ids_ocupacion():
                    clones.append(plantilla.clonar_para(ocupado, franja))
                    cambios.add((ocupado, franja))
        afectados = self.repo.bloquear(clones)
        for ocupado, franja in cambios:
            self._avisar("ocupada", ocupado, franja)
        for reserva in afectados:
            self.avisos.publicar("aviso", {"sede": self.recursos[reserva.recurso].sede,
                                           "destinatario": reserva.estudiante,
                                           "idReserva": reserva.id,
                                           "texto": f"Reserva {reserva.id} anulada por bloqueo"})
            self.resultados_pago.publicar("resultado", {"idReserva": reserva.id,
                                                       "resultado": "ANULADA"})
        self._registrar_administracion(usuario, "CREAR_BLOQUEO",
                                       f"{motivo}: {len(recursos_ids)} recursos, {len(franjas)} fechas")
        return tuple(afectados)

    def gestionar_recurso(self, token, recurso_id, habilitado=None, horario=None):
        usuario = self._usuario(token, admin=True)
        recurso = self.recursos[recurso_id]
        if habilitado is False:
            activas = [r for r in self.repo.historial(recurso.sede, datetime.min,
                                                      datetime.max)
                       if r.estado == "ACTIVA" and recurso_id in r.ocupados]
            if activas:
                raise ValueError("Hay reservas activas; use bloqueo o anulación explícita")
        if habilitado is not None:
            recurso.habilitado = habilitado
        if horario:
            recurso.horarios_permitidos.append(horario)
        self.cache.invalidar(recurso_id, horario)
        self._registrar_administracion(usuario, "GESTIONAR_RECURSO", recurso_id)
        return {"recurso": recurso_id, "habilitado": recurso.habilitado,
                "horarios": len(recurso.horarios_permitidos)}

    def reservar_en_competencia(self, solicitudes):
        """Policy de PSet 2: prioriza capitán solo entre solicitudes pendientes antes de las 18."""
        if not solicitudes:
            return ()
        c = ConfiguracionReglas()
        primera = solicitudes[0]
        if any(s[1] != primera[1] or s[2] != primera[2] for s in solicitudes):
            raise ValueError("La competencia requiere el mismo recurso y franja")
        orden = list(enumerate(solicitudes))
        if self.reloj.ahora().hour < c.hora_prioridad:
            orden.sort(key=lambda x: self._usuario(x[1][0]).rol == "capitan", reverse=True)
        respuestas = [None] * len(solicitudes)
        for indice, (token, recurso, franja) in orden:
            try:
                respuestas[indice] = (201, self.reservar(token, recurso, franja))
            except ValueError as exc:
                respuestas[indice] = (409, str(exc))
        return tuple(respuestas)

    def unirse_espera(self, token, recurso, franja):
        usuario = self._usuario(token)
        objeto = self.recursos[recurso]
        if self.repo.disponible(objeto.ids_ocupacion(), franja):
            raise ValueError("La franja está libre; no requiere lista de espera")
        return self.lista.inscribir(recurso, franja, usuario.email)

    def vencer_ofertas(self):
        nuevas = self.lista.vencer(
            self.reloj.ahora(),
            lambda email: bool(self.usuarios.obtener(email) and
                               self.usuarios.obtener(email).puede_reservar(self.reloj.ahora())),
            lambda recurso, franja: self.repo.disponible(
                self.recursos[recurso].ids_ocupacion(), franja))
        for oferta in nuevas:
            objeto = self.recursos[oferta.recurso]
            if self.repo.disponible(objeto.ids_ocupacion(), oferta.franja):
                self.avisos.publicar("aviso", {"sede": objeto.sede, "destinatario": oferta.estudiante,
                                               "texto": f"Oferta {oferta.id}: vence en 15 minutos"})
            else:
                oferta.estado = "CERRADA_OCUPADA"
        return nuevas

    def mis_reservas(self, token):
        usuario = self._usuario(token)
        return self.repo.listar_estudiante(usuario.email)

    def reporte(self, token, sede, inicio, fin):
        self._usuario(token, admin=True)
        reservas = self.repo.historial(sede, inicio, fin)
        return {"sede": sede, "reservas": len(reservas),
                "minutos": sum(int((r.franja.fin - r.franja.inicio).total_seconds() / 60)
                               for r in reservas if r.estado == "ACTIVA")}

    def asignar_prioridad(self, token, email, equipo):
        administrador = self._usuario(token, admin=True)
        usuario = self.usuarios.obtener(email)
        if not usuario or not equipo:
            raise ValueError("Estudiante o equipo oficial inválido")
        usuario.rol, usuario.equipo = "capitan", equipo
        self._registrar_administracion(administrador, "ASIGNAR_PRIORIDAD", email)
        return {"email": email, "rol": "capitan", "equipo": equipo}
