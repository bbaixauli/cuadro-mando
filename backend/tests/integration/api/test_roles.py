from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Annotated

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from cuadro_mando.auth.authz import accessible_object_ids, delete_object_grants
from cuadro_mando.auth.deps import require_object
from cuadro_mando.auth.permissions import ObjectPermission, ObjectType, Permission, Principal
from cuadro_mando.db.models import Dataset, DatasetKind, User
from tests.integration.api.conftest import USER_PASSWORD, login

AddUser = Callable[..., int]
AddRole = Callable[..., int]


def _as(client: TestClient, add_user: AddUser, username: str, **kwargs: object) -> int:
    user_id = add_user(username, **kwargs)
    login(client, username, USER_PASSWORD)
    return user_id


# --- Catálogo y permisos del usuario actual ---


def test_catalogo_para_cualquier_usuario(client: TestClient, add_user: AddUser) -> None:
    _as(client, add_user, "ana")

    catalogo = client.get("/api/v1/roles/catalog").json()

    assert set(catalogo["permissions"]) == {p.value for p in Permission}
    assert catalogo["object_permissions"] == ["view", "edit", "execute", "download"]


def test_me_incluye_los_permisos_de_sus_roles(
    client: TestClient, add_user: AddUser, add_role: AddRole
) -> None:
    ana = add_user("ana")
    add_role("Auditores", ["audit.view"], users=[ana])
    add_role("Gestores", ["users.manage", "audit.view"], users=[ana])
    add_role("Otro", ["roles.manage"])

    body = login(client, "ana", USER_PASSWORD)
    me = client.get("/api/v1/auth/me").json()

    assert body["permissions"] == me["permissions"] == ["audit.view", "users.manage"]
    assert [r["name"] for r in me["user"]["roles"]] == ["Auditores", "Gestores"]


def test_me_del_superusuario_tiene_todos_los_permisos(
    client: TestClient, add_user: AddUser
) -> None:
    _as(client, add_user, "jefa", is_superuser=True)

    assert set(client.get("/api/v1/auth/me").json()["permissions"]) == {p.value for p in Permission}


# --- Acceso a los endpoints ---


def test_sin_permisos_no_accede_a_roles_ni_usuarios(client: TestClient, add_user: AddUser) -> None:
    _as(client, add_user, "ana")

    assert client.get("/api/v1/roles").status_code == 403
    assert client.post("/api/v1/roles", json={"name": "X"}).status_code == 403
    assert client.get("/api/v1/users").status_code == 403


def test_gestor_de_usuarios_lista_roles_pero_no_los_crea(
    client: TestClient, add_user: AddUser, add_role: AddRole
) -> None:
    ana = add_user("ana")
    add_role("Gestores", ["users.manage"], users=[ana])
    login(client, "ana", USER_PASSWORD)

    assert client.get("/api/v1/users").status_code == 200
    assert [r["name"] for r in client.get("/api/v1/roles").json()] == ["Gestores"]
    assert client.post("/api/v1/roles", json={"name": "X"}).status_code == 403


# --- CRUD de roles ---


