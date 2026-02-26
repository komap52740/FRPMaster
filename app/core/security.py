from sqlalchemy import select, update   # добавить update
import uuid
import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any

import jwt
from fastapi import HTTPException, status, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.config import settings
from app.models.user import User
from app.models.refresh_token import RefreshToken

# JWT settings
ALGORITHM = settings.JWT_ALGORITHM
ACCESS_TOKEN_EXPIRE_MINUTES = 15          # 15 минут
REFRESH_TOKEN_EXPIRE_DAYS = 7              # 7 дней

def create_access_token(user_id: int) -> str:
    payload = {
        "sub": str(user_id),
        "jti": str(uuid.uuid4()),
        "exp": datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=ALGORITHM)

def create_refresh_token() -> str:
    """Создаёт сырой refresh токен (случайная строка)."""
    return str(uuid.uuid4())

def hash_refresh_token(token: str) -> str:
    """SHA256 хеш refresh токена."""
    return hashlib.sha256(token.encode()).hexdigest()

def verify_access_token(token: str) -> Dict[str, Any]:
    try:
        payload = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token"
        )

async def create_refresh_token_record(
    db: AsyncSession,
    user_id: int,
    rotated_from_id: Optional[int] = None
) -> RefreshToken:
    """Создаёт запись refresh токена в БД и возвращает объект (без сохранения)."""
    jti = str(uuid.uuid4())
    raw_token = create_refresh_token()
    token_hash = hash_refresh_token(raw_token)
    expires_at = datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)

    refresh_record = RefreshToken(
        user_id=user_id,
        token_hash=token_hash,
        jti=jti,
        expires_at=expires_at,
        revoked=False,
        rotated_from=rotated_from_id,
        created_at=datetime.now(timezone.utc)
    )
    return refresh_record, raw_token

async def verify_refresh_token(db: AsyncSession, raw_token: str) -> Optional[RefreshToken]:
    """Проверяет refresh токен и возвращает запись, если валиден.
    Если токен отозван, отзывает ВСЕ токены пользователя (Stripe-style)."""
    token_hash = hash_refresh_token(raw_token)
    result = await db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    )
    record = result.scalar_one_or_none()
    if not record:
        return None

    # Если токен отозван – подозрение на кражу
    if record.revoked:
        await revoke_all_user_tokens(db, record.user_id)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token reuse detected"
        )

    if record.expires_at <= datetime.now(timezone.utc):
        return None

    return record

async def revoke_refresh_token(db: AsyncSession, record: RefreshToken) -> None:
    """Отзывает токен (без коммита – коммит должен быть сделан вызывающей стороной)."""
    record.revoked = True
    db.add(record)
    # коммит НЕ здесь

async def revoke_all_user_tokens(db: AsyncSession, user_id: int) -> None:
    """Отзывает все refresh токены пользователя (при подозрении на кражу)."""
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked == False)
        .values(revoked=True)
    )