from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collectors.bilibili import BilibiliCollector
from app.models.entities import (
    Account,
    AccountMetricSnapshot,
    Comment,
    JobRun,
    Subtitle,
    Video,
    VideoMetricSnapshot,
)
from app.services.metrics import checkpoint_schedule, classify_snapshot, ensure_utc


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def from_timestamp(value: int | float | None) -> datetime:
    return datetime.fromtimestamp(value or 0, UTC)


def create_job(
    db: Session,
    job_type: str,
    account_id: int | None = None,
    video_id: int | None = None,
) -> JobRun:
    job = JobRun(
        job_type=job_type,
        account_id=account_id,
        video_id=video_id,
        status="running",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def finish_job(db: Session, job: JobRun, status: str, message: str = "") -> None:
    job.status = status
    job.message = message[:4000]
    job.finished_at = datetime.now(UTC)
    db.commit()


def _save_account_snapshot(db: Session, account: Account, data: dict[str, Any]) -> None:
    now = datetime.now(UTC)
    latest = db.scalar(
        select(AccountMetricSnapshot)
        .where(AccountMetricSnapshot.account_id == account.id)
        .order_by(AccountMetricSnapshot.collected_at.desc())
        .limit(1)
    )
    # 账号总量每日保留一次；首次采集不受限制。
    if latest and ensure_utc(latest.collected_at) >= now - timedelta(hours=20):
        return
    db.add(
        AccountMetricSnapshot(
            account_id=account.id,
            followers=data["followers"],
            following=data["following"],
            likes=data["likes"],
            views=data["views"],
            video_count=data["video_count"],
            raw_json=dumps(data["raw"]),
        )
    )


def _video_from_detail(account: Account, detail: dict[str, Any], tags: list[str]) -> Video:
    return Video(
        account_id=account.id,
        aid=detail["aid"],
        bvid=detail["bvid"],
        cid=detail["cid"],
        title=detail["title"],
        description=detail["description"],
        cover_url=detail["cover_url"],
        published_at=from_timestamp(detail["published_at"]),
        duration_seconds=detail["duration_seconds"],
        category=detail["category"],
        tags_json=dumps(tags),
    )


def _update_video(video: Video, detail: dict[str, Any], tags: list[str] | None = None) -> None:
    video.aid = detail["aid"]
    video.cid = detail["cid"]
    video.title = detail["title"]
    video.description = detail["description"]
    video.cover_url = detail["cover_url"]
    video.published_at = from_timestamp(detail["published_at"])
    video.duration_seconds = detail["duration_seconds"]
    video.category = detail["category"]
    if tags is not None:
        video.tags_json = dumps(tags)
    video.last_collected_at = datetime.now(UTC)


def _add_snapshot(
    db: Session,
    account: Account,
    video: Video,
    detail: dict[str, Any],
    checkpoint: str,
    scheduled_for: datetime | None = None,
    delayed: bool = False,
) -> VideoMetricSnapshot | None:
    exists = db.scalar(
        select(VideoMetricSnapshot.id).where(
            VideoMetricSnapshot.video_id == video.id,
            VideoMetricSnapshot.checkpoint == checkpoint,
        )
    )
    if exists:
        return None
    metrics = detail["metrics"]
    snapshot = VideoMetricSnapshot(
        video_id=video.id,
        checkpoint=checkpoint,
        scheduled_for=scheduled_for,
        delayed=delayed,
        raw_json=dumps(detail["raw"].get("stat", {})),
        **metrics,
    )
    db.add(snapshot)
    db.flush()
    classify_snapshot(db, account, video, snapshot)
    return snapshot


async def _save_content_assets(
    db: Session,
    collector: BilibiliCollector,
    video: Video,
) -> None:
    if not video.subtitles:
        for item in await collector.get_subtitles(video.bvid, video.cid):
            db.add(Subtitle(video_id=video.id, **item))
    comments = await collector.get_top_comments(video.aid, 20)
    existing = set(db.scalars(select(Comment.rpid).where(Comment.video_id == video.id)).all())
    for item in comments:
        if item["rpid"] and item["rpid"] not in existing:
            db.add(
                Comment(
                    video_id=video.id,
                    rpid=item["rpid"],
                    author_name=item["author_name"],
                    message=item["message"],
                    likes=item["likes"],
                    published_at=from_timestamp(item["published_at"]),
                )
            )


async def ingest_video(
    db: Session,
    collector: BilibiliCollector,
    account: Account,
    bvid: str,
    checkpoint: str,
    *,
    collect_assets: bool = False,
    scheduled_for: datetime | None = None,
    delayed: bool = False,
) -> tuple[Video, bool]:
    detail = await collector.get_video(bvid)
    video = db.scalar(select(Video).where(Video.bvid == bvid))
    is_new = video is None
    tags: list[str] | None = None
    if is_new:
        tags = await collector.get_tags(bvid)
        video = _video_from_detail(account, detail, tags)
        db.add(video)
        db.flush()
    else:
        _update_video(video, detail)
    _add_snapshot(db, account, video, detail, checkpoint, scheduled_for, delayed)
    if collect_assets:
        await _save_content_assets(db, collector, video)
    db.commit()
    return video, is_new


async def backfill_account(db: Session, account_id: int, limit: int | None = None) -> int:
    account = db.get(Account, account_id)
    if not account:
        raise ValueError("账号不存在")
    job = create_job(db, "backfill", account_id=account.id)
    count = 0
    try:
        async with BilibiliCollector() as collector:
            profile = await collector.get_account(account.uid)
            account.name = profile["name"]
            account.last_error = None
            _save_account_snapshot(db, account, profile)
            rows = await collector.list_videos(account.uid, limit or account.backfill_limit)
            for row in rows:
                bvid = row.get("bvid")
                if not bvid:
                    continue
                _video, created = await ingest_video(
                    db,
                    collector,
                    account,
                    bvid,
                    "backfill",
                    # 历史回溯只采元数据和指标；字幕评论在分析时按需补采，避免请求洪峰。
                    collect_assets=False,
                )
                count += int(created)
            account.last_checked_at = datetime.now(UTC)
            db.commit()
        finish_job(db, job, "success", f"回溯完成，新增{count}条视频")
        return count
    except Exception as exc:
        account.last_error = str(exc)
        db.commit()
        finish_job(db, job, "failed", str(exc))
        raise


async def collect_video_assets(db: Session, video_id: int) -> None:
    video = db.get(Video, video_id)
    if not video:
        raise ValueError("视频不存在")
    async with BilibiliCollector() as collector:
        await _save_content_assets(db, collector, video)
    db.commit()


async def poll_account(db: Session, account_id: int) -> int:
    account = db.get(Account, account_id)
    if not account or not account.enabled:
        return 0
    job = create_job(db, "poll_account", account_id=account.id)
    new_count = 0
    try:
        async with BilibiliCollector() as collector:
            profile = await collector.get_account(account.uid)
            account.name = profile["name"]
            _save_account_snapshot(db, account, profile)
            rows = await collector.list_videos(account.uid, 20)
            for row in rows:
                bvid = row.get("bvid")
                if not bvid:
                    continue
                existing = db.scalar(select(Video.id).where(Video.bvid == bvid))
                if existing:
                    continue
                _video, created = await ingest_video(
                    db, collector, account, bvid, "discovered", collect_assets=True
                )
                new_count += int(created)
            account.last_checked_at = datetime.now(UTC)
            account.last_error = None
            db.commit()
        finish_job(db, job, "success", f"发现{new_count}条新视频")
        return new_count
    except Exception as exc:
        account.last_error = str(exc)
        db.commit()
        finish_job(db, job, "failed", str(exc))
        raise


async def collect_due_snapshots(db: Session) -> int:
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=31)
    videos = db.scalars(
        select(Video).where(Video.published_at >= cutoff, Video.published_at <= now)
    ).all()
    count = 0
    async with BilibiliCollector() as collector:
        for video in videos:
            existing = set(
                db.scalars(
                    select(VideoMetricSnapshot.checkpoint).where(
                        VideoMetricSnapshot.video_id == video.id
                    )
                ).all()
            )
            due = [
                (name, at)
                for name, at in checkpoint_schedule(video.published_at, now)
                if name not in existing
            ]
            if not due:
                continue
            detail = await collector.get_video(video.bvid)
            _update_video(video, detail)
            for name, scheduled_for in due:
                delayed = now > ensure_utc(scheduled_for) + timedelta(minutes=20)
                if _add_snapshot(
                    db,
                    video.account,
                    video,
                    detail,
                    name,
                    scheduled_for=scheduled_for,
                    delayed=delayed,
                ):
                    count += 1
            db.commit()
    return count