def test_crud_de_roles(client: TestClient, add_user: AddUser) -> None:
    _as(client, add_user, "jefa", is_superuser=True)
    luis = add_user("luis")

    creado = client.post(
        "/api/v1/roles",
        json={
            "name": "  Analistas ",
            "description": "Ven y ejecutan consultas",
            "permissions": ["queries.create", "dashboards.create"],
        },
    )
    role_id = creado.json()["id"]
    duplicado = client.post("/api/v1/roles", json={"name": "analistas"})
    vacio = client.post("/api/v1/roles", json={"name": "   "})
    desconocido = client.post("/api/v1/roles", json={"name": "Y", "permissions": ["todo"]})
    asignado = client.patch(f"/api/v1/users/{luis}", json={"role_ids": [role_id]})
    modificado = client.patch(
        f"/api/v1/roles/{role_id}",
        json={"name": "Analistas de datos", "description": None, "permissions": ["audit.view"]},
    )
    lista = client.get("/api/v1/roles").json()

    assert creado.status_code == 201
    assert creado.json()["name"] == "Analistas"
    assert creado.json()["permissions"] == ["dashboards.create", "queries.create"]
    assert duplicado.status_code == 409
    assert duplicado.json()["error"]["code"] == "role_exists"
    assert vacio.status_code == desconocido.status_code == 422
    assert asignado.json()["roles"] == [{"id": role_id, "name": "Analistas"}]
    assert modificado.status_code == 200
    assert modificado.json() | {"grants": []} == {
        "id": role_id,
        "name": "Analistas de datos",
        "description": None,
        "permissions": ["audit.view"],
        "ldap_groups": [],
        "user_count": 1,
        "grants": [],
    }
    assert lista == [{k: v for k, v in modificado.json().items() if k != "grants"}]

    borrado = client.delete(f"/api/v1/roles/{role_id}")

    assert borrado.status_code == 204
    assert client.get(f"/api/v1/roles/{role_id}").status_code == 404
    assert client.get(f"/api/v1/users/{luis}").json()["roles"] == []


def test_rol_inexistente_al_asignar(client: TestClient, add_user: AddUser) -> None:
    _as(client, add_user, "jefa", is_superuser=True)
    luis = add_user("luis")

    respuesta = client.patch(f"/api/v1/users/{luis}", json={"role_ids": [999999]})

    assert respuesta.status_code == 422
    assert respuesta.json()["error"]["code"] == "unknown_role"


# --- Escalada de privilegios ---


def test_gestor_de_usuarios_no_asigna_roles_con_mas_permisos(
    client: TestClient, add_user: AddUser, add_role: AddRole
) -> None:
    ana = add_user("ana")
    gestores = add_role("Gestores", ["users.manage"], users=[ana])
    lectores = add_role("Lectores", [])
    admins = add_role("Admins de roles", ["roles.manage"])
    luis = add_user("luis")
    login(client, "ana", USER_PASSWORD)

    con_permiso = client.patch(f"/api/v1/users/{luis}", json={"role_ids": [lectores, gestores]})
    escalada = client.patch(f"/api/v1/users/{luis}", json={"role_ids": [admins]})
    a_si_misma = client.patch(f"/api/v1/users/{ana}", json={"role_ids": [gestores, admins]})
    creado = client.post(
        "/api/v1/users",
        json={
            "username": "eva",
            "display_name": "Eva",
            "password": "Clave-Inicial-Eva-1",
            "role_ids": [admins],
        },
    )

    assert con_permiso.status_code == 200
    assert escalada.status_code == a_si_misma.status_code == creado.status_code == 403
    assert escalada.json()["error"]["code"] == "permission_escalation"


def test_gestor_de_usuarios_puede_quitar_roles_que_no_podria_dar(
    client: TestClient, add_user: AddUser, add_role: AddRole
) -> None:
    ana = add_user("ana")
    add_role("Gestores", ["users.manage"], users=[ana])
    luis = add_user("luis")
    add_role("Admins de roles", ["roles.manage"], users=[luis])
    login(client, "ana", USER_PASSWORD)

    respuesta = client.patch(f"/api/v1/users/{luis}", json={"role_ids": []})

    assert respuesta.status_code == 200
    assert respuesta.json()["roles"] == []


def test_gestor_de_usuarios_no_toca_superusuarios(
    client: TestClient, add_user: AddUser, add_role: AddRole
) -> None:
    ana = add_user("ana")
    add_role("Gestores", ["users.manage"], users=[ana])
    jefa = add_user("jefa", is_superuser=True)
    luis = add_user("luis")
    login(client, "ana", USER_PASSWORD)

    llamadas = [
        client.patch(f"/api/v1/users/{jefa}", json={"display_name": "Otra"}),
        client.post(
            f"/api/v1/users/{jefa}/password",
            json={"password": "Clave-Nueva-Jefa-1", "must_change_password": False},
        ),
        client.post(f"/api/v1/users/{jefa}/unlock"),
        client.patch(f"/api/v1/users/{luis}", json={"is_superuser": True}),
        client.post(
            "/api/v1/users",
            json={
                "username": "eva",
                "display_name": "Eva",
                "password": "Clave-Inicial-Eva-1",
                "is_superuser": True,
            },
        ),
    ]

    assert [r.status_code for r in llamadas] == [403] * len(llamadas)
    assert client.get(f"/api/v1/users/{jefa}").json()["display_name"] == "Jefa"


