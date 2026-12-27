"""SQLite connections, transactions and migrations."""

import random
import re
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS = Path(__file__).parent / "migrations"
BEGIN_ATTEMPTS = 3


class DatabaseBusy(Exception):
    """Another writer held the lock through every bounded retry. Nothing was written."""


class Database:
    """Opens one short-lived connection per transaction, so it is safe to use from any thread."""

    def __init__(self, path: Path | str, busy_timeout_ms: int = 5000) -> None:
        self.path = str(path)
        self.busy_timeout_ms = busy_timeout_ms

    def connect(self) -> sqlite3.Connection:
        # isolation_level=None: transactions begin only where this module says so.
        conn = sqlite3.connect(self.path, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute(f"PRAGMA busy_timeout = {int(self.busy_timeout_ms)}")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA synchronous = FULL")
        return conn

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        """A consistent snapshot. Never blocks the writer in WAL mode."""
        conn = self.connect()
        try:
            conn.execute("BEGIN")
            yield conn
        finally:
            conn.close()

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        """Take the write lock up front, so nothing can change between a check and its write.

        Never call a model, the network or anything slow inside this block.
        """
        conn = self.connect()
        try:
            self._begin_immediate(conn)
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    @staticmethod
    def _begin_immediate(conn: sqlite3.Connection) -> None:
        # Only BEGIN is retried: it has no effects, so repeating it is always safe.
        for attempt in range(BEGIN_ATTEMPTS):
            try:
                conn.execute("BEGIN IMMEDIATE")
                return
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode & 0xFF != sqlite3.SQLITE_BUSY:
                    raise
                if attempt == BEGIN_ATTEMPTS - 1:
                    raise DatabaseBusy from exc
                time.sleep(random.uniform(0.01, 0.05) * 2**attempt)

    def migrate(self) -> int:
        """Apply missing migrations, each in its own transaction. Safe to run from many processes."""
        conn = self.connect()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        finally:
            conn.close()

        files = sorted(MIGRATIONS.glob("[0-9][0-9][0-9][0-9]_*.sql"))
        for number, file in enumerate(files, start=1):
            if int(file.name[:4]) != number:
                raise RuntimeError(f"migration numbering has a gap at {file.name}")
            with self.write() as conn:
                version = conn.execute("PRAGMA user_version").fetchone()[0]
                if version > len(files):
                    raise RuntimeError(f"database version {version} is newer than this code")
                if version >= number:
                    continue
                for statement in _statements(file.read_text(encoding="utf-8")):
                    conn.execute(statement)
                conn.execute(f"PRAGMA user_version = {number}")
        return len(files)


def _statements(script: str) -> Iterator[str]:
    # sqlite3.executescript() would commit our transaction, so split and run each statement.
    buffer = ""
    for part in re.split(r"(?<=;)", script):
        buffer += part
        if sqlite3.complete_statement(buffer):
            yield buffer
            buffer = ""
