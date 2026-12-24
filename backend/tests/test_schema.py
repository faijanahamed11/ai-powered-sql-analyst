from app.services.schema_inspector import (
    get_table_names,
    get_table_columns,
    get_primary_keys,
    get_foreign_keys,
    get_complete_schema,
)


def test_table_names():
    tables = get_table_names()

    expected_tables = {
        "customers",
        "categories",
        "products",
        "orders",
        "order_items",
    }

    assert set(tables) == expected_tables


def test_customer_columns():
    columns = get_table_columns("customers")
    column_names = {column["name"] for column in columns}

    assert "customer_id" in column_names
    assert "email" in column_names
    assert "registration_date" in column_names


def test_primary_keys():
    assert get_primary_keys("customers") == ["customer_id"]
    assert get_primary_keys("orders") == ["order_id"]


def test_foreign_keys():
    foreign_keys = get_foreign_keys("orders")

    assert {
        "column": ["customer_id"],
        "references_table": "customers",
        "references_column": ["customer_id"],
    } in foreign_keys


def test_complete_schema():
    schema = get_complete_schema()

    assert schema["database"] == "ecommerce_analytics"
    assert len(schema["tables"]) == 5
    assert "customers" in schema["tables"]
    assert "orders" in schema["tables"]
