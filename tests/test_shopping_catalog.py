import json
import socket
from urllib.parse import quote
from email.message import Message
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

import app.agents.shopping as shopping
import app.api.routes as routes
import app.catalog_import as loader
from app.catalog_parser import CatalogImportError, CatalogProduct, parse_catalog_html, parse_yml
from app.main import app

SHOP = "https://store.example/shop/"
OTHER = "https://second.example/"


@pytest.fixture
async def client(monkeypatch):
    monkeypatch.setattr(shopping, "settings", SimpleNamespace(llm_enabled=False, llm_api_key=""))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as session:
        await session.post("/auth/guest")
        yield session


def set_feed(monkeypatch, *items):
    async def feed(url):
        return list(items)
    monkeypatch.setattr(routes, "import_catalog", feed)


async def advise(client, need, **fields):
    result = await client.post("/shopping/advice", json={"need": need, "currency": "RUB", **fields})
    assert result.status_code == 200, result.text
    return result.json()


def test_jsonld_prices_stock_currency_and_untrusted_links():
    data = {"@graph": [{"@type": None}, {
        "@type": ["https://schema.org/Product"], "name": "Гарнитура", "brand": {"name": "Forma"},
        "sku": "A1", "url": "/headset", "description": "Для поездок",
        "additionalProperty": {"name": "Автономность", "value": 12, "unitText": "ч"},
        "offers": [
            {"priceCurrency": "RUB", "price": 200, "availability": "OutOfStock"},
            {"priceCurrency": "RUB", "price": "3 499,90", "url": "javascript:alert(1)",
             "availability": "https://schema.org/InStock"},
            {"priceSpecification": {"priceCurrency": "USD", "price": 50}},
            {"price": "9.99"}, {"priceCurrency": "RUB", "price": False},
        ],
    }]}
    html = '<script type="application/ld+json">broken</script><script type="application/ld+json">' + json.dumps(data) + "</script>"
    products = parse_catalog_html(html, SHOP)
    assert len(products) == 2
    assert products[0] == CatalogProduct("Гарнитура", 3499.90, "RUB", "https://store.example/headset",
                                         "Forma · Автономность 12 ч · Для поездок", True, "A1")
    assert products[1].currency == "USD"
    assert products[1].available is None


def test_html_cards_microdata_and_ambiguous_prices():
    page = """
      <article><a href="abc"><img alt=""></a>
        <h3><a href="abc" title="Полное название">Полное ...</a></h3>
        <p class="price_color">£14.75</p><p class="availability">In stock</p>
      </article>
      <div itemscope itemtype="https://schema.org/Product">
        <meta itemprop="name" content="Клавиатура">
        <meta itemprop="price" content="14.50"><meta itemprop="priceCurrency" content="BYN">
        <link itemprop="availability" href="https://schema.org/OutOfStock">
      </div>
      <article><h2>Нет валюты</h2><div class="price">500</div></article>
      <article><h2>Две цены</h2><div class="price">400 ₽ 350 ₽</div></article>
      <div class="product-card"><h2>Мышь</h2><span class="price">9 990,50 руб.</span></div>
    """
    assert parse_catalog_html(page, SHOP) == [
        CatalogProduct("Полное название", 14.75, "GBP", SHOP + "abc", available=True),
        CatalogProduct("Клавиатура", 14.5, "BYN", available=False),
        CatalogProduct("Мышь", 9990.50, "RUB"),
    ]


def test_yml_and_xml_safety():
    data = """
    <yml_catalog><shop><offers>
      <offer id="9" available="true"><typePrefix>Кресло</typePrefix><vendor>F</vendor><model>Air</model>
        <price>19 999.95</price><currencyId>RUR</currencyId><url>chair</url>
        <param name="Высота" unit="см">110</param>
      </offer>
      <offer id="10" available="false"><name>Стол</name><price>50</price><currencyId>KZT</currencyId></offer>
    </offers></shop></yml_catalog>"""
    chair, table = parse_yml(data.encode(), SHOP)
    assert chair == CatalogProduct("Кресло F Air", 19999.95, "RUB", SHOP + "chair", "F · Высота 110 см", True, "9")
    assert table.available is False
    with pytest.raises(CatalogImportError):
        parse_yml(b'<!DOCTYPE a [<!ENTITY x "test">]><a>&x;</a>', SHOP)


async def test_every_redirect_is_checked_and_pinned(monkeypatch):
    targets = []
    headers = Message()
    headers["Location"] = "https://internal.example/catalog"

    def resolve(host, *args, **kwargs):
        ip = "10.1.2.3" if host == "internal.example" else "8.8.8.8"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]

    class Connection:
        def __init__(self, host, ip):
            targets.append((host, ip))

        def request(self, method, target, headers):
            assert target == quote("/товары")

        def getresponse(self):
            return SimpleNamespace(status=302, getheader=headers.get)

        def close(self):
            pass

    monkeypatch.setattr(loader.socket, "getaddrinfo", resolve)
    monkeypatch.setattr(loader, "_PinnedHTTPSConnection", Connection)
    with pytest.raises(CatalogImportError, match="публичный"):
        await loader.import_catalog("https://store.example/товары")
    assert targets == [("store.example", "8.8.8.8")]


