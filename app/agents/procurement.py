from app.agents.base import Agent, AgentContext, AgentResult
from app.agents.helpers import log_event
from app.tools.suppliers import SearchSuppliersTool, SupplierPriceTool


class ProcurementAgent(Agent):
    name = "procurement"
    instructions = "Find suppliers and calculate comparable purchase offers."
    permissions = {"suppliers:read"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.tools = [SearchSuppliersTool(), SupplierPriceTool()]

    async def execute(self, ctx: AgentContext, session) -> AgentResult:
        shortage = ctx.data["inventory"]["shortage"]
        suppliers = await self.tools[0].execute(
            session=session,
            owner_id=ctx.data["owner_id"],
            product_id=ctx.data["order"].product_id,
            quantity=shortage,
        )
        offers = [
            await self.tools[1].execute(supplier=supplier, quantity=shortage)
            for supplier in suppliers
        ]
        ctx.data["offers"] = offers
        message = f"Получено предложений поставщиков: {len(offers)} на {shortage} шт."
        await log_event(session, ctx.workflow_id, self.name, "SUPPLIERS_FOUND", message, offers)
        return AgentResult("OK", message, {"offers": offers})
