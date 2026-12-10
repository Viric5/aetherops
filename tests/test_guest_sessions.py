import pytest
from httpx import ASGITransport, AsyncClient

from app.infrastructure.db import init_db
from app.main import app


async def start_guest(client):
    response = await client.post("/auth/guest")
    assert response.status_code == 200
    return response.json()["user_id"]


async def create_order(client, quantity):
    customer = (await client.get("/customers")).json()[0]
    product = (await client.get("/products")).json()[0]
    response = await client.post(
        "/orders",
        json={
            "customer_id": customer["id"],
            "items": [{"product_id": product["id"], "quantity": quantity}],
        },
    )
    return response, product["id"]


async def add_workspace_data(client):
    customer = await client.post("/customers", json={"name": "Test Company"})
    product = await client.post(
        "/products",
        json={"name": "Test Product", "price": 10, "stock": 180},
    )
    supplier = await client.post(
        "/suppliers",
        json={
            "product_id": product.json()["id"],
            "name": "Test Supplier",
            "unit_price": 8,
            "risk": "LOW",
            "available_qty": 1000,
        },
    )
    assert customer.status_code == product.status_code == supplier.status_code == 201


@pytest.mark.asyncio
async def test_guest_workspaces_isolate_inventory_workflows_and_approvals():
    await init_db()
    async with (
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as first,
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as second,
    ):
        assert (await first.get("/products")).status_code == 401
        first_user = await start_guest(first)
        second_user = await start_guest(second)
        assert first_user != second_user
        await add_workspace_data(first)
        await add_workspace_data(second)

        first_order, first_product_id = await create_order(first, quantity=100)
        assert first_order.status_code == 201
        assert (await second.get("/products")).json()[0]["stock"] == 180
        assert (await first.get("/products")).json()[0]["stock"] == 80

        pending_order, _ = await create_order(first, quantity=500)
        assert pending_order.status_code == 201
        workflow_id = pending_order.json()["workflow_id"]
        approval = (await first.get("/approvals")).json()[0]

        assert (await second.get("/approvals")).json() == []
        assert (await second.get(f"/workflows/{workflow_id}")).status_code == 404
        assert (await second.get(f"/orders/{pending_order.json()['id']}")).status_code == 404
        assert (await second.post(f"/approvals/{approval['id']}/approve")).status_code == 404
        assert (await first.get(f"/workflows/{workflow_id}")).json()["status"] == "WAITING_APPROVAL"
        assert (await first.get("/products")).json()[0]["id"] == first_product_id


@pytest.mark.asyncio
async def test_guest_session_cookie_can_be_used_as_an_api_bearer_token():
    await init_db()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        session = await client.post("/auth/guest")
        token = session.headers["set-cookie"].split(";", 1)[0].split("=", 1)[1]
        client.cookies.clear()

        response = await client.get(
            "/products",
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 200
    assert response.json() == []
