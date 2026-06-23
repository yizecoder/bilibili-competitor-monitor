from fastapi.testclient import TestClient

from app.api.routes import is_allowed_cover_url
from app.database import SessionLocal
from app.main import app
from app.models.entities import Account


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
