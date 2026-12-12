from sqlalchemy import create_engine, inspect

from app.infrastructure.db import _ensure_owner_columns


def test_existing_supplier_table_gets_product_reference_column():
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE suppliers (id INTEGER PRIMARY KEY, owner_id VARCHAR(36))"
            )
            _ensure_owner_columns(connection)
            columns = {column["name"] for column in inspect(connection).get_columns("suppliers")}

        assert "product_id" in columns
    finally:
        engine.dispose()


def test_existing_product_table_gets_catalog_source_column():
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE products (id INTEGER PRIMARY KEY, owner_id VARCHAR(36))"
            )
            connection.exec_driver_sql("INSERT INTO products (id) VALUES (1)")
            _ensure_owner_columns(connection)
            _ensure_owner_columns(connection)
            assert connection.exec_driver_sql("SELECT currency, details, listed FROM products").one() == ("EUR", "", 1)
            columns = {
                column["name"] for column in inspect(connection).get_columns("products")
            }

        assert "source_url" in columns
    finally:
        engine.dispose()
