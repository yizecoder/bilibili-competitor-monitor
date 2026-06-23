from fastapi.testclient import TestClient

from app.api.routes import is_allowed_cover_url
from app.database import SessionLocal
from app.main import app
from app.models.entities import Account, Video


def test_health_and_pages_render():
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert client.get("/").status_code == 200
        assert client.get("/accounts").status_code == 200
        detail = client.get("/video/BV-CACHE-TEST")
        assert detail.status_code == 200
        assert "/static/app.js?v=" in detail.text
        css = client.get("/static/style.css")
        assert css.status_code == 200
        assert ".chart{height:330px;min-height:330px}" in css.text


def test_create_account_validates_url():
    with TestClient(app) as client:
        response = client.post(
            "/api/accounts",
            json={"uid_or_url": "https://example.com/not-bilibili"},
        )
        assert response.status_code == 422


def test_insights_status_explains_missing_ai_configuration():
    with TestClient(app) as client:
        response = client.get("/api/insights/status")
        assert response.status_code == 200
        payload = response.json()
        assert payload["configured"] is False
        assert "OPENAI_API_KEY" in payload["message"]


def test_update_account_alias_and_group():
    with SessionLocal() as db:
        account = Account(uid="999001", url="https://space.bilibili.com/999001", name="原名称")
        db.add(account)
        db.commit()
        db.refresh(account)
        account_id = account.id
    with TestClient(app) as client:
        response = client.patch(
            f"/api/accounts/{account_id}",
            json={"alias": "竞品A", "group_name": "AI内容"},
        )
        assert response.status_code == 200
        assert response.json()["alias"] == "竞品A"
        assert response.json()["group_name"] == "AI内容"


def test_cover_proxy_only_allows_bilibili_image_hosts():
    assert is_allowed_cover_url("https://i0.hdslb.com/bfs/archive/test.jpg")
    assert is_allowed_cover_url("https://archive.biliimg.com/test.webp")
    assert not is_allowed_cover_url("https://example.com/image.jpg")
    assert not is_allowed_cover_url("http://127.0.0.1/private")


def test_video_note_update_persistence_search_and_clear():
    from datetime import UTC, datetime

    with SessionLocal() as db:
        account = Account(uid="999002", url="https://space.bilibili.com/999002", name="备注测试")
        db.add(account)
        db.flush()
        video = Video(
            account_id=account.id,
            bvid="BV-NOTE-TEST",
            title="备注功能测试",
            published_at=datetime(2026, 6, 23, 4, 12, 30, tzinfo=UTC),
        )
        db.add(video)
        db.commit()
    with TestClient(app) as client:
        updated = client.patch(
            "/api/videos/BV-NOTE-TEST",
            json={"note": "  重点观察标题结构\n下周复盘  "},
        )
        assert updated.status_code == 200
        assert updated.json()["note"] == "重点观察标题结构\n下周复盘"

        rows = client.get("/api/videos?keyword=下周复盘").json()
        assert len(rows) == 1
        assert rows[0]["note"] == "重点观察标题结构\n下周复盘"
        assert rows[0]["published_at"].endswith(("Z", "+00:00"))

        detail = client.get("/api/videos/BV-NOTE-TEST/timeline").json()
        assert detail["video"]["note"] == "重点观察标题结构\n下周复盘"

        too_long = client.patch("/api/videos/BV-NOTE-TEST", json={"note": "x" * 1001})
        assert too_long.status_code == 422

        cleared = client.patch("/api/videos/BV-NOTE-TEST", json={"note": ""})
        assert cleared.status_code == 200
        assert cleared.json()["note"] == ""
