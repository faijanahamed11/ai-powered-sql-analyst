
import json
import re

from sqlalchemy import text

from app.database import engine


def validate_identifier(value: str) -> str:
    """Allow only safe PostgreSQL identifiers."""
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,62}", value):
        raise ValueError("Invalid database identifier")

    return value


def register_dataset(
    workspace_id: str,
    original_filename: str,
    schema_name: str,
    table_name: str,
    columns_metadata: list,
    row_count: int,
) -> dict:
    """Register an uploaded CSV dataset in the workspace registry."""

    schema_name = validate_identifier(schema_name)
    table_name = validate_identifier(table_name)

    if row_count < 0:
        raise ValueError("Row count cannot be negative")

    with engine.begin() as connection:
        result = connection.execute(
            text("""
                INSERT INTO app_private.csv_datasets (
                    workspace_id,
                    original_filename,
                    schema_name,
                    table_name,
                    columns_metadata,
                    row_count
                )
                SELECT
                    workspace_id,
                    :filename,
                    :schema_name,
                    :table_name,
                    CAST(:columns_metadata AS JSONB),
                    :row_count
                FROM app_private.csv_workspaces
                WHERE workspace_id = CAST(:workspace_id AS UUID)
                  AND is_active = TRUE
                  AND expires_at > NOW()
                RETURNING
                    dataset_id,
                    workspace_id,
                    original_filename,
                    schema_name,
                    table_name,
                    columns_metadata,
                    row_count,
                    created_at
            """),
            {
                "workspace_id": workspace_id,
                "filename": original_filename,
                "schema_name": schema_name,
                "table_name": table_name,
                "columns_metadata": json.dumps(columns_metadata),
                "row_count": row_count,
            },
        ).mappings().one_or_none()

        if result is None:
            raise ValueError("Workspace not found or expired")

        return dict(result)


def get_workspace_datasets(workspace_id: str) -> list:
    """Retrieve all datasets belonging to an active workspace."""

    with engine.connect() as connection:
        result = connection.execute(
            text("""
                SELECT
                    dataset_id,
                    original_filename,
                    schema_name,
                    table_name,
                    columns_metadata,
                    row_count,
                    created_at
                FROM app_private.csv_datasets
                WHERE workspace_id = CAST(:workspace_id AS UUID)
                  AND EXISTS (
                      SELECT 1
                      FROM app_private.csv_workspaces
                      WHERE workspace_id = CAST(:workspace_id AS UUID)
                        AND is_active = TRUE
                        AND expires_at > NOW()
                  )
                ORDER BY created_at DESC
            """),
            {"workspace_id": workspace_id},
        )

        return [dict(row) for row in result.mappings()]


def get_dataset(
    workspace_id: str,
    dataset_id: str,
) -> dict | None:
    """Retrieve one dataset belonging to the specified workspace."""

    with engine.connect() as connection:
        result = connection.execute(
            text("""
                SELECT
                    dataset_id,
                    original_filename,
                    schema_name,
                    table_name,
                    columns_metadata,
                    row_count,
                    created_at
                FROM app_private.csv_datasets
                WHERE dataset_id = CAST(:dataset_id AS UUID)
                  AND workspace_id = CAST(:workspace_id AS UUID)
                  AND EXISTS (
                      SELECT 1
                      FROM app_private.csv_workspaces
                      WHERE workspace_id = CAST(:workspace_id AS UUID)
                        AND is_active = TRUE
                        AND expires_at > NOW()
                  )
            """),
            {
                "workspace_id": workspace_id,
                "dataset_id": dataset_id,
            },
        )

        row = result.mappings().one_or_none()
        return dict(row) if row else None
