from sqlalchemy import text
from app.database import readonly_engine

with readonly_engine.connect() as connection:
    result = connection.execute(
        text("SELECT COUNT(*) FROM customers")
    )

    print("Customer count:", result.scalar())
    print("Read-only connection successful!")

try:
    with readonly_engine.begin() as connection:
        connection.execute(
            text("DELETE FROM customers")
        )
except Exception as error:
    print("Write blocked:", type(error).__name__)