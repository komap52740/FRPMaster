from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.redis import RedisStorage
from app.core.config import settings
import redis.asyncio as redis

redis_client = redis.from_url(settings.REDIS_URL)
storage = RedisStorage(redis_client)

bot = Bot(settings.MASTER_BOT_TOKEN)
dp = Dispatcher(storage=storage)

from app.bots.master.handlers import router
dp.include_router(router)