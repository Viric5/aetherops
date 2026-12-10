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
            message = f"Бюджет превышен: нет предложений в пределах €{self.budget:.0f}"
            await log_event(session, ctx.workflow_id, self.name, "BUDGET_BLOCK", message, {"budget": self.budget})
            return AgentResult("BLOCKED", message, {"budget": self.budget})
        message = f"В бюджете €{self.budget:.0f} предложений: {len(affordable)}"
        await log_event(session, ctx.workflow_id, self.name, "BUDGET_CHECK", message, {"budget": self.budget})
        return AgentResult("OK", message, {"budget": self.budget, "offers": affordable})
