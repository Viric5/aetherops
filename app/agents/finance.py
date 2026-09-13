from app.agents.base import Agent, AgentContext, AgentResult
from app.agents.helpers import log_event


class FinanceAgent(Agent):
    name = "finance"
    instructions = "Reject offers above the configured budget."
    permissions = {"finance:read"}
    budget = 5000.0

    async def execute(self, ctx: AgentContext, session) -> AgentResult:
        affordable = [offer for offer in ctx.data["risk_offers"] if offer["total"] <= self.budget]
        ctx.data["affordable"] = affordable
        if not affordable:
            message = f"Budget blocked: no offer fits the €{self.budget:.0f} limit"
            await log_event(session, ctx.workflow_id, self.name, "BUDGET_BLOCK", message, {"budget": self.budget})
            return AgentResult("BLOCKED", message, {"budget": self.budget})
        message = f"Budget passed: {len(affordable)} offers within €{self.budget:.0f}"
        await log_event(session, ctx.workflow_id, self.name, "BUDGET_CHECK", message, {"budget": self.budget})
        return AgentResult("OK", message, {"budget": self.budget, "offers": affordable})
