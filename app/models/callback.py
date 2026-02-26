from sqlalchemy import String, DateTime, Index
from sqlalchemy.orm import Mapped, mapped_column
from datetime import datetime, timezone

from app.models.base import Base

class ProcessedCallback(Base):
    __tablename__ = "processed_callbacks"
    __table_args__ = (
        Index('ix_processed_callbacks_created_at', 'created_at'),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)  # callback_id
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))