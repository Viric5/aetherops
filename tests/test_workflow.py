import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from app.main import app
from app.domain.models import PurchaseOrder, Supplier
from app.infrastructure.db import SessionLocal

@pytest.mark.asyncio
async def test_customers_are_available_for_order_entry():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/customers")
        assert response.status_code == 200
        customers = response.json()
        assert len(customers) == 12
        assert customers[0] == {"id": 1, "name": "Northstar Robotics"}


@pytest.mark.asyncio
async def test_order_triggers_procurement_and_approval():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/orders", json={"customer_id": 1, "items": [{"product_id": 1, "quantity": 500}]})
        assert response.status_code == 201
        order = response.json()
        assert order["status"] == "PROCESSING"
        approvals = (await client.get("/approvals")).json()
        assert approvals[0]["status"] == "PENDING"
        workflow = (await client.get(f"/workflows/{approvals[0]['workflow_id']}")).json()
        assert workflow["status"] == "WAITING_APPROVAL"


@pytest.mark.asyncio
async def test_agent_registry_and_explicit_rejection():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        agents = (await client.get("/agents")).json()
        assert [agent["name"] for agent in agents] == [
            "sales", "inventory", "procurement", "risk", "finance", "manager"
        ]
        manager = (await client.get("/agents/manager/status")).json()
        assert "approvals:create" in manager["permissions"]

        await client.post("/orders", json={"customer_id": 1, "items": [{"product_id": 1, "quantity": 500}]})
        approval = (await client.get("/approvals")).json()[0]
        rejected = await client.post(f"/approvals/{approval['id']}/reject")
        assert rejected.status_code == 200
        assert rejected.json()["status"] == "rejected"


@pytest.mark.asyncio
async def test_approval_finalizes_purchase_and_decrements_supplier_capacity():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        order = (await client.post(
            "/orders", json={"customer_id": 1, "items": [{"product_id": 1, "quantity": 500}]}
        )).json()
        approval = (await client.get("/approvals")).json()[0]
        before = (await client.get("/workflows/{}/events".format(order["workflow_id"]))).json()
        chosen = next(event["payload"]["chosen"] for event in before if event["event_type"] == "APPROVAL_REQUIRED")

        response = await client.post(f"/approvals/{approval['id']}/approve")
        assert response.status_code == 200
        workflow = (await client.get(f"/workflows/{order['workflow_id']}" )).json()
        assert workflow["status"] == "COMPLETED"
        assert workflow["current_step"] == "completed"

        async with SessionLocal() as session:
            purchase = (await session.execute(select(PurchaseOrder))).scalars().one()
            supplier = (await session.execute(select(Supplier).where(Supplier.id == chosen["id"]))).scalar_one()
            assert purchase.status == "APPROVED"
            assert supplier.available_qty == chosen["available_qty"] - 320


@pytest.mark.asyncio
async def test_unknown_order_references_return_not_found():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/orders", json={"customer_id": 999, "items": [{"product_id": 1, "quantity": 1}]})
        assert response.status_code == 404
        response = await client.post("/orders", json={"customer_id": 1, "items": [{"product_id": 999, "quantity": 1}]})
        assert response.status_code == 404


@pytest.mark.asyncio
async def test_each_agent_records_a_short_deterministic_summary_when_llm_is_disabled():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        order = await client.post(
            "/orders", json={"customer_id": 1, "items": [{"product_id": 1, "quantity": 500}]}
        )
        events = (await client.get(f"/workflows/{order.json()['workflow_id']}/events")).json()
        summaries = [event for event in events if event["event_type"] == "AGENT_SUMMARY"]
        assert len(summaries) == 6
        assert all(event["payload"]["source"] == "deterministic" for event in summaries)
        assert all(len(event["message"].split()) <= 18 for event in summaries)
