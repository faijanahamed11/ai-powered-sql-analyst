import concurrent.futures
import hashlib
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.database import engine
from app.main import app
from app.workspace.cleanup import cleanup_workspace
from app.workspace.csv_processor import MAX_FILE_SIZE
from app.workspace.roles import workspace_schema_name
from app.workspace.session import COOKIE_NAME


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client
        test_client.cookies.clear()


@pytest.fixture
def session_workspace():
    token = f"test_quota_{uuid.uuid4().hex}"
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    workspace_id = uuid.uuid4()

    with engine.begin() as connection:
        connection.execute(
            text("""
                INSERT INTO app_private.csv_workspaces (
                    workspace_id, token_hash, expires_at
                )
                VALUES (:workspace_id, :token_hash, NOW() + INTERVAL '1 hour')
            """),
            {"workspace_id": workspace_id, "token_hash": token_hash},
        )

    yield str(workspace_id), token

    cleanup_workspace(str(workspace_id))


def _upload(client, token, filename, content):
    client.cookies.set(COOKIE_NAME, token)
    return client.post(
        "/workspace/upload",
        files={"file": (filename, content, "text/csv")},
    )


def _datasets(client, token):
    client.cookies.set(COOKIE_NAME, token)
    return client.get("/workspace/datasets")


def test_file_count_quota_and_rollback(client, session_workspace):
    workspace_id, token = session_workspace

    for index in range(10):
        response = _upload(
            client,
            token,
            f"file_{index}.csv",
            b"id,value\n1,a\n",
        )
        assert response.status_code == 200, response.text

    # 11th upload is rejected before any DDL.
    rejected = _upload(client, token, "file_10.csv", b"id,value\n1,b\n")
    assert rejected.status_code == 400
    assert "Maximum 10 CSV files" in rejected.json()["detail"]

    with engine.connect() as connection:
        tables = connection.execute(
            text("""
                SELECT COUNT(*) FROM information_schema.tables
                WHERE table_schema = :schema
            """),
            {"schema": workspace_schema_name(workspace_id)},
        ).scalar()
        assert tables == 10

    datasets = _datasets(client, token)
    assert datasets.status_code == 200
    assert len(datasets.json()["datasets"]) == 10
    assert datasets.json()["quota"]["file_count"] == 10
    assert datasets.json()["quota"]["used_bytes"] == 10 * len(b"id,value\n1,a\n")


def test_file_size_stored_once_outside_column_metadata(
    client,
    session_workspace,
):
    workspace_id, token = session_workspace
    content = b"id,name,active\n1,Alice,true\n2,Bob,false\n"

    response = _upload(client, token, "people.csv", content)
    assert response.status_code == 200
    assert set(response.json()) == {"message", "dataset"}
    assert set(response.json()["dataset"]) == {
        "dataset_id",
        "filename",
        "row_count",
        "columns",
    }
    assert workspace_schema_name(workspace_id) not in response.text

    datasets_body = _datasets(client, token).json()
    assert "workspace_id" not in datasets_body
    assert workspace_schema_name(workspace_id) not in str(datasets_body)

    with engine.connect() as connection:
        row = connection.execute(
            text("""
                SELECT file_size_bytes, columns_metadata
                FROM app_private.csv_datasets
                WHERE workspace_id = :workspace_id
            """),
            {"workspace_id": uuid.UUID(workspace_id)},
        ).mappings().one()

        assert row["file_size_bytes"] == len(content)
        assert all(
            "file_size_bytes" not in column
            for column in row["columns_metadata"]
        )


def test_failed_upload_preserves_existing_datasets(
    client,
    session_workspace,
    monkeypatch,
):
    workspace_id, token = session_workspace

    first = _upload(client, token, "good.csv", b"id\n1\n")
    assert first.status_code == 200

    # Simulate a database failure after a table has been created.
    from app.workspace import storage

    original_execute = storage.Connection.execute

    def fail_on_insert(self, statement, *args, **kwargs):
        if "INSERT INTO" in str(statement) and "csv_datasets" not in str(statement):
            raise RuntimeError("simulated insert failure")
        return original_execute(self, statement, *args, **kwargs)

    monkeypatch.setattr(storage.Connection, "execute", fail_on_insert)

    failed = _upload(client, token, "broken.csv", b"id\n2\n")
    assert failed.status_code == 500

    monkeypatch.undo()

    with engine.connect() as connection:
        tables = connection.execute(
            text("""
                SELECT table_name FROM information_schema.tables
                WHERE table_schema = :schema
            """),
            {"schema": workspace_schema_name(workspace_id)},
        ).scalars().all()
        assert len(tables) == 1

    datasets = _datasets(client, token)
    assert len(datasets.json()["datasets"]) == 1
    assert datasets.json()["datasets"][0]["filename"] == "good.csv"


