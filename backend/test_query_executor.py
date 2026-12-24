from app.services.query_executor import execute_sql

query = """
SELECT
    customer_id,
    first_name,
    last_name,
    email
FROM customers
LIMIT 5;
"""

try:
    result = execute_sql(query)

    print("Columns:", result["columns"])
    print("Rows:", result["rows"])
    print("Row count:", result["row_count"])
    print("Truncated:", result["truncated"])

except Exception as error:
    print("Execution failed:", type(error).__name__, str(error))
