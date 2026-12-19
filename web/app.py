"""Interfaz web en Streamlit para ReservaU.

Se comunica exclusivamente con la API a través de web.cliente (endpoints /v2/
y GET /health) y no importa nada de dominio/, casos_de_uso/ ni adaptadores/.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import json
from typing import Any

import streamlit as st

from web.cliente import (
    ClienteReservaU,
    RespuestaAPI,
    generar_clave_idempotencia,
)


def _combinar_iso(fecha: date, hora: time) -> str:
    return datetime.combine(fecha, hora).isoformat(timespec="seconds")


def _fin_iso(fecha: date, hora: time, duracion_min: int) -> str:
    return (datetime.combine(fecha, hora) + timedelta(minutes=int(duracion_min))).isoformat(
        timespec="seconds"
    )


def _clave_para_operacion(nombre: str, carga: dict[str, Any]) -> str:
    firma = json.dumps(carga, sort_keys=True, ensure_ascii=False)
    almacen = st.session_state.setdefault("claves_idempotencia", {})
    guardada = almacen.get(nombre)
    if guardada and guardada.get("firma") == firma:
        return guardada["clave"]
    clave = generar_clave_idempotencia()
    almacen[nombre] = {"firma": firma, "clave": clave}
    return clave


_ESTADOS_TRANSITORIOS = frozenset({502, 503, 504})


def _cerrar_clave(
    nombre: str, respuesta: RespuestaAPI, conservar: bool = False
) -> None:
    if conservar or respuesta.estado in _ESTADOS_TRANSITORIOS:
        return
    st.session_state.setdefault("claves_idempotencia", {}).pop(nombre, None)


def _mostrar_flash() -> None:
    flash = st.session_state.pop("mensaje_flash", None)
    if flash:
        nivel, texto = flash
        if nivel == "success":
            st.success(texto)
        elif nivel == "error":
            st.error(texto)
        else:
            st.info(texto)


def _render_indicador_entorno(resp_salud: RespuestaAPI) -> dict[str, Any] | None:
    if not resp_salud.ok or not isinstance(resp_salud.datos, dict):
        return None
    datos = resp_salud.datos
    estado = str(datos.get("estado") or "desconocido").strip().lower()
    entorno = str(datos.get("entorno") or "desconocido").strip().lower()
    sha = str(datos.get("sha") or "desconocido").strip()
    sha_corto = sha[:7] if sha != "desconocido" and len(sha) > 7 else sha
    etiqueta_entorno = entorno.upper()

    if estado != "ok":
        st.error(
            f"Estado de la API: {estado} · Entorno: {etiqueta_entorno} · "
            f"Versión: {sha_corto}"
        )
    elif entorno == "prod":
        st.warning(
            f"Entorno: {etiqueta_entorno} (producción — no crear reservas de prueba) · "
            f"Versión: {sha_corto}"
        )
    elif entorno == "dev":
        st.info(
            f"Entorno: {etiqueta_entorno} (desarrollo) · Versión: {sha_corto}"
        )
    else:
        st.info(f"Entorno: {etiqueta_entorno} · Versión: {sha_corto}")

    st.sidebar.caption(f"API: **{etiqueta_entorno}** · `{sha_corto}`")
    return {"estado": estado, "entorno": entorno, "sha": sha}


def _guardar_sesion(
    token: str,
    usuario: dict[str, Any],
    sincronizar_selector: bool = False,
) -> None:
    st.session_state["token"] = token
    st.session_state["usuario_email"] = usuario["email"]
    st.session_state["usuario_rol"] = usuario.get("rol", "estudiante")
    st.session_state["usuario_equipo"] = usuario.get("equipo")
    st.session_state["claves_idempotencia"] = {}
    if sincronizar_selector:
        # El selectbox ya fue instanciado en este ciclo; se aplica antes de crearlo en el rerun.
        st.session_state["selector_usuario_pendiente"] = usuario["email"]


def _limpiar_sesion() -> None:
    for campo in (
        "token",
        "usuario_email",
        "usuario_rol",
        "usuario_equipo",
        "claves_idempotencia",
        "selector_usuario_pendiente",
    ):
        st.session_state.pop(campo, None)


def _etiqueta_nodo(nodo: dict[str, Any]) -> str:
    estado = "" if nodo.get("habilitado", True) else " [deshabilitado]"
    tipo = nodo.get("tipo", "espacio")
    return f"{nodo['id']} — {nodo['nombre']} ({nodo['sede']}, {tipo}){estado}"


def _etiqueta_equipo(nodo: dict[str, Any]) -> str:
    asociado = nodo.get("asociado_a")
    sufijo = f"asociado a {asociado}" if asociado else "independiente"
    return f"{nodo['id']} — {nodo['nombre']} ({sufijo})"


def _render_sidebar(cliente: ClienteReservaU) -> list[dict[str, Any]]:
    st.sidebar.header("Usuario activo")
    resp_usuarios = cliente.listar_usuarios()
    if not resp_usuarios.ok:
        st.sidebar.error(resp_usuarios.error or "No se pudo cargar la lista de usuarios.")
        return []

    usuarios = (resp_usuarios.datos or {}).get("usuarios", [])
    usuarios_por_email = {u["email"]: u for u in usuarios}

    if usuarios:
        emails = list(usuarios_por_email.keys())
        actual = st.session_state.get("usuario_email")
        pendiente = st.session_state.pop("selector_usuario_pendiente", None)
        if pendiente in emails:
            st.session_state["selector_usuario"] = pendiente
        elif st.session_state.get("selector_usuario") not in emails:
            st.session_state["selector_usuario"] = (
                actual if actual in emails else emails[0]
            )
        elegido = st.sidebar.selectbox(
            "Seleccionar usuario",
            options=emails,
            key="selector_usuario",
            format_func=lambda correo: (
                f"{correo} ({usuarios_por_email[correo].get('rol', 'estudiante')})"
            ),
        )
        if elegido != actual or not st.session_state.get("token"):
            resp_sel = cliente.seleccionar_usuario(elegido)
            token = (resp_sel.datos or {}).get("token") if resp_sel.ok else None
            if token:
                _guardar_sesion(token, usuarios_por_email[elegido])
            else:
                _limpiar_sesion()
                st.sidebar.error(resp_sel.error or "No se pudo iniciar la sesión.")
    else:
        _limpiar_sesion()
        st.sidebar.info("No hay usuarios registrados aún. Registra un estudiante abajo.")

    if st.session_state.get("usuario_email"):
        rol = st.session_state.get("usuario_rol", "estudiante")
        equipo = st.session_state.get("usuario_equipo")
        detalle = f"Rol: **{rol}**"
        if equipo:
            detalle += f" · Equipo: **{equipo}**"
        st.sidebar.markdown(detalle)

    if st.sidebar.button("Actualizar datos", key="btn_actualizar_sidebar"):
        st.rerun()

    with st.sidebar.expander("Registrar estudiante"):
        with st.form("form_registro_usuario", clear_on_submit=True):
            email_reg = st.text_input("Correo institucional", key="reg_email")
            clave_reg = st.text_input("Contraseña", type="password", key="reg_clave")
            equipo_reg = st.text_input("Equipo (opcional)", key="reg_equipo")
            enviar_reg = st.form_submit_button("Registrar")
        if enviar_reg:
            if not email_reg.strip() or not clave_reg:
                st.sidebar.warning("Ingresa correo y contraseña.")
            else:
                resp_reg = cliente.registrar_usuario(
                    email_reg.strip(),
                    clave_reg,
                    equipo_reg.strip() or None,
                )
                if resp_reg.ok:
                    st.session_state["mensaje_flash"] = (
                        "success",
                        f"Usuario {email_reg.strip()} registrado.",
                    )
                    st.rerun()
                else:
                    st.sidebar.error(resp_reg.error or "No se pudo registrar el usuario.")

    with st.sidebar.expander("Entrar con contraseña"):
        with st.form("form_login_clave", clear_on_submit=True):
            email_login = st.text_input("Correo", key="login_email")
            clave_login = st.text_input("Contraseña", type="password", key="login_clave")
            enviar_login = st.form_submit_button("Iniciar sesión")
        if enviar_login:
            if not email_login.strip() or not clave_login:
                st.sidebar.warning("Ingresa correo y contraseña.")
            else:
                resp_login = cliente.iniciar_sesion(email_login.strip(), clave_login)
                token = (resp_login.datos or {}).get("token") if resp_login.ok else None
                if token:
                    info = usuarios_por_email.get(
                        email_login.strip(),
                        {"email": email_login.strip(), "rol": "estudiante", "equipo": None},
                    )
                    _guardar_sesion(token, info, sincronizar_selector=True)
                    st.session_state["mensaje_flash"] = (
                        "success",
                        f"Sesión iniciada como {info['email']}.",
                    )
                    st.rerun()
                else:
                    st.sidebar.error(resp_login.error or "Credenciales inválidas.")

    return usuarios


def _render_disponibilidad(
    cliente: ClienteReservaU,
    token: str,
    nodos: list[dict[str, Any]],
    nodos_por_id: dict[str, dict[str, Any]],
) -> None:
    st.subheader("Buscar disponibilidad")
    if not nodos:
        st.info("No hay espacios disponibles en el catálogo.")
        return

    with st.form("form_disponibilidad"):
        nodo_id = st.selectbox(
            "Espacio o recurso",
            options=[n["id"] for n in nodos],
            key="disp_nodo",
            format_func=lambda nid: _etiqueta_nodo(nodos_por_id[nid]),
        )
        col1, col2, col3 = st.columns(3)
        fecha = col1.date_input("Fecha", value=date.today() + timedelta(days=1), key="disp_fecha")
        hora = col2.time_input("Hora de inicio", value=time(18, 0), key="disp_hora")
        duracion = col3.number_input(
            "Duración (min)", min_value=15, max_value=480, value=60, step=15, key="disp_dur"
        )
        buscar = st.form_submit_button("Buscar")

    if buscar:
        inicio = _combinar_iso(fecha, hora)
        fin = _fin_iso(fecha, hora, int(duracion))
        resp = cliente.consultar_disponibilidad(token, nodo_id, inicio, fin)
        if not resp.ok:
            st.error(resp.error or "No se pudo consultar disponibilidad.")
            return
        ids_libres = (resp.datos or {}).get("recursos", [])
        if not ids_libres:
            st.info("No hay recursos disponibles para esa franja.")
        else:
            st.success(f"{len(ids_libres)} recurso(s) disponible(s).")
            st.dataframe(
                [
                    {
                        "id": rid,
                        "nombre": nodos_por_id[rid]["nombre"] if rid in nodos_por_id else rid,
                        "sede": nodos_por_id[rid]["sede"] if rid in nodos_por_id else "",
                        "tipo": nodos_por_id[rid]["tipo"] if rid in nodos_por_id else "",
                    }
                    for rid in ids_libres
                ],
                hide_index=True,
            )


def _render_reservar(
    cliente: ClienteReservaU,
    token: str,
    recursos: list[dict[str, Any]],
    nodos_por_id: dict[str, dict[str, Any]],
    equipos: list[dict[str, Any]],
    rol: str,
) -> None:
    st.subheader("Crear reserva individual")
    if not recursos:
        st.info("No hay recursos reservables en el catálogo.")
        return

    recurso_sel = st.selectbox(
        "Recurso",
        options=[r["id"] for r in recursos],
        key="res_recurso",
        format_func=lambda rid: _etiqueta_nodo(nodos_por_id[rid]),
    )
    info_recurso = nodos_por_id[recurso_sel]
    parte: str | None = None
    if info_recurso.get("tiene_mitades"):
        opcion_parte = st.radio(
            "Sector de la cancha",
            options=["Cancha completa", "A", "B"],
            horizontal=True,
            key="res_parte",
        )
        parte = None if opcion_parte == "Cancha completa" else opcion_parte

    equipos_sede = [e["id"] for e in equipos if e["sede"] == info_recurso["sede"]]

    with st.form("form_reserva_individual"):
        col1, col2, col3 = st.columns(3)
        fecha = col1.date_input("Fecha", value=date.today() + timedelta(days=2), key="res_fecha")
        hora = col2.time_input("Hora de inicio", value=time(18, 0), key="res_hora")
        duracion = col3.number_input(
            "Duración (min)", min_value=15, max_value=480, value=60, step=15, key="res_dur"
        )
        equipos_sel = st.multiselect(
            "Equipos adicionales (opcional)",
            options=equipos_sede,
            key="res_equipos",
            format_func=lambda eid: _etiqueta_equipo(nodos_por_id[eid]),
        )
        conservar = st.checkbox(
            "Conservar Idempotency-Key para probar reintento",
            value=False,
            key="res_conservar_clave",
        )
        enviar = st.form_submit_button("Confirmar reserva")

    if enviar:
        carga: dict[str, Any] = {
            "recurso": recurso_sel,
            "fecha": fecha.isoformat(),
            "inicio": hora.strftime("%H:%M"),
            "duracion_min": int(duracion),
            "parte": parte,
            "equipos": sorted(equipos_sel),
        }
        clave = _clave_para_operacion("reserva", carga)
        resp = cliente.crear_reserva(
            token=token,
            recurso=recurso_sel,
            fecha=fecha.isoformat(),
            inicio=hora.strftime("%H:%M"),
            duracion_min=int(duracion),
            clave_idempotencia=clave,
            parte=parte,
            equipos=equipos_sel,
        )
        _cerrar_clave("reserva", resp, conservar=conservar)
        if resp.ok:
            datos = resp.datos or {}
            st.success(f"Reserva confirmada: ID `{datos.get('id', '')}`.")
            st.caption(f"Idempotency-Key usada: `{clave}`")
            st.json(datos)
        else:
            st.error(resp.error or "No se pudo crear la reserva.")
            if resp.estado == 503:
                st.info("Se conservó la Idempotency-Key para reintentar sin duplicar la reserva.")

    st.divider()
    st.subheader("Crear reserva recurrente (rol capitán)")
    if rol != "capitan":
        st.caption("Esta operación requiere rol `capitan` asignado por el administrador.")

    rec_id = st.selectbox(
        "Recurso para la serie",
        options=[r["id"] for r in recursos],
        key="rec_recurso",
        format_func=lambda rid: _etiqueta_nodo(nodos_por_id[rid]),
    )
    equipos_rec_sede = [e["id"] for e in equipos if e["sede"] == nodos_por_id[rec_id]["sede"]]

    with st.form("form_reserva_recurrente"):
        col1, col2, col3, col4 = st.columns(4)
        fecha_rec = col1.date_input(
            "Primera fecha", value=date.today() + timedelta(days=7), key="rec_fecha"
        )
        hora_rec = col2.time_input("Hora de inicio", value=time(18, 0), key="rec_hora")
        dur_rec = col3.number_input(
            "Duración (min)", min_value=15, max_value=480, value=60, step=15, key="rec_dur"
        )
        semanas = col4.number_input(
            "Semanas", min_value=2, max_value=8, value=2, step=1, key="rec_semanas"
        )
        eq_rec = st.multiselect(
            "Equipos adicionales (opcional)",
            options=equipos_rec_sede,
            key="rec_equipos",
            format_func=lambda eid: _etiqueta_equipo(nodos_por_id[eid]),
        )
        notas = st.text_input("Notas (opcional)", key="rec_notas")
        conservar_rec = st.checkbox(
            "Conservar Idempotency-Key para probar reintento",
            value=False,
            key="rec_conservar_clave",
        )
        enviar_rec = st.form_submit_button("Crear serie recurrente")

    if enviar_rec:
        inicio_rec = _combinar_iso(fecha_rec, hora_rec)
        fin_rec = _fin_iso(fecha_rec, hora_rec, int(dur_rec))
        carga_rec: dict[str, Any] = {
            "recurso": rec_id,
            "inicio": inicio_rec,
            "fin": fin_rec,
            "semanas": int(semanas),
            "equipos": sorted(eq_rec),
            "notas": notas.strip(),
        }
        clave_rec = _clave_para_operacion("recurrente", carga_rec)
        resp_rec = cliente.crear_reserva_recurrente(
            token=token,
            recurso=rec_id,
            inicio=inicio_rec,
            fin=fin_rec,
            semanas=int(semanas),
            clave_idempotencia=clave_rec,
            equipos=eq_rec,
            notas=notas.strip(),
        )
        _cerrar_clave("recurrente", resp_rec, conservar=conservar_rec)
        if resp_rec.ok:
            reservas_creadas = (resp_rec.datos or {}).get("reservas", [])
            st.success(f"Serie creada con {len(reservas_creadas)} reservas.")
            st.caption(f"Idempotency-Key usada: `{clave_rec}`")
            st.dataframe(reservas_creadas, hide_index=True)
        else:
            st.error(resp_rec.error or "No se pudo crear la serie recurrente.")


def _render_mis_reservas(cliente: ClienteReservaU, token: str) -> None:
    st.subheader("Mis reservas")
    resp = cliente.listar_reservas(token)
    if not resp.ok:
        st.error(resp.error or "No se pudieron listar tus reservas.")
        return

    reservas = (resp.datos or {}).get("reservas", [])
    if not reservas:
        st.info("Todavía no tienes reservas registradas.")
    else:
        st.dataframe(reservas, hide_index=True)

    with st.expander("Consultar detalle por ID"):
        id_det = st.text_input("ID de reserva", key="det_id")
        if st.button("Consultar detalle", key="btn_det_reserva"):
            if not id_det.strip():
                st.warning("Ingresa un ID de reserva.")
            else:
                resp_det = cliente.obtener_reserva(token, id_det.strip())
                if resp_det.ok:
                    st.json(resp_det.datos)
                else:
                    st.error(resp_det.error or "No se encontró la reserva.")

    activas = [r["id"] for r in reservas if r.get("estado") == "ACTIVA"]
    st.divider()
    col_cancel, col_pago = st.columns(2)

    with col_cancel:
        st.subheader("Cancelar reserva")
        if not activas:
            st.caption("No tienes reservas activas para cancelar.")
        else:
            id_cancel = st.selectbox("Reserva activa", options=activas, key="cancel_id")
            if st.button("Cancelar reserva", key="btn_cancelar"):
                resp_cancel = cliente.cancelar_reserva(token, id_cancel)
                if resp_cancel.ok:
                    st.session_state["mensaje_flash"] = (
                        "success",
                        f"Reserva {id_cancel} actualizada a "
                        f"{(resp_cancel.datos or {}).get('estado', 'CANCELADA')}.",
                    )
                    st.rerun()
                else:
                    st.error(resp_cancel.error or "No se pudo cancelar la reserva.")

    with col_pago:
        st.subheader("Pagar garantía")
        opciones_pago = [r["id"] for r in reservas]
        with st.form("form_pago"):
            id_pago = (
                st.selectbox("Reserva", options=opciones_pago, key="pago_id")
                if opciones_pago
                else st.text_input("ID de reserva", key="pago_id_manual")
            )
            monto = st.text_input("Monto (USD)", value="5.00", key="pago_monto")
            conservar_pago = st.checkbox(
                "Conservar Idempotency-Key para probar reintento",
                value=False,
                key="pago_conservar_clave",
            )
            enviar_pago = st.form_submit_button("Cobrar garantía")
        if enviar_pago:
            if not id_pago.strip() or not monto.strip():
                st.warning("Ingresa el ID de reserva y el monto.")
            else:
                carga_pago = {"idReserva": id_pago.strip(), "monto": monto.strip()}
                clave_pago = _clave_para_operacion("pago", carga_pago)
                resp_pago = cliente.cobrar_pago(
                    token=token,
                    id_reserva=id_pago.strip(),
                    monto=monto.strip(),
                    clave_idempotencia=clave_pago,
                )
                _cerrar_clave("pago", resp_pago, conservar=conservar_pago)
                if resp_pago.ok:
                    st.success("Pago procesado.")
                    st.caption(f"Idempotency-Key usada: `{clave_pago}`")
                    st.json(resp_pago.datos)
                else:
                    st.error(resp_pago.error or "No se pudo procesar el pago.")


def _render_espera_y_ofertas(
    cliente: ClienteReservaU,
    token: str,
    recursos: list[dict[str, Any]],
    nodos_por_id: dict[str, dict[str, Any]],
) -> None:
    st.subheader("Unirse a lista de espera")
    if recursos:
        with st.form("form_lista_espera"):
            recurso_esp = st.selectbox(
                "Recurso ocupado",
                options=[r["id"] for r in recursos],
                key="esp_recurso",
                format_func=lambda rid: _etiqueta_nodo(nodos_por_id[rid]),
            )
            col1, col2, col3 = st.columns(3)
            fecha_esp = col1.date_input(
                "Fecha", value=date.today() + timedelta(days=2), key="esp_fecha"
            )
            hora_esp = col2.time_input("Hora de inicio", value=time(18, 0), key="esp_hora")
            dur_esp = col3.number_input(
                "Duración (min)", min_value=15, max_value=480, value=60, step=15, key="esp_dur"
            )
            enviar_esp = st.form_submit_button("Unirme a la lista")
        if enviar_esp:
            inicio = _combinar_iso(fecha_esp, hora_esp)
            fin = _fin_iso(fecha_esp, hora_esp, int(dur_esp))
            resp_esp = cliente.unirse_lista_espera(token, recurso_esp, inicio, fin)
            if resp_esp.ok:
                posicion = (resp_esp.datos or {}).get("posicion")
                st.success(f"Inscrito en lista de espera en la posición {posicion}.")
            else:
                st.error(resp_esp.error or "No se pudo inscribir en la lista de espera.")

    st.divider()
    st.subheader("Mis ofertas abiertas")
    resp_ofertas = cliente.listar_ofertas(token)
    if not resp_ofertas.ok:
        st.error(resp_ofertas.error or "No se pudieron consultar tus ofertas.")
        return

    ofertas = (resp_ofertas.datos or {}).get("ofertas", [])
    if not ofertas:
        st.info("No tienes ofertas abiertas por el momento.")
        return

    for oferta in ofertas:
        oid = oferta["id"]
        with st.container(border=True):
            st.markdown(
                f"**{oferta['recurso']}** · `{oferta['inicio']}` → `{oferta['fin']}` "
                f"(vence `{oferta['vence_en']}`)"
            )
            if st.button("Aceptar oferta", key=f"aceptar_{oid}"):
                op_nombre = f"oferta:{oid}"
                clave_of = _clave_para_operacion(op_nombre, {"oferta_id": oid})
                resp_ac = cliente.aceptar_oferta(token, oid, clave_of)
                _cerrar_clave(op_nombre, resp_ac)
                if resp_ac.ok:
                    st.session_state["mensaje_flash"] = (
                        "success",
                        f"Oferta aceptada. Reserva ID: {(resp_ac.datos or {}).get('id', '')}.",
                    )
                    st.rerun()
                else:
                    st.error(resp_ac.error or "No se pudo aceptar la oferta.")


def _render_admin(
    cliente: ClienteReservaU,
    token: str,
    usuarios: list[dict[str, Any]],
    recursos: list[dict[str, Any]],
    nodos_por_id: dict[str, dict[str, Any]],
    equipos: list[dict[str, Any]],
    sedes: list[str],
) -> None:
    st.subheader("Reservas de todas las sedes")
    opciones_sede = ["Todas", *sedes]
    sede_filtro = st.selectbox("Filtrar por sede", options=opciones_sede, key="adm_sede")
    resp_adm = cliente.listar_reservas_admin(
        token,
        sede=None if sede_filtro == "Todas" else sede_filtro,
    )
    if resp_adm.ok:
        todas = (resp_adm.datos or {}).get("reservas", [])
        if todas:
            st.dataframe(todas, hide_index=True)
            activas_adm = [r["id"] for r in todas if r.get("estado") == "ACTIVA"]
            if activas_adm:
                anular_id = st.selectbox(
                    "Anular reserva (administrativo)",
                    options=activas_adm,
                    key="adm_anular_id",
                )
                if st.button("Anular reserva", key="btn_adm_anular"):
                    resp_an = cliente.cancelar_reserva(token, anular_id, administrativo=True)
                    if resp_an.ok:
                        st.session_state["mensaje_flash"] = (
                            "success",
                            f"Reserva {anular_id} anulada administrativamente.",
                        )
                        st.rerun()
                    else:
                        st.error(resp_an.error or "No se pudo anular la reserva.")
        else:
            st.info("No hay reservas registradas.")
    else:
        st.error(resp_adm.error or "No se pudieron listar las reservas administrativas.")

    st.divider()
    col_bloq, col_rec = st.columns(2)

    with col_bloq:
        st.subheader("Crear bloqueo")
        with st.form("form_bloqueo"):
            recs_bloq = st.multiselect(
                "Recursos a bloquear",
                options=[r["id"] for r in recursos],
                key="bloq_recursos",
                format_func=lambda rid: _etiqueta_nodo(nodos_por_id[rid]),
            )
            fecha_bloq = st.date_input(
                "Fecha", value=date.today() + timedelta(days=2), key="bloq_fecha"
            )
            hora_bloq = st.time_input("Hora de inicio", value=time(18, 0), key="bloq_hora")
            dur_bloq = st.number_input(
                "Duración (min)", min_value=15, max_value=1440, value=60, step=15, key="bloq_dur"
            )
            motivo = st.text_input("Motivo", key="bloq_motivo")
            eq_montaje = st.multiselect(
                "Equipo de montaje (opcional)",
                options=[e["id"] for e in equipos],
                key="bloq_equipo",
                format_func=lambda eid: _etiqueta_equipo(nodos_por_id[eid]),
            )
            enviar_bloq = st.form_submit_button("Aplicar bloqueo")
        if enviar_bloq:
            if not recs_bloq or not motivo.strip():
                st.warning("Selecciona al menos un recurso y escribe el motivo.")
            else:
                franja = {
                    "inicio": _combinar_iso(fecha_bloq, hora_bloq),
                    "fin": _fin_iso(fecha_bloq, hora_bloq, int(dur_bloq)),
                }
                resp_bloq = cliente.crear_bloqueo(
                    token, recs_bloq, [franja], motivo.strip(), eq_montaje
                )
                if resp_bloq.ok:
                    anuladas = (resp_bloq.datos or {}).get("anuladas", [])
                    st.success(f"Bloqueo aplicado. Reservas anuladas: {len(anuladas)}.")
                    if anuladas:
                        st.json(anuladas)
                else:
                    st.error(resp_bloq.error or "No se pudo crear el bloqueo.")

    with col_rec:
        st.subheader("Gestionar recurso")
        if recursos:
            rec_gest = st.selectbox(
                "Recurso",
                options=[r["id"] for r in recursos],
                key="gest_recurso",
                format_func=lambda rid: _etiqueta_nodo(nodos_por_id[rid]),
            )
            habilitado_actual = bool(nodos_por_id[rec_gest].get("habilitado", True))
            with st.form("form_gestionar_recurso"):
                nuevo_estado = st.checkbox(
                    "Recurso habilitado",
                    value=habilitado_actual,
                    key="gest_habilitado",
                )
                agregar_horario = st.checkbox(
                    "Agregar horario permitido",
                    value=False,
                    key="gest_agregar_hor",
                )
                hor_fecha = st.date_input("Fecha referencia", value=date.today(), key="hor_fecha")
                hor_ini = st.time_input("Inicio horario", value=time(8, 0), key="hor_ini")
                hor_fin = st.time_input("Fin horario", value=time(20, 0), key="hor_fin")
                enviar_gest = st.form_submit_button("Guardar cambios")
            if enviar_gest:
                horario = None
                if agregar_horario:
                    horario = {
                        "inicio": _combinar_iso(hor_fecha, hor_ini),
                        "fin": _combinar_iso(hor_fecha, hor_fin),
                    }
                resp_gest = cliente.gestionar_recurso(
                    token, rec_gest, habilitado=nuevo_estado, horario=horario
                )
                if resp_gest.ok:
                    st.session_state["mensaje_flash"] = (
                        "success",
                        f"Recurso {rec_gest} actualizado.",
                    )
                    st.rerun()
                else:
                    st.error(resp_gest.error or "No se pudo actualizar el recurso.")

    st.divider()
    col_prio, col_rep = st.columns(2)

    with col_prio:
        st.subheader("Asignar prioridad de capitán")
        with st.form("form_prioridad"):
            emails_u = [u["email"] for u in usuarios]
            email_prio = (
                st.selectbox("Estudiante", options=emails_u, key="prio_email")
                if emails_u
                else st.text_input("Correo estudiante", key="prio_email_manual")
            )
            equipo_prio = st.text_input("Equipo oficial", key="prio_equipo")
            enviar_prio = st.form_submit_button("Asignar prioridad")
        if enviar_prio:
            if not email_prio.strip() or not equipo_prio.strip():
                st.warning("Indica correo y nombre del equipo.")
            else:
                resp_prio = cliente.asignar_prioridad(
                    token, email_prio.strip(), equipo_prio.strip()
                )
                if resp_prio.ok:
                    st.success(f"Prioridad asignada a {email_prio.strip()}.")
                    st.json(resp_prio.datos)
                else:
                    st.error(resp_prio.error or "No se pudo asignar prioridad.")

    with col_rep:
        st.subheader("Reporte semanal de ocupación")
        with st.form("form_reporte"):
            sede_rep = st.selectbox("Sede", options=sedes or ["Norte"], key="rep_sede")
            rep_ini = st.date_input("Desde", value=date.today(), key="rep_inicio")
            rep_fin = st.date_input(
                "Hasta", value=date.today() + timedelta(days=7), key="rep_fin"
            )
            enviar_rep = st.form_submit_button("Generar reporte")
        if enviar_rep:
            if rep_ini > rep_fin:
                st.warning("La fecha inicial no puede ser posterior a la final.")
            else:
                inicio_iso = _combinar_iso(rep_ini, time(0, 0))
                fin_iso = _combinar_iso(rep_fin + timedelta(days=1), time(0, 0))
                resp_rep = cliente.obtener_reporte_ocupacion(
                    token, sede_rep, inicio_iso, fin_iso
                )
                if resp_rep.ok:
                    datos_rep = resp_rep.datos or {}
                    m1, m2 = st.columns(2)
                    m1.metric("Reservas", datos_rep.get("reservas", 0))
                    m2.metric("Minutos", datos_rep.get("minutos", 0))
                else:
                    st.error(resp_rep.error or "No se pudo generar el reporte.")

    st.divider()
    st.subheader("Auditoría administrativa")
    resp_aud = cliente.listar_auditoria(token)
    if resp_aud.ok:
        acciones = (resp_aud.datos or {}).get("acciones", [])
        if acciones:
            st.dataframe(acciones, hide_index=True)
        else:
            st.info("No hay acciones administrativas registradas todavía.")
    else:
        st.error(resp_aud.error or "No se pudo consultar la auditoría.")


def main() -> None:
    st.set_page_config(page_title="ReservaU", layout="wide")
    st.title("ReservaU")
    st.caption("Aplicación web desacoplada sobre la API /v2/")
    _mostrar_flash()

    try:
        cliente = ClienteReservaU.desde_entorno()
    except ValueError as exc:
        st.error(str(exc))
        st.stop()

    with st.spinner("Conectando con la API de ReservaU..."):
        resp_salud = cliente.consultar_salud()

    if resp_salud.estado in _ESTADOS_TRANSITORIOS:
        st.error(
            resp_salud.error
            or "No se pudo conectar con la API de ReservaU. Espera unos segundos e intenta de nuevo."
        )
        if st.button("Reintentar conexión", key="btn_reintentar_api"):
            st.rerun()
        return

    if not resp_salud.ok:
        st.warning(
            "No se pudo verificar el ambiente y la versión de la API en /health."
        )
    elif _render_indicador_entorno(resp_salud) is None:
        st.warning("No se pudo interpretar la respuesta de /health.")

    usuarios = _render_sidebar(cliente)
    token = st.session_state.get("token")
    if not token:
        st.info("Selecciona o registra un usuario en la barra lateral para comenzar.")
        return

    resp_espacios = cliente.listar_espacios(token)
    if not resp_espacios.ok:
        st.error(resp_espacios.error or "No se pudo cargar el catálogo de espacios.")
        if resp_espacios.estado == 403 and st.button("Renovar sesión", key="btn_renovar"):
            _limpiar_sesion()
            st.rerun()
        return

    nodos = (resp_espacios.datos or {}).get("nodos", [])
    nodos_por_id = {n["id"]: n for n in nodos}
    recursos = [n for n in nodos if n.get("reservable")]
    equipos = [r for r in recursos if r.get("tipo") == "equipo"]
    sedes = sorted({n["sede"] for n in nodos if n.get("sede")})
    rol = st.session_state.get("usuario_rol", "estudiante")

    titulos = [
        "Disponibilidad",
        "Reservar",
        "Mis reservas y pagos",
        "Lista de espera y ofertas",
    ]
    if rol == "admin":
        titulos.append("Administración")

    pestanas = st.tabs(titulos)
    with pestanas[0]:
        _render_disponibilidad(cliente, token, nodos, nodos_por_id)
    with pestanas[1]:
        _render_reservar(cliente, token, recursos, nodos_por_id, equipos, rol)
    with pestanas[2]:
        _render_mis_reservas(cliente, token)
    with pestanas[3]:
        _render_espera_y_ofertas(cliente, token, recursos, nodos_por_id)
    if rol == "admin":
        with pestanas[4]:
            _render_admin(
                cliente, token, usuarios, recursos, nodos_por_id, equipos, sedes
            )


if __name__ == "__main__":
    main()
