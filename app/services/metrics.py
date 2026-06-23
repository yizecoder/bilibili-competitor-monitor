from __future__ import annotations

from datetime import UTC, datetime, timedelta
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import Account, Alert, Video, VideoMetricSnapshot

CHECKPOINTS = [
    ("1h", timedelta(hours=1)),
    ("6h", timedelta(hours=6)),
    ("24h", timedelta(days=1)),
    ("3d", timedelta(days=3)),
    ("7d", timedelta(days=7)),
]


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def checkpoint_schedule(
    published_at: datetime, now: datetime | None = None
) -> list[tuple[str, datetime]]:
    published_at = ensure_utc(published_at)
    now = ensure_utc(now or datetime.now(UTC))
    schedule = [(name, published_at + delta) for name, delta in CHECKPOINTS]
    for day in range(8, 31):
        schedule.append((f"day_{day}", published_at + timedelta(days=day)))
    return [(name, due) for name, due in schedule if due <= now]


def engagement_rate(snapshot: VideoMetricSnapshot) -> float:
    if snapshot.views <= 0:
        return 0.0
    interactions = (
        snapshot.likes + snapshot.coins + snapshot.favorites + snapshot.replies + snapshot.shares
    )
    return interactions / snapshot.views


def view_velocity(current: VideoMetricSnapshot, previous: VideoMetricSnapshot | None) -> float:
    if not previous:
        return 0.0
    elapsed = (ensure_utc(current.collected_at) - ensure_utc(previous.collected_at)).total_seconds()
    if elapsed <= 0:
        return 0.0
    return max(0, current.views - previous.views) / (elapsed / 3600)


def calculate_baseline(
    db: Session,
    video: Video,
    checkpoint: str,
    window: int,
) -> tuple[float | None, str]:
    """优先使用同节点真实快照；不足10条时退化到成熟视频当前值。"""
    same_checkpoint = db.scalars(
        select(VideoMetricSnapshot.views)
        .join(Video)
        .where(
            Video.account_id == video.account_id,
            Video.published_at < video.published_at,
            VideoMetricSnapshot.checkpoint == checkpoint,
        )
        .order_by(Video.published_at.desc())
        .limit(window)
    ).all()
    positive = [value for value in same_checkpoint if value > 0]
    if len(positive) >= 10:
        return float(median(positive)), "tracked"

    cutoff = ensure_utc(video.published_at) - timedelta(days=7)
    mature_videos = db.scalars(
        select(Video)
        .where(Video.account_id == video.account_id, Video.published_at <= cutoff)
        .order_by(Video.published_at.desc())
        .limit(window)
    ).all()
    latest_values: list[int] = []
    for historic in mature_videos:
        latest = db.scalar(
            select(VideoMetricSnapshot)
            .where(VideoMetricSnapshot.video_id == historic.id)
            .order_by(VideoMetricSnapshot.collected_at.desc())
            .limit(1)
        )
        if latest and latest.views > 0:
            latest_values.append(latest.views)
    if len(latest_values) >= 5:
        return float(median(latest_values)), "estimated"
    return None, "insufficient"


def classify_snapshot(
    db: Session,
    account: Account,
    video: Video,
    snapshot: VideoMetricSnapshot,
) -> None:
    baseline, quality = calculate_baseline(db, video, snapshot.checkpoint, account.baseline_window)
    snapshot.baseline_quality = quality
    if not baseline:
        snapshot.baseline_multiple = None
        snapshot.viral_level = None
        return

    multiple = snapshot.views / baseline
    snapshot.baseline_multiple = round(multiple, 3)
    if multiple >= account.threshold_strong:
        level = "strong"
    elif multiple >= account.threshold_viral:
        level = "viral"
    elif multiple >= account.threshold_potential:
        level = "potential"
    else:
        level = "normal"
    snapshot.viral_level = level

    if level in {"potential", "viral", "strong"}:
        existing = db.scalar(select(Alert).where(Alert.video_id == video.id, Alert.level == level))
        if not existing:
            label = {"potential": "潜力", "viral": "爆款", "strong": "强爆款"}[level]
            db.add(
                Alert(
                    video_id=video.id,
                    level=level,
                    title=f"{label}视频：{video.title}",
                    message=f"{snapshot.checkpoint}播放量达到账号基线的{multiple:.2f}倍",
                )
            )
