from concurrent.futures import ThreadPoolExecutor

import app.database as db
from app.rotator import ProactiveRotator


def test_acquire_key_is_atomic_under_concurrency(tmp_path, monkeypatch):
    # Isolate test database so your real ZeroDrop DB is untouched
    test_db = tmp_path / "test_zerodrop.db"
    if hasattr(db, "DB_PATH"):
        monkeypatch.setattr(db, "DB_PATH", test_db)
    elif hasattr(db, "DATABASE_PATH"):
        monkeypatch.setattr(db, "DATABASE_PATH", test_db)

    db.init_db()

    # 2 keys * (5 rpm_limit - 1 safety_buffer) = 8 total safe slots
    db.add_key("test-gemini-key-1", "gemini", rpm_limit=5, label="Test-Key-1")
    db.add_key("test-gemini-key-2", "gemini", rpm_limit=5, label="Test-Key-2")

    rotator = ProactiveRotator(safety_buffer=1, window_seconds=60, cooldown_seconds=60)

    # Fire 20 concurrent acquisitions at the exact same time
    with ThreadPoolExecutor(max_workers=20) as executor:
        results = list(executor.map(lambda _: rotator.acquire_key(), range(20)))

    acquired = [r for r in results if r is not None]
    rejected = [r for r in results if r is None]

    assert len(acquired) == 8, f"Expected 8 acquired slots, got {len(acquired)}"
    assert len(rejected) == 12, f"Expected 12 rejected calls, got {len(rejected)}"

    pool = rotator.get_pool_status()
    for key in pool:
        assert key["requests_in_window"] == 4
        assert key["total_requests"] == 4
        assert key["status"] == "COOLDOWN"