def test_file_size_row_and_column_limits(client, session_workspace):
    _, token = session_workspace

    too_large = _upload(
        client,
        token,
        "large.csv",
        b"a" * (MAX_FILE_SIZE + 1),
    )
    assert too_large.status_code == 400
    assert "10 MB" in too_large.json()["detail"]

    too_many_columns = _upload(
        client,
        token,
        "wide.csv",
        (",".join(f"c{i}" for i in range(101)) + "\n" + ",".join("1" for _ in range(101)) + "\n").encode(),
    )
    assert too_many_columns.status_code == 400
    assert "100 column" in too_many_columns.json()["detail"]

    too_many_rows = _upload(
        client,
        token,
        "tall.csv",
        b"id\n" + b"1\n" * 100_001,
    )
    assert too_many_rows.status_code == 400
    assert "100,000 row" in too_many_rows.json()["detail"]

    unsupported_type = _upload(client, token, "notes.txt", b"hello\n")
    assert unsupported_type.status_code == 400
    assert "Only CSV files" in unsupported_type.json()["detail"]


def test_total_storage_quota(client, session_workspace):
    workspace_id, token = session_workspace

    # 6 x ~9 MB = ~54 MB > 50 MB total limit, even though each file < 10 MB.
    payload = b"a" * (9 * 1024 * 1024) + b"\n"
    big_csv = b"id,data\n1," + payload
    assert len(big_csv) < MAX_FILE_SIZE

    for index in range(5):
        response = _upload(client, token, f"big_{index}.csv", big_csv)
        assert response.status_code == 200, response.text

        usage = _datasets(client, token).json()["quota"]
        assert usage["used_bytes"] == (index + 1) * len(big_csv)

    rejected = _upload(client, token, "big_5.csv", big_csv)
    assert rejected.status_code == 400
    assert "50 MB" in rejected.json()["detail"]

    datasets = _datasets(client, token)
    assert len(datasets.json()["datasets"]) == 5
    assert datasets.json()["quota"]["used_bytes"] == 5 * len(big_csv)

    with engine.connect() as connection:
        tables = connection.execute(
            text("""
                SELECT COUNT(*) FROM information_schema.tables
                WHERE table_schema = :schema
            """),
            {"schema": workspace_schema_name(workspace_id)},
        ).scalar()
        assert tables == 5


def test_concurrent_first_uploads_do_not_race(client, session_workspace):
    workspace_id, token = session_workspace

    def upload(index):
        return _upload(client, token, f"concurrent_{index}.csv", b"id,value\n1,ok\n")

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        responses = list(executor.map(upload, range(4)))

    assert all(response.status_code == 200 for response in responses), [
        (r.status_code, r.text) for r in responses
    ]

    datasets = _datasets(client, token)
    assert len(datasets.json()["datasets"]) == 4

    with engine.connect() as connection:
        tables = connection.execute(
            text("""
                SELECT COUNT(*) FROM information_schema.tables
                WHERE table_schema = :schema
            """),
            {"schema": workspace_schema_name(workspace_id)},
        ).scalar()
        assert tables == 4


def test_concurrent_uploads_cannot_bypass_file_count_quota(client, session_workspace):
    _, token = session_workspace

    def upload(index):
        return _upload(client, token, f"race_{index}.csv", b"id\n1\n")

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
        responses = list(executor.map(upload, range(12)))

    assert sum(r.status_code == 200 for r in responses) == 10
    assert sum(r.status_code == 400 for r in responses) == 2

    datasets = _datasets(client, token)
    assert len(datasets.json()["datasets"]) == 10
