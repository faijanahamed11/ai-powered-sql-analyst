from app.database import engine, readonly_engine
from sqlalchemy import text


def check_connection(name, db_engine):
    try:
        with db_engine.connect() as conn:
            result = conn.execute(text("""
                SELECT
                    current_database(),
                    current_user,
                    has_table_privilege(
                        current_user,
                        'public.customers',
                        'SELECT'
                    ),
                    has_table_privilege(
                        current_user,
                        'public.customers',
                        'INSERT'
                    )
            """))

            database, user, can_select, can_insert = result.fetchone()

            print(f"\n{name}: SUCCESS")
            print("Database:", database)
            print("User:", user)
            print("SELECT permission:", can_select)
            print("INSERT permission:", can_insert)

            if name == "READ-ONLY":
                print(
                    "Default transaction read-only:",
                    conn.execute(
                        text("SHOW default_transaction_read_only")
                    ).scalar()
                )

                print(
                    "Current transaction read-only:",
                    conn.execute(
                        text("SHOW transaction_read_only")
                    ).scalar()
                )

    except Exception as error:
        print(f"\n{name}: FAILED")
        print(type(error).__name__, str(error))


check_connection("NORMAL", engine)
check_connection("READ-ONLY", readonly_engine)

print("\nTesting explicit read-only transaction...")

try:
    with readonly_engine.connect() as conn:
        with conn.begin():
            conn.execute(text("SET TRANSACTION READ ONLY"))

            status = conn.execute(
                text("SHOW transaction_read_only")
            ).scalar()

            print("Transaction read-only:", status)

except Exception as error:
    print("Test failed:", error)
