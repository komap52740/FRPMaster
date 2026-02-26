from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import Optional, List

from app.models.user import User, UserRole

class UserRepo:
    @staticmethod
    async def get_by_telegram_id(session: AsyncSession, telegram_id: int) -> Optional[User]:
        return await session.scalar(select(User).where(User.telegram_id == telegram_id))

    @staticmethod
    async def get_or_create(session: AsyncSession, telegram_id: int, role: UserRole = UserRole.CLIENT) -> User:
        user = await UserRepo.get_by_telegram_id(session, telegram_id)
        if not user:
            user = User(telegram_id=telegram_id, role=role)
            session.add(user)
        elif role and role == UserRole.ADMIN and user.role != UserRole.ADMIN:
            user.role = UserRole.ADMIN
        await session.flush()
        return user

    @staticmethod
    async def get_masters_and_admins(session: AsyncSession) -> List[User]:
        result = await session.execute(
            select(User).where(User.role.in_([UserRole.MASTER, UserRole.ADMIN]))
        )
        return result.scalars().all()

    @staticmethod
    async def get_admins(session: AsyncSession) -> List[User]:
        result = await session.execute(select(User).where(User.role == UserRole.ADMIN))
        return result.scalars().all()