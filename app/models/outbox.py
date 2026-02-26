from sqlalchemy import Column, Integer, String, DateTime, Boolean, JSON, Index
from sqlalchemy.orm import declarative_base
from datetime import datetime, timezone

Base = declarative_base()

class OutboxMessage(Base):
    __tablename__ = "outbox_messages"
    __table_args__ = (
        Index('ix_outbox_status_created', 'status', 'created_at'),
    )

    id = Column(Integer, primary_key=True)
    event_type = Column(String, nullable=False, index=True)
    payload = Column(JSON, nullable=False)
    status = Column(String, default='pending', nullable=False)  # pending, sent, failed
    attempts = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    processed_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(String, nullable=True)  