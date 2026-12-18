"""Pruebas de interfaz Streamlit para sesión, entorno y resiliencia."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from web.cliente import RespuestaAPI

APP_PATH = Path(__file__).resolve().parent.parent / "web" / "app.py"


class _ClienteFalso:
    def __init__(self, salud: RespuestaAPI | None = None) -> None:
        self.salud = salud or RespuestaAPI(
            ok=True,
            estado=200,
            datos={"estado": "ok", "entorno": "dev", "sha": "2225d85abcdef"},
        )
        self.llamadas_usuarios = 0
        self.llamadas_espacios = 0
        self.selecciones: list[str] = []
        self.logins: list[tuple[str, str]] = []

    def consultar_salud(self) -> RespuestaAPI:
        return self.salud

    def listar_usuarios(self) -> RespuestaAPI:
        self.llamadas_usuarios += 1
        return RespuestaAPI(
            ok=True,
            estado=200,
            datos={
                "usuarios": [
                    {"email": "ana@example.com", "rol": "estudiante", "equipo": None},
                    {"email": "beto@example.com", "rol": "estudiante", "equipo": None},
                ]
            },
        )

    def seleccionar_usuario(self, email: str) -> RespuestaAPI:
        self.selecciones.append(email)
        return RespuestaAPI(
            ok=True,
            estado=200,
            datos={"token": f"tok-sel-{email}"},
        )

    def iniciar_sesion(self, email: str, clave: str) -> RespuestaAPI:
        self.logins.append((email, clave))
        return RespuestaAPI(
            ok=True,
            estado=200,
            datos={"token": f"tok-login-{email}"},
        )

    def listar_espacios(self, token: str) -> RespuestaAPI:
        self.llamadas_espacios += 1
        return RespuestaAPI(ok=True, estado=200, datos={"nodos": []})

    def listar_reservas(self, token: str) -> RespuestaAPI:
        return RespuestaAPI(ok=True, estado=200, datos={"reservas": []})

    def listar_ofertas(self, token: str) -> RespuestaAPI:
        return RespuestaAPI(ok=True, estado=200, datos={"ofertas": []})


def test_login_con_contrasena_sincroniza_selector_y_conserva_token() -> None:
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    cliente = _ClienteFalso()
    with patch("web.cliente.ClienteReservaU.desde_entorno", return_value=cliente):
        at = AppTest.from_file(str(APP_PATH)).run()
        assert not at.exception, at.exception
        assert any("DEV" in i.value and "2225d85" in i.value for i in at.info)
        assert at.session_state["usuario_email"] == "ana@example.com"
        assert at.session_state["selector_usuario"] == "ana@example.com"
        assert at.session_state["token"] == "tok-sel-ana@example.com"

        # Enviar el login vacío muestra advertencia y no invoca la API.
        boton_login = [b for b in at.sidebar.button if b.label == "Iniciar sesión"][0]
        boton_login.click().run()
        assert any("Ingresa correo y contraseña." in w.value for w in at.sidebar.warning)
        assert cliente.logins == []

        at.text_input(key="login_email").set_value("beto@example.com")
        at.text_input(key="login_clave").set_value("secreto")
        boton_login = [b for b in at.sidebar.button if b.label == "Iniciar sesión"][0]
        boton_login.click().run()

        assert not at.exception, at.exception
        assert at.session_state["usuario_email"] == "beto@example.com"
        assert at.session_state["selector_usuario"] == "beto@example.com"
        assert at.sidebar.selectbox(key="selector_usuario").value == "beto@example.com"
        assert at.session_state["token"] == "tok-login-beto@example.com"
        assert "selector_usuario_pendiente" not in at.session_state
        assert cliente.logins == [("beto@example.com", "secreto")]
        assert cliente.selecciones == ["ana@example.com"]

        # Un rerun posterior no debe revertir el usuario ni sobrescribir el token.
        at.run()
        assert not at.exception, at.exception
        assert at.session_state["usuario_email"] == "beto@example.com"
        assert at.session_state["selector_usuario"] == "beto@example.com"
        assert at.session_state["token"] == "tok-login-beto@example.com"
        assert cliente.selecciones == ["ana@example.com"]

        # Cambiar manualmente en el selector vuelve a solicitar token de selección.
        at.sidebar.selectbox(key="selector_usuario").select("ana@example.com").run()
        assert not at.exception, at.exception
        assert at.session_state["usuario_email"] == "ana@example.com"
        assert at.session_state["token"] == "tok-sel-ana@example.com"
        assert cliente.selecciones == ["ana@example.com", "ana@example.com"]


def test_indicador_entorno_prod_y_error_cold_start() -> None:
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    cliente_prod = _ClienteFalso(
        salud=RespuestaAPI(
            ok=True,
            estado=200,
            datos={"estado": "ok", "entorno": "prod", "sha": "abc1234999999"},
        )
    )
    with patch("web.cliente.ClienteReservaU.desde_entorno", return_value=cliente_prod):
        at = AppTest.from_file(str(APP_PATH)).run()
        assert not at.exception, at.exception
        assert any(
            "PROD" in w.value and "abc1234" in w.value and "no crear reservas de prueba" in w.value
            for w in at.warning
        )

    cliente_caido = _ClienteFalso(
        salud=RespuestaAPI(
            ok=False,
            estado=503,
            error="No se pudo conectar a tiempo con la API de ReservaU. Puede estar despertando.",
        )
    )
    with patch("web.cliente.ClienteReservaU.desde_entorno", return_value=cliente_caido):
        at = AppTest.from_file(str(APP_PATH)).run()
        assert not at.exception, at.exception
        assert any("despertando" in e.value for e in at.error)
        assert any(b.label == "Reintentar conexión" for b in at.button)
        assert cliente_caido.llamadas_usuarios == 0
        assert cliente_caido.llamadas_espacios == 0


def test_cerrar_clave_conserva_idempotencia_en_502_503_504() -> None:
    pytest.importorskip("streamlit")
    import web.app as app_mod

    for codigo in (502, 503, 504):
        falso_st = SimpleNamespace(
            session_state={"claves_idempotencia": {"reserva": {"clave": "k1"}}}
        )
        with patch.object(app_mod, "st", falso_st):
            app_mod._cerrar_clave("reserva", RespuestaAPI(ok=False, estado=codigo))
        assert "reserva" in falso_st.session_state["claves_idempotencia"]

    falso_st = SimpleNamespace(
        session_state={"claves_idempotencia": {"reserva": {"clave": "k1"}}}
    )
    with patch.object(app_mod, "st", falso_st):
        app_mod._cerrar_clave("reserva", RespuestaAPI(ok=False, estado=409))
    assert "reserva" not in falso_st.session_state["claves_idempotencia"]
