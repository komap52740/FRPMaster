from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_current_user
from app.core.db import get_db
from app.services.stats_service import StatsService
from app.models.user import User



router = APIRouter(prefix="/api/stats", tags=["stats"])

@router.get("/")
async def get_stats(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    return await StatsService.get_stats(db)