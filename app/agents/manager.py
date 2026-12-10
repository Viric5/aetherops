from app.agents.base import Agent, AgentContext, AgentResult
from app.agents.helpers import log_event
from app.domain.models import Approval, PurchaseOrder


class ManagerAgent(Agent):
    name = "manager"
    instructions = "Choose the lowest-risk affordable offer and require human approval above the threshold."
    permissions = {"purchases:propose", "approvals:create"}
    approval_threshold = 1000.0

    async def execute(self, ctx: AgentContext, session) -> AgentResult:
        candidates = ctx.data["affordable"]
        if not candidates:
            return AgentResult("BLOCKED", "Нет подходящих предложений поставщиков")
        chosen = sorted(candidates, key=lambda offer: (offer["risk_score"], offer["total"]))[0]
        ctx.data["chosen"] = chosen
        purchase_order = PurchaseOrder(
            workflow_id=ctx.workflow_id,
            supplier_id=chosen["id"],
            quantity=ctx.data["inventory"]["shortage"],
            total=chosen["total"],
            status="PROPOSED",
        )
        session.add(purchase_order)
        await session.flush()
        ctx.data["purchase_order_id"] = purchase_order.id
        if chosen["total"] >= self.approval_threshold:
            approval = Approval(
                workflow_id=ctx.workflow_id,
                requested_by=self.name,
                reason=f"Закупка {ctx.data['inventory']['shortage']} шт. у поставщика {chosen['name']}",
                amount=chosen["total"],
                status="PENDING",
            )
            session.add(approval)
            await session.flush()
            ctx.data["approval_id"] = approval.id
            await log_event(
                session, ctx.workflow_id, self.name, "APPROVAL_REQUIRED",
                f"Требуется подтверждение: закупка у {chosen['name']} на €{chosen['total']:.2f}", {"approval_id": approval.id, "chosen": chosen},
            )
            return AgentResult("WAITING_APPROVAL", f"Нужно подтвердить закупку у {chosen['name']} на €{chosen['total']:.2f}", {"approval_id": approval.id, "chosen": chosen})
        purchase_order.status = "APPROVED"
        message = f"Закупка одобрена автоматически: {chosen['name']} на €{chosen['total']:.2f}"
        await log_event(session, ctx.workflow_id, self.name, "AUTO_APPROVED", message, chosen)
        return AgentResult("APPROVED", message, chosen)
