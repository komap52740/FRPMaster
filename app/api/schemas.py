from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime

class OrderItemOut(BaseModel):
    id: int
    model_name: str
    photo_path: str

class OrderOut(BaseModel):
    id: int
    status: str
    price: Optional[int]
    price_confirmed: bool
    created_at: datetime
    updated_at: datetime
    client: Optional[dict]
    master: Optional[dict]
    items: List[OrderItemOut]
    has_unread: bool

class OrderDetailOut(OrderOut):
    messages: List[dict]

class SetPriceIn(BaseModel):
    price: int