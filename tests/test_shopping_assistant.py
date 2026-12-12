from types import SimpleNamespace

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

import app.agents.shopping as shopping
from app.main import app
from app.infrastructure.db import init_db


async def start_guest(client):
    await init_db()
    response = await client.post("/auth/guest")
    assert response.status_code == 200


async def add_catalog_product(client, name="Industrial Sensor", price=120, stock=180):
    response = await client.post(
        "/products",
        json={"name": name, "price": price, "stock": stock},
    )
    assert response.status_code == 201
    return response.json()


@pytest.mark.asyncio
async def test_shopping_advice_ranks_matching_items_and_checks_total_budget(monkeypatch):
    monkeypatch.setattr(shopping, "settings", SimpleNamespace(llm_enabled=False, llm_api_key=""))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
        await add_catalog_product(client)
        await add_catalog_product(client, "Control Module", 260, 900)
        response = await client.post("/shopping/advice", json={
            "need": "I need industrial sensors",
            "quantity": 10,
            "budget": 1500,
        })

    assert response.status_code == 200
    advice = response.json()
    assert advice["response_source"] == "deterministic"
    assert advice["needs_clarification"] is False
    assert advice["recommendations"][0]["name"] == "Industrial Sensor"
    assert advice["recommendations"][0]["total_price"] == 1200
    assert advice["recommendations"][0]["within_budget"] is True
    assert len(advice["recommendations"]) == 1


@pytest.mark.asyncio
async def test_shopping_advice_asks_for_clarification_when_catalog_has_no_name_match(monkeypatch):
    monkeypatch.setattr(shopping, "settings", SimpleNamespace(llm_enabled=False, llm_api_key=""))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
        await add_catalog_product(client)
        response = await client.post("/shopping/advice", json={
            "need": "I need cat food",
            "quantity": 1,
        })

    assert response.status_code == 200
    advice = response.json()
    assert advice["needs_clarification"] is True
    assert advice["recommendations"] == []
    assert "Не удалось найти точное совпадение" in advice["response"]


@pytest.mark.asyncio
async def test_shopping_advice_falls_back_explicitly_when_optional_model_is_unavailable(monkeypatch):
    async def unavailable_model(*, system, user, json_object):
        raise httpx.ConnectError("model provider unavailable")

    monkeypatch.setattr(shopping, "settings", SimpleNamespace(llm_enabled=True, llm_api_key="configured"))
    monkeypatch.setattr(shopping.llm, "chat", unavailable_model)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
        await add_catalog_product(client)
        response = await client.post("/shopping/advice", json={
            "need": "industrial sensor",
            "quantity": 1,
        })

    assert response.status_code == 200
    advice = response.json()
    assert advice["response_source"] == "deterministic"
    assert "пояснение модели" in advice["notice"]
    assert advice["recommendations"][0]["name"] == "Industrial Sensor"


@pytest.mark.asyncio
async def test_provider_failure_keeps_advice_and_hides_private_error_text(monkeypatch):
    async def limited_model(**kwargs):
        raise httpx.HTTPStatusError(
            "private error text",
            request=httpx.Request("POST", "https://example.org"),
            response=httpx.Response(429, text="private provider response"),
        )

    monkeypatch.setattr(shopping, "settings", SimpleNamespace(llm_enabled=True, llm_api_key="configured"))
    monkeypatch.setattr(shopping.llm, "chat", limited_model)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
        result = await client.post("/shopping/advice", json={
            "need": "Наушники", "demo": True, "currency": "RUB", "budget": 8000,
        })
    assert result.status_code == 200
    advice = result.json()
    assert advice["response_source"] == "deterministic" and advice["recommendations"]
    assert "429" in advice["notice"] and "private" not in result.text


@pytest.mark.asyncio
async def test_shopping_advice_validates_quantity_and_budget():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
        await add_catalog_product(client)
        zero_quantity = await client.post("/shopping/advice", json={
            "need": "industrial sensors",
            "quantity": 0,
        })
        negative_budget = await client.post("/shopping/advice", json={
            "need": "industrial sensors",
            "budget": -1,
        })

    assert zero_quantity.status_code == 422
    assert negative_budget.status_code == 422


@pytest.mark.asyncio
async def test_shopping_advice_returns_clear_empty_catalog_message(monkeypatch):
    monkeypatch.setattr(shopping, "settings", SimpleNamespace(llm_enabled=False, llm_api_key=""))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
        response = await client.post("/shopping/advice", json={
            "need": "нужны датчики",
            "quantity": 2,
        })

    assert response.status_code == 200
    advice = response.json()
    assert advice["recommendations"] == []
    assert "Каталог пока пуст" in advice["response"]


@pytest.mark.asyncio
async def test_shopping_advice_matches_cyrillic_product_names(monkeypatch):
    monkeypatch.setattr(shopping, "settings", SimpleNamespace(llm_enabled=False, llm_api_key=""))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
        await add_catalog_product(client, "Датчик давления", 12, 20)
        response = await client.post("/shopping/advice", json={
            "need": "Нужны датчики давления",
            "quantity": 2,
        })

    assert response.status_code == 200
    advice = response.json()
    assert advice["needs_clarification"] is False
    assert advice["recommendations"][0]["matched_terms"] == ["давления", "датчик"]
