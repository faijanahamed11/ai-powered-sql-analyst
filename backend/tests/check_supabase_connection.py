from sqlalchemy import create_engine, text
from app.database import settings

def test_connection(name, database_url, readonly=False):
    engine = create_engine(
        database_url,
        connect_args={
            "connect_timeout": 10,
            "options": (
                "-c default_transaction_read_only=on"
                if readonly else ""
            ),
        },
    )

    try:
        with engine.connect() as connection:
            result = connection.execute(
                text("""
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
                """)
            )

            database, user, can_select, can_insert = result.fetchone()

            print(f"\n{name} connection successful!")
            print("Database:", database)
            print("User:", user)
            print("Can SELECT:", can_select)
            print("Can INSERT:", can_insert)

            if readonly:
                read_only = connection.execute(
                    text("SHOW transaction_read_only")
                ).scalar()

                print("Transaction read-only:", read_only)

    except Exception as error:
        print(f"\n{name} connection failed!")
        print(type(error).__name__, str(error))

    finally:
        engine.dispose()


test_connection(
    "NORMAL",
    settings.DATABASE_URL
)

test_connection(
    "READ-ONLY",
    settings.READONLY_DATABASE_URL,
    readonly=True
)
