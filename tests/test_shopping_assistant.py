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


@pytest.mark.asyncio
async def test_shopping_advice_ranks_matching_items_and_checks_total_budget(monkeypatch):
    monkeypatch.setattr(shopping, "settings", SimpleNamespace(llm_enabled=False, llm_api_key=""))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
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
    assert advice["recommendations"][1]["within_budget"] is False


@pytest.mark.asyncio
async def test_shopping_advice_asks_for_clarification_when_catalog_has_no_name_match(monkeypatch):
    monkeypatch.setattr(shopping, "settings", SimpleNamespace(llm_enabled=False, llm_api_key=""))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
        response = await client.post("/shopping/advice", json={
            "need": "I need cat food",
            "quantity": 1,
        })

    assert response.status_code == 200
    advice = response.json()
    assert advice["needs_clarification"] is True
    assert advice["recommendations"][0]["matched_terms"] == []
    assert "couldn't find a direct name match" in advice["response"]


@pytest.mark.asyncio
async def test_shopping_advice_falls_back_explicitly_when_optional_model_is_unavailable(monkeypatch):
    async def unavailable_model(*, system, user):
        raise httpx.ConnectError("model provider unavailable")

    monkeypatch.setattr(shopping, "settings", SimpleNamespace(llm_enabled=True, llm_api_key="configured"))
    monkeypatch.setattr(shopping.llm, "chat", unavailable_model)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
        response = await client.post("/shopping/advice", json={
            "need": "industrial sensor",
            "quantity": 1,
        })

    assert response.status_code == 200
    advice = response.json()
    assert advice["response_source"] == "deterministic"
    assert "model could not provide an explanation" in advice["notice"]
    assert advice["recommendations"][0]["name"] == "Industrial Sensor"


@pytest.mark.asyncio
async def test_shopping_advice_validates_quantity_and_budget():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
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
