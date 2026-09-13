import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.agents.helpers import log_event
from app.api.schemas import ApprovalAction, OrderCreate, OrderResponse, WorkflowResponse
from app.domain.models import Approval, AgentEvent, Customer, Order, Product, PurchaseOrder, Workflow, WorkflowStatus
from app.infrastructure.db import get_session
from app.workflows.orchestrator import orchestrator

router = APIRouter()

def workflow_to_response(w: Workflow):
    return WorkflowResponse(id=w.id, order_id=w.order_id, status=w.status, current_step=w.current_step, decision=w.decision, created_at=w.created_at, updated_at=w.updated_at)

@router.get("/health")
async def health():
    return {"status": "ok", "service": "aetherops"}

@router.get("/agents")
async def list_agents():
    return orchestrator.list_agents()

@router.get("/customers")
async def list_customers(session: AsyncSession = Depends(get_session)):
    customers = (await session.execute(select(Customer).order_by(Customer.id))).scalars().all()
    return [{"id": customer.id, "name": customer.name} for customer in customers]

@router.get("/agents/{name}/status")
async def get_agent_status(name: str):
    agent = next((agent for agent in orchestrator.agents if agent.name == name), None)
    if not agent:
        raise HTTPException(404, "Agent not found")
    return agent.status()

@router.post("/orders", response_model=OrderResponse, status_code=201)
async def create_order(payload: OrderCreate, session: AsyncSession = Depends(get_session)):
    item = payload.items[0]
    if not (await session.execute(select(Customer).where(Customer.id == payload.customer_id))).scalar_one_or_none():
        raise HTTPException(404, "Customer not found")
    if not (await session.execute(select(Product).where(Product.id == item.product_id))).scalar_one_or_none():
        raise HTTPException(404, "Product not found")
    order = Order(customer_id=payload.customer_id, product_id=item.product_id, quantity=item.quantity, status="CREATED")
    session.add(order)
    await session.flush()
    workflow = Workflow(order_id=order.id, status=WorkflowStatus.RUNNING.value, current_step="sales")
    session.add(workflow)
    await session.flush()
    await orchestrator.run_order(workflow, session)
    return OrderResponse(id=order.id, workflow_id=workflow.id, customer_id=order.customer_id, product_id=order.product_id, quantity=order.quantity, status=order.status)

@router.get("/orders/{order_id}", response_model=OrderResponse)
async def get_order(order_id: int, session: AsyncSession = Depends(get_session)):
    order = (await session.execute(select(Order).where(Order.id == order_id))).scalar_one_or_none()
    if not order:
        raise HTTPException(404, "Order not found")
    workflow = (await session.execute(select(Workflow).where(Workflow.order_id == order.id))).scalar_one_or_none()
    return OrderResponse(id=order.id, workflow_id=workflow.id if workflow else None, customer_id=order.customer_id, product_id=order.product_id, quantity=order.quantity, status=order.status)

@router.get("/workflows/latest", response_model=WorkflowResponse)
async def get_latest_workflow(session: AsyncSession = Depends(get_session)):
    workflow = (await session.execute(select(Workflow).order_by(desc(Workflow.id)).limit(1))).scalar_one_or_none()
    if not workflow:
        raise HTTPException(404, "No workflows found")
    return workflow_to_response(workflow)

@router.get("/workflows/{workflow_id}", response_model=WorkflowResponse)
async def get_workflow(workflow_id: int, session: AsyncSession = Depends(get_session)):
    workflow = (await session.execute(select(Workflow).where(Workflow.id == workflow_id))).scalar_one_or_none()
    if not workflow:
        raise HTTPException(404, "Workflow not found")
    return workflow_to_response(workflow)

@router.get("/workflows/{workflow_id}/events")
async def get_events(workflow_id: int, session: AsyncSession = Depends(get_session)):
    events = (await session.execute(select(AgentEvent).where(AgentEvent.workflow_id == workflow_id).order_by(AgentEvent.id))).scalars().all()
    return [{"id": e.id, "agent": e.agent, "event_type": e.event_type, "message": e.message, "payload": json.loads(e.payload) if e.payload else None, "created_at": e.created_at} for e in events]

@router.get("/approvals")
async def list_approvals(session: AsyncSession = Depends(get_session)):
    approvals = (await session.execute(select(Approval).order_by(Approval.id.desc()))).scalars().all()
    return [{"id": a.id, "workflow_id": a.workflow_id, "requested_by": a.requested_by, "reason": a.reason, "amount": a.amount, "status": a.status} for a in approvals]

async def _resolve_approval(approval_id: int, session: AsyncSession):
    approval = (await session.execute(select(Approval).where(Approval.id == approval_id))).scalar_one_or_none()
    if not approval:
        raise HTTPException(404, "Approval not found")
    if approval.status != "PENDING":
        raise HTTPException(409, f"Approval is already {approval.status}")
    workflow = (await session.execute(select(Workflow).where(Workflow.id == approval.workflow_id))).scalar_one()
    return approval, workflow

async def _approve(approval_id: int, session: AsyncSession):
    approval, workflow = await _resolve_approval(approval_id, session)
    await log_event(session, workflow.id, "human", "APPROVED", f"Human approved purchase for €{approval.amount:.2f}", {"approval_id": approval.id})
    await orchestrator.approve(workflow, approval, session)
    return {"status": "approved", "workflow": workflow_to_response(workflow)}

async def _reject(approval_id: int, session: AsyncSession):
    approval, workflow = await _resolve_approval(approval_id, session)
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
async def approve_explicit(approval_id: int, session: AsyncSession = Depends(get_session)):
    return await _approve(approval_id, session)

@router.post("/approvals/{approval_id}/reject")
async def reject_explicit(approval_id: int, session: AsyncSession = Depends(get_session)):
    return await _reject(approval_id, session)

@router.post("/approvals/{approval_id}")
async def approve(approval_id: int, action: ApprovalAction, session: AsyncSession = Depends(get_session)):
    if action.approved:
        return await _approve(approval_id, session)
    return await _reject(approval_id, session)
