import json
import socket
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from app.services.sqlite_storage import create_backup, restore_backup


def create_database(path: Path, value: str) -> None:
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        connection.execute("INSERT INTO sample VALUES (?)", (value,))
        connection.execute("CREATE TABLE alembic_version (version_num TEXT NOT NULL)")
        connection.execute("INSERT INTO alembic_version VALUES ('0002')")
        connection.commit()


def read_value(path: Path) -> str:
    with closing(sqlite3.connect(path)) as connection:
        return str(connection.execute("SELECT value FROM sample").fetchone()[0])


def test_online_wal_backup_is_consistent(tmp_path):
    database = tmp_path / "monitor.db"
    with closing(sqlite3.connect(database)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        writer.execute("INSERT INTO sample VALUES ('first')")
        writer.commit()
        writer.execute("INSERT INTO sample VALUES ('second')")
        writer.commit()

        archive = create_backup(database, tmp_path / "backups")

    with zipfile.ZipFile(archive) as bundle:
        assert set(bundle.namelist()) == {"monitor.db", "manifest.json"}
        manifest = json.loads(bundle.read("manifest.json"))
        assert manifest["format_version"] == 1
        extracted = tmp_path / "snapshot.db"
        extracted.write_bytes(bundle.read("monitor.db"))
    with closing(sqlite3.connect(extracted)) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute("SELECT COUNT(*) FROM sample").fetchone() == (2,)


def test_restore_creates_safety_backup_and_replaces_database(tmp_path):
    source = tmp_path / "source.db"
    current = tmp_path / "current.db"
    create_database(source, "archived")
    create_database(current, "current")
    archive = create_backup(source, tmp_path / "archives")

    safety = restore_backup(
        current,
        archive,
        tmp_path / "safety",
        service_host="127.0.0.1",
        service_port=0,
    )

    assert safety is not None and safety.is_file()
    assert read_value(current) == "archived"


def test_restore_refuses_when_service_port_is_open(tmp_path):
    database = tmp_path / "monitor.db"
    create_database(database, "current")
    archive = create_backup(database, tmp_path / "archives")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = int(listener.getsockname()[1])
        with pytest.raises(RuntimeError, match="请先停止服务"):
            restore_backup(
                database,
                archive,
                tmp_path / "safety",
                service_host="127.0.0.1",
                service_port=port,
            )


def test_restore_rejects_unexpected_archive_members(tmp_path):
    database = tmp_path / "monitor.db"
    archive = tmp_path / "invalid.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("../monitor.db", b"not a database")
        bundle.writestr("manifest.json", json.dumps({"format_version": 1}))

    with pytest.raises(ValueError, match="备份包结构无效"):
        restore_backup(
            database,
            archive,
            tmp_path / "safety",
            service_host="127.0.0.1",
            service_port=0,
        )
