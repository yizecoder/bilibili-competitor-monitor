import os
import tempfile
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEST_DB = Path(tempfile.gettempdir()) / f"bilibili-monitor-test-{os.getpid()}.db"
os.environ["ENABLE_SCHEDULER"] = "false"
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"


@pytest.fixture(scope="session", autouse=True)
def migrate_test_database():
    """Tests use the same migration path as a real installation."""
    TEST_DB.unlink(missing_ok=True)
    config = Config(PROJECT_ROOT / "alembic.ini")
    command.upgrade(config, "head")
    try:
        yield
    finally:
        # Windows不允许删除仍被SQLAlchemy连接池持有的SQLite文件。
        from app.database import engine

        engine.dispose()
        for suffix in ("", "-wal", "-shm"):
            Path(f"{TEST_DB}{suffix}").unlink(missing_ok=True)
