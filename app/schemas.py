from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AccountCreate(BaseModel):
    uid_or_url: str = Field(min_length=1, max_length=255)
    alias: str | None = Field(default=None, max_length=128)
    group_name: str | None = Field(default=None, max_length=64)
    tags: list[str] = []
    backfill_limit: int = Field(default=100, ge=1, le=500)
    poll_interval_minutes: int = Field(default=30, ge=10, le=1440)


class AccountUpdate(BaseModel):
    alias: str | None = Field(default=None, max_length=128)
    group_name: str | None = Field(default=None, max_length=64)
    tags: list[str] | None = None
    enabled: bool | None = None
    backfill_limit: int | None = Field(default=None, ge=1, le=500)
    poll_interval_minutes: int | None = Field(default=None, ge=10, le=1440)
    baseline_window: int | None = Field(default=None, ge=10, le=100)
    threshold_potential: float | None = Field(default=None, ge=1)
    threshold_viral: float | None = Field(default=None, ge=1)
    threshold_strong: float | None = Field(default=None, ge=1)


class AccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    platform: str
    uid: str
    url: str
    name: str | None
    alias: str | None
    group_name: str | None
    enabled: bool
    backfill_limit: int
    poll_interval_minutes: int
    last_checked_at: datetime | None
    last_error: str | None
    created_at: datetime


class VideoRead(BaseModel):
    id: int
    account_id: int
    account_name: str | None
    bvid: str
    title: str
    note: str
    cover_url: str | None
    published_at: datetime
    duration_seconds: int
    views: int
    likes: int
    favorites: int
    replies: int
    baseline_multiple: float | None
    viral_level: str | None
    insight_status: str | None


class VideoUpdate(BaseModel):
    note: str = Field(default="", max_length=1000)


class TaskResponse(BaseModel):
    status: str
    message: str
    job_id: int | None = None
