import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.agents.helpers import log_event
from app.catalog_import import CatalogImportError, import_catalog
from app.auth import (
    SESSION_COOKIE,
    create_session_token,
    get_session_user_id,
    require_guest_session,
)
from app.api.schemas import (
    ApprovalAction,
    CatalogImportRequest,
    CustomerCreate,
    OrderCreate,
    OrderResponse,
    ProductCreate,
    ShoppingAdviceRequest,
    ShoppingAdviceResponse,
    SupplierCreate,
    WorkflowResponse,
)
from app.agents.shopping import shopping_agent
from app.config import settings
from app.domain.models import Approval, AgentEvent, Customer, Order, Product, PurchaseOrder, Supplier, Workflow, WorkflowStatus
from app.infrastructure.db import get_session
from app.workflows.orchestrator import orchestrator

router = APIRouter()

def workflow_to_response(w: Workflow):
    return WorkflowResponse(id=w.id, order_id=w.order_id, status=w.status, current_step=w.current_step, decision=w.decision, created_at=w.created_at, updated_at=w.updated_at)

@router.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "aetherops",
        "llm_enabled": settings.llm_enabled and bool(settings.llm_api_key.strip()),
        "llm_model": settings.llm_model if settings.llm_enabled and settings.llm_api_key.strip() else None,
    }


@router.post("/auth/guest")
async def create_guest_session(request: Request, response: Response):
    owner_id = get_session_user_id(request)
    if owner_id is None:
        owner_id = str(uuid.uuid4())

    response.set_cookie(
        key=SESSION_COOKIE,
        value=create_session_token(owner_id),
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.app_environment == "production",
        samesite="lax",
        path="/",
    )
    return {"user_id": owner_id, "expires_in": settings.session_ttl_seconds}


@router.get("/agents")
async def list_agents():
    return orchestrator.list_agents()

