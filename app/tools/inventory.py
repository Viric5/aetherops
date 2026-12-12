from sqlalchemy import select

from app.domain.models import Product
from app.tools.base import Tool


class CheckInventoryTool(Tool):
    name = "check_inventory"
    description = "Checks product stock for an order."

    async def execute(
        self, *, session, owner_id: str, product_id: int, quantity: int
    ) -> dict:
        product = (
            await session.execute(
                select(Product).where(
                    Product.id == product_id,
                    Product.owner_id == owner_id,
                ).with_for_update().execution_options(populate_existing=True)
            )
        ).scalar_one()
        return {
            "product": product,
            "required": quantity,
            "available": product.stock,
            "shortage": max(quantity - product.stock, 0),
        }

    async def reserve(self, *, session, product: Product, quantity: int) -> None:
        product.stock -= quantity
        await session.flush()
