from app.agents.base import Agent, AgentContext, AgentResult
from app.agents.helpers import log_event
from app.tools.suppliers import SupplierRiskTool
import httpx


class RiskAgent(Agent):
    name = "risk"
    instructions = "Score supplier risk deterministically and explain it with the optional LLM."
    permissions = {"suppliers:risk"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.tools = [SupplierRiskTool()]

    async def execute(self, ctx: AgentContext, session) -> AgentResult:
        scored = [await self.tools[0].execute(offer=offer) for offer in ctx.data["offers"]]
        ctx.data["risk_offers"] = scored
        best = min((offer["risk_score"] for offer in scored), default=None)
        message = f"Scored {len(scored)} suppliers; lowest risk score is {best:.1f}" if best is not None else "No supplier risks to score"
        await log_event(session, ctx.workflow_id, self.name, "RISK_SCORED", message, scored)
        try:
            explanation = await self.llm.chat(
                system="Explain supplier risk scores briefly. Do not change the scores or recommend a supplier.",
                user=f"Supplier offers with deterministic risk scores: {scored}",
            )
            await log_event(
                session, ctx.workflow_id, self.name, "RISK_EXPLAINED", "Supplier risks explained by LLM", {"explanation": explanation},
            )
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
            await log_event(
                session, ctx.workflow_id, self.name, "LLM_UNAVAILABLE", "Risk explanation unavailable; deterministic score retained", {"error": str(error)},
            )
        return AgentResult("OK", message, {"offers": scored})
