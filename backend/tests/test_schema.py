
from app.services.schema_inspector import (
    get_table_names,
    get_table_columns,
    get_primary_keys,
    get_foreign_keys,
    get_complete_schema,
)


EXPECTED_TABLES = {
    "customers",
    "sellers",
    "products",
    "orders",
    "order_items",
    "order_payments",
    "order_reviews",
    "category_translation",
}


def test_table_names():
    tables = get_table_names()

    assert set(tables) == EXPECTED_TABLES


def test_customer_columns():
    columns = get_table_columns("customers")
    column_names = {column["name"] for column in columns}

    assert "customer_id" in column_names
    assert "customer_unique_id" in column_names
    assert "customer_city" in column_names
    assert "customer_state" in column_names


def test_primary_keys():
    assert get_primary_keys("customers") == ["customer_id"]
    assert get_primary_keys("orders") == ["order_id"]
    assert get_primary_keys("products") == ["product_id"]


def test_foreign_keys():
    foreign_keys = get_foreign_keys("orders")

    assert {
        "column": ["customer_id"],
        "references_table": "customers",
        "references_column": ["customer_id"],
    } in foreign_keys


def test_complete_schema():
    schema = get_complete_schema()

    assert schema["database"] == "postgres"
    assert len(schema["tables"]) == 8

    assert "customers" in schema["tables"]
    assert "orders" in schema["tables"]
    assert "products" in schema["tables"]
    assert "order_items" in schema["tables"]
