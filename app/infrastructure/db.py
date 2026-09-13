import csv
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from app.config import settings
from app.domain.models import Base, Customer, Product, Supplier

engine = create_async_engine(settings.database_url, echo=False)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with SessionLocal() as session:
        from sqlalchemy import select
        if not (await session.execute(select(Customer))).scalars().first():
            customer_file = Path(__file__).resolve().parents[2] / "data" / "customers.csv"
            with customer_file.open(newline="", encoding="utf-8") as file:
                session.add_all([
                    Customer(id=int(row["id"]), name=row["name"])
                    for row in csv.DictReader(file)
                ])
        if not (await session.execute(select(Product))).scalars().first():
            session.add_all([
                Product(id=1, name="Industrial Sensor", price=120.0, stock=180),
                Product(id=2, name="Control Module", price=260.0, stock=900),
            ])
        if not (await session.execute(select(Supplier))).scalars().first():
            session.add_all([
                Supplier(id=1, name="Northwind Components", unit_price=8.50, risk="LOW", available_qty=1000),
                Supplier(id=2, name="Rapid Parts", unit_price=7.25, risk="HIGH", available_qty=5000),
                Supplier(id=3, name="Reliable Supply", unit_price=7.90, risk="MEDIUM", available_qty=5000),
            ])
        await session.commit()

async def get_session():
    async with SessionLocal() as session:
        yield session
