from sqlalchemy import text

from app.database import readonly_engine
from app.services.sql_validator import validate_sql


MAX_ROWS = 1000


def execute_sql(sql: str) -> dict:
    # Validate again before execution (defence in depth)
    safe_sql = validate_sql(sql)

    with readonly_engine.connect() as connection:
        result = connection.execute(text(safe_sql))

        columns = list(result.keys())

        # Fetch one extra row to detect whether results were truncated
        fetched_rows = result.mappings().fetchmany(MAX_ROWS + 1)

        truncated = len(fetched_rows) > MAX_ROWS
        rows = [
            dict(row)
            for row in fetched_rows[:MAX_ROWS]
        ]

        return {
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
        }
