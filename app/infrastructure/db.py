from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.schema import CreateColumn

from app.config import settings
from app.domain.models import Base, Product

engine = create_async_engine(settings.database_url, echo=False, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


def _ensure_owner_columns(connection):
    inspector = inspect(connection)
    for table in ("customers", "products", "suppliers", "workflows"):
        if table in inspector.get_table_names() and "owner_id" not in {
            column["name"] for column in inspector.get_columns(table)
        }:
            connection.exec_driver_sql(
                f"ALTER TABLE {table} ADD COLUMN owner_id VARCHAR(36)"
            )
    if "suppliers" in inspector.get_table_names() and "product_id" not in {
        column["name"] for column in inspector.get_columns("suppliers")
    }:
        connection.exec_driver_sql(
            "ALTER TABLE suppliers ADD COLUMN product_id INTEGER"
        )
    if "products" in inspector.get_table_names():
        columns = {c["name"] for c in inspector.get_columns("products")}
        for name in ("source_url", "catalog_key", "product_url", "currency", "details",
                     "available", "previous_price", "checked_at", "listed"):
            if name not in columns:
                definition = CreateColumn(Product.__table__.c[name]).compile(dialect=connection.dialect)
                connection.exec_driver_sql(f"ALTER TABLE products ADD COLUMN {definition}")
        for index in Product.__table__.indexes:
            index.create(connection, checkfirst=True)


def _sync_postgres_sequences(connection):
    if connection.dialect.name != "postgresql":
        return

    for table in ("customers", "products", "suppliers"):
        connection.exec_driver_sql(
            f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
            f"COALESCE((SELECT MAX(id) FROM {table}), 1), "
            f"EXISTS (SELECT 1 FROM {table}))"
        )


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_ensure_owner_columns)
    async with engine.begin() as conn:
        await conn.run_sync(_sync_postgres_sequences)


async def get_session():
    async with SessionLocal() as session:
        yield session