def test_gestor_de_roles_solo_concede_lo_que_tiene(
    client: TestClient, add_user: AddUser, add_role: AddRole
) -> None:
    ana = add_user("ana")
    add_role("Admins de roles", ["roles.manage", "audit.view"], users=[ana])
    ajeno = add_role("Gestores", ["users.manage"])
    login(client, "ana", USER_PASSWORD)

    propio = client.post("/api/v1/roles", json={"name": "Auditores", "permissions": ["audit.view"]})
    escalada = client.post(
        "/api/v1/roles", json={"name": "Todo", "permissions": ["connections.manage"]}
    )
    ampliar = client.patch(
        f"/api/v1/roles/{propio.json()['id']}", json={"permissions": ["audit.view", "users.manage"]}
    )
    editar_ajeno = client.patch(f"/api/v1/roles/{ajeno}", json={"description": "x"})
    borrar_ajeno = client.delete(f"/api/v1/roles/{ajeno}")

    assert propio.status_code == 201
    assert escalada.status_code == ampliar.status_code == 403
    assert editar_ajeno.status_code == borrar_ajeno.status_code == 403


# --- Permisos por objeto ---


@pytest.fixture
def objects_app(app: FastAPI) -> FastAPI:
    """Endpoints de prueba protegidos con ``require_object`` (los objetos reales llegarán luego)."""
    router = APIRouter(prefix="/api/test/datasets")

    @router.get("/{query_id}")
    def ver(
        query_id: int,
        _: Annotated[
            Principal, require_object(ObjectType.DATASET, ObjectPermission.VIEW, "query_id")
        ],
    ) -> dict[str, int]:
        return {"id": query_id}

    @router.get("/{query_id}/download")
    def descargar(
        query_id: int,
        _: Annotated[
            Principal, require_object(ObjectType.DATASET, ObjectPermission.DOWNLOAD, "query_id")
        ],
    ) -> dict[str, int]:
        return {"id": query_id}

    app.include_router(router)
    return app


