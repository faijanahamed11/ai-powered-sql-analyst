from app.services.sql_generator import clean_sql


def test_clean_sql():
    assert clean_sql("SELECT * FROM customers;") == (
        "SELECT * FROM customers;"
    )


def test_clean_sql_with_markdown():
    response = "```sql\nSELECT * FROM customers;\n```"
    assert clean_sql(response) == "SELECT * FROM customers;"


def test_clean_sql_with_whitespace():
    response = "  \nSELECT * FROM customers;\n  "
    assert clean_sql(response) == "SELECT * FROM customers;"