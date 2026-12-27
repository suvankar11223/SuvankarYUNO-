import pytest
from pathlib import Path
from yuno.db import Database
from yuno.store import Store

@pytest.fixture
def store(tmp_path: Path):
    db=Database(tmp_path/'test.sqlite3')
    db.migrate()
    return Store(db)

@pytest.fixture
def user_conversation(store):
    user=store.create_user('Asia/Kolkata')
    conversation=store.create_conversation(user)
    return user,conversation
