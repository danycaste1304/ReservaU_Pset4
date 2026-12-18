import httpx
import pytest


@pytest.mark.e2e
def test_salud_api_y_streamlit(cliente_http):
    assert cliente_http.get("/health").json()["sha"]
    web = cliente_http.get("http://127.0.0.1:8501/_stcore/health")
    assert web.status_code == 200
    assert web.text.strip() == "ok"


@pytest.mark.e2e
def test_registro_y_seleccion(cliente_http, crear_usuario, listar):
    email, usuario = crear_usuario()
    usuarios = cliente_http.get("/v2/usuarios").raise_for_status().json()["usuarios"]
    assert any(u["email"] == email and u["rol"] == "estudiante" for u in usuarios)
    assert listar(usuario) == []


@pytest.mark.e2e
def test_disponibilidad_reserva_y_liberacion(
    cliente_http, crear_reserva, estudiante, fecha_reserva, crear_usuario
):
    otro = crear_usuario()[1]

    def disponibles():
        respuesta = cliente_http.get(
            "/v2/disponibilidad",
            headers=otro,
            params={
                "nodo_id": "Norte-piso1",
                "inicio": f"{fecha_reserva}T18:00:00",
                "fin": f"{fecha_reserva}T19:00:00",
            },
        )
        return respuesta.raise_for_status().json()["recursos"]

    assert "Norte-sala2" in disponibles()
    reserva = crear_reserva(estudiante)
    assert "Norte-sala2" not in disponibles()
    cierre = cliente_http.post(
        f"/v2/reservas/{reserva['id']}/cancelacion", headers=estudiante, json={}
    )
    assert cierre.raise_for_status().json()["estado"] == "CANCELADA"
    assert "Norte-sala2" in disponibles()
    assert crear_reserva(otro)["id"] != reserva["id"]


@pytest.mark.e2e
def test_consulta_persistida_desde_otra_sesion(
    cliente_http, crear_usuario, crear_reserva
):
    email, usuario = crear_usuario()
    reserva = crear_reserva(usuario)
    with httpx.Client(
        base_url=cliente_http.base_url, trust_env=False, timeout=10
    ) as nuevo:
        sesion = nuevo.post(
            "/v2/sesiones/seleccion", json={"email": email}
        ).raise_for_status()
        cabeceras = {"Authorization": sesion.json()["token"]}
        assert cabeceras != usuario
        lista = nuevo.get("/v2/reservas", headers=cabeceras).raise_for_status()
        assert lista.json()["reservas"] == [reserva]
        detalle = nuevo.get(f"/v2/reservas/{reserva['id']}", headers=cabeceras)
        assert detalle.raise_for_status().json() == reserva
