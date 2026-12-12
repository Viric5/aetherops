import socket

import pytest
from httpx import ASGITransport, AsyncClient

import app.api.routes as routes
import app.catalog_import as catalog_import
from app.catalog_import import CatalogImportError, CatalogProduct
from app.main import app
from app.infrastructure.db import init_db


def test_parse_catalog_reads_schema_products_inside_item_list():
    document = """
    <script type="application/ld+json">
    {
      "@context": "https://schema.org",
      "@type": "ItemList",
      "itemListElement": [
        {
          "@type": "ListItem",
          "item": {
            "@type": "Product",
            "name": "Датчик давления",
            "offers": {"@type": "Offer", "price": "19.95", "priceCurrency": "EUR"}
          }
        },
        {
          "@type": "Product",
          "name": "Not EUR",
          "offers": {"@type": "Offer", "price": "12.00", "priceCurrency": "USD"}
        }
      ]
    }
    </script>
    """

    assert catalog_import.parse_catalog_html(document) == [
        CatalogProduct(name="Датчик давления", price=19.95),
        CatalogProduct(name="Not EUR", price=12, currency="USD"),
    ]


def test_catalog_requires_a_priced_offer():
    with pytest.raises(CatalogImportError, match="Schema.org"):
        catalog_import.parse_catalog_html("<html><body>Обычная страница магазина</body></html>")


def test_catalog_url_rejects_non_public_addresses(monkeypatch):
    def private_resolution(*args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 443))]

    monkeypatch.setattr(catalog_import.socket, "getaddrinfo", private_resolution)

    with pytest.raises(CatalogImportError, match="публичный"):
        catalog_import._validate_public_url("https://store.example/products")


@pytest.mark.parametrize(
    "url",
    [
        "http://store.example/products",
        "https://user:password@store.example/products",
        "https://127.0.0.1/products",
        "https://store.example:8443/products",
    ],
)
def test_catalog_url_rejects_unsafe_url_shapes(url):
    with pytest.raises(CatalogImportError):
        catalog_import._validate_public_url(url)


@pytest.mark.asyncio
async def test_catalog_import_saves_products_and_skips_duplicates(monkeypatch):
    async def parsed_catalog(url):
        return [CatalogProduct(name="Кабель", price=5.5)]

    monkeypatch.setattr(routes, "import_catalog", parsed_catalog)
    await init_db()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await client.post("/auth/guest")
        payload = {
            "url": "https://store.example/catalog",
            "initial_stock": 4,
        }
        first = await client.post("/products/import", json=payload)
        second = await client.post("/products/import", json=payload)
        products = await client.get("/products")

    assert first.status_code == 201
    assert first.json()["imported_count"] == 1
    assert first.json()["imported"][0]["source_url"] == payload["url"]
    assert second.json()["imported_count"] == 0
    assert second.json()["skipped_count"] == 1
    assert products.json()[0]["stock"] == 4


@pytest.mark.asyncio
async def test_order_can_start_without_a_company_record():
    await init_db()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await client.post("/auth/guest")
        product = await client.post(
            "/products",
            json={"name": "Кабель", "price": 5.5, "stock": 10},
        )
        order = await client.post(
            "/orders",
            json={"items": [{"product_id": product.json()["id"], "quantity": 2}]},
        )
        customers = await client.get("/customers")

    assert order.status_code == 201
    assert customers.json() == []
