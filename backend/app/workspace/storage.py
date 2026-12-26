
import re
import uuid
import json
from pathlib import Path

import pandas as pd
from sqlalchemy import text

from app.database import engine
from app.workspace.roles import grant_dataset_access_on_connection


ALLOWED_TYPES = {
    "TEXT",
    "BIGINT",
    "DOUBLE PRECISION",
    "BOOLEAN",
}

READONLY_ROLE = "analyst_reader"


def quote_identifier(value: str) -> str:
    """Validate and quote PostgreSQL identifiers."""

    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,62}", value):
        raise ValueError("Invalid PostgreSQL identifier")

    return f'"{value}"'


def create_table_name(filename: str) -> str:
    """Generate a safe, unique table name."""

    stem = Path(filename).stem.lower()
    stem = re.sub(r"[^a-z0-9_]", "_", stem)
    stem = re.sub(r"_+", "_", stem).strip("_")

    if not stem:
        stem = "dataset"

    return f"{stem[:40]}_{uuid.uuid4().hex[:8]}"


def convert_value(value):
    """Convert Pandas values into PostgreSQL-compatible values."""

    if pd.isna(value):
        return None

    if hasattr(value, "item"):
        return value.item()

    return value


def store_csv_dataset(
    workspace_id: str,
    original_filename: str,
    dataframe: pd.DataFrame,
    columns_metadata: list,
) -> dict:
    """
    Create an isolated workspace schema, create a table,
    insert CSV records and register the dataset.
    """

    try:
        workspace_uuid = uuid.UUID(workspace_id)
    except ValueError:
        raise ValueError("Invalid workspace ID")

    if dataframe.empty:
        raise ValueError("Cannot store an empty dataset")

    if not columns_metadata:
        raise ValueError("CSV column metadata is missing")

    schema_name = f"ws_{workspace_uuid.hex}"

    table_name = create_table_name(original_filename)

    quoted_schema = quote_identifier(schema_name)
    quoted_table = quote_identifier(table_name)

    column_definitions = []

    for column in columns_metadata:
        name = column["name"]
        column_type = column["type"]

        if name not in dataframe.columns:
            raise ValueError(f"Missing CSV column: {name}")

        if column_type not in ALLOWED_TYPES:
            raise ValueError(f"Unsupported column type: {column_type}")

        quoted_column = quote_identifier(name)

        column_definitions.append(
            f"{quoted_column} {column_type}"
        )

    create_table_sql = f"""
        CREATE TABLE {quoted_schema}.{quoted_table} (
            {", ".join(column_definitions)}
        )
    """

    insert_columns = [
        column["name"] for column in columns_metadata
    ]

    quoted_columns = ", ".join(
        quote_identifier(column)
        for column in insert_columns
    )

    placeholders = ", ".join(
        f":v{i}" for i in range(len(insert_columns))
    )

    insert_sql = text(f"""
        INSERT INTO {quoted_schema}.{quoted_table}
        ({quoted_columns})
        VALUES ({placeholders})
    """)

    records = []

    for row in dataframe[insert_columns].itertuples(
        index=False,
        name=None,
    ):
        records.append({
            f"v{i}": convert_value(value)
            for i, value in enumerate(row)
        })

    with engine.begin() as connection:

        # Confirm workspace is still active.
        workspace_exists = connection.execute(
            text("""
                SELECT 1
                FROM app_private.csv_workspaces
                WHERE workspace_id = :workspace_id
                  AND is_active = TRUE
                  AND expires_at > NOW()
            """),
            {"workspace_id": workspace_uuid},
        ).scalar_one_or_none()

        if not workspace_exists:
            raise ValueError("Workspace not found or expired")

        # Create workspace-specific schema.
        connection.execute(
            text(f"CREATE SCHEMA IF NOT EXISTS {quoted_schema}")
        )

        # Create the CSV table.
        connection.execute(text(create_table_sql))

        
        # Insert CSV records in batches.
        batch_size = 1000

        for start in range(0, len(records), batch_size):
            batch = records[start:start + batch_size]
            connection.execute(insert_sql, batch)

        # Register the dataset.
        dataset = connection.execute(
            text("""
                INSERT INTO app_private.csv_datasets (
                    workspace_id,
                    original_filename,
                    schema_name,
                    table_name,
                    columns_metadata,
                    row_count
                )
                VALUES (
                    :workspace_id,
                    :filename,
                    :schema_name,
                    :table_name,
                    CAST(:columns_metadata AS JSONB),
                    :row_count
                )
                RETURNING dataset_id
            """),
            {
                "workspace_id": workspace_uuid,
                "filename": original_filename,
                "schema_name": schema_name,
                "table_name": table_name,
                "columns_metadata": json.dumps(columns_metadata),
                "row_count": len(dataframe),
            },
        ).mappings().one()

        # Scope the workspace NOLOGIN role to its own schema and table.
        grant_dataset_access_on_connection(
            connection,
            workspace_uuid,
            schema_name,
            table_name,
        )

    return {
        "dataset_id": str(dataset["dataset_id"]),
        "workspace_id": str(workspace_uuid),
        "filename": original_filename,
        "schema_name": schema_name,
        "table_name": table_name,
        "row_count": len(dataframe),
        "columns_metadata": columns_metadata,
    }
