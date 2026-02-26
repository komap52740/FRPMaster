from sqlalchemy import String, Integer, BigInteger, ForeignKey, DateTime, Boolean, Text, Index, case
from sqlalchemy.orm import Mapped, mapped_column, relationship
from datetime import datetime, timezone
from typing import Optional, List
from enum import Enum

from app.models.base import Base

class OrderStatus(str, Enum):
    NEW = "NEW"
    PRICE_NEGOTIATION = "PRICE_NEGOTIATION"
    WAITING_PRICE_CONFIRMATION = "WAITING_PRICE_CONFIRMATION"
    WAITING_PAYMENT = "WAITING_PAYMENT"
    PAYMENT_SENT = "PAYMENT_SENT"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"

STATUS_PROGRESS = {
    OrderStatus.NEW: 10,
    OrderStatus.PRICE_NEGOTIATION: 30,
    OrderStatus.WAITING_PRICE_CONFIRMATION: 45,
    OrderStatus.WAITING_PAYMENT: 60,
    OrderStatus.PAYMENT_SENT: 75,
    OrderStatus.IN_PROGRESS: 90,
    OrderStatus.COMPLETED: 100,
    OrderStatus.CANCELLED: 100,
}

def get_status_progress(status: OrderStatus) -> int:
    return STATUS_PROGRESS.get(status, 0)

class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        Index('ix_orders_status', 'status'),
        Index('ix_orders_assigned_master_id', 'assigned_master_id'),
        Index('ix_orders_updated_at', 'updated_at'),
        Index('ix_orders_client_id', 'client_id'),
        Index('ix_orders_assigned_master_id_status', 'assigned_master_id', 'status'),
        Index('ix_orders_status_updated_at', 'status', 'updated_at'),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    assigned_master_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)

    status: Mapped[OrderStatus] = mapped_column(String, default=OrderStatus.NEW)
    reminder_count: Mapped[int] = mapped_column(Integer, default=0)
    escalated: Mapped[bool] = mapped_column(Boolean, default=False)

    price: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    price_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)

    last_client_message_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_master_message_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    # Оптимистичная блокировка
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    client: Mapped["User"] = relationship(foreign_keys=[client_id], back_populates="orders")
    master: Mapped["User"] = relationship(foreign_keys=[assigned_master_id], back_populates="master_orders")
    items: Mapped[List["OrderItem"]] = relationship(back_populates="order", cascade="all, delete-orphan")
    messages: Mapped[List["OrderMessage"]] = relationship(back_populates="order", cascade="all, delete-orphan")
    payment: Mapped["Payment"] = relationship(back_populates="order", uselist=False, cascade="all, delete-orphan")
    events: Mapped[List["OrderEvent"]] = relationship(back_populates="order", cascade="all, delete-orphan")

class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    model_name: Mapped[str] = mapped_column(String)
    photo_path: Mapped[str] = mapped_column(String)

    order: Mapped["Order"] = relationship(back_populates="items")

class OrderMessage(Base):
    __tablename__ = "order_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    sender_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    order: Mapped["Order"] = relationship(back_populates="messages")
    sender: Mapped[Optional["User"]] = relationship()

class OrderEvent(Base):
    __tablename__ = "order_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    actor_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    old_status: Mapped[OrderStatus] = mapped_column(String)
    new_status: Mapped[OrderStatus] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    order: Mapped["Order"] = relationship(back_populates="events")
    actor: Mapped[Optional["User"]] = relationship()