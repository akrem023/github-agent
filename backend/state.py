"""State of the approval flow, kept in the SQLite file next to the event log.

Runs (what /analyze proposed), actions (what /approve did) and idempotency
keys used to live in dictionaries, so a restart lost them: Undo answered
"Unknown action" for a pull request that was still open on GitHub, and every
edit with --reload wiped the pending runs.

A Store looks like a dictionary of JSON values and keeps them in one table.
It holds nothing in memory, so every process that opens the same file sees
the same data. Reading returns a fresh copy: change it, then store it again.
"""

import json
import re
import sqlite3
import time
from collections.abc import MutableMapping
from contextlib import closing

import config

TABLE = re.compile(r"[a-z_]+")


def _now() -> float:
    return time.time()


class Store(MutableMapping):
    """A dictionary of JSON values in an SQLite table.

    Entries come back in the order they were first stored, oldest first. With
    a ttl (seconds), an entry is gone that long after it was first stored, and
    storing it again does not extend that.
    """

    def __init__(self, table: str, ttl: float | None = None):
        if not TABLE.fullmatch(table):
            raise ValueError("Invalid table name.")

        self.table = table
        self.ttl = ttl

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(config.db_path(), timeout=10)

        con.execute(
            f"CREATE TABLE IF NOT EXISTS {self.table} ("
            "key TEXT PRIMARY KEY, "
            "created REAL NOT NULL, "
            "value TEXT NOT NULL)"
        )

        if self.ttl is not None:
            con.execute(
                f"DELETE FROM {self.table} WHERE created < ?",
                (_now() - self.ttl,),
            )
            con.commit()

        return con

    def __getitem__(self, key):
        with closing(self._connect()) as con:
            row = con.execute(
                f"SELECT value FROM {self.table} WHERE key = ?",
                (key,),
            ).fetchone()

        if row is None:
            raise KeyError(key)

        return json.loads(row[0])

    def __setitem__(self, key, value):
        with closing(self._connect()) as con, con:
            con.execute(
                f"INSERT INTO {self.table} (key, created, value) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, _now(), json.dumps(value)),
            )

    def __delitem__(self, key):
        with closing(self._connect()) as con, con:
            deleted = con.execute(
                f"DELETE FROM {self.table} WHERE key = ?",
                (key,),
            ).rowcount

        if not deleted:
            raise KeyError(key)

    def __iter__(self):
        with closing(self._connect()) as con:
            keys = [
                row[0]
                for row in con.execute(
                    f"SELECT key FROM {self.table} ORDER BY created, rowid"
                )
            ]

        return iter(keys)

    def __len__(self):
        with closing(self._connect()) as con:
            return con.execute(
                f"SELECT COUNT(*) FROM {self.table}"
            ).fetchone()[0]

    def clear(self):
        with closing(self._connect()) as con, con:
            con.execute(f"DELETE FROM {self.table}")
