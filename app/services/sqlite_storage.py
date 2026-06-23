from __future__ import annotations

import json
import os
import shutil
import socket
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.engine import make_url

BACKUP_MEMBERS = {"monitor.db", "manifest.json"}


def database_path_from_url(database_url: str, project_root: Path) -> Path:
    """Resolve the configured SQLite database path and reject other backends."""
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        raise ValueError("备份与恢复目前只支持文件形式的SQLite数据库")
    database = Path(url.database)
    if not database.is_absolute():
        database = project_root / database
    return database.resolve()


def is_port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    """Conservatively treat any listener on the configured port as an active service."""
    connect_host = "127.0.0.1" if host in {"0.0.0.0", "::", "localhost"} else host
    try:
        with socket.create_connection((connect_host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _integrity_check(database: Path) -> None:
    try:
        with closing(sqlite3.connect(database)) as connection:
            result = connection.execute("PRAGMA integrity_check").fetchone()
    except sqlite3.DatabaseError as exc:
        raise ValueError("备份中的数据库无法读取") from exc
    if result != ("ok",):
        raise ValueError(f"SQLite完整性检查失败：{result[0] if result else '未知错误'}")


def _revision(database: Path) -> str | None:
    with closing(sqlite3.connect(database)) as connection:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version'"
        ).fetchone()
        if not exists:
            return None
        row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        return str(row[0]) if row else None


def create_backup(database: Path, destination: Path, prefix: str = "bilibili-monitor") -> Path:
    """Create a transactionally consistent SQLite backup while the app may be running."""
    database = database.resolve()
    if not database.is_file():
        raise FileNotFoundError(f"数据库尚未创建：{database}")
    destination = destination.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    archive = destination / f"{prefix}-{stamp}.zip"

    with tempfile.TemporaryDirectory(prefix="bilibili-backup-") as temp_dir:
        snapshot = Path(temp_dir) / "monitor.db"
        with (
            closing(sqlite3.connect(database)) as source,
            closing(sqlite3.connect(snapshot)) as target,
        ):
            source.execute("PRAGMA busy_timeout=5000")
            source.backup(target)
        _integrity_check(snapshot)
        manifest: dict[str, Any] = {
            "format_version": 1,
            "created_at": datetime.now(UTC).isoformat(),
            "database": "monitor.db",
            "alembic_revision": _revision(snapshot),
        }
        manifest_path = Path(temp_dir) / "manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.write(snapshot, "monitor.db")
            bundle.write(manifest_path, "manifest.json")
    return archive


def _validate_archive(bundle: zipfile.ZipFile) -> dict[str, Any]:
    members = set(bundle.namelist())
    if members != BACKUP_MEMBERS:
        raise ValueError("备份包结构无效，只允许monitor.db和manifest.json")
    try:
        manifest = json.loads(bundle.read("manifest.json").decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError) as exc:
        raise ValueError("备份清单损坏") from exc
    if manifest.get("format_version") != 1 or manifest.get("database") != "monitor.db":
        raise ValueError("不支持的备份格式")
    return manifest


def restore_backup(
    database: Path,
    archive: Path,
    safety_destination: Path,
    *,
    service_host: str,
    service_port: int,
) -> Path | None:
    """Validate and atomically restore a backup after confirming the app is stopped."""
    if is_port_open(service_host, service_port):
        raise RuntimeError(f"检测到本地服务仍在监听端口{service_port}，请先停止服务")
    archive = archive.resolve()
    if not archive.is_file():
        raise FileNotFoundError(f"备份不存在：{archive}")
    database = database.resolve()
    database.parent.mkdir(parents=True, exist_ok=True)

    safety_backup = None
    if database.is_file():
        safety_backup = create_backup(database, safety_destination, prefix="pre-restore")

    with tempfile.TemporaryDirectory(prefix="bilibili-restore-", dir=database.parent) as temp_dir:
        restored = Path(temp_dir) / "monitor.db"
        with zipfile.ZipFile(archive) as bundle:
            _validate_archive(bundle)
            with bundle.open("monitor.db") as source, restored.open("wb") as target:
                shutil.copyfileobj(source, target)
        _integrity_check(restored)

        for suffix in ("-wal", "-shm"):
            Path(f"{database}{suffix}").unlink(missing_ok=True)
        os.replace(restored, database)
    _integrity_check(database)
    return safety_backup
