from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.collectors.bilibili import parse_uid
from app.config import get_settings
from app.database import SessionLocal, get_db
from app.models.entities import (
    Account,
    AccountMetricSnapshot,
    AIInsight,
    Alert,
    JobRun,
    Video,
    VideoMetricSnapshot,
)
from app.schemas import AccountCreate, AccountUpdate, TaskResponse, VideoUpdate
from app.services.ai_analysis import analyze_video, topic_summary
from app.services.metrics import engagement_rate, view_velocity
from app.services.monitor import backfill_account, collect_video_assets, poll_account

router = APIRouter(prefix="/api")


def is_allowed_cover_url(url: str) -> bool:
    """只允许代理B站图片域名，防止封面接口被利用进行SSRF。"""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return parsed.scheme in {"http", "https"} and (
        host == "hdslb.com"
        or host.endswith(".hdslb.com")
        or host == "biliimg.com"
        or host.endswith(".biliimg.com")
    )


def _json(value: str | None, fallback: Any) -> Any:
    try:
        return json.loads(value or "")
    except (json.JSONDecodeError, TypeError):
        return fallback


def _run_backfill(account_id: int, limit: int | None = None) -> None:
    with SessionLocal() as db:
        asyncio.run(backfill_account(db, account_id, limit))


def _run_poll(account_id: int) -> None:
    with SessionLocal() as db:
        asyncio.run(poll_account(db, account_id))


def _run_analysis(video_id: int) -> None:
    with SessionLocal() as db:

        async def run() -> None:
            await collect_video_assets(db, video_id)
            await analyze_video(db, video_id)

        asyncio.run(run())


def _account_dict(db: Session, account: Account) -> dict[str, Any]:
    latest = db.scalar(
        select(AccountMetricSnapshot)
        .where(AccountMetricSnapshot.account_id == account.id)
        .order_by(AccountMetricSnapshot.collected_at.desc())
        .limit(1)
    )
    return {
        "id": account.id,
        "platform": account.platform,
        "uid": account.uid,
        "url": account.url,
        "name": account.name,
        "alias": account.alias,
        "group_name": account.group_name,
        "tags": _json(account.tags_json, []),
        "enabled": account.enabled,
        "backfill_limit": account.backfill_limit,
        "poll_interval_minutes": account.poll_interval_minutes,
        "baseline_window": account.baseline_window,
        "threshold_potential": account.threshold_potential,
        "threshold_viral": account.threshold_viral,
        "threshold_strong": account.threshold_strong,
        "last_checked_at": account.last_checked_at,
        "last_error": account.last_error,
        "metrics": {
            "followers": latest.followers if latest else 0,
            "following": latest.following if latest else 0,
            "likes": latest.likes if latest else 0,
            "views": latest.views if latest else 0,
            "video_count": latest.video_count if latest else 0,
            "collected_at": latest.collected_at if latest else None,
        },
    }


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "time": datetime.now(UTC).isoformat()}


