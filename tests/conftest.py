import os
import tempfile
from dataclasses import replace
from pathlib import Path

# yuno.security and yuno.api read these at import. Tests must never touch real data or models.
os.environ["YUNO_DATA_DIR"] = tempfile.mkdtemp(prefix="yuno-tests-")
os.environ["YUNO_COOKIE_SECRET"] = "test-secret-long-enough-for-local-tests"
os.environ["YUNO_ENABLE_LOCAL"] = "0"
os.environ["YUNO_ALLOWED_HOSTS"] = "testserver,127.0.0.1"
for name in ("OPENROUTER_API_KEY", "YUNO_ENV"):
    os.environ.pop(name, None)

import pytest
from hypothesis import settings

from tests.fakes import RecordingHub
from yuno.config import load
from yuno.db import Database
from yuno.orchestrator import Orchestrator
from yuno.store import Store

# Property tests check results, not speed. A busy machine must not fail them.
settings.register_profile("yuno", deadline=None)
settings.load_profile("yuno")


@pytest.fixture
def store(tmp_path: Path):
    db = Database(tmp_path / "test.sqlite3")
    db.migrate()
    return Store(db)


@pytest.fixture
def user_conversation(store):
    user = store.create_user("Asia/Kolkata")
    return user, store.create_conversation(user)


@pytest.fixture
def make_engine(store):
    def make(local=None, cloud=None, hub=None, **settings):
        engine = Orchestrator(store, hub or RecordingHub(), replace(load(), **settings))
        engine.local, engine.cloud = local, cloud
        return engine

    return make
