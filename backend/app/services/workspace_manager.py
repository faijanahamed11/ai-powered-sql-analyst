import re
import uuid

from sqlalchemy import text
from app.database import engine


def create_workspace() -> dict:
    """
    Creates an isolated PostgreSQL schema
    for a new uploaded dataset.
    """

    dataset_id = str(uuid.uuid4())

    # Generate a safe schema name
    schema_name = f"upload_{dataset_id.replace('-', '')[:12]}"

    # Create the schema
    with engine.begin() as connection:
        connection.execute(
            text(f'CREATE SCHEMA "{schema_name}"')
        )

    return {
        "dataset_id": dataset_id,
        "schema_name": schema_name,
    }


def is_valid_schema_name(schema_name: str) -> bool:
    """
    Allows only our generated workspace schema format.
    """

    return bool(
        re.fullmatch(r"upload_[a-f0-9]{12}", schema_name)
    )
