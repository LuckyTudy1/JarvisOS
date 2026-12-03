"""SQLite storage with numbered, forward-only migrations.

Queries are tiny and local, so a single connection guarded by a lock is simpler and safer
than a pool. WAL mode lets the dashboard read while the scheduler writes.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, UTC
from pathlib import Path
from typing import Any
from collections.abc import Iterator

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        raise ValueError("naive datetimes are not stored; attach a timezone")
    return dt.astimezone(UTC).isoformat(timespec="seconds")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._in_tx = False

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------ primitives
    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, params)

    def executescript(self, sql: str) -> None:
        with self._lock:
            self._conn.executescript(sql)

    def query(self, sql: str, params: tuple | dict = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def query_one(self, sql: str, params: tuple | dict = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
            return dict(row) if row else None

    def scalar(self, sql: str, params: tuple | dict = ()) -> Any:
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
            return row[0] if row else None

    @staticmethod
    def _names(*names: str) -> None:
        """Table and column names are interpolated, so they must be plain identifiers from code."""
        for n in names:
            if not _IDENT.fullmatch(n):
                raise ValueError(f"not a valid SQL identifier: {n!r}")

    def insert(self, table: str, values: dict[str, Any]) -> int:
        self._names(table, *values)
        cols = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        cur = self.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})",
                           tuple(_to_sql(v) for v in values.values()))
        return int(cur.lastrowid)

    def update(self, table: str, key: str, key_value: Any, values: dict[str, Any]) -> int:
        self._names(table, key, *values)
        sets = ", ".join(f"{c} = ?" for c in values)
        cur = self.execute(f"UPDATE {table} SET {sets} WHERE {key} = ?",
                           tuple(_to_sql(v) for v in values.values()) + (key_value,))
        return cur.rowcount

    @contextmanager
    def transaction(self) -> Iterator["Database"]:
        with self._lock:
            if self._in_tx:  # nested: join the outer transaction
                yield self
                return
            self._conn.execute("BEGIN IMMEDIATE")
            self._in_tx = True
            try:
                yield self
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")
            finally:
                self._in_tx = False

    # ------------------------------------------------------------------ migrations
    def schema_version(self) -> int:
        self.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
        v = self.scalar("SELECT MAX(version) FROM schema_version")
        return int(v or 0)

    def migrate(self, migrations: list[tuple[int, str]]) -> list[int]:
        applied: list[int] = []
        current = self.schema_version()
        for version, sql in sorted(migrations):
            if version <= current:
                continue
            with self._lock:
                try:
                    self._conn.execute("BEGIN IMMEDIATE")
                    for statement in _split_sql(sql):
                        self._conn.execute(statement)
                    self._conn.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))
                    self._conn.execute("COMMIT")
                except BaseException:
                    self._conn.execute("ROLLBACK")
                    raise
            applied.append(version)
        return applied

    def backup_to(self, target: Path) -> None:
        """Consistent online copy of the database (safe while jarvisd runs)."""
        with self._lock:
            dest = sqlite3.connect(str(target))
            try:
                self._conn.backup(dest)
            finally:
                dest.close()


def _split_sql(sql: str) -> list[str]:
    return [s.strip() for s in sql.split(";\n") if s.strip()]


def _to_sql(v: Any) -> Any:
    if isinstance(v, (dict, list)):
        return json.dumps(v, separators=(",", ":"), sort_keys=True)
    if isinstance(v, datetime):
        return iso(v)
    if isinstance(v, bool):
        return int(v)
    return v


def loads(value: str | None, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default
