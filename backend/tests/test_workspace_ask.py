
import hashlib
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.database import engine
from app.main import app
from app.workspace.csv_processor import process_csv
from app.workspace.query_executor import (
    WorkspaceQueryError,
    execute_workspace_sql,
)
from app.workspace.roles import (
    revoke_workspace_role,
    quote_identifier,
    workspace_schema_name,
)
from app.workspace.session import COOKIE_NAME
from app.workspace.sql_generator import generate_workspace_sql
from app.workspace.sql_validator import (
    WorkspaceSQLValidationError,
    validate_workspace_sql,
)
from app.workspace.storage import store_csv_dataset


def _make_cookie_token():
    return f"test_ask_session_{uuid.uuid4().hex}"


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client
        test_client.cookies.clear()


@pytest.fixture
def workspace_factory():
    """Create isolated test workspaces with CSV datasets and clean up."""

    made = []

    def create_workspace():
        workspace_uuid = uuid.uuid4()
        token = _make_cookie_token()
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()

        with engine.begin() as connection:
            connection.execute(
                text("""
                    INSERT INTO app_private.csv_workspaces (
                        workspace_id,
                        token_hash,
                        expires_at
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

        made.append(workspace_uuid)
        return str(workspace_uuid), token

    def expire_workspace(workspace_id):
        with engine.begin() as connection:
            connection.execute(
                text("""
                    UPDATE app_private.csv_workspaces
                    SET expires_at = NOW() - INTERVAL '1 minute'
                    WHERE workspace_id = CAST(:workspace_id AS UUID)
                """),
                {"workspace_id": workspace_id},
            )

    def upload_csv(workspace_id, filename, csv_content):
        processed = process_csv(
            filename=filename,
            file_content=csv_content.encode("utf-8"),
        )
        return store_csv_dataset(
            workspace_id=workspace_id,
            original_filename=processed["filename"],
            dataframe=processed["dataframe"],
            columns_metadata=processed["columns_metadata"],
        )

    yield create_workspace, upload_csv, expire_workspace

    for workspace_uuid in reversed(made):
        schema = workspace_schema_name(workspace_uuid)
        revoke_workspace_role(workspace_uuid)
        with engine.begin() as connection:
            connection.execute(
                text(f"DROP SCHEMA IF EXISTS {quote_identifier(schema)} CASCADE")
            )
            connection.execute(
                text("""
                    DELETE FROM app_private.csv_workspaces
                    WHERE workspace_id = :workspace_id
                """),
                {"workspace_id": workspace_uuid},
            )


def _mock_gemini(monkeypatch, sql_response=None, explanation="Test explanation."):
    def fake_sql_generator(prompt):
        if sql_response is None:
            raise AssertionError("Gemini SQL generation should not be called")
        return sql_response

    def fake_explainer(prompt):
        return explanation

    monkeypatch.setattr(
        "app.workspace.sql_generator.generate_response",
        fake_sql_generator,
    )
    monkeypatch.setattr(
        "app.services.result_explainer.generate_response",
        fake_explainer,
    )


def _qualified(dataset):
    return (
        f"{quote_identifier(dataset['schema_name'])}."
        f"{quote_identifier(dataset['table_name'])}"
    )


def test_workspace_a_can_query_own_uploaded_csv(
    client,
    workspace_factory,
    monkeypatch,
):
    create, upload, _ = workspace_factory
    ws_a, token_a = create()
    dataset = upload(
        ws_a,
        "sales.csv",
        "customer_id,amount\n101,50.5\n102,120.0\n",
    )

    sql = (
        f"SELECT customer_id, amount FROM {_qualified(dataset)} "
        "ORDER BY amount DESC"
    )
    _mock_gemini(monkeypatch, sql)

    client.cookies.set(COOKIE_NAME, token_a)
    response = client.post(
        "/workspace/ask",
        json={"question": "Show sales by customer"},
    )

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "question",
        "generated_sql",
        "columns",
        "rows",
        "row_count",
        "truncated",
        "explanation",
    }
    assert body["generated_sql"].upper().startswith("SELECT")
    assert '"csv_workspace"."sales"' in body["generated_sql"]
    assert dataset["schema_name"] not in str(body)
    assert dataset["table_name"] not in str(body)
    assert ws_a not in str(body)
    assert body["columns"] == ["customer_id", "amount"]
    assert body["rows"] == [
        {"customer_id": 102, "amount": 120.0},
        {"customer_id": 101, "amount": 50.5},
    ]
    assert body["row_count"] == 2
    assert body["truncated"] is False
    assert body["explanation"] == "Test explanation."


def test_workspace_a_cannot_query_workspace_b_dataset(
    client,
    workspace_factory,
    monkeypatch,
):
    create, upload, _ = workspace_factory
    ws_a, token_a = create()
    ws_b, _ = create()
    upload(ws_a, "a.csv", "id,val\n1,a\n")
    dataset_b = upload(ws_b, "b.csv", "id,val\n2,b\n")

    sql = f"SELECT * FROM {_qualified(dataset_b)}"
    _mock_gemini(monkeypatch, sql)

    client.cookies.set(COOKIE_NAME, token_a)
    response = client.post(
        "/workspace/ask",
        json={"question": "Read the other workspace data"},
    )

    assert response.status_code == 400
    assert "validated" in response.json()["detail"].lower()

    from app.workspace.schema_inspector import get_workspace_schema

    with pytest.raises(WorkspaceSQLValidationError):
        validate_workspace_sql(
            sql,
            get_workspace_schema(ws_a)["allowlist"],
        )


def test_workspace_a_cannot_query_public_olist_tables(
    client,
    workspace_factory,
    monkeypatch,
):
    create, upload, _ = workspace_factory
    ws_a, token_a = create()
    upload(ws_a, "a.csv", "id,val\n1,a\n")

    from app.workspace.schema_inspector import get_workspace_schema

    allowlist = get_workspace_schema(ws_a)["allowlist"]

    for sql in (
        "SELECT * FROM public.customers LIMIT 1",
        "SELECT * FROM customers LIMIT 1",
    ):
        with pytest.raises(WorkspaceSQLValidationError):
            validate_workspace_sql(sql, allowlist)

    _mock_gemini(monkeypatch, "SELECT * FROM public.customers LIMIT 1")
    client.cookies.set(COOKIE_NAME, token_a)
    response = client.post(
        "/workspace/ask",
        json={"question": "List Olist customers"},
    )
    assert response.status_code == 400


def test_workspace_a_cannot_query_app_private(
    client,
    workspace_factory,
    monkeypatch,
):
    create, upload, _ = workspace_factory
    ws_a, token_a = create()
    upload(ws_a, "a.csv", "id,val\n1,a\n")

    _mock_gemini(
        monkeypatch,
        "SELECT * FROM app_private.csv_workspaces LIMIT 1",
    )
    client.cookies.set(COOKIE_NAME, token_a)
    response = client.post(
        "/workspace/ask",
        json={"question": "Show workspace sessions"},
    )
    assert response.status_code == 400


@pytest.mark.parametrize(
    "make_sql",
    [
        lambda t: f"INSERT INTO {t} (id, val) VALUES (9, 'evil')",
        lambda t: f"UPDATE {t} SET val = 'evil'",
        lambda t: f"DELETE FROM {t}",
        lambda t: f"DROP TABLE {t}",
        lambda t: "CREATE TABLE public.evil_table (id INT)",
        lambda t: f"TRUNCATE TABLE {t}",
        lambda t: f"COPY {t} TO STDOUT",
        lambda t: f"SELECT * INTO {t}_copy FROM {t}",
        lambda t: "SELECT pg_read_file('/etc/passwd')",
        lambda t: "SELECT current_setting('statement_timeout')",
        lambda t: "SELECT set_config('role', 'postgres', false)",
    ],
)
def test_workspace_a_cannot_execute_write_or_unsafe_operations(
    client,
    workspace_factory,
    monkeypatch,
    make_sql,
):
    create, upload, _ = workspace_factory
    ws_a, token_a = create()
    dataset = upload(ws_a, "a.csv", "id,val\n1,a\n")

    from app.workspace.schema_inspector import get_workspace_schema

    schema = get_workspace_schema(ws_a)
    sql = make_sql(_qualified(dataset))

    with pytest.raises(WorkspaceSQLValidationError):
        validate_workspace_sql(sql, schema["allowlist"])

    with pytest.raises(WorkspaceSQLValidationError):
        execute_workspace_sql(sql, ws_a, schema["allowlist"])

    _mock_gemini(monkeypatch, sql)
    client.cookies.set(COOKIE_NAME, token_a)
    response = client.post(
        "/workspace/ask",
        json={"question": "Run this"},
    )
    assert response.status_code == 400

    with engine.connect() as connection:
        count = connection.execute(
            text(f"SELECT count(*) FROM {_qualified(dataset)}")
        ).scalar()
    assert count == 1


def test_multiple_registered_datasets_can_be_joined(
    client,
    workspace_factory,
    monkeypatch,
):
    create, upload, _ = workspace_factory
    ws_a, token_a = create()
    customers = upload(
        ws_a,
        "customers.csv",
        "customer_id,name\n1,Alice\n2,Bob\n",
    )
    orders = upload(
        ws_a,
        "orders.csv",
        "order_id,customer_id,total\n10,1,75.0\n11,1,25.0\n12,2,40.0\n",
    )

    sql = (
        f"SELECT c.name, SUM(o.total) AS total_spent "
        f"FROM {_qualified(customers)} c "
        f"JOIN {_qualified(orders)} o "
        "ON c.customer_id = o.customer_id "
        "GROUP BY c.name ORDER BY total_spent DESC"
    )
    _mock_gemini(monkeypatch, sql)

    client.cookies.set(COOKIE_NAME, token_a)
    response = client.post(
        "/workspace/ask",
        json={"question": "Total spending by customer"},
    )

    assert response.status_code == 200
    assert response.json()["rows"] == [
        {"name": "Alice", "total_spent": 100.0},
        {"name": "Bob", "total_spent": 40.0},
    ]


def test_ctes_work_without_bypassing_table_restrictions(
    client,
    workspace_factory,
    monkeypatch,
):
    create, upload, _ = workspace_factory
    ws_a, token_a = create()
    ws_b, _ = create()
    dataset_a = upload(ws_a, "a.csv", "id,val\n1,10\n2,20\n")
    dataset_b = upload(ws_b, "b.csv", "id,val\n3,30\n")

    from app.workspace.schema_inspector import get_workspace_schema

    allowlist_a = get_workspace_schema(ws_a)["allowlist"]

    valid_cte = (
        "WITH filtered AS ("
        f"SELECT id, val FROM {_qualified(dataset_a)} WHERE val >= 20"
        ") SELECT * FROM filtered"
    )
    assert validate_workspace_sql(valid_cte, allowlist_a)

    _mock_gemini(monkeypatch, valid_cte)
    client.cookies.set(COOKIE_NAME, token_a)
    response = client.post(
        "/workspace/ask",
        json={"question": "Show values of at least 20"},
    )
    assert response.status_code == 200
    assert response.json()["rows"] == [{"id": 2, "val": 20}]

    for bad_cte in (
        "WITH leak AS (SELECT * FROM public.customers) SELECT * FROM leak",
        "WITH leak AS (SELECT * FROM app_private.csv_datasets) SELECT * FROM leak",
        f"WITH leak AS (SELECT * FROM {_qualified(dataset_b)}) SELECT * FROM leak",
        "WITH val AS (SELECT 1) SELECT * FROM val",
    ):
        with pytest.raises(WorkspaceSQLValidationError):
            validate_workspace_sql(bad_cte, allowlist_a)


def test_queries_exceeding_row_limit_are_truncated(
    client,
    workspace_factory,
    monkeypatch,
):
    create, upload, _ = workspace_factory
    ws_a, token_a = create()
    rows = "\n".join(f"{i},value_{i}" for i in range(1, 1006))
    dataset = upload(
        ws_a,
        "large.csv",
        f"id,label\n{rows}\n",
    )

    from app.workspace.schema_inspector import get_workspace_schema

    sql = f"SELECT * FROM {_qualified(dataset)}"
    result = execute_workspace_sql(
        sql,
        ws_a,
        get_workspace_schema(ws_a)["allowlist"],
    )
    assert result["row_count"] == 1000
    assert result["truncated"] is True
    assert len(result["rows"]) == 1000

    _mock_gemini(monkeypatch, sql)
    client.cookies.set(COOKIE_NAME, token_a)
    response = client.post(
        "/workspace/ask",
        json={"question": "Show all rows"},
    )
    assert response.status_code == 200
    assert response.json()["row_count"] == 1000
    assert response.json()["truncated"] is True


def test_expired_and_empty_workspaces_are_rejected(
    client,
    workspace_factory,
    monkeypatch,
):
    create, upload, expire_workspace = workspace_factory

    _mock_gemini(monkeypatch, None)
    response = client.post(
        "/workspace/ask",
        json={"question": "Anything"},
    )
    assert response.status_code == 400
    assert "missing or expired" in response.json()["detail"].lower()

    ws, token = create()
    client.cookies.set(COOKIE_NAME, token)
    response = client.post(
        "/workspace/ask",
        json={"question": "Anything"},
    )
    assert response.status_code == 400
    assert "no csv datasets" in response.json()["detail"].lower()

    expired_ws, expired_token = create()
    upload(expired_ws, "expired.csv", "id,val\n1,a\n")
    expire_workspace(expired_ws)
    client.cookies.set(COOKIE_NAME, expired_token)
    response = client.post(
        "/workspace/ask",
        json={"question": "Anything"},
    )
    assert response.status_code == 400
    assert "missing or expired" in response.json()["detail"].lower()


def test_clarification_and_ai_failure_handling(
    client,
    workspace_factory,
    monkeypatch,
):
    create, upload, _ = workspace_factory
    ws_a, token_a = create()
    upload(ws_a, "a.csv", "id,val\n1,a\n")

    _mock_gemini(
        monkeypatch,
        "CLARIFICATION_NEEDED: Which column should be summed?",
    )
    client.cookies.set(COOKIE_NAME, token_a)
    response = client.post(
        "/workspace/ask",
        json={"question": "Sum the values"},
    )
    assert response.status_code == 400
    assert "ambiguous" in response.json()["detail"].lower()

    def failing_gemini(prompt):
        raise RuntimeError("Upstream provider unavailable")

    monkeypatch.setattr(
        "app.workspace.sql_generator.generate_response",
        failing_gemini,
    )
    response = client.post(
        "/workspace/ask",
        json={"question": "Show everything"},
    )
    assert response.status_code == 503
    assert "AI service" in response.json()["detail"]


def test_workspace_generator_rejects_ambiguous_or_invalid_questions(
    workspace_factory,
    monkeypatch,
):
    create, upload, _ = workspace_factory
    ws_a, _ = create()
    dataset = upload(ws_a, "a.csv", "id,val\n1,10\n")

    from app.workspace.schema_inspector import get_workspace_schema

    schema = get_workspace_schema(ws_a)

    with pytest.raises(ValueError):
        generate_workspace_sql("", schema)

    with pytest.raises(ValueError):
        generate_workspace_sql("x" * 1001, schema)

    monkeypatch.setattr(
        "app.workspace.sql_generator.generate_response",
        lambda prompt: "CLARIFICATION_NEEDED: Which table?",
    )
    with pytest.raises(ValueError, match="ambiguous"):
        generate_workspace_sql("Compare with last year", schema)

    monkeypatch.setattr(
        "app.workspace.sql_generator.generate_response",
        lambda prompt: f"SELECT * FROM {_qualified(dataset)}",
    )
    assert generate_workspace_sql("Show rows", schema).startswith("SELECT")


def test_workspace_query_error_is_user_friendly(workspace_factory, monkeypatch):
    create, upload, _ = workspace_factory
    ws_a, _ = create()
    upload(ws_a, "a.csv", "id,val\n1,10\n")

    from app.workspace.schema_inspector import get_workspace_schema

    schema = get_workspace_schema(ws_a)

    sql = f"SELECT * FROM {_qualified(schema['tables'][0])}"

    def raise_db_error(pg_error):
        def _raise(*args, **kwargs):
            from sqlalchemy.exc import DBAPIError
            raise DBAPIError("SELECT 1", {}, pg_error("failure"))
        return _raise

    from psycopg.errors import InsufficientPrivilege, QueryCanceled

    monkeypatch.setattr(
        "app.workspace.query_executor.workspace_query_transaction",
        raise_db_error(QueryCanceled),
    )
    with pytest.raises(WorkspaceQueryError, match="took too long"):
        execute_workspace_sql(sql, ws_a, schema["allowlist"])

    monkeypatch.setattr(
        "app.workspace.query_executor.workspace_query_transaction",
        raise_db_error(InsufficientPrivilege),
    )
    with pytest.raises(WorkspaceQueryError, match="could not be completed"):
        execute_workspace_sql(sql, ws_a, schema["allowlist"])


def test_workspace_datasets_endpoint_lists_only_current_workspace(
    client,
    workspace_factory,
):
    create, upload, expire_workspace = workspace_factory
    ws_a, token_a = create()
    ws_b, _ = create()

    upload(ws_a, "sales.csv", "id,amount\n1,42\n")
    upload(ws_b, "secret.csv", "id,secret\n9,hidden\n")

    client.cookies.set(COOKIE_NAME, token_a)
    response = client.get("/workspace/datasets")

    assert response.status_code == 200
    body = response.json()
    assert "workspace_id" not in body
    assert len(body["datasets"]) == 1
    assert body["datasets"][0]["filename"] == "sales.csv"
    assert body["datasets"][0]["row_count"] == 1
    assert {c["name"] for c in body["datasets"][0]["columns"]} == {
        "id",
        "amount",
    }
    assert "schema_name" not in body["datasets"][0]
    assert "table_name" not in body["datasets"][0]

    expire_workspace(ws_a)
    expired_response = client.get("/workspace/datasets")
    assert expired_response.status_code == 400
    assert "missing or expired" in expired_response.json()["detail"].lower()


def test_existing_olist_functionality_remains_intact(client):
    home = client.get("/")
    assert home.status_code == 200
    assert home.json() == {"message": "AI SQL Analyst API is running"}

    schema = client.get("/schema")
    assert schema.status_code == 200
    assert len(schema.json()["tables"]) == 8

    paths = set(app.openapi()["paths"])
    assert "/ask" in paths
    assert "/workspace/ask" in paths


def test_generated_sql_uses_validated_query_with_sanitized_identifiers(
    client,
    workspace_factory,
    monkeypatch,
):
    create, upload, _ = workspace_factory
    ws, token = create()
    dataset = upload(
        ws,
        "Sales Report (2024).csv",
        "region,amount\nNorth,10\nSouth,20\n",
    )

    raw_sql = (
        f"SELECT \"{dataset['schema_name']}\".\"{dataset['table_name']}\".\"region\", "
        f"SUM(\"{dataset['schema_name']}\".\"{dataset['table_name']}\".\"amount\") "
        f"AS total FROM \"{dataset['schema_name']}\".\"{dataset['table_name']}\" "
        "GROUP BY \"region\" ORDER BY total DESC"
    )
    _mock_gemini(monkeypatch, raw_sql)

    client.cookies.set(COOKIE_NAME, token)
    response = client.post("/workspace/ask", json={"question": "Sales by region"})

    assert response.status_code == 200
    generated_sql = response.json()["generated_sql"]
    assert '"csv_workspace"."sales_report_2024"' in generated_sql
    assert "GROUP BY" in generated_sql
    assert "ORDER BY total DESC" in generated_sql
    assert dataset["schema_name"] not in generated_sql
    assert dataset["table_name"] not in generated_sql
    assert ws not in generated_sql
    assert ws.replace("-", "") not in generated_sql
    assert "ws_ro_" not in generated_sql
    assert "ws_query_runner" not in generated_sql

    # The returned SQL must be derived from the exact validated query.
    from app.workspace.schema_inspector import get_workspace_schema
    from app.workspace.sql_validator import (
        build_table_display_names,
        format_validated_sql_for_display,
    )

    schema = get_workspace_schema(ws)
    validated_sql = validate_workspace_sql(raw_sql, schema["allowlist"])
    expected = format_validated_sql_for_display(
        validated_sql,
        schema["allowlist"],
        build_table_display_names(schema["tables"]),
    )
    assert generated_sql == expected


def test_generated_sql_rejects_unvalidated_gemini_output(
    client,
    workspace_factory,
    monkeypatch,
):
    create, upload, _ = workspace_factory
    ws, token = create()
    dataset = upload(ws, "sales.csv", "id,amount\n1,10\n")

    _mock_gemini(monkeypatch, "DROP TABLE public.products")

    client.cookies.set(COOKIE_NAME, token)
    response = client.post("/workspace/ask", json={"question": "Delete products"})

    assert response.status_code == 400
    assert "generated_sql" not in response.json()
    assert dataset["table_name"] not in str(response.json())


def test_generated_sql_friendly_names_avoid_collisions(
    client,
    workspace_factory,
    monkeypatch,
):
    create, upload, _ = workspace_factory
    ws, token = create()
    upload(ws, "sales.csv", "region,amount\nNorth,10\n")
    upload(ws, "sales.csv", "region,quantity\nNorth,3\n")

    from app.workspace.schema_inspector import get_workspace_schema
    from app.workspace.sql_validator import (
        build_table_display_names,
        format_validated_sql_for_display,
    )

    schema = get_workspace_schema(ws)
    names = build_table_display_names(schema["tables"])
    assert set(names.values()) == {"sales", "sales_2"}

    internal_tables = [
        f'"{schema["schema_name"]}"."{table["table_name"]}"'
        for table in schema["tables"]
    ]
    sql = (
        f"SELECT region FROM {internal_tables[0]} "
        f"UNION ALL SELECT region FROM {internal_tables[1]}"
    )
    validated = validate_workspace_sql(sql, schema["allowlist"])
    display_sql = format_validated_sql_for_display(
        validated,
        schema["allowlist"],
        names,
    )
    assert '"csv_workspace"."sales"' in display_sql
    assert '"csv_workspace"."sales_2"' in display_sql
    assert all(table["table_name"] not in display_sql for table in schema["tables"])


def test_execute_workspace_sql_returns_validated_sql(
    workspace_factory,
):
    create, upload, _ = workspace_factory
    ws, _ = create()
    dataset = upload(ws, "sales.csv", "id,amount\n1,42\n")

    sql = f"SELECT id, amount FROM {_qualified(dataset)} ORDER BY amount DESC"
    from app.workspace.schema_inspector import get_workspace_schema

    schema = get_workspace_schema(ws)
    result = execute_workspace_sql(sql, ws, schema["allowlist"])
    assert result["generated_sql"] == validate_workspace_sql(
        sql,
        schema["allowlist"],
    )
