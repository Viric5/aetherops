import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from app.main import app
from app.domain.models import PurchaseOrder, Supplier
from app.infrastructure.db import SessionLocal, init_db


async def start_guest(client):
    await init_db()
    response = await client.post("/auth/guest")
    assert response.status_code == 200


async def add_workspace_data(client):
    customer = await client.post("/customers", json={"name": "Test Company"})
    product = await client.post(
        "/products",
        json={"name": "Test Product", "price": 120, "stock": 180},
    )
    supplier = await client.post(
        "/suppliers",
        json={
            "product_id": product.json()["id"],
            "name": "Test Supplier",
            "unit_price": 8.5,
            "risk": "LOW",
            "available_qty": 1000,
        },
    )
    assert customer.status_code == product.status_code == supplier.status_code == 201


async def create_order(client, quantity=500):
    await add_workspace_data(client)
    customer = (await client.get("/customers")).json()[0]
    product = (await client.get("/products")).json()[0]
    return await client.post(
        "/orders",
        json={
            "customer_id": customer["id"],
            "items": [{"product_id": product["id"], "quantity": quantity}],
        },
    )

@pytest.mark.asyncio
async def test_new_workspace_starts_without_fabricated_data():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
        assert (await client.get("/customers")).json() == []
        assert (await client.get("/products")).json() == []
        assert (await client.get("/suppliers")).json() == []


@pytest.mark.asyncio
async def test_order_triggers_procurement_and_approval():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
        response = await create_order(client)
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
        await start_guest(client)
        agents = (await client.get("/agents")).json()
        assert [agent["name"] for agent in agents] == [
            "sales", "inventory", "procurement", "risk", "finance", "manager"
        ]
        manager = (await client.get("/agents/manager/status")).json()
        assert "approvals:create" in manager["permissions"]

        await create_order(client)
        approval = (await client.get("/approvals")).json()[0]
        rejected = await client.post(f"/approvals/{approval['id']}/reject")
        assert rejected.status_code == 200
        assert rejected.json()["status"] == "rejected"


@pytest.mark.asyncio
async def test_approval_finalizes_purchase_and_decrements_supplier_capacity():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
        order = (await create_order(client)).json()
        approval = (await client.get("/approvals")).json()[0]
        before = (await client.get("/workflows/{}/events".format(order["workflow_id"]))).json()
        chosen = next(event["payload"]["chosen"] for event in before if event["event_type"] == "APPROVAL_REQUIRED")

        response = await client.post(f"/approvals/{approval['id']}/approve")
        assert response.status_code == 200
        workflow = (await client.get(f"/workflows/{order['workflow_id']}" )).json()
        assert workflow["status"] == "COMPLETED"
        assert workflow["current_step"] == "completed"
        assert (await client.get("/products")).json()[0]["stock"] == 0

        async with SessionLocal() as session:
            purchase = (await session.execute(
                select(PurchaseOrder).where(
                    PurchaseOrder.workflow_id == order["workflow_id"]
                )
            )).scalars().one()
            supplier = (await session.execute(select(Supplier).where(Supplier.id == chosen["id"]))).scalar_one()
            assert purchase.status == "APPROVED"
            assert supplier.available_qty == chosen["available_qty"] - 320


async def test_small_purchase_uses_existing_stock_and_buys_only_shortage():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
        order = await create_order(client, quantity=200)
        assert order.json()["status"] == "COMPLETED"
        assert (await client.get("/products")).json()[0]["stock"] == 0
        assert (await client.get("/suppliers")).json()[0]["available_qty"] == 980


async def test_stale_approval_rolls_back_both_stock_and_supplier_changes():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
        order = (await create_order(client)).json()
        approval = (await client.get("/approvals")).json()[0]
        await client.post("/orders", json={"items": [{"product_id": order["product_id"], "quantity": 1}]})
        result = await client.post(f"/approvals/{approval['id']}/approve")
        assert result.status_code == 409
        assert (await client.get("/products")).json()[0]["stock"] == 179
        assert (await client.get("/suppliers")).json()[0]["available_qty"] == 1000
        assert (await client.get("/approvals")).json()[0]["status"] == "PENDING"


@pytest.mark.asyncio
async def test_unknown_order_references_return_not_found():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
        await add_workspace_data(client)
        product = (await client.get("/products")).json()[0]
        customer = (await client.get("/customers")).json()[0]
        response = await client.post("/orders", json={"customer_id": 999, "items": [{"product_id": product["id"], "quantity": 1}]})
        assert response.status_code == 404
        response = await client.post("/orders", json={"customer_id": customer["id"], "items": [{"product_id": 999, "quantity": 1}]})
        assert response.status_code == 404


@pytest.mark.asyncio
async def test_supplier_is_scoped_to_its_product_and_workspace():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as first:
        await start_guest(first)
        await add_workspace_data(first)
        other_product = (await first.post(
            "/products",
            json={"name": "Other Product", "price": 20, "stock": 0},
        )).json()
        customer = (await first.get("/customers")).json()[0]
        order = await first.post(
            "/orders",
            json={
                "customer_id": customer["id"],
                "items": [{"product_id": other_product["id"], "quantity": 10}],
            },
        )
        events = (await first.get(
            f"/workflows/{order.json()['workflow_id']}/events"
        )).json()

    assert order.status_code == 201
    offers = next(
        event["payload"] for event in events
        if event["event_type"] == "SUPPLIERS_FOUND"
    )
    assert offers == []


@pytest.mark.asyncio
async def test_each_agent_records_a_short_deterministic_summary_when_llm_is_disabled():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await start_guest(client)
        order = await create_order(client)
        events = (await client.get(f"/workflows/{order.json()['workflow_id']}/events")).json()
        summaries = [event for event in events if event["event_type"] == "AGENT_SUMMARY"]
        assert len(summaries) == 6
        assert all(event["payload"]["source"] == "deterministic" for event in summaries)
        assert all(len(event["message"].split()) <= 18 for event in summaries)