@router.get("/assets/covers/{bvid}")
async def cover_asset(bvid: str, db: Session = Depends(get_db)) -> Response:
    video = db.scalar(select(Video).where(Video.bvid == bvid))
    if not video or not video.cover_url:
        raise HTTPException(status_code=404, detail="封面不存在")
    if not is_allowed_cover_url(video.cover_url):
        raise HTTPException(status_code=400, detail="封面地址不受信任")
    url = video.cover_url.replace("http://", "https://", 1)
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            upstream = await client.get(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                    "Referer": "https://www.bilibili.com/",
                },
            )
            upstream.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="读取B站封面失败") from exc
    content_type = upstream.headers.get("content-type", "image/jpeg").split(";", 1)[0]
    if not content_type.startswith("image/"):
        raise HTTPException(status_code=502, detail="B站返回的封面格式异常")
    return Response(
        content=upstream.content,
        media_type=content_type,
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.get("/overview")
def overview(db: Session = Depends(get_db)) -> dict[str, Any]:
    account_count = db.scalar(select(func.count()).select_from(Account)) or 0
    video_count = db.scalar(select(func.count()).select_from(Video)) or 0
    unread_alerts = (
        db.scalar(select(func.count()).select_from(Alert).where(Alert.read.is_(False))) or 0
    )
    failed_jobs = (
        db.scalar(select(func.count()).select_from(JobRun).where(JobRun.status == "failed")) or 0
    )
    alerts = db.scalars(select(Alert).order_by(Alert.created_at.desc()).limit(10)).all()
    latest_videos = db.scalars(select(Video).order_by(Video.published_at.desc()).limit(10)).all()
    return {
        "counts": {
            "accounts": account_count,
            "videos": video_count,
            "unread_alerts": unread_alerts,
            "failed_jobs": failed_jobs,
        },
        "alerts": [
            {
                "id": item.id,
                "video_id": item.video_id,
                "level": item.level,
                "title": item.title,
                "message": item.message,
                "read": item.read,
                "created_at": item.created_at,
            }
            for item in alerts
        ],
        "latest_videos": [
            {
                "id": video.id,
                "bvid": video.bvid,
                "title": video.title,
                "account": video.account.alias or video.account.name or video.account.uid,
                "published_at": video.published_at,
                "cover_url": video.cover_url,
            }
            for video in latest_videos
        ],
    }


@router.post("/accounts", status_code=status.HTTP_201_CREATED)
def create_account(
    payload: AccountCreate,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        uid = parse_uid(payload.uid_or_url)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if db.scalar(select(Account).where(Account.uid == uid)):
        raise HTTPException(status_code=409, detail="该账号已存在")
    account = Account(
        uid=uid,
        url=f"https://space.bilibili.com/{uid}",
        alias=payload.alias,
        group_name=payload.group_name,
        tags_json=json.dumps(payload.tags, ensure_ascii=False),
        backfill_limit=payload.backfill_limit,
        poll_interval_minutes=payload.poll_interval_minutes,
    )
    db.add(account)
    db.commit()
    db.refresh(account)
    background.add_task(_run_backfill, account.id, payload.backfill_limit)
    return _account_dict(db, account)


@router.get("/accounts")
def list_accounts(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    accounts = db.scalars(select(Account).order_by(Account.created_at.desc())).all()
    return [_account_dict(db, account) for account in accounts]


@router.get("/accounts/{account_id}")
def get_account(account_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    account = db.get(Account, account_id)
    if not account:
        raise HTTPException(status_code=404, detail="账号不存在")
    data = _account_dict(db, account)
    data["video_count_local"] = (
        db.scalar(select(func.count()).select_from(Video).where(Video.account_id == account.id))
        or 0
    )
    return data


@router.patch("/accounts/{account_id}")
def update_account(
    account_id: int,
    payload: AccountUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    account = db.get(Account, account_id)
    if not account:
        raise HTTPException(status_code=404, detail="账号不存在")
    values = payload.model_dump(exclude_unset=True)
    tags = values.pop("tags", None)
    if tags is not None:
        account.tags_json = json.dumps(tags, ensure_ascii=False)
    for key, value in values.items():
        setattr(account, key, value)
    if not (account.threshold_potential <= account.threshold_viral <= account.threshold_strong):
        raise HTTPException(status_code=422, detail="阈值必须满足：潜力 ≤ 爆款 ≤ 强爆款")
    db.commit()
    db.refresh(account)
    return _account_dict(db, account)


@router.delete("/accounts/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(account_id: int, db: Session = Depends(get_db)) -> None:
    if not db.get(Account, account_id):
        raise HTTPException(status_code=404, detail="账号不存在")
    db.execute(delete(Account).where(Account.id == account_id))
    db.commit()


@router.post("/accounts/{account_id}/backfill", response_model=TaskResponse)
def trigger_backfill(
    account_id: int,
    background: BackgroundTasks,
    limit: int | None = Query(default=None, ge=1, le=500),
    db: Session = Depends(get_db),
) -> TaskResponse:
    if not db.get(Account, account_id):
        raise HTTPException(status_code=404, detail="账号不存在")
    background.add_task(_run_backfill, account_id, limit)
    return TaskResponse(status="queued", message="历史回溯任务已加入队列")


@router.post("/accounts/{account_id}/poll", response_model=TaskResponse)
def trigger_poll(
    account_id: int,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
) -> TaskResponse:
    if not db.get(Account, account_id):
        raise HTTPException(status_code=404, detail="账号不存在")
    background.add_task(_run_poll, account_id)
    return TaskResponse(status="queued", message="账号检查任务已加入队列")


@router.get("/accounts/{account_id}/timeline")
def account_timeline(account_id: int, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(AccountMetricSnapshot)
        .where(AccountMetricSnapshot.account_id == account_id)
        .order_by(AccountMetricSnapshot.collected_at)
    ).all()
    return [
        {
            "collected_at": row.collected_at,
            "followers": row.followers,
            "likes": row.likes,
            "views": row.views,
            "video_count": row.video_count,
        }
        for row in rows
    ]


@router.get("/videos")
def list_videos(
    account_id: int | None = None,
    keyword: str | None = None,
    viral_level: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    query = select(Video).order_by(Video.published_at.desc()).offset(offset).limit(limit)
    if account_id:
        query = query.where(Video.account_id == account_id)
    if keyword:
        query = query.where(
            or_(
                Video.title.contains(keyword),
                Video.description.contains(keyword),
                Video.note.contains(keyword),
            )
        )
    videos = db.scalars(query).all()
    result = []
    for video in videos:
        latest = db.scalar(
            select(VideoMetricSnapshot)
            .where(VideoMetricSnapshot.video_id == video.id)
            .order_by(VideoMetricSnapshot.collected_at.desc())
            .limit(1)
        )
        if viral_level and (not latest or latest.viral_level != viral_level):
            continue
        result.append(
            {
                "id": video.id,
                "account_id": video.account_id,
                "account_name": video.account.alias or video.account.name or video.account.uid,
                "bvid": video.bvid,
                "title": video.title,
                "note": video.note or "",
                "cover_url": video.cover_url,
                "published_at": video.published_at,
                "duration_seconds": video.duration_seconds,
                "views": latest.views if latest else 0,
                "likes": latest.likes if latest else 0,
                "favorites": latest.favorites if latest else 0,
                "replies": latest.replies if latest else 0,
                "baseline_multiple": latest.baseline_multiple if latest else None,
                "viral_level": latest.viral_level if latest else None,
                "baseline_quality": latest.baseline_quality if latest else None,
                "insight_status": video.insight.status if video.insight else None,
            }
        )
    return result


@router.patch("/videos/{bvid}")
def update_video(
    bvid: str,
    payload: VideoUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    video = db.scalar(select(Video).where(Video.bvid == bvid))
    if not video:
        raise HTTPException(status_code=404, detail="视频不存在")
    video.note = payload.note.strip()
    db.commit()
    return {"bvid": video.bvid, "note": video.note}


@router.get("/videos/{bvid}/timeline")
def video_timeline(bvid: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    video = db.scalar(select(Video).where(Video.bvid == bvid))
    if not video:
        raise HTTPException(status_code=404, detail="视频不存在")
    snapshots = db.scalars(
        select(VideoMetricSnapshot)
        .where(VideoMetricSnapshot.video_id == video.id)
        .order_by(VideoMetricSnapshot.collected_at)
    ).all()
    rows = []
    previous = None
    for row in snapshots:
        rows.append(
            {
                "checkpoint": row.checkpoint,
                "scheduled_for": row.scheduled_for,
                "collected_at": row.collected_at,
                "delayed": row.delayed,
                "views": row.views,
                "likes": row.likes,
                "coins": row.coins,
                "favorites": row.favorites,
                "replies": row.replies,
                "danmaku": row.danmaku,
                "shares": row.shares,
                "engagement_rate": engagement_rate(row),
                "view_velocity": view_velocity(row, previous),
                "baseline_multiple": row.baseline_multiple,
                "baseline_quality": row.baseline_quality,
                "viral_level": row.viral_level,
            }
        )
        previous = row
    return {
        "video": {
            "id": video.id,
            "bvid": video.bvid,
            "title": video.title,
            "note": video.note or "",
            "description": video.description,
            "cover_url": video.cover_url,
            "published_at": video.published_at,
            "duration_seconds": video.duration_seconds,
            "tags": _json(video.tags_json, []),
            "source_url": f"https://www.bilibili.com/video/{video.bvid}/",
        },
        "snapshots": rows,
        "insight": {
            "status": video.insight.status,
            "completeness": video.insight.completeness,
            "analysis": _json(video.insight.analysis_json, None),
            "error": video.insight.error,
        }
        if video.insight
        else None,
    }


@router.post("/videos/{bvid}/analyze", response_model=TaskResponse)
def trigger_analysis(
    bvid: str,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
) -> TaskResponse:
    video = db.scalar(select(Video).where(Video.bvid == bvid))
    if not video:
        raise HTTPException(status_code=404, detail="视频不存在")
    background.add_task(_run_analysis, video.id)
    return TaskResponse(status="queued", message="内容分析任务已加入队列")


@router.get("/insights/topics")
def insights_topics(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return topic_summary(db)


@router.get("/insights/status")
def insights_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    settings = get_settings()
    total = db.scalar(select(func.count()).select_from(AIInsight)) or 0
    success = (
        db.scalar(select(func.count()).select_from(AIInsight).where(AIInsight.status == "success"))
        or 0
    )
    disabled = (
        db.scalar(select(func.count()).select_from(AIInsight).where(AIInsight.status == "disabled"))
        or 0
    )
    configured = bool(settings.openai_api_key and settings.openai_model)
    return {
        "configured": configured,
        "model": settings.openai_model if configured else None,
        "total": total,
        "success": success,
        "disabled": disabled,
        "message": (
            "AI模型已配置，可以从视频详情发起内容分析。"
            if configured
            else "尚未配置OPENAI_API_KEY和OPENAI_MODEL，数据监控正常，但不会生成内容洞察。"
        ),
    }


@router.get("/insights")
def insights(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(select(AIInsight).order_by(AIInsight.updated_at.desc())).all()
    return [
        {
            "video_id": row.video_id,
            "bvid": row.video.bvid,
            "title": row.video.title,
            "status": row.status,
            "completeness": row.completeness,
            "model": row.model,
            "analysis": _json(row.analysis_json, None),
            "error": row.error,
            "updated_at": row.updated_at,
        }
        for row in rows
    ]


@router.get("/jobs")
def jobs(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    query = select(JobRun).order_by(JobRun.started_at.desc()).limit(limit)
    if status_filter:
        query = query.where(JobRun.status == status_filter)
    rows = db.scalars(query).all()
    return [
        {
            "id": row.id,
            "job_type": row.job_type,
            "account_id": row.account_id,
            "video_id": row.video_id,
            "status": row.status,
            "message": row.message,
            "started_at": row.started_at,
            "finished_at": row.finished_at,
        }
        for row in rows
    ]
