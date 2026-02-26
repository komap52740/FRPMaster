import asyncio
import logging
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import AsyncSessionLocal
from app.models.outbox import OutboxMessage
from app.services.notification_service import handle_outbox_event

logger = logging.getLogger(__name__)

async def process_outbox():
    while True:
        try:
            async with AsyncSessionLocal() as session:
                # Берём сообщения с блокировкой SKIP LOCKED
                stmt = (
                    select(OutboxMessage)
                    .where(OutboxMessage.status == "pending")
                    .with_for_update(skip_locked=True)
                    .limit(50)
                )
                result = await session.execute(stmt)
                messages = result.scalars().all()

                for msg in messages:
                    try:
                        await handle_outbox_event(msg)
                        msg.status = "sent"
                        msg.processed_at = datetime.now(timezone.utc)
                        msg.attempts += 1
                    except Exception as e:
                        logger.exception(f"Outbox message {msg.id} failed: {e}")
                        msg.attempts += 1
                        msg.last_error = str(e)
                        if msg.attempts >= 5:
                            msg.status = "failed"
                        # Здесь можно добавить exponential backoff, но для простоты пропустим
                    await session.commit()
        except Exception as e:
            logger.exception("Outbox worker error")
        await asyncio.sleep(5)

if __name__ == "__main__":
    asyncio.run(process_outbox())