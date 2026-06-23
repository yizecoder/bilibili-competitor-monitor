from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """运行配置。敏感字段只从环境变量或本地 .env 读取。"""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "B站UP主数据监控"
    app_host: str = "127.0.0.1"
    app_port: int = 8787
    database_url: str = f"sqlite:///{(PROJECT_ROOT / 'data' / 'monitor.db').as_posix()}"
    enable_scheduler: bool = True
    scheduler_tick_minutes: int = Field(default=5, ge=1, le=60)

    bilibili_cookie: str = ""
    bilibili_cookies_file: str = ""
    bilibili_requests_per_second: float = Field(default=0.8, gt=0, le=5)
    bilibili_max_retries: int = Field(default=4, ge=1, le=10)

    openai_base_url: str = "https://api.openai.com/v1"
    openai_api_key: str = ""
    openai_model: str = ""
    timezone: str = "Asia/Shanghai"

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


@lru_cache
def get_settings() -> Settings:
    return Settings()
