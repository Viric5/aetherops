import csv
from pathlib import Path

from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from app.config import settings
from app.domain.models import Base, Customer, Product, Supplier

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
    async with SessionLocal() as session:
        if not (await session.execute(
            select(Customer).where(Customer.owner_id.is_(None))
        )).scalars().first():
            customer_file = Path(__file__).resolve().parents[2] / "data" / "customers.csv"
            with customer_file.open(newline="", encoding="utf-8") as file:
                session.add_all([
                    Customer(id=int(row["id"]), name=row["name"], owner_id=None)
                    for row in csv.DictReader(file)
                ])
        if not (await session.execute(
            select(Product).where(Product.owner_id.is_(None))
        )).scalars().first():
            session.add_all([
                Product(id=1, name="Industrial Sensor", price=120.0, stock=180, owner_id=None),
                Product(id=2, name="Control Module", price=260.0, stock=900, owner_id=None),
            ])
        if not (await session.execute(
            select(Supplier).where(Supplier.owner_id.is_(None))
        )).scalars().first():
            session.add_all([
                Supplier(id=1, name="Northwind Components", unit_price=8.50, risk="LOW", available_qty=1000, owner_id=None),
                Supplier(id=2, name="Rapid Parts", unit_price=7.25, risk="HIGH", available_qty=5000, owner_id=None),
                Supplier(id=3, name="Reliable Supply", unit_price=7.90, risk="MEDIUM", available_qty=5000, owner_id=None),
            ])
        await session.commit()

    async with engine.begin() as conn:
        await conn.run_sync(_sync_postgres_sequences)


async def create_guest_workspace(owner_id: str):
    async with SessionLocal() as session:
        customers = (await session.execute(
            select(Customer).where(Customer.owner_id.is_(None)).order_by(Customer.id)
        )).scalars().all()
        products = (await session.execute(
            select(Product).where(Product.owner_id.is_(None)).order_by(Product.id)
        )).scalars().all()
        suppliers = (await session.execute(
            select(Supplier).where(Supplier.owner_id.is_(None)).order_by(Supplier.id)
        )).scalars().all()

        session.add_all([
            Customer(name=customer.name, owner_id=owner_id)
            for customer in customers
        ])
        session.add_all([
            Product(
                name=product.name,
                price=product.price,
                stock=product.stock,
                owner_id=owner_id,
            )
            for product in products
        ])
        session.add_all([
            Supplier(
                name=supplier.name,
                unit_price=supplier.unit_price,
                risk=supplier.risk,
                available_qty=supplier.available_qty,
                owner_id=owner_id,
            )
            for supplier in suppliers
        ])
        await session.commit()


async def get_session():
    async with SessionLocal() as session:
        yield session
