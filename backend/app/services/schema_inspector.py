from sqlalchemy import inspect

from app.database import engine


def get_table_names():

    inspector = inspect(engine)

    tables = inspector.get_table_names()

    return tables


def get_table_columns(table_name):

    inspector = inspect(engine)

    columns = inspector.get_columns(table_name)

    column_details = []

    for column in columns:

        column_details.append({
            "name": column["name"],
            "type": str(column["type"]),
            "nullable": column["nullable"],
            "default": column["default"]
        })

    return column_details


def get_primary_keys(table_name):

    inspector = inspect(engine)

    primary_key = inspector.get_pk_constraint(table_name)

    return primary_key["constrained_columns"]


def get_foreign_keys(table_name):

    inspector = inspect(engine)

    foreign_keys = inspector.get_foreign_keys(table_name)

    foreign_key_details = []

    for fk in foreign_keys:

        foreign_key_details.append({
            "column": fk["constrained_columns"],
            "references_table": fk["referred_table"],
            "references_column": fk["referred_columns"]
        })

    return foreign_key_details


def get_complete_schema():

    inspector = inspect(engine)

    table_names = inspector.get_table_names()

    schema = {}

    for table_name in table_names:

        columns = get_table_columns(table_name)

        primary_keys = get_primary_keys(table_name)

        foreign_keys = get_foreign_keys(table_name)

        schema[table_name] = {
            "columns": columns,
            "primary_keys": primary_keys,
            "foreign_keys": foreign_keys
        }

    return {
        "database": engine.url.database,
        "tables": schema
    }
