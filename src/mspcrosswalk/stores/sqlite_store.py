"""SQLite store: one file, indexed lookups, safe for larger estates."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Optional, Union

from mspcrosswalk.models.entity import Entity, EntityKind, PlatformRef
from mspcrosswalk.stores.base import KindLike, MappingStore

SCHEMA = """
CREATE TABLE IF NOT EXISTS entities (
    canonical_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    name TEXT,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS refs (
    kind TEXT NOT NULL,
    platform TEXT NOT NULL,
    native_id TEXT NOT NULL,
    canonical_id TEXT NOT NULL REFERENCES entities(canonical_id) ON DELETE CASCADE,
    name TEXT,
    attributes TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (kind, platform, native_id)
);
CREATE INDEX IF NOT EXISTS refs_by_entity ON refs(canonical_id);
"""


class SQLiteStore(MappingStore):
    """Mapping store backed by a SQLite database (``":memory:"`` works for tests)."""

    def __init__(self, path: Union[str, Path] = ":memory:") -> None:
        self.path = str(path)
        self._conn = sqlite3.connect(self.path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA)

    def get(self, canonical_id: str) -> Optional[Entity]:
        row = self._conn.execute(
            "SELECT * FROM entities WHERE canonical_id = ?", (canonical_id,)
        ).fetchone()
        return self._hydrate(row) if row else None

    def find(
        self, platform: str, native_id: str, kind: KindLike = EntityKind.COMPANY
    ) -> Optional[Entity]:
        row = self._conn.execute(
            "SELECT canonical_id FROM refs WHERE kind = ? AND platform = ? AND native_id = ?",
            (EntityKind.coerce(kind).value, platform, str(native_id)),
        ).fetchone()
        return self.get(row["canonical_id"]) if row else None

    def save(self, entity: Entity) -> Entity:
        with self._conn:
            self._conn.execute(
                "INSERT INTO entities (canonical_id, kind, name, notes) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(canonical_id) DO UPDATE SET "
                "kind = excluded.kind, name = excluded.name, notes = excluded.notes",
                (entity.canonical_id, entity.kind.value, entity.name, entity.notes),
            )
            self._conn.execute("DELETE FROM refs WHERE canonical_id = ?", (entity.canonical_id,))
            self._conn.executemany(
                "INSERT OR REPLACE INTO refs "
                "(kind, platform, native_id, canonical_id, name, attributes) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (
                        r.kind.value,
                        r.platform,
                        r.native_id,
                        entity.canonical_id,
                        r.name,
                        json.dumps(r.attributes, default=str),
                    )
                    for r in entity.refs
                ],
            )
        return self.require(entity.canonical_id)

    def delete(self, canonical_id: str) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM entities WHERE canonical_id = ?", (canonical_id,))

    def iter_entities(self, kind: Optional[KindLike] = None) -> Iterator[Entity]:
        if kind is None:
            rows = self._conn.execute("SELECT * FROM entities ORDER BY name").fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM entities WHERE kind = ? ORDER BY name",
                (EntityKind.coerce(kind).value,),
            ).fetchall()
        for row in rows:
            yield self._hydrate(row)

    def _hydrate(self, row: sqlite3.Row) -> Entity:
        refs = [
            PlatformRef(
                platform=r["platform"],
                native_id=r["native_id"],
                name=r["name"],
                kind=r["kind"],
                attributes=json.loads(r["attributes"] or "{}"),
            )
            for r in self._conn.execute(
                "SELECT * FROM refs WHERE canonical_id = ? ORDER BY rowid",
                (row["canonical_id"],),
            )
        ]
        return Entity(
            kind=row["kind"],
            canonical_id=row["canonical_id"],
            name=row["name"],
            notes=row["notes"],
            refs=refs,
        )

    def close(self) -> None:
        self._conn.close()
