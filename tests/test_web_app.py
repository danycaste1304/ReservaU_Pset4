"""Pruebas de interfaz Streamlit para la sincronización de sesión."""

from pathlib import Path
from unittest.mock import patch

import pytest

from web.cliente import RespuestaAPI

APP_PATH = Path(__file__).resolve().parent.parent / "web" / "app.py"


class _ClienteFalso:
    def __init__(self) -> None:
        self.selecciones: list[str] = []
        self.logins: list[tuple[str, str]] = []

    def listar_usuarios(self) -> RespuestaAPI:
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
        assert at.session_state["usuario_email"] == "ana@example.com"
        assert at.session_state["selector_usuario"] == "ana@example.com"
        assert at.session_state["token"] == "tok-sel-ana@example.com"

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
