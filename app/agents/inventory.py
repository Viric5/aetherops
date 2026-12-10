from app.agents.base import Agent, AgentContext, AgentResult
from app.agents.helpers import log_event
from app.tools.inventory import CheckInventoryTool


class InventoryAgent(Agent):
    name = "inventory"
    instructions = "Use deterministic stock rules; reserve only when stock is sufficient."
    permissions = {"inventory:read", "inventory:reserve"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.tools = [CheckInventoryTool()]

    async def execute(self, ctx: AgentContext, session) -> AgentResult:
        order = ctx.data["order"]
        inventory = await self.tools[0].execute(
            session=session,
            owner_id=ctx.data["owner_id"],
            product_id=order.product_id,
            quantity=order.quantity,
        )
        ctx.data["product"] = inventory.pop("product")
        if inventory["shortage"]:
            message = (
                f"На складе {inventory['available']} шт.; "
                f"не хватает {inventory['shortage']} шт."
            )
            await log_event(session, ctx.workflow_id, self.name, "SHORTAGE", message, inventory)
            return AgentResult("SHORTAGE", message, inventory)
        await self.tools[0].reserve(session=session, product=ctx.data["product"], quantity=order.quantity)
        message = f"Со склада зарезервировано {order.quantity} шт."
        await log_event(session, ctx.workflow_id, self.name, "RESERVED", message, inventory)
        return AgentResult("OK", message, inventory)
