from datetime import UTC, datetime

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import Account, Base, Video


def test_sqlite_datetime_roundtrip_restores_utc_timezone():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    expected = datetime(2026, 6, 23, 4, 12, 30, tzinfo=UTC)
    with Session(engine) as db:
        account = Account(uid="utc-test", url="https://space.bilibili.com/1")
        db.add(account)
        db.flush()
        db.add(
            Video(
                account_id=account.id,
                bvid="BV-UTC-TEST",
                title="UTC测试",
                published_at=expected,
            )
        )
        db.commit()
        db.expire_all()
        loaded = db.scalar(select(Video).where(Video.bvid == "BV-UTC-TEST"))
        assert loaded is not None
        assert loaded.published_at == expected
        assert loaded.published_at.tzinfo is UTC
