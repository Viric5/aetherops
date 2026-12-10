from datetime import datetime
from typing import Annotated, Literal
from pydantic import BaseModel, Field, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]

class OrderItem(BaseModel):
    product_id: int
    quantity: int = Field(gt=0)

class OrderCreate(BaseModel):
    customer_id: int | None = None
    items: list[OrderItem] = Field(min_length=1, max_length=1)

class CustomerCreate(BaseModel):
    name: Name

class ProductCreate(BaseModel):
    name: Name
    price: float = Field(gt=0)
    stock: int = Field(ge=0)

class CatalogImportRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)
    initial_stock: int = Field(default=0, ge=0, le=1_000_000)

class SupplierCreate(BaseModel):
    product_id: int
    name: Name
    unit_price: float = Field(gt=0)
    risk: Literal["LOW", "MEDIUM", "HIGH"]
    available_qty: int = Field(gt=0)

class OrderResponse(BaseModel):
    id: int
    workflow_id: int | None = None
    customer_id: int
    product_id: int
    quantity: int
    status: str

class WorkflowResponse(BaseModel):
    id: int
    order_id: int
    status: str
    current_step: str
    decision: str | None
    created_at: datetime
    updated_at: datetime

class ApprovalAction(BaseModel):
    approved: bool

class ShoppingAdviceRequest(BaseModel):
    need: str = Field(min_length=3, max_length=500)
    quantity: int = Field(default=1, gt=0, le=10000)
    budget: float | None = Field(default=None, gt=0)

class ShoppingRecommendation(BaseModel):
    product_id: int
    name: str
    unit_price: float
    quantity: int
    total_price: float
    available_stock: int
    shortage: int
    within_budget: bool | None
    matched_terms: list[str]
    reason: str

class ShoppingAdviceResponse(BaseModel):
    response: str
    response_source: Literal["deterministic", "llm"]
    notice: str | None = None
    needs_clarification: bool
    recommendations: list[ShoppingRecommendation]
