from app.agents.base import Agent, AgentContext, AgentResult
from app.agents.helpers import log_event
from app.config import settings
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
        message = (
            f"Оценено поставщиков: {len(scored)}; минимальный риск {best:.1f}"
            if best is not None else "Нет поставщиков для оценки риска"
        )
        await log_event(session, ctx.workflow_id, self.name, "RISK_SCORED", message, scored)
        if not settings.llm_enabled or not settings.llm_api_key.strip():
            return AgentResult("OK", message, {"offers": scored})
        try:
            explanation = await self.llm.chat(
                system=(
                    "Кратко объясни оценки риска поставщиков на русском языке. "
                    "Не меняй оценки и не выбирай поставщика. Используй только переданные факты."
                ),
                user=f"Предложения поставщиков и детерминированные оценки риска: {scored}",
            )
            await log_event(
                session, ctx.workflow_id, self.name, "RISK_EXPLAINED", "Модель пояснила оценку рисков", {"explanation": explanation},
            )
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
            await log_event(
                session, ctx.workflow_id, self.name, "LLM_UNAVAILABLE", "Пояснение модели недоступно; детерминированная оценка сохранена", {"error": str(error)},
            )
        return AgentResult("OK", message, {"offers": scored})
