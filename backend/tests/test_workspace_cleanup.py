import hashlib
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.database import engine
from app.main import app
from app.workspace.cleanup import (
    cleanup_expired_workspaces,
    cleanup_workspace,
)
from app.workspace.csv_processor import process_csv
from app.workspace.roles import (
    verify_workspace_role_membership,
    workspace_role_name,
    workspace_schema_name,
)
from app.workspace.storage import store_csv_dataset


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client
        test_client.cookies.clear()


@pytest.fixture
def workspace_factory():
    made = []

    def create(expired=False):
        workspace_uuid = uuid.uuid4()
        token = f"test_cleanup_{uuid.uuid4().hex}"
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()

        # Create an active workspace first, upload its dataset, then expire it.
        with engine.begin() as connection:
            connection.execute(
                text("""
                    INSERT INTO app_private.csv_workspaces (
                        workspace_id, token_hash, expires_at
                    )
                    VALUES (
                        :workspace_id,
                        :token_hash,
                        NOW() + INTERVAL '1 hour'
                    )
                """),
                {
                    "workspace_id": workspace_uuid,
                    "token_hash": token_hash,
                },
            )

        processed = process_csv(
            filename="cleanup.csv",
            file_content=b"id,amount\n1,10\n",
        )
        store_csv_dataset(
            workspace_id=str(workspace_uuid),
            original_filename=processed["filename"],
            dataframe=processed["dataframe"],
            columns_metadata=processed["columns_metadata"],
            file_size_bytes=15,
        )

        if expired:
            with engine.begin() as connection:
                connection.execute(
                    text("""
                        UPDATE app_private.csv_workspaces
                        SET expires_at = NOW() - INTERVAL '1 minute'
                        WHERE workspace_id = :workspace_id
                    """),
                    {"workspace_id": workspace_uuid},
                )

        made.append(workspace_uuid)
        return str(workspace_uuid), token

    yield create

    for workspace_uuid in reversed(made):
        cleanup_workspace(str(workspace_uuid))


def _schema_exists(schema):
    with engine.connect() as connection:
        return bool(connection.execute(
            text("SELECT 1 FROM information_schema.schemata WHERE schema_name = :s"),
            {"s": schema},
        ).scalar())


def _role_exists(role):
    with engine.connect() as connection:
        return bool(connection.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :r"),
            {"r": role},
        ).scalar())


def _workspace_exists(workspace_id):
    with engine.connect() as connection:
        return bool(connection.execute(
            text("SELECT 1 FROM app_private.csv_workspaces WHERE workspace_id = :w"),
            {"w": uuid.UUID(workspace_id)},
        ).scalar())


def test_expired_cleanup_drops_schema_role_and_metadata_only_for_expired(workspace_factory):
    expired_id, _ = workspace_factory(expired=True)
    active_id, _ = workspace_factory(expired=False)

    expired_schema = workspace_schema_name(expired_id)
    expired_role = workspace_role_name(expired_id)
    active_schema = workspace_schema_name(active_id)

    assert _schema_exists(expired_schema)
    assert verify_workspace_role_membership(expired_id)

    summary = cleanup_expired_workspaces()

    assert summary["cleaned"] >= 1
    assert not _schema_exists(expired_schema)
    assert not _role_exists(expired_role)
    assert not _workspace_exists(expired_id)

    # Active workspace, Olist tables and protected schemas remain intact.
    assert _schema_exists(active_schema)
    assert _workspace_exists(active_id)
    assert _schema_exists("public")
    assert _schema_exists("app_private")

    with engine.connect() as connection:
        olist_tables = connection.execute(
            text("""
                SELECT table_name FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'products'
            """)
        ).scalar()
        assert olist_tables == "products"


def test_cleanup_is_idempotent_and_rejects_invalid_ids(workspace_factory):
    expired_id, _ = workspace_factory(expired=True)

    assert cleanup_workspace(expired_id) is True
    assert cleanup_workspace(expired_id) is False
    assert cleanup_expired_workspaces()["failed"] == 0

    with pytest.raises(ValueError):
        cleanup_workspace("not-a-uuid")


def test_delete_workspace_endpoint_clears_only_current_workspace(client, workspace_factory):
    first_id, first_token = workspace_factory()
    second_id, _ = workspace_factory()

    client.cookies.set("csv_workspace_session", first_token)

    response = client.delete("/workspace")

    assert response.status_code == 200
    assert response.json()["status"] == "cleared"

    assert not _schema_exists(workspace_schema_name(first_id))
    assert not _role_exists(workspace_role_name(first_id))
    assert not _workspace_exists(first_id)

    # Second workspace's schema and role are untouched.
    assert _schema_exists(workspace_schema_name(second_id))
    assert verify_workspace_role_membership(second_id)

    # Repeated request is safe.
    assert client.delete("/workspace").status_code == 400


def test_delete_workspace_without_cookie_returns_400(client):
    response = client.delete("/workspace")
    assert response.status_code == 400
    assert "missing or expired" in response.json()["detail"]