@pytest.fixture
def objects_client(objects_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(objects_app) as c:
        yield c


@pytest.fixture
def ds(migrated_engine: Engine) -> list[int]:
    """Datasets reales: los permisos sobre un objeto que no existe son siempre ninguno."""
    with Session(migrated_engine) as db, db.begin():
        datasets = [Dataset(kind=DatasetKind.COMBINED, name=f"D{i}") for i in range(4)]
        db.add_all(datasets)
        db.flush()
        return [d.id for d in datasets]


def test_permisos_por_objeto(
    objects_client: TestClient,
    new_client: Callable[[], TestClient],
    add_user: AddUser,
    add_role: AddRole,
    ds: list[int],
) -> None:
    admin = objects_client
    _as(admin, add_user, "jefa", is_superuser=True)
    ana_id = add_user("ana")
    lectores = add_role("Lectores", users=[ana_id])
    editores = add_role("Editores", users=[ana_id])
    ana = new_client()
    login(ana, "ana", USER_PASSWORD)

    assert ana.get(f"/api/test/datasets/{ds[0]}").status_code == 404  # sin permisos: no se revela
    assert admin.get(f"/api/test/datasets/{ds[0]}").status_code == 200  # superusuario

    respuesta = admin.put(
        f"/api/v1/roles/{lectores}/grants/dataset/{ds[0]}", json={"permissions": ["view", "view"]}
    )
    assert respuesta.json() == {
        "object_type": "dataset",
        "object_id": ds[0],
        "permissions": ["view"],
    }
    assert ana.get(f"/api/test/datasets/{ds[0]}").status_code == 200
    assert ana.get(f"/api/test/datasets/{ds[0]}/download").status_code == 403
    assert ana.get(f"/api/test/datasets/{ds[1]}").status_code == 404

    admin.put(f"/api/v1/roles/{editores}/grants/dataset/{ds[1]}", json={"permissions": ["edit"]})
    assert ana.get(f"/api/test/datasets/{ds[1]}/download").status_code == 200  # edit ⇒ download

    detalle = admin.get(f"/api/v1/roles/{editores}").json()
    assert detalle["grants"] == [
        {"object_type": "dataset", "object_id": ds[1], "permissions": ["edit"]}
    ]

    admin.put(f"/api/v1/roles/{lectores}/grants/dataset/{ds[0]}", json={"permissions": []})
    assert ana.get(f"/api/test/datasets/{ds[0]}").status_code == 404
    assert (
        admin.put(
            f"/api/v1/roles/{lectores}/grants/informe/1", json={"permissions": ["view"]}
        ).status_code
        == 422
    )


def test_solo_concede_permisos_que_tiene_sobre_el_objeto(
    client: TestClient,
    new_client: Callable[[], TestClient],
    add_user: AddUser,
    add_role: AddRole,
    ds: list[int],
) -> None:
    ana = add_user("ana")
    propio = add_role("Admins de roles", ["roles.manage"], users=[ana])
    otro = add_role("Lectores")
    jefa = new_client()
    _as(jefa, add_user, "jefa", is_superuser=True)
    jefa.put(f"/api/v1/roles/{propio}/grants/dataset/{ds[2]}", json={"permissions": ["download"]})
    login(client, "ana", USER_PASSWORD)

    dar_view = client.put(
        f"/api/v1/roles/{otro}/grants/dataset/{ds[2]}", json={"permissions": ["view"]}
    )
    dar_edit = client.put(
        f"/api/v1/roles/{otro}/grants/dataset/{ds[2]}", json={"permissions": ["edit"]}
    )
    otro_objeto = client.put(
        f"/api/v1/roles/{otro}/grants/dataset/{ds[3]}", json={"permissions": ["view"]}
    )

    assert dar_view.status_code == 200
    assert dar_edit.status_code == otro_objeto.status_code == 403


def test_ids_accesibles_y_borrado_de_permisos(
    migrated_engine: Engine, add_user: AddUser, add_role: AddRole, client: TestClient
) -> None:
    ana_id = add_user("ana")
    role = add_role("Lectores", users=[ana_id])
    jefa = add_user("jefa", is_superuser=True)
    login(client, "jefa", USER_PASSWORD)
    for object_id, perm in [(1, "view"), (2, "edit"), (3, "download")]:
        client.put(f"/api/v1/roles/{role}/grants/dataset/{object_id}", json={"permissions": [perm]})
    client.put(f"/api/v1/roles/{role}/grants/dashboard/1", json={"permissions": ["view"]})

    with Session(migrated_engine) as db:
        ana = Principal.of(db.get_one(User, ana_id))
        superusuario = Principal.of(db.get_one(User, jefa))

        assert accessible_object_ids(db, ana, ObjectType.DATASET, ObjectPermission.VIEW) == {
            1,
            2,
            3,
        }
        assert accessible_object_ids(db, ana, ObjectType.DATASET, ObjectPermission.DOWNLOAD) == {
            2,
            3,
        }
        assert accessible_object_ids(db, ana, ObjectType.DATASET, ObjectPermission.EDIT) == {2}
        todos = accessible_object_ids(db, superusuario, ObjectType.DATASET, ObjectPermission.EDIT)
        assert todos is None

        delete_object_grants(db, ObjectType.DATASET, 2)
        db.commit()

        assert accessible_object_ids(db, ana, ObjectType.DATASET, ObjectPermission.VIEW) == {1, 3}
        assert accessible_object_ids(db, ana, ObjectType.DASHBOARD, ObjectPermission.VIEW) == {1}