async def test_refresh_preserves_stock_skips_missing_offers_and_isolates_sources(client, monkeypatch):
    set_feed(monkeypatch, CatalogProduct("Кресло", 5000, "RUB", sku="123"),
             CatalogProduct("Стол", 1000, "RUB"), CatalogProduct("Кресло", 5, "EUR"))
    payload = {"url": SHOP, "initial_stock": 7}
    first = (await client.post("/products/import", json=payload)).json()
    assert first["imported_count"] == 3
    product_id = first["imported"][0]["id"]
    set_feed(monkeypatch, CatalogProduct("Кресло Air", 4499, "RUB", sku="123", available=True))
    second = (await client.post("/products/import", json={"url": SHOP})).json()
    assert (second["updated_count"], second["retired_count"], second["imported_count"]) == (1, 2, 0)
    await client.post("/products/import", json={"url": OTHER})
    set_feed(monkeypatch)
    assert (await client.post("/products/import", json={"url": SHOP})).status_code == 422
    data = await advise(client, "кресло", source_url=SHOP)
    assert len(data["recommendations"]) == 1
    item = data["recommendations"][0]
    assert item["source_url"] == SHOP and item["available_stock"] == 7
    assert item["product_id"] == product_id and item["unit_price"] == 4499
    assert item["previous_price"] == 5000 and item["checked_at"].endswith("Z")
    assert not (await advise(client, "стол"))["recommendations"]
    assert len((await advise(client, "кресло"))["recommendations"]) == 2
    assert (await client.post("/orders", json={"items": [{"product_id": product_id, "quantity": 1}]})).status_code == 422
    client.cookies.clear()
    await client.post("/auth/guest")
    assert not (await advise(client, "кресло"))["recommendations"]


async def test_budget_applies_to_total_and_currency_and_stock(client, monkeypatch):
    set_feed(monkeypatch, CatalogProduct("Кофемолка", 100, "USD"),
             CatalogProduct("Кофемолка ручная", 200, "RUB", available=True),
             CatalogProduct("Кофемолка электрическая", 300, "RUB"),
             CatalogProduct("Кофемолка белая", 100, "RUB", available=False))
    await client.post("/products/import", json={"url": SHOP})
    data = await advise(client, "Кофемолка до 1 000 ₽", currency="USD", quantity=5)
    assert (data["currency"], data["budget"]) == ("RUB", 1000)
    assert [r["total_price"] for r in data["recommendations"]] == [1000]
    assert not (await advise(client, "кофемолка", quantity=5, budget=999))["recommendations"]
    data = await advise(client, "кофемолка без ручной", only_available=True)
    assert data["needs_clarification"] and not data["recommendations"]
    assert (await advise(client, "кофемолка без ручной"))["recommendations"][0]["unit_price"] == 300


async def test_demo_is_ephemeral_and_ranking_can_change(client):
    need = "Беспроводные наушники с шумоподавлением для поездок"
    data = await advise(client, need, demo=True, budget=8000, only_available=True)
    assert [r["unit_price"] for r in data["recommendations"]] == [6790, 3290]
    data = await advise(client, need, demo=True, budget=8000, priority="price")
    assert [r["unit_price"] for r in data["recommendations"]] == [3290, 6790]
    assert (await client.get("/products")).json() == []


async def test_semantic_shortlist_only_accepts_eligible_ids(client, monkeypatch):
    monkeypatch.setattr(shopping, "settings", SimpleNamespace(llm_enabled=True, llm_api_key="configured"))
    set_feed(monkeypatch, CatalogProduct("Quiet", 550, "RUB", details="ANC"),
             CatalogProduct("Нет в наличии", 100, "RUB", available=False),
             CatalogProduct("Дорого", 999, "RUB"), CatalogProduct("Доллары", 1, "USD"))
    result = (await client.post("/products/import", json={"url": SHOP})).json()
    allowed, sold_out = [p["id"] for p in result["imported"][:2]]
    chosen = allowed

    async def model(*, system, user, json_object):
        assert json_object is True
        assert SHOP not in user
        assert [p["product_id"] for p in json.loads(user)["options"]] == [allowed]
        return json.dumps({"choices": [{"product_id": chosen, "reason": "Есть ANC для поездок."}]})

    monkeypatch.setattr(shopping.llm, "chat", model)
    advice = await advise(client, "Нужна тишина в метро", budget=600)
    assert advice["response_source"] == "llm"
    assert advice["recommendations"][0]["product_id"] == allowed
    chosen = sold_out
    advice = await advise(client, "Quiet", budget=600)
    assert advice["response_source"] == "deterministic" and advice["notice"]
    assert [r["product_id"] for r in advice["recommendations"]] == [allowed]
    assert not (await advise(client, "Нужна тишина в метро", use_ai=False))["recommendations"]
