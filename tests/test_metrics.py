from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Account, Base, Video, VideoMetricSnapshot
from app.services.metrics import checkpoint_schedule, classify_snapshot, engagement_rate


def make_video(account_id: int, index: int, published_at: datetime) -> Video:
    return Video(
        account_id=account_id,
        bvid=f"BV{index:010d}",
        title=f"视频{index}",
        published_at=published_at,
    )


def test_checkpoint_schedule_contains_key_nodes_and_daily_nodes():
    published = datetime(2026, 1, 1, tzinfo=UTC)
    schedule = checkpoint_schedule(published, published + timedelta(days=10))
    names = [name for name, _ in schedule]
    assert names[:5] == ["1h", "6h", "24h", "3d", "7d"]
    assert "day_8" in names
    assert "day_10" in names
    assert "day_11" not in names


def test_classification_uses_same_checkpoint_baseline():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        account = Account(uid="1", url="https://space.bilibili.com/1", baseline_window=30)
        db.add(account)
        db.flush()
        now = datetime.now(UTC)
        for index in range(10):
            video = make_video(account.id, index, now - timedelta(days=20 - index))
            db.add(video)
            db.flush()
            db.add(
                VideoMetricSnapshot(
                    video_id=video.id,
                    checkpoint="24h",
                    views=100,
                )
            )
        current = make_video(account.id, 99, now)
        db.add(current)
        db.flush()
        snapshot = VideoMetricSnapshot(video_id=current.id, checkpoint="24h", views=300)
        db.add(snapshot)
        db.flush()
        classify_snapshot(db, account, current, snapshot)
        assert snapshot.baseline_quality == "tracked"
        assert snapshot.baseline_multiple == 3.0
        assert snapshot.viral_level == "viral"


def test_engagement_rate_handles_zero_and_components():
    empty = VideoMetricSnapshot(video_id=1, checkpoint="x", views=0)
    assert engagement_rate(empty) == 0
    row = VideoMetricSnapshot(
        video_id=1,
        checkpoint="x",
        views=100,
        likes=5,
        coins=2,
        favorites=3,
        replies=1,
        shares=1,
    )
    assert engagement_rate(row) == 0.12