@router.get("/customers")
async def list_customers(
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    customers = (await session.execute(
        select(Customer)
        .where(
            Customer.owner_id == owner_id,
            Customer.name != "Внутренний заказ",
        )
        .order_by(Customer.id)
    )).scalars().all()
    return [{"id": customer.id, "name": customer.name} for customer in customers]

@router.post("/customers", status_code=201)
async def create_customer(
    payload: CustomerCreate,
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    customer = Customer(name=payload.name.strip(), owner_id=owner_id)
    session.add(customer)
    await session.commit()
    await session.refresh(customer)
    return {"id": customer.id, "name": customer.name}

@router.get("/products")
async def list_products(
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    products = (await session.execute(
        select(Product)
        .where(Product.owner_id == owner_id)
        .order_by(Product.id)
    )).scalars().all()
    return [
        {
            "id": product.id,
            "name": product.name,
            "price": product.price,
            "stock": product.stock,
            "source_url": product.source_url,
        }
        for product in products
    ]

@router.post("/products/import", status_code=201)
async def import_products(
    payload: CatalogImportRequest,
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    source_url = payload.url.strip()
    try:
        catalog_products = await import_catalog(source_url)
    except CatalogImportError as error:
        raise HTTPException(422, str(error)) from error

    imported = []
    skipped = 0
    for item in catalog_products:
        existing = (await session.execute(
            select(Product).where(
                Product.owner_id == owner_id,
                Product.name == item.name,
                Product.source_url == source_url,
            )
        )).scalar_one_or_none()
        if existing:
            skipped += 1
            continue
        product = Product(
            name=item.name,
            price=item.price,
            stock=payload.initial_stock,
            owner_id=owner_id,
            source_url=source_url,
        )
        session.add(product)
        imported.append(product)

    await session.flush()
    await session.commit()
    return {
        "imported": [
            {
                "id": product.id,
                "name": product.name,
                "price": product.price,
                "stock": product.stock,
                "source_url": product.source_url,
            }
            for product in imported
        ],
        "imported_count": len(imported),
        "skipped_count": skipped,
    }

@router.post("/products", status_code=201)
async def create_product(
    payload: ProductCreate,
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    product = Product(
        name=payload.name.strip(),
        price=payload.price,
        stock=payload.stock,
        owner_id=owner_id,
        source_url=None,
    )
    session.add(product)
    await session.commit()
    await session.refresh(product)
    return {
        "id": product.id,
        "name": product.name,
        "price": product.price,
        "stock": product.stock,
        "source_url": product.source_url,
    }

@router.get("/suppliers")
async def list_suppliers(
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    suppliers = (await session.execute(
        select(Supplier)
        .where(Supplier.owner_id == owner_id)
        .order_by(Supplier.id)
    )).scalars().all()
    return [
        {
            "id": supplier.id,
            "product_id": supplier.product_id,
            "name": supplier.name,
            "unit_price": supplier.unit_price,
            "risk": supplier.risk,
            "available_qty": supplier.available_qty,
        }
        for supplier in suppliers
    ]

@router.post("/suppliers", status_code=201)
async def create_supplier(
    payload: SupplierCreate,
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    product = (await session.execute(
        select(Product).where(
            Product.id == payload.product_id,
            Product.owner_id == owner_id,
        )
    )).scalar_one_or_none()
    if not product:
        raise HTTPException(404, "Product not found")
    supplier = Supplier(
        product_id=payload.product_id,
        name=payload.name.strip(),
        unit_price=payload.unit_price,
        risk=payload.risk,
        available_qty=payload.available_qty,
        owner_id=owner_id,
    )
    session.add(supplier)
    await session.commit()
    await session.refresh(supplier)
    return {
        "id": supplier.id,
        "product_id": supplier.product_id,
        "name": supplier.name,
        "unit_price": supplier.unit_price,
        "risk": supplier.risk,
        "available_qty": supplier.available_qty,
    }

@router.post("/shopping/advice", response_model=ShoppingAdviceResponse)
async def shopping_advice(
    payload: ShoppingAdviceRequest,
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    return await shopping_agent.advise(
        session=session,
        owner_id=owner_id,
        need=payload.need,
        quantity=payload.quantity,
        budget=payload.budget,
    )

@router.get("/agents/{name}/status")
async def get_agent_status(name: str):
    agent = next((agent for agent in orchestrator.agents if agent.name == name), None)
    if not agent:
        raise HTTPException(404, "Agent not found")
    return agent.status()

@router.post("/orders", response_model=OrderResponse, status_code=201)
async def create_order(
    payload: OrderCreate,
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    item = payload.items[0]
    if payload.customer_id is None:
        customer = (await session.execute(
            select(Customer).where(
                Customer.owner_id == owner_id,
                Customer.name == "Внутренний заказ",
            )
        )).scalar_one_or_none()
        if not customer:
            customer = Customer(name="Внутренний заказ", owner_id=owner_id)
            session.add(customer)
            await session.flush()
        customer_id = customer.id
    else:
        customer = (await session.execute(
            select(Customer).where(
                Customer.id == payload.customer_id,
                Customer.owner_id == owner_id,
            )
        )).scalar_one_or_none()
        if not customer:
            raise HTTPException(404, "Customer not found")
        customer_id = customer.id
    if not (await session.execute(
        select(Product).where(
            Product.id == item.product_id,
            Product.owner_id == owner_id,
        )
    )).scalar_one_or_none():
        raise HTTPException(404, "Product not found")
    order = Order(customer_id=customer_id, product_id=item.product_id, quantity=item.quantity, status="CREATED")
    session.add(order)
    await session.flush()
    workflow = Workflow(
        order_id=order.id,
        owner_id=owner_id,
        status=WorkflowStatus.RUNNING.value,
        current_step="sales",
    )
    session.add(workflow)
    await session.flush()
    await orchestrator.run_order(workflow, session)
    return OrderResponse(id=order.id, workflow_id=workflow.id, customer_id=order.customer_id, product_id=order.product_id, quantity=order.quantity, status=order.status)

@router.get("/orders/{order_id}", response_model=OrderResponse)
async def get_order(
    order_id: int,
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    order = (await session.execute(
        select(Order)
        .join(Workflow, Workflow.order_id == Order.id)
        .where(Order.id == order_id, Workflow.owner_id == owner_id)
    )).scalar_one_or_none()
    if not order:
        raise HTTPException(404, "Order not found")
    workflow = (await session.execute(
        select(Workflow).where(
            Workflow.order_id == order.id,
            Workflow.owner_id == owner_id,
        )
    )).scalar_one_or_none()
    return OrderResponse(id=order.id, workflow_id=workflow.id if workflow else None, customer_id=order.customer_id, product_id=order.product_id, quantity=order.quantity, status=order.status)

@router.get("/workflows/latest", response_model=WorkflowResponse)
async def get_latest_workflow(
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    workflow = (await session.execute(
        select(Workflow)
        .where(Workflow.owner_id == owner_id)
        .order_by(desc(Workflow.id))
        .limit(1)
    )).scalar_one_or_none()
    if not workflow:
        raise HTTPException(404, "No workflows found")
    return workflow_to_response(workflow)

@router.get("/workflows/{workflow_id}", response_model=WorkflowResponse)
async def get_workflow(
    workflow_id: int,
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    workflow = (await session.execute(
        select(Workflow).where(
            Workflow.id == workflow_id,
            Workflow.owner_id == owner_id,
        )
    )).scalar_one_or_none()
    if not workflow:
        raise HTTPException(404, "Workflow not found")
    return workflow_to_response(workflow)

@router.get("/workflows/{workflow_id}/events")
async def get_events(
    workflow_id: int,
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    events = (await session.execute(
        select(AgentEvent)
        .join(Workflow, Workflow.id == AgentEvent.workflow_id)
        .where(
            AgentEvent.workflow_id == workflow_id,
            Workflow.owner_id == owner_id,
        )
        .order_by(AgentEvent.id)
    )).scalars().all()
    return [{"id": e.id, "agent": e.agent, "event_type": e.event_type, "message": e.message, "payload": json.loads(e.payload) if e.payload else None, "created_at": e.created_at} for e in events]

@router.get("/approvals")
async def list_approvals(
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    approvals = (await session.execute(
        select(Approval)
        .join(Workflow, Workflow.id == Approval.workflow_id)
        .where(Workflow.owner_id == owner_id)
        .order_by(Approval.id.desc())
    )).scalars().all()
    return [{"id": a.id, "workflow_id": a.workflow_id, "requested_by": a.requested_by, "reason": a.reason, "amount": a.amount, "status": a.status} for a in approvals]

async def _resolve_approval(approval_id: int, owner_id: str, session: AsyncSession):
    approval = (await session.execute(
        select(Approval)
        .join(Workflow, Workflow.id == Approval.workflow_id)
        .where(
            Approval.id == approval_id,
            Workflow.owner_id == owner_id,
        )
    )).scalar_one_or_none()
    if not approval:
        raise HTTPException(404, "Approval not found")
    if approval.status != "PENDING":
        raise HTTPException(409, f"Approval is already {approval.status}")
    workflow = (await session.execute(select(Workflow).where(Workflow.id == approval.workflow_id))).scalar_one()
    return approval, workflow

async def _approve(approval_id: int, owner_id: str, session: AsyncSession):
    approval, workflow = await _resolve_approval(approval_id, owner_id, session)
    await log_event(session, workflow.id, "human", "APPROVED", f"Human approved purchase for €{approval.amount:.2f}", {"approval_id": approval.id})
    await orchestrator.approve(workflow, approval, session)
    return {"status": "approved", "workflow": workflow_to_response(workflow)}

async def _reject(approval_id: int, owner_id: str, session: AsyncSession):
    approval, workflow = await _resolve_approval(approval_id, owner_id, session)
    approval.status = "REJECTED"
    workflow.status = WorkflowStatus.REJECTED.value
    workflow.decision = "Purchase rejected by human"
    workflow.current_step = "rejected"
    proposal = (await session.execute(
        select(PurchaseOrder).where(PurchaseOrder.workflow_id == workflow.id).order_by(PurchaseOrder.id.desc())
    )).scalars().first()
    if proposal:
        proposal.status = "REJECTED"
    await log_event(session, workflow.id, "human", "REJECTED", "Human rejected purchase", {"approval_id": approval.id})
    await session.commit()
    return {"status": "rejected", "workflow": workflow_to_response(workflow)}

@router.post("/approvals/{approval_id}/approve")
async def approve_explicit(
    approval_id: int,
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    return await _approve(approval_id, owner_id, session)

@router.post("/approvals/{approval_id}/reject")
async def reject_explicit(
    approval_id: int,
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    return await _reject(approval_id, owner_id, session)

@router.post("/approvals/{approval_id}")
async def approve(
    approval_id: int,
    action: ApprovalAction,
    owner_id: str = Depends(require_guest_session),
    session: AsyncSession = Depends(get_session),
):
    if action.approved:
        return await _approve(approval_id, owner_id, session)
    return await _reject(approval_id, owner_id, session)
