import os
from pathlib import Path

os.environ["ENABLE_SCHEDULER"] = "false"
os.environ["DATABASE_URL"] = "sqlite:///./data/test.db"


def pytest_sessionfinish(session, exitstatus):
    # Windows不允许删除仍被SQLAlchemy连接池持有的SQLite文件。
    from app.database import engine

    engine.dispose()
    test_db = Path(__file__).resolve().parent.parent / "data" / "test.db"
    test_db.unlink(missing_ok=True)
