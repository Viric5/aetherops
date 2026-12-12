from sqlalchemy import select, update
from app.agents.base import AgentContext
from app.agents.helpers import log_event
from app.agents.agents import SalesAgent, InventoryAgent, ProcurementAgent, RiskAgent, FinanceAgent, ManagerAgent
from app.domain.models import Approval, Order, Product, PurchaseOrder, Supplier, Transaction, Workflow, WorkflowStatus


class FulfillmentConflict(Exception):
    """Inventory or supplier capacity changed after the proposal was created."""

class Orchestrator:
    def __init__(self):
        self.agents = [SalesAgent(), InventoryAgent(), ProcurementAgent(), RiskAgent(), FinanceAgent(), ManagerAgent()]

    def list_agents(self):
        return [agent.status() for agent in self.agents]

    async def run_order(self, workflow: Workflow, session):
        order = (await session.execute(select(Order).where(Order.id == workflow.order_id))).scalar_one()
        ctx = AgentContext(
            workflow_id=workflow.id,
            order_id=order.id,
            data={"order": order, "owner_id": workflow.owner_id},
        )
        workflow.status = WorkflowStatus.RUNNING.value
        order.status = "PROCESSING"
        for agent in self.agents:
            workflow.current_step = agent.name
            result = await agent.execute(ctx, session)
            summary, source = await agent.summarize(result)
            await log_event(
                session,
                workflow.id,
                agent.name,
                "AGENT_SUMMARY",
                summary,
                {"summary": summary, "source": source, "status": result.status},
            )
            if agent.name == "inventory":
                ctx.data["inventory"] = result.data
                if result.status == "OK":
                    workflow.decision = "Fulfilled from inventory"
                    workflow.status = WorkflowStatus.COMPLETED.value
                    workflow.current_step = "completed"
                    order.status = "COMPLETED"
                    await session.commit()
                    return workflow
                if result.status != "SHORTAGE":
                    workflow.status = WorkflowStatus.FAILED.value
                    workflow.current_step = "failed"
                    await session.commit()
                    return workflow
            elif agent.name == "procurement":
                if result.status != "OK":
                    workflow.status = WorkflowStatus.FAILED.value
                    workflow.current_step = "failed"
                    await session.commit(); return workflow
            elif agent.name == "risk":
                if result.status != "OK":
                    workflow.status = WorkflowStatus.FAILED.value
                    workflow.current_step = "failed"
                    await session.commit(); return workflow
            elif agent.name == "finance":
                if result.status != "OK":
                    workflow.status = WorkflowStatus.FAILED.value
                    workflow.decision = result.message
                    workflow.current_step = "failed"
                    await session.commit(); return workflow
            elif agent.name == "manager":
                if result.status == "WAITING_APPROVAL":
                    workflow.status = WorkflowStatus.WAITING_APPROVAL.value
                    workflow.decision = result.message
                    workflow.current_step = "approval"
                    await session.commit(); return workflow
                if result.status == "APPROVED":
                    await self._finalize_purchase(workflow, session)
                    workflow.status = WorkflowStatus.COMPLETED.value
                    workflow.decision = f"Purchase approved: {result.data['name']} for €{result.data['total']:.2f}"
                    workflow.current_step = "completed"
                    order.status = "COMPLETED"
                    await session.commit(); return workflow
        workflow.status = WorkflowStatus.FAILED.value
        workflow.current_step = "failed"
        await session.commit()
        return workflow

    async def _finalize_purchase(self, workflow: Workflow, session):
        purchase_order = (await session.execute(
            select(PurchaseOrder)
            .where(PurchaseOrder.workflow_id == workflow.id)
            .order_by(PurchaseOrder.id.desc())
        )).scalars().first()
        if not purchase_order:
            raise ValueError("Purchase proposal not found")
        # Only the shortage is purchased. The rest was not reserved while awaiting approval.
        order = await session.get(Order, workflow.order_id)
        from_stock = order.quantity - purchase_order.quantity
        stock = await session.execute(
            update(Product).where(
                Product.id == order.product_id, Product.owner_id == workflow.owner_id,
                Product.stock >= from_stock,
            ).values(stock=Product.stock - from_stock)
        )
        capacity = await session.execute(
            update(Supplier).where(
                Supplier.id == purchase_order.supplier_id, Supplier.owner_id == workflow.owner_id,
                Supplier.product_id == order.product_id, Supplier.available_qty >= purchase_order.quantity,
            ).values(available_qty=Supplier.available_qty - purchase_order.quantity)
        )
        if stock.rowcount != 1 or capacity.rowcount != 1:
            await session.rollback()
            raise FulfillmentConflict("Остатки или предложение поставщика изменились. Пересчитайте заказ.")
        purchase_order.status = "APPROVED"
        session.add(Transaction(
            workflow_id=workflow.id,
            kind="PURCHASE_APPROVED",
            amount=purchase_order.total,
        ))

    async def approve(self, workflow: Workflow, approval: Approval, session):
        approval.status = "APPROVED"
        await self._finalize_purchase(workflow, session)
        workflow.status = WorkflowStatus.COMPLETED.value
        workflow.decision = f"Human approved purchase for €{approval.amount:.2f}"
        workflow.current_step = "completed"
        order = (await session.execute(select(Order).where(Order.id == workflow.order_id))).scalar_one()
        order.status = "COMPLETED"
        await session.commit()
        return workflow

orchestrator = Orchestrator()
