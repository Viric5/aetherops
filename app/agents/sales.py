from app.agents.base import Agent, AgentContext, AgentResult
from app.agents.helpers import log_event


class SalesAgent(Agent):
    name = "sales"
    instructions = "Validate the order before operational processing."
    permissions = {"orders:read"}

    async def execute(self, ctx: AgentContext, session) -> AgentResult:
        order = ctx.data["order"]
        message = f"Order validated: {order.quantity} units requested"
        await log_event(session, ctx.workflow_id, self.name, "VALIDATED", message)
        return AgentResult("OK", message)
