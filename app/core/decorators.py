from functools import wraps
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import Depends
from app.database import get_db

def transactional(func):
    @wraps(func)
    async def wrapper(*args, db: AsyncSession = Depends(get_db), **kwargs):
        async with db.begin():
            return await func(*args, db=db, **kwargs)
    return wrapper
