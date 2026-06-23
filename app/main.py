from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.api.routes import router
from app.config import PROJECT_ROOT, get_settings
from app.database import engine
from app.jobs.scheduler import start_scheduler, stop_scheduler
from app.models.entities import Base


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(engine)
    start_scheduler()
    yield
    stop_scheduler()


settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.include_router(router)
static_dir = PROJECT_ROOT / "app" / "static"
app.mount("/static", StaticFiles(directory=static_dir), name="static")
templates = Jinja2Templates(directory=PROJECT_ROOT / "app" / "templates")


def asset_version() -> str:
    """按静态文件修改时间生成版本，避免模板与旧JS/CSS缓存不一致。"""
    files = [static_dir / "app.js", static_dir / "style.css", static_dir / "features.css"]
    return str(max(int(path.stat().st_mtime_ns) for path in files if path.exists()))


def render(
    request: Request,
    template: str,
    title: str,
    page: str,
    **extra_context,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name=template,
        context={
            "title": title,
            "page": page,
            "app_name": settings.app_name,
            "timezone": settings.timezone,
            "asset_version": asset_version(),
            **extra_context,
        },
    )


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request) -> HTMLResponse:
    return render(request, "overview.html", "总览", "overview")


@app.get("/accounts", response_class=HTMLResponse)
def accounts_page(request: Request) -> HTMLResponse:
    return render(request, "accounts.html", "监控账号", "accounts")


@app.get("/account/{account_id}", response_class=HTMLResponse)
def account_page(request: Request, account_id: int) -> HTMLResponse:
    return render(
        request,
        "account_detail.html",
        "账号分析",
        "accounts",
        account_id=account_id,
    )


@app.get("/videos", response_class=HTMLResponse)
def videos_page(request: Request) -> HTMLResponse:
    return render(request, "videos.html", "视频追踪", "videos")


@app.get("/video/{bvid}", response_class=HTMLResponse)
def video_page(request: Request, bvid: str) -> HTMLResponse:
    return render(request, "video_detail.html", "视频详情", "videos", bvid=bvid)


@app.get("/insights", response_class=HTMLResponse)
def insights_page(request: Request) -> HTMLResponse:
    return render(request, "insights.html", "内容灵感库", "insights")


@app.get("/jobs", response_class=HTMLResponse)
def jobs_page(request: Request) -> HTMLResponse:
    return render(request, "jobs.html", "系统状态", "jobs")
