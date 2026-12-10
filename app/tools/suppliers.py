from sqlalchemy import select

from app.domain.models import Supplier
from app.tools.base import Tool


class SearchSuppliersTool(Tool):
    name = "search_suppliers"
    description = "Finds suppliers that can cover a shortage."

    async def execute(
        self, *, session, owner_id: str, product_id: int, quantity: int
    ) -> list[dict]:
        suppliers = (
            await session.execute(
                select(Supplier).where(
                    Supplier.owner_id == owner_id,
                    Supplier.product_id == product_id,
                    Supplier.available_qty >= quantity,
                )
            )
        ).scalars().all()
        return [
            {
                "id": supplier.id,
                "name": supplier.name,
                "unit_price": supplier.unit_price,
                "risk": supplier.risk,
                "available_qty": supplier.available_qty,
            }
            for supplier in suppliers
        ]


class SupplierPriceTool(Tool):
    name = "get_supplier_price"
    description = "Calculates the purchase total for a supplier offer."

    async def execute(self, *, supplier: dict, quantity: int) -> dict:
        return {**supplier, "total": round(supplier["unit_price"] * quantity, 2)}


class SupplierRiskTool(Tool):
    name = "check_supplier_risk"
    description = "Converts supplier risk into a sortable risk score."

    async def execute(self, *, offer: dict) -> dict:
        risk_rank = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}
        score = risk_rank[offer["risk"]] * 100 + offer["total"] / 1000
        return {**offer, "risk_score": round(score, 3)}
