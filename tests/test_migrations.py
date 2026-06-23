import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from sqlalchemy.engine import make_url

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def run_alembic(database: Path, revision: str) -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{database.as_posix()}"
    env["ENABLE_SCHEDULER"] = "false"
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", revision],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )


def column_names(database: Path, table: str) -> set[str]:
    with closing(sqlite3.connect(database)) as connection:
        return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}


def test_fresh_database_migrates_from_original_schema_to_head(tmp_path):
    database = tmp_path / "fresh.db"

    run_alembic(database, "0001")
    assert "note" not in column_names(database, "videos")

    run_alembic(database, "head")
    assert "note" in column_names(database, "videos")
    with closing(sqlite3.connect(database)) as connection:
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
    assert revision == ("0002",)


def test_existing_test_database_is_at_head():
    database = Path(make_url(os.environ["DATABASE_URL"]).database)
    assert "note" in column_names(database, "videos")
    with closing(sqlite3.connect(database)) as connection:
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
    assert revision == ("0002",)
