import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Request, Response, HTTPException, status, Depends
from fastapi.security import HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update

from app.api.deps import get_db
from app.core.security import (
    create_access_token, create_refresh_token_record,
    verify_refresh_token, revoke_refresh_token,
    revoke_all_user_tokens, hash_refresh_token
)
from app.models.user import User
from app.models.refresh_token import RefreshToken
from app.schemas.auth import LoginRequest, TokenResponse  # создадим эти схемы
import jwt
from app.core.config import settings

router = APIRouter()

# Настройки cookie
ACCESS_TOKEN_MAX_AGE = 15 * 60          # 15 минут
REFRESH_TOKEN_MAX_AGE = 7 * 24 * 60 * 60  # 7 дней

def set_auth_cookies(response: Response, access_token: str, refresh_token: str):
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        max_age=ACCESS_TOKEN_MAX_AGE,
        path="/"
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="strict",
        max_age=REFRESH_TOKEN_MAX_AGE,
        path="/auth"
    )

def clear_auth_cookies(response: Response):
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("refresh_token", path="/auth")

@router.post("/login")
async def login(
    request: LoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db)
):
    # Здесь должна быть проверка пароля или телеграм-логина
    # Упрощённо: получаем пользователя по telegram_id
    user = await db.scalar(select(User).where(User.telegram_id == request.telegram_id))
    if not user:
        raise HTTPException(status_code=400, detail="User not found")

    # Создаём access токен
    access_token = create_access_token({"sub": str(user.id), "role": user.role.value})

    # Создаём refresh токен
    refresh_record, raw_refresh = await create_refresh_token_record(db, user.id)
    db.add(refresh_record)
    await db.commit()

    set_auth_cookies(response, access_token, raw_refresh)
    return {"status": "ok", "access_token": access_token}  # access_token возвращается для тестирования, в проде можно не возвращать

@router.post("/refresh")
async def refresh(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db)
):
    refresh_token = request.cookies.get("refresh_token")
    if not refresh_token:
        raise HTTPException(status_code=401, detail="Missing refresh token")

    # Проверяем токен
    record = await verify_refresh_token(db, refresh_token)
    if not record:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")

    # Получаем пользователя
    user = await db.get(User, record.user_id)
    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    # Начинаем ротацию: отзываем старый токен, создаём новый
    old_id = record.id
    await revoke_refresh_token(db, record)

    new_record, new_raw = await create_refresh_token_record(db, user.id, rotated_from_id=old_id)
    db.add(new_record)
    await db.commit()

    # Создаём новый access
    access_token = create_access_token({"sub": str(user.id), "role": user.role.value})

    set_auth_cookies(response, access_token, new_raw)
    return {"status": "ok"}

@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db)
):
    refresh_token = request.cookies.get("refresh_token")
    if refresh_token:
        record = await verify_refresh_token(db, refresh_token)
        if record:
            await revoke_refresh_token(db, record)
            await db.commit()
    clear_auth_cookies(response)
    return {"status": "ok"}

@router.post("/logout-all")
async def logout_all(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db)
):
    """При подозрении на компрометацию — отзывает все токены пользователя."""
    # Определяем пользователя по access токену (если есть)
    access_token = request.cookies.get("access_token")
    if not access_token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = jwt.decode(access_token, settings.JWT_SECRET_KEY, algorithms=[ALGORITHM])
        user_id = int(payload.get("sub"))
    except:
        raise HTTPException(status_code=401, detail="Invalid access token")

    await revoke_all_user_tokens(db, user_id)
    await db.commit()
    clear_auth_cookies(response)
    return {"status": "ok"}

@router.post("/login")
async def login(form_data: OAuth2PasswordRequestForm = Depends(), db: AsyncSession = Depends(get_db)):
    user = await authenticate_user(db, form_data.username, form_data.password)
    if not user:
        raise HTTPException(status_code=401, detail="Incorrect email or password")

    access_token = create_access_token({"sub": str(user.id)})
    refresh_token = create_refresh_token({"sub": str(user.id)})

    await create_session(db, user.id, refresh_token)

    response = JSONResponse({"access_token": access_token, "token_type": "bearer"})
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=False,  # True в проде
        samesite="lax",
        max_age=60*60*24*30
    )
    return response

@router.post("/refresh")
async def refresh_token(request: Request, db: AsyncSession = Depends(get_db)):
    refresh_token = request.cookies.get("refresh_token")
    if not refresh_token:
        raise HTTPException(status_code=401, detail="No refresh token")

    result = await db.execute(select(UserSession).where(UserSession.refresh_token == refresh_token))
    session = result.scalar_one_or_none()

    if not session or session.revoked or session.expires_at < datetime.utcnow():
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")

    # Rotation
    new_refresh_token = create_refresh_token({"sub": str(session.user_id)})
    session.refresh_token = new_refresh_token
    session.expires_at = datetime.utcnow() + timedelta(days=30)
    await db.commit()

    new_access_token = create_access_token({"sub": str(session.user_id)})

    response = JSONResponse({"access_token": new_access_token})
    response.set_cookie("refresh_token", new_refresh_token, httponly=True, secure=False, samesite="lax", max_age=60*60*24*30)
    return response