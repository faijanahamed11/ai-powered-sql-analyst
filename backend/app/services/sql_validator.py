import sqlglot
from sqlglot import exp

from app.services.schema_inspector import get_table_names


class SQLValidationError(Exception):
    pass


def validate_sql(sql: str) -> str:
    if not sql or not sql.strip():
        raise SQLValidationError("SQL query cannot be empty")

    try:
        statements = sqlglot.parse(sql, read="postgres")
    except sqlglot.errors.ParseError as error:
        raise SQLValidationError("Invalid SQL syntax") from error

    # Reject multiple statements
    if len(statements) != 1 or statements[0] is None:
        raise SQLValidationError("Only one SQL statement is allowed")

    parsed = statements[0]

    # Only read-only query structures are allowed
    if not isinstance(parsed, exp.Query):
        raise SQLValidationError("Only SELECT queries are allowed")

    # Reject SELECT INTO, which can create a table
    if isinstance(parsed, exp.Select) and parsed.args.get("into"):
        raise SQLValidationError("SELECT INTO is not allowed")

    # Check tables against our actual database schema
    allowed_tables = {
        table.lower() for table in get_table_names()
    }

    # Collect CTE names so they aren't mistaken for database tables
    cte_names = {
        cte.alias_or_name.lower()
        for cte in parsed.find_all(exp.CTE)
    }

    for table in parsed.find_all(exp.Table):
        table_name = table.name.lower()

        if table.catalog:
            raise SQLValidationError("Cross-database queries are not allowed")

        if table.db and table.db.lower() != "public":
            raise SQLValidationError("Only the public schema is allowed")

        if table_name in cte_names:
            continue

        if table_name not in allowed_tables:
            raise SQLValidationError(
                f"Table '{table.name}' does not exist or is not allowed"
            )

    return parsed.sql(dialect="postgres")
