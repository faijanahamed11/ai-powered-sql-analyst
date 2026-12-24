import pytest

from app.services.sql_validator import (
    validate_sql,
    SQLValidationError,
)


def test_valid_select():
    sql = "SELECT * FROM customers"
    result = validate_sql(sql)

    assert "SELECT" in result.upper()
    assert "customers" in result


def test_valid_join():
    sql = """
    SELECT c.first_name, o.total_amount
    FROM customers c
    JOIN orders o ON c.customer_id = o.customer_id
    """

    result = validate_sql(sql)
    assert "JOIN" in result.upper()


def test_reject_insert():
    with pytest.raises(SQLValidationError):
        validate_sql(
            "INSERT INTO customers (first_name) VALUES ('John')"
        )


def test_reject_delete():
    with pytest.raises(SQLValidationError):
        validate_sql("DELETE FROM customers")


def test_reject_multiple_statements():
    with pytest.raises(SQLValidationError):
        validate_sql(
            "SELECT * FROM customers; DELETE FROM customers;"
        )


def test_reject_unknown_table():
    with pytest.raises(SQLValidationError):
        validate_sql("SELECT * FROM secret_table")


def test_reject_empty_query():
    with pytest.raises(SQLValidationError):
        validate_sql("")
