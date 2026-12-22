from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from tests.integration.api.conftest import USER_PASSWORD, login


def _admin(client: TestClient, add_user: Callable[..., int]) -> int:
    admin_id = add_user("jefa", is_superuser=True)
    login(client, "jefa", USER_PASSWORD)
    return admin_id


def test_crear_listar_y_buscar(client: TestClient, add_user: Callable[..., int]) -> None:
    _admin(client, add_user)

    creado = client.post(
        "/api/v1/users",
        json={
            "username": "Luis.Perez",
            "display_name": "Luis Pérez",
            "email": "luis@example.org",
            "password": "Clave-Inicial-Luis-1",
        },
    )
    duplicado = client.post(
        "/api/v1/users",
        json={"username": "luis.perez", "display_name": "Otro", "password": "Clave-Inicial-Luis-1"},
    )
    lista = client.get("/api/v1/users", params={"q": "pérez"}).json()

    assert creado.status_code == 201
    assert creado.json()["username"] == "luis.perez"
    assert creado.json()["must_change_password"] is True
    assert duplicado.status_code == 409
    assert lista["total"] == 1
    assert lista["items"][0]["display_name"] == "Luis Pérez"


def test_crear_valida_politica_y_datos(client: TestClient, add_user: Callable[..., int]) -> None:
    _admin(client, add_user)

    debil = client.post(
        "/api/v1/users", json={"username": "x", "display_name": "X", "password": "corta"}
    )
    email = client.post(
        "/api/v1/users",
        json={"username": "y", "display_name": "Y", "password": "Clave-Valida-Y-1", "email": "no"},
    )
    nombre = client.post(
        "/api/v1/users",
        json={"username": "con espacios", "display_name": "Z", "password": "Clave-Valida-Z-1"},
    )

    assert debil.status_code == 422
    assert debil.json()["error"]["code"] == "password_policy"
    assert email.status_code == nombre.status_code == 422


def test_desactivar_cierra_sesiones_e_impide_login(
    client: TestClient, add_user: Callable[..., int], new_client: Callable[[], TestClient]
) -> None:
    _admin(client, add_user)
    ana_id = add_user("ana")
    ana = new_client()
    login(ana, "ana", USER_PASSWORD)

    response = client.patch(f"/api/v1/users/{ana_id}", json={"is_active": False})

    assert response.status_code == 200
    assert response.json()["is_active"] is False
    assert ana.get("/api/v1/auth/me").status_code == 401
    otro = new_client().post(
        "/api/v1/auth/login", json={"username": "ana", "password": USER_PASSWORD}
    )
    assert otro.status_code == 401


def test_no_puede_quitarse_permisos_a_si_mismo(
    client: TestClient, add_user: Callable[..., int]
) -> None:
    admin_id = _admin(client, add_user)

    response = client.patch(f"/api/v1/users/{admin_id}", json={"is_superuser": False})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "self_lockout"


def test_establecer_contrasena_obliga_a_cambiarla(
    client: TestClient, add_user: Callable[..., int], new_client: Callable[[], TestClient]
) -> None:
    _admin(client, add_user)
    ana_id = add_user("ana")

    response = client.post(
        f"/api/v1/users/{ana_id}/password", json={"password": "Temporal-Clave-2026"}
    )
    ana = new_client()
    body = login(ana, "ana", "Temporal-Clave-2026")

    assert response.status_code == 204
    assert body["user"]["must_change_password"] is True  # type: ignore[index]


def test_usuario_normal_no_administra(client: TestClient, add_user: Callable[..., int]) -> None:
    add_user("ana")
    login(client, "ana", USER_PASSWORD)

    assert client.get("/api/v1/users").status_code == 403
    assert (
        client.post(
            "/api/v1/users",
            json={"username": "x", "display_name": "X", "password": "Clave-Valida-X-1"},
        ).status_code
        == 403
    )


def test_usuario_inexistente(client: TestClient, add_user: Callable[..., int]) -> None:
    _admin(client, add_user)

    assert client.get("/api/v1/users/999999").status_code == 404
