# B站UP主数据监控

本地运行的B站账号监控、视频增长追踪和内容情报看板。输入UID或空间主页，即可回溯历史投稿、发现新视频、记录关键节点指标，并使用可选AI模型分析选题、封面、字幕和评论。

## 已实现能力

- 任意B站账号配置，默认回溯最近100条投稿。
- 账号粉丝、获赞、播放和视频数量快照。
- 视频播放、点赞、投币、收藏、评论、弹幕和分享快照。
- 首次发现、1h、6h、24h、3d、7d以及第8–30天节点追踪。
- 离线补采、延迟标记、限流重试、失败任务记录。
- 账号相对基线与潜力/爆款/强爆款分级。
- 公开字幕、热门评论和OpenAI-compatible内容分析。
- 总览、账号趋势、视频曲线、灵感库和系统状态页面。

## 运行环境

- Windows 10/11
- [uv](https://docs.astral.sh/uv/)
- Python 3.12（`uv`会自动安装所需版本）

## 首次运行

```powershell
cd E:\Workspace\_projects\bilibili-competitor-monitor
Copy-Item .env.example .env
uv sync --python 3.12
uv run alembic upgrade head
uv run uvicorn app.main:app --host 127.0.0.1 --port 8787
```

浏览器打开 <http://127.0.0.1:8787>。

也可以直接运行：

```powershell
.\scripts\start.ps1
```

## 配置

编辑 `.env`：

- `BILIBILI_COOKIE`：可选。匿名请求受限时，填写专门低权限账号的Cookie。禁止提交到Git。
- `BILIBILI_COOKIES_FILE`：可选。指向Get cookies.txt等扩展导出的Netscape格式文件；无需复制Cookie明文。若同时配置，优先使用`BILIBILI_COOKIE`。
- `BILIBILI_REQUESTS_PER_SECOND`：默认0.8，遇到风控时应降低，而不是增加代理。
- `OPENAI_BASE_URL`、`OPENAI_API_KEY`、`OPENAI_MODEL`：可选。未配置时监控和看板仍可用。
- `ENABLE_SCHEDULER`：是否启用后台调度。

Cookie失效时，账号页面和任务记录会显示错误。更新 `.env` 后重启程序即可。

匿名模式通常可以读取基础账号和视频信息，但空间分页、累计播放量、字幕或评论可能被风控限制。完整历史回溯建议配置低权限账号Cookie。历史视频的字幕与评论在点击“内容分析”时按需采集，避免初始化阶段产生请求洪峰。

## Windows开机启动

先成功手动运行一次，再执行：

```powershell
.\scripts\install-startup.ps1
```

该脚本在当前用户登录后后台启动服务。查看或删除任务可使用Windows“任务计划程序”。

## 备份与恢复

停止服务不是备份的必要条件，但数据库写入繁忙时建议先停止。

```powershell
.\scripts\backup.ps1
.\scripts\restore.ps1 -Archive .\backups\bilibili-monitor-20260101-120000.zip
```

恢复前必须停止服务。数据默认位于 `data/monitor.db`。

## API

服务启动后可访问 `/docs` 查看完整OpenAPI文档。主要接口：

- `POST /api/accounts`
- `PATCH /api/accounts/{id}`
- `POST /api/accounts/{id}/backfill`
- `GET /api/videos`
- `GET /api/videos/{bvid}/timeline`
- `POST /api/videos/{bvid}/analyze`
- `GET /api/insights/topics`
- `GET /api/jobs`

## 测试

```powershell
uv run ruff check .
uv run pytest
```

实时B站验收会访问外网，不纳入默认单元测试。可在看板中添加UID `3706955719772347` 验证完整采集流程。

## 数据与合规边界

系统只采集网页公开数据，不下载完整音视频，不绕过验证码，不提供代理池。B站网页接口可能调整，因此采集实现集中在 `app/collectors`，接口变化时应只修改适配层。封面、字幕和评论仅用于个人研究，不应公开转载。
