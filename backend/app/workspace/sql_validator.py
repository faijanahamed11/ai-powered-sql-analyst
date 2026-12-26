
import sqlglot
from sqlglot import exp

from app.workspace.roles import validate_identifier


class WorkspaceSQLValidationError(Exception):
    """Raised when generated SQL is not safe for the current workspace."""


# Only explicitly known, side-effect-free PostgreSQL functions are allowed.
# Unknown functions (exp.Anonymous) and all administrative/file/network
# functions are rejected by default.
ALLOWED_FUNCTIONS = frozenset({
    "count", "sum", "avg", "min", "max", "string_agg", "array_agg",
    "bool_and", "bool_or", "every", "stddev", "variance", "corr",
    "covar_pop", "covar_samp", "percentile_cont", "percentile_disc",
    "row_number", "rank", "dense_rank", "ntile", "lag", "lead",
    "first_value", "last_value", "coalesce", "nullif", "greatest",
    "least", "abs", "round", "ceil", "ceiling", "floor", "trunc",
    "power", "sqrt", "sign", "exp", "ln", "log", "lower", "upper",
    "initcap", "length", "char_length", "character_length", "trim",
    "btrim", "ltrim", "rtrim", "left", "right", "substring", "substr",
    "replace", "split_part", "strpos", "position", "concat",
    "concat_ws", "repeat", "reverse", "translate", "lpad", "rpad",
    "to_char", "to_number", "to_date", "to_timestamp", "make_date",
    "make_interval", "date_trunc", "date_part", "extract", "age",
    "current_date", "current_timestamp", "cast", "try_cast", "case",
    "if", "cardinality", "array_length", "unnest", "json_extract",
    "json_extract_scalar", "jsonb_extract_path_text",
})


DISALLOWED_EXPRESSIONS = (
    exp.DML,
    exp.DDL,
    exp.Alter,
    exp.Create,
    exp.Drop,
    exp.TruncateTable,
    exp.Transaction,
    exp.Set,
    exp.Grant,
    exp.Revoke,
    exp.Command,
    exp.Into,
    exp.Lock,
    exp.LockingStatement,
)


class WorkspaceAllowlist:
    """Registered schema, tables and columns for one active workspace."""

    def __init__(
        self,
        schema_name: str,
        tables: dict[str, set[str]],
    ):
        validate_identifier(schema_name)
        self.schema_name = schema_name
        self.tables = {
            validate_identifier(table): {
                validate_identifier(column)
                for column in columns
            }
            for table, columns in tables.items()
        }


def validate_workspace_sql(
    sql: str,
    allowlist: WorkspaceAllowlist,
) -> str:
    """
    Parse and validate a single read-only SELECT query against the exact
    registered tables of one workspace.
    """

    if not sql or not sql.strip():
        raise WorkspaceSQLValidationError("SQL query cannot be empty")

    try:
        statements = sqlglot.parse(sql, read="postgres")
    except sqlglot.errors.ParseError as error:
        raise WorkspaceSQLValidationError("Invalid SQL syntax") from error

    if len(statements) != 1 or statements[0] is None:
        raise WorkspaceSQLValidationError(
            "Only one SQL statement is allowed"
        )

    parsed = statements[0]

    if not isinstance(parsed, (exp.Select, exp.SetOperation)):
        raise WorkspaceSQLValidationError(
            "Only SELECT queries are allowed"
        )

    if isinstance(parsed, exp.Select) and parsed.args.get("into"):
        raise WorkspaceSQLValidationError("SELECT INTO is not allowed")

    # Reject write/DDL/administrative constructs anywhere in the AST,
    # including inside CTEs or subqueries.
    for node in parsed.walk():
        if isinstance(node, DISALLOWED_EXPRESSIONS):
            raise WorkspaceSQLValidationError(
                "Only read-only SELECT queries are allowed"
            )

        if isinstance(node, exp.Func):
            func_name = node.sql_name().lower()

            if func_name not in ALLOWED_FUNCTIONS:
                raise WorkspaceSQLValidationError(
                    "Unsupported or unsafe SQL function"
                )

    cte_names = {
        cte.alias_or_name.lower()
        for cte in parsed.find_all(exp.CTE)
    }

    # CTE aliases must not shadow registered tables or columns.
    registered_names = {
        name.lower()
        for name in allowlist.tables
    }
    registered_names.update(
        column.lower()
        for columns in allowlist.tables.values()
        for column in columns
    )

    if cte_names.intersection(registered_names):
        raise WorkspaceSQLValidationError(
            "CTE names cannot shadow registered tables or columns"
        )

    table_aliases: dict[str, str] = {}

    for table in parsed.find_all(exp.Table):
        if table.catalog:
            raise WorkspaceSQLValidationError(
                "Cross-database queries are not allowed"
            )

        if table.args.get("hints") or table.args.get("laterals"):
            raise WorkspaceSQLValidationError(
                "Unsupported table reference"
            )

        table_db = table.db
        table_name = table.name

        if table_db:
            if table_db != allowlist.schema_name:
                raise WorkspaceSQLValidationError(
                    "Only this workspace's registered schema is allowed"
                )

            if table_name.lower() in cte_names:
                raise WorkspaceSQLValidationError(
                    "CTE names cannot be schema-qualified"
                )

            if table_name not in allowlist.tables:
                raise WorkspaceSQLValidationError(
                    "Table is not registered in this workspace"
                )

            alias = table.alias or table_name
            table_aliases[alias.lower()] = table_name

        elif table_name.lower() in cte_names:
            continue

        else:
            raise WorkspaceSQLValidationError(
                "All database tables must be schema-qualified"
            )

    # Validate qualified column references against registered columns.
    for column in parsed.find_all(exp.Column):
        if not column.table:
            continue

        qualifier = column.table.lower()

        if qualifier in cte_names:
            continue

        if column.db and column.db != allowlist.schema_name:
            raise WorkspaceSQLValidationError(
                "Only this workspace's registered schema is allowed"
            )

        table_name = table_aliases.get(qualifier)

        if table_name is None:
            raise WorkspaceSQLValidationError(
                "Unknown table qualifier in query"
            )

        allowed_columns = {
            name.lower() for name in allowlist.tables[table_name]
        }

        if column.name.lower() not in allowed_columns:
            raise WorkspaceSQLValidationError(
                "Column is not registered in this workspace"
            )

    return parsed.sql(dialect="postgres")
