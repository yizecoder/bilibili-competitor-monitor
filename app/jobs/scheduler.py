from __future__ import annotations

import asyncio
import threading
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal
from app.models.entities import Account, JobRun
from app.services.metrics import ensure_utc
from app.services.monitor import collect_due_snapshots, finish_job, poll_account

_scheduler: BackgroundScheduler | None = None
_run_lock = threading.Lock()


def _tick() -> None:
    if not _run_lock.acquire(blocking=False):
        return
    try:
        asyncio.run(_async_tick())
    finally:
        _run_lock.release()


async def _async_tick() -> None:
    with SessionLocal() as db:
        accounts = db.scalars(select(Account).where(Account.enabled.is_(True))).all()
        now = datetime.now(UTC)
        for account in accounts:
            last = ensure_utc(account.last_checked_at) if account.last_checked_at else None
            if last and now - last < timedelta(minutes=account.poll_interval_minutes):
                continue
            try:
                await poll_account(db, account.id)
            except Exception:
                # 单个账号失败不阻断其他账号，具体原因已经写入任务记录。
                continue

        job = JobRun(job_type="snapshot_tick", status="running")
        db.add(job)
        db.commit()
        db.refresh(job)
        try:
            count = await collect_due_snapshots(db)
            finish_job(db, job, "success", f"新增{count}个视频快照")
        except Exception as exc:
            finish_job(db, job, "failed", str(exc))


def start_scheduler() -> BackgroundScheduler | None:
    global _scheduler
    settings = get_settings()
    if not settings.enable_scheduler or _scheduler:
        return _scheduler
    _scheduler = BackgroundScheduler(timezone=settings.timezone)
    _scheduler.add_job(
        _tick,
        "interval",
        minutes=settings.scheduler_tick_minutes,
        id="monitor_tick",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        next_run_time=datetime.now(),
    )
    _scheduler.start()
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None
