"""Workspace catalog snapshots. Stock belongs to the workspace, never to a feed."""
from datetime import UTC, datetime
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog_parser import CatalogImportError, CatalogProduct
from app.domain.models import Product


def example_products() -> list[Product]:
    """Opt-in, in-memory example. Negative IDs cannot refer to a persisted product."""
    examples = [
        ("Наушники Forma Air", 6790, "Беспроводные · Активное шумоподавление · До 30 часов", True),
        ("Наушники Loop Mini", 3290, "Беспроводные · Вкладыши · До 6 часов", True),
        ("Наушники Forma Studio", 11990, "Беспроводные · Активное шумоподавление · До 45 часов", True),
        ("Наушники Bass Go", 2490, "Беспроводные · Шумоподавление · До 12 часов", False),
    ]
    return [
        Product(id=-i, name=name, price=price, currency="RUB", details=details,
                stock=0, available=available, listed=True)
        for i, (name, price, details, available) in enumerate(examples, 1)
    ]


def product_info(product: Product) -> dict:
    return {
        "id": product.id, "name": product.name, "price": product.price, "stock": product.stock,
        "currency": product.currency, "source_url": product.source_url, "product_url": product.product_url,
        "details": product.details, "available": product.available, "previous_price": product.previous_price,
        # SQLite returns naive timestamps even for timezone-aware columns.
        "checked_at": product.checked_at.replace(tzinfo=UTC) if product.checked_at else None,
        "listed": product.listed,
    }


async def save_catalog(
    session: AsyncSession, owner_id: str, url: str, items: list[CatalogProduct],
    initial_stock: int, currency: str | None,
) -> dict:
    if currency:
        items = [item for item in items if item.currency == currency]
    if not items and currency:
        raise CatalogImportError(f"Нет предложений в выбранной валюте ({currency}).")
    if not items:
        raise CatalogImportError("В каталоге не найдены товары с ценой.")

    query = select(Product).where(Product.owner_id == owner_id, Product.source_url == url)
    if currency:
        query = query.where(Product.currency == currency)
    existing = (await session.scalars(query.with_for_update())).all()
    by_key = {row.catalog_key: row for row in existing if row.catalog_key}
    # Imports created before v0.2 only recorded the source URL and name.
    legacy = {(row.name.casefold(), row.currency): row for row in existing if not row.catalog_key}
    now = datetime.now(UTC)
    imported, updated = [], []
    seen = set()
    for item in items:
        identity, code = item.identity
        key = sha256(f"{url}\0{code}\0{identity}".encode()).hexdigest()
        if key in seen:
            continue
        seen.add(key)
        product = by_key.get(key) or legacy.pop((item.name.casefold(), code), None)
        if product is None:
            product = Product(owner_id=owner_id, source_url=url, currency=code, stock=initial_stock)
            session.add(product)
            imported.append(product)
        elif (product.price != item.price or product.available != item.available or not product.listed
              or product.details != item.details or product.name != item.name or product.product_url != item.product_url):
            updated.append(product)
            if product.price != item.price:
                product.previous_price = product.price
        product.catalog_key = key
        product.name, product.price = item.name, item.price
        product.product_url, product.details = item.product_url, item.details
        product.available, product.checked_at, product.listed = item.available, now, True

    retired = 0
    for row in existing:
        if row.catalog_key not in seen and row.listed:
            row.listed = False
            retired += 1

    await session.commit()
    return {
        "imported": [product_info(p) for p in imported],
        "imported_count": len(imported),
        "updated_count": len(updated),
        "skipped_count": len(seen) - len(imported) - len(updated),
        "retired_count": retired,
        "currencies": sorted({item.currency for item in items}),
        "source_url": url,
    }
