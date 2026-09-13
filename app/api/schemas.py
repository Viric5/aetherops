from datetime import datetime
from pydantic import BaseModel, Field

class OrderItem(BaseModel):
    product_id: int
    quantity: int = Field(gt=0)

class OrderCreate(BaseModel):
    customer_id: int
    items: list[OrderItem] = Field(min_length=1, max_length=1)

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
