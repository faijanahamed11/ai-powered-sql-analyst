
from app.workspace.manager import get_workspace_datasets
from app.workspace.roles import (
    assert_workspace_schema,
    to_uuid,
    validate_identifier,
    workspace_schema_name,
)
from app.workspace.sql_validator import WorkspaceAllowlist


def get_workspace_schema(workspace_id: str) -> dict:
    """
    Inspect only the registered datasets for one active workspace.

    Uses app_private.csv_datasets (scoped by workspace_id) rather than
    inspecting PostgreSQL schemas directly, so other workspaces are
    never read or exposed.
    """

    workspace_uuid = to_uuid(workspace_id)
    datasets = get_workspace_datasets(str(workspace_uuid))
    expected_schema = workspace_schema_name(workspace_uuid)

    tables = []
    allowed_tables: dict[str, set[str]] = {}

    for dataset in datasets:
        assert_workspace_schema(dataset["schema_name"], workspace_uuid)
        table_name = validate_identifier(dataset["table_name"])

        columns = []
        for column in dataset["columns_metadata"] or []:
            column_name = validate_identifier(column["name"])
            columns.append({
                "name": column_name,
                "type": column["type"],
                "nullable": bool(column.get("nullable", True)),
            })

        allowed_tables[table_name] = {
            column["name"] for column in columns
        }

        tables.append({
            "original_filename": dataset["original_filename"],
            "schema_name": dataset["schema_name"],
            "table_name": table_name,
            "columns": columns,
            "row_count": dataset["row_count"],
        })

    return {
        "schema_name": expected_schema,
        "tables": tables,
        "allowlist": WorkspaceAllowlist(expected_schema, allowed_tables),
    }
