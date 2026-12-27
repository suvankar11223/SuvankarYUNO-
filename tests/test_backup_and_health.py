"""Tests for /health/live, /health/ready, and online SQLite backup/restore."""

from scripts.backup_db import backup, restore
from tests.test_api import client, start  # noqa: F401
from yuno.db import Database


def test_health_live_and_ready_endpoints(client):  # noqa: F811
    live = client.get("/health/live")
    assert live.status_code == 200 and live.json() == {"status": "ok"}
    ready = client.get("/health/ready")
    assert ready.status_code == 200 and ready.json()["status"] == "ready"


def test_backup_and_restore_preserves_data_and_integrity(tmp_path):
    db_path = tmp_path / "live.sqlite3"
    db = Database(db_path)
    db.migrate()
    with db.write() as conn:
        conn.execute("INSERT INTO users (id, timezone, created_at) VALUES ('u1', 'Asia/Kolkata', 1)")

    bak_path = tmp_path / "backups" / "yuno.sqlite3.bak"
    backup(db_path, bak_path)

    restored_path = tmp_path / "restored.sqlite3"
    restore(bak_path, restored_path)
    restored = Database(restored_path)
    with restored.read() as conn:
        row = conn.execute("SELECT id, timezone FROM users WHERE id = 'u1'").fetchone()
    assert tuple(row) == ("u1", "Asia/Kolkata")
