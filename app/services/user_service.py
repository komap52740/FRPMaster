from sqlalchemy.ext.asyncio import AsyncSession
from app.repositories.user_repo import UserRepo
from app.models.user import User, UserRole
from typing import List, Optional

class UserService:
    @staticmethod
    async def get_or_create_user(session: AsyncSession, telegram_id: int, role: UserRole = UserRole.CLIENT) -> User:
        return await UserRepo.get_or_create(session, telegram_id, role)

    @staticmethod
    async def get_masters_and_admins(session: AsyncSession) -> List[User]:
        return await UserRepo.get_masters_and_admins(session)

    @staticmethod
    async def get_admins(session: AsyncSession) -> List[User]:
        return await UserRepo.get_admins(session)

    @staticmethod
    async def is_admin(session: AsyncSession, user_id: int) -> bool:
        user = await session.get(User, user_id)
        return user is not None and user.role == UserRole.ADMIN