from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.settings import Setting
from typing import Optional

class SettingsService:
    @staticmethod
    async def get_setting(session: AsyncSession, key: str) -> Optional[str]:
        return await session.scalar(select(Setting.value).where(Setting.key == key))

    @staticmethod
    async def set_setting(session: AsyncSession, key: str, value: str):
        setting = await session.scalar(select(Setting).where(Setting.key == key))
        if setting:
            setting.value = value
        else:
            session.add(Setting(key=key, value=value))

    @staticmethod
    async def get_payment_details(session: AsyncSession) -> tuple[Optional[str], Optional[str]]:
        card = await SettingsService.get_setting(session, "payment_card")
        name = await SettingsService.get_setting(session, "payment_name")
        return card, name