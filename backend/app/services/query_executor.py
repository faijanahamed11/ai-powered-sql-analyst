
from sqlalchemy import text

from app.database import readonly_engine
from app.services.sql_validator import validate_sql


MAX_ROWS = 1000


def execute_sql(sql: str) -> dict:
    # 1. Validate SQL before execution
    safe_sql = validate_sql(sql)

    # 2. Open read-only database connection
    with readonly_engine.connect() as connection:

        # 3. Start an explicit read-only transaction
        with connection.begin():

            connection.execute(
                text("SET TRANSACTION READ ONLY")
            )

            # 4. Execute validated SQL
            result = connection.execute(text(safe_sql))

            columns = list(result.keys())

            # 5. Fetch one extra row to detect truncation
            fetched_rows = result.mappings().fetchmany(
                MAX_ROWS + 1
            )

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
