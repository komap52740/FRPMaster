from sqlalchemy import String, BigInteger, Boolean, Integer, Text, Float, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from typing import Optional, List
from enum import Enum

from app.models.base import Base

class UserRole(str, Enum):
    CLIENT = "CLIENT"
    MASTER = "MASTER"
    ADMIN = "ADMIN"

class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    role: Mapped[UserRole] = mapped_column(String)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    ignored_orders_count: Mapped[int] = mapped_column(Integer, default=0)
    completed_orders_count: Mapped[int] = mapped_column(Integer, default=0)

    client_profile: Mapped["ClientProfile"] = relationship(back_populates="user", uselist=False)
    orders: Mapped[List["Order"]] = relationship(foreign_keys="Order.client_id", back_populates="client")
    master_orders: Mapped[List["Order"]] = relationship(foreign_keys="Order.assigned_master_id", back_populates="master")

class ClientProfile(Base):
    __tablename__ = "client_profiles"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    tags: Mapped[Optional[str]] = mapped_column(String)
    is_blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    rating: Mapped[float] = mapped_column(default=5.0)
    successful_orders: Mapped[int] = mapped_column(Integer, default=0)
    cancelled_orders: Mapped[int] = mapped_column(Integer, default=0)
    fraud_flags: Mapped[int] = mapped_column(Integer, default=0)

    user: Mapped["User"] = relationship(back_populates="client_profile")