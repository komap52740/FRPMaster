from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List, Optional


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    DATABASE_URL: str = "postgresql+asyncpg://frp:frp_pass@localhost/frp"
    REDIS_URL: str = "redis://localhost:6379/0"

    CLIENT_BOT_TOKEN: str
    MASTER_BOT_TOKEN: str
    ADMIN_IDS: List[int] = []

    COOKIE_SECURE: bool = True   # по умолчанию True для продакшна

    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440

    MAX_ACTIVE_ORDERS_PER_MASTER: int = 5
    MAX_ITEMS_PER_ORDER: int = 5
    MAX_FILE_SIZE_MB: int = 10

    vps_domain: str
    vps_email: str

    @property
    def MAX_FILE_SIZE_BYTES(self) -> int:
        return self.MAX_FILE_SIZE_MB * 1024 * 1024

    STORAGE_TYPE: str = "local"  # local or s3
    S3_BUCKET: Optional[str] = None
    S3_ENDPOINT: Optional[str] = None
    AWS_ACCESS_KEY_ID: Optional[str] = None
    AWS_SECRET_ACCESS_KEY: Optional[str] = None

    PROMETHEUS_PORT: int = 8101
    SENTRY_DSN: Optional[str] = None

    SLA_REMINDER_MINUTES: int = 5
    NEW_ORDER_REMINDER_MINUTES: int = 5
    CLIENT_WAITING_REMINDER_MINUTES: int = 5

settings = Settings()