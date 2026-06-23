from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.entities import AIInsight, Video

SYSTEM_PROMPT = """你是一名严谨的内容策略分析师。只基于输入证据分析，不虚构。
返回一个JSON对象，字段固定为：
topic_category(string), keywords(string[]), target_audience(string),
title_pattern(string), cover_analysis(string), content_summary(string),
content_structure(string[]), audience_needs(string[]), reusable_angles(string[]),
evidence(string[])。不要返回Markdown。"""


def _extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fenced:
        text = fenced.group(1)
    return json.loads(text)


def _analysis_input(video: Video) -> tuple[str, str]:
    subtitle = "\n".join(item.content for item in video.subtitles)[:12000]
    comments = "\n".join(
        f"- {item.message}（赞{item.likes}）"
        for item in sorted(video.comments, key=lambda row: row.likes, reverse=True)[:20]
    )[:6000]
    completeness = "full" if subtitle and comments else "subtitle" if subtitle else "metadata_only"
    prompt = f"""视频：{video.title}
简介：{video.description or "无"}
标签：{video.tags_json}
时长：{video.duration_seconds}秒
字幕：{subtitle or "无公开字幕"}
热门评论：{comments or "暂无可用评论"}
来源：https://www.bilibili.com/video/{video.bvid}/
请完成结构化内容分析。"""
    return prompt, completeness


async def analyze_video(db: Session, video_id: int) -> AIInsight:
    settings = get_settings()
    video = db.get(Video, video_id)
    if not video:
        raise ValueError("视频不存在")
    insight = db.scalar(select(AIInsight).where(AIInsight.video_id == video.id))
    if not insight:
        insight = AIInsight(video_id=video.id)
        db.add(insight)
    prompt, completeness = _analysis_input(video)
    insight.completeness = completeness
    if not settings.openai_api_key or not settings.openai_model:
        insight.status = "disabled"
        insight.error = "未配置OPENAI_API_KEY或OPENAI_MODEL"
        db.commit()
        db.refresh(insight)
        return insight

    insight.status = "running"
    insight.model = settings.openai_model
    insight.error = None
    db.commit()
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    if video.cover_url:
        content.append({"type": "image_url", "image_url": {"url": video.cover_url}})
    payload = {
        "model": settings.openai_model,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": content},
        ],
    }
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            response = await client.post(
                settings.openai_base_url.rstrip("/") + "/chat/completions",
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                json=payload,
            )
            response.raise_for_status()
            text = response.json()["choices"][0]["message"]["content"]
        insight.analysis_json = json.dumps(_extract_json(text), ensure_ascii=False)
        insight.status = "success"
    except Exception as exc:
        insight.status = "failed"
        insight.error = str(exc)[:2000]
    db.commit()
    db.refresh(insight)
    return insight


def topic_summary(db: Session) -> list[dict[str, Any]]:
    insights = db.scalars(select(AIInsight).where(AIInsight.status == "success")).all()
    topics: Counter[str] = Counter()
    keywords: Counter[str] = Counter()
    for insight in insights:
        try:
            data = json.loads(insight.analysis_json or "{}")
        except json.JSONDecodeError:
            continue
        if data.get("topic_category"):
            topics[str(data["topic_category"])] += 1
        keywords.update(str(item) for item in data.get("keywords", []) if item)
    return [
        {"type": "topic", "name": name, "count": count} for name, count in topics.most_common(20)
    ] + [
        {"type": "keyword", "name": name, "count": count}
        for name, count in keywords.most_common(30)
    ]
