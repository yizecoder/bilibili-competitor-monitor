# B站UP主数据监控

[![CI](https://github.com/yizecoder/bilibili-competitor-monitor/actions/workflows/ci.yml/badge.svg)](https://github.com/yizecoder/bilibili-competitor-monitor/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

本地运行的B站UP主监控、视频增长追踪和内容情报看板。输入UID或空间主页，即可回溯历史投稿、发现新视频、记录关键节点指标，并使用可选的OpenAI-compatible模型分析选题、字幕和评论。

> 本项目是非官方研究工具，与哔哩哔哩无关联。仅用于处理公开信息和个人研究数据，请遵守平台规则、著作权要求与适用法律。

![总览](docs/screenshots/overview.png)

## 功能

- 自定义监控多个B站UP主，支持别名、分组和账号级监控策略。
- 默认回溯最近100条投稿，每30分钟检查新视频。
- 保存首次发现、1h、6h、24h、3d、7d以及第8–30天播放与互动快照。
- 计算播放速度、互动率、粉丝效率和账号相对基线。
- 按1.5倍、2倍、5倍基线标记潜力、爆款和强爆款。
- 查看视频增长曲线、个人备注、内容灵感和任务状态。
- 可选采集公开字幕与热门评论，并调用OpenAI-compatible模型分析内容。
- 支持SQLite在线一致性备份、完整性校验和安全恢复。

![视频追踪](docs/screenshots/videos.png)

## 运行要求

- Windows 10/11
- [Git](https://git-scm.com/download/win)
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- Python 3.12，由uv自动安装和管理

## 快速开始

```powershell
git clone https://github.com/yizecoder/bilibili-competitor-monitor.git
cd bilibili-competitor-monitor
Copy-Item .env.example .env
.\scripts\start.ps1
```

浏览器打开 <http://127.0.0.1:8787>。首次启动会安装锁定依赖并执行数据库迁移。

也可以分步运行：

```powershell
uv sync --python 3.12 --locked
uv run alembic upgrade head
uv run python -m app.run
```

## 配置

复制 `.env.example` 为 `.env` 后按需修改：

| 配置 | 默认值 | 说明 |
| --- | --- | --- |
| `APP_HOST` | `127.0.0.1` | 本地监听地址，不要改为公网地址 |
| `APP_PORT` | `8787` | 本地服务端口 |
| `DATABASE_URL` | `sqlite:///./data/monitor.db` | SQLite数据库位置 |
| `ENABLE_SCHEDULER` | `true` | 是否运行后台监控任务 |
| `BILIBILI_COOKIE` | 空 | 可选的B站Cookie字符串 |
| `BILIBILI_COOKIES_FILE` | 空 | Netscape cookies.txt文件路径 |
| `BILIBILI_REQUESTS_PER_SECOND` | `0.8` | B站请求频率上限 |
| `OPENAI_BASE_URL` | OpenAI API | 可选模型服务地址 |
| `OPENAI_API_KEY` | 空 | 可选模型服务密钥 |
| `OPENAI_MODEL` | 空 | 可选模型名称 |
| `TIMEZONE` | `Asia/Shanghai` | 看板显示时区 |

未配置Cookie时会使用匿名模式；未配置AI时，采集、指标和看板仍可正常工作。

### Cookie安全

- 建议创建专门的低权限B站账号，不要使用主账号Cookie。
- 推荐把cookies.txt放在仓库目录之外，并通过绝对路径配置 `BILIBILI_COOKIES_FILE`。
- `.env`、`cookies.txt`、`*_cookies.txt`、数据库和备份已加入 `.gitignore`，仍应在每次提交前检查 `git status`。
- Cookie失效后更新本地文件并重启服务，不要把Cookie粘贴到Issue、日志或截图中。

## 数据流

```mermaid
flowchart LR
    Browser[本地浏览器] --> API[FastAPI看板与API]
    Scheduler[APScheduler] --> Collector[B站采集适配层]
    Collector --> Bilibili[B站公开网页接口]
    API --> SQLite[(SQLite WAL)]
    Scheduler --> SQLite
    API -. 可选 .-> Model[OpenAI-compatible模型]
```

账号、视频、指标、字幕、评论、分析和任务记录保存在本地SQLite。配置AI分析后，视频标题、简介、标签、公开字幕、热门评论和封面URL会发送给所配置的模型服务。

## 备份与恢复

运行中的服务可以安全备份，脚本使用SQLite Backup API生成一致性快照：

```powershell
.\scripts\backup.ps1
```

备份默认写入 `backups/`。恢复前必须停止服务：

```powershell
.\scripts\restore.ps1 -Archive .\backups\bilibili-monitor-20260101-120000-000000.zip
```

恢复脚本会拒绝覆盖运行中的服务、校验备份结构和SQLite完整性，并在替换数据库前自动创建 `pre-restore` 安全备份。恢复完成后自动执行迁移。

## Windows开机启动

先手动启动成功一次，再运行：

```powershell
.\scripts\install-startup.ps1
```

脚本会在当前用户登录后启动本地服务。查看或删除任务请使用Windows“任务计划程序”。

## 常见问题

### HTTP 412：B站风控

降低请求频率，等待一段时间后重试，并确认Cookie仍有效。项目不会绕过验证码，也不提供代理池。

### HTTP 429：请求过多

降低 `BILIBILI_REQUESTS_PER_SECOND`。不要通过增加并发或轮换代理规避限制。

### 登录凭证无效

重新导出低权限账号Cookie，更新 `.env` 或cookies.txt路径后重启服务。

### 字幕、评论或累计播放为空

这些数据可能未公开、需要登录状态，或者被B站接口限制。系统会降级运行，不影响基础监控。

### 任务被程序重启中断

任务运行在本地进程内，不是持久化任务队列。重启后可在账号页面重新触发历史回溯；采集使用去重写入，不会重复创建视频。

## API与开发

运行后访问 <http://127.0.0.1:8787/docs> 查看OpenAPI文档。主要接口包括：

- `POST /api/accounts`
- `PATCH /api/accounts/{id}`
- `POST /api/accounts/{id}/backfill`
- `GET /api/videos`
- `PATCH /api/videos/{bvid}`
- `GET /api/videos/{bvid}/timeline`
- `POST /api/videos/{bvid}/analyze`
- `GET /api/insights/topics`
- `GET /api/jobs`

本地检查：

```powershell
uv sync --python 3.12 --locked --all-groups
uv run ruff check .
uv run pytest -q
uv run alembic check
uv build
```

实时B站验收会访问外网，不纳入默认测试。可在看板中添加公开UID验证采集流程。

## 安全与已知限制

- 这是无身份认证的本地单用户工具，只应绑定 `127.0.0.1`，禁止直接暴露到局域网或公网。
- B站网页接口不是稳定的公共API，可能随时调整或限制访问。
- 第一版仅支持Windows 10/11、SQLite和B站，不包含Docker、多用户权限或分布式任务队列。
- 不下载完整音视频，不绕过验证码，不建设代理池。
- 封面、字幕、评论及账号内容的权利归原作者或相关权利人所有，不因本项目采用MIT许可证而改变。

安全问题请查看 [SECURITY.md](SECURITY.md)。

## License

[MIT](LICENSE) © 2026 yizecoder
