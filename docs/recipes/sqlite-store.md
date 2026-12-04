# Recipe: a SQLite store

`mspcrosswalk` ships one concrete store, `MemoryStore`. This recipe is a complete
`MappingStore` on SQLite in about 150 lines, for anyone who wants the identity table in one
file. Copy it into your project and change what you like; it's yours, not the library's.

What it does right that phase one's built-in `SQLiteStore` didn't:

- **One commit per batch, not per row.** `with store.batch():` around a bulk load commits once.
  Measured: about 0.5 s for 10,000 entities batched, against about 28 s committing every row.
- **Lossless.** Each entity is stored as `Entity.to_json()`, refs, typed records, datetimes and
  raw tails included, so `get(e.canonical_id) == e`. Nothing goes through `default=str`.
- **A schema version** in a `meta` table, checked on open.
- **One query per listing.** `iter_entities()` reads bodies in one `SELECT`, not one query per
  entity for its refs.
- **The ref index enforces the contract.** `refs` has `(kind, platform, native_id)` as its
  primary key, and `save()` calls `check_refs_free()` first, so a ref never lands on two
  entities.

```python
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Optional

from mspcrosswalk import Decision, Entity, EntityKind, MappingStore, Relationship

SCHEMA_VERSION = 1
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS entities (
    canonical_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    body TEXT NOT NULL                -- Entity.to_json(), refs and records included
);
CREATE TABLE IF NOT EXISTS refs (     -- the index that keeps one ref on one entity
    kind TEXT NOT NULL, platform TEXT NOT NULL, native_id TEXT NOT NULL,
    canonical_id TEXT NOT NULL REFERENCES entities(canonical_id) ON DELETE CASCADE,
    PRIMARY KEY (kind, platform, native_id)
);
CREATE INDEX IF NOT EXISTS refs_by_entity ON refs(canonical_id);
CREATE TABLE IF NOT EXISTS decisions (key TEXT PRIMARY KEY, kind TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS relationships (
    from_id TEXT NOT NULL, relation TEXT NOT NULL, to_id TEXT NOT NULL, body TEXT NOT NULL,
    PRIMARY KEY (from_id, relation, to_id)
);
"""


class SQLiteStore(MappingStore):
    """One SQLite file. Wrap bulk loads in ``with store.batch():`` for one commit."""

    def __init__(self, path: str = ":memory:") -> None:
        self.conn = sqlite3.connect(path)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        row = self.conn.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone()
        if row is None:
            self.conn.execute("INSERT INTO meta VALUES ('schema', ?)", (str(SCHEMA_VERSION),))
        elif int(row[0]) != SCHEMA_VERSION:
            raise RuntimeError(f"{path} uses schema {row[0]}; this code reads {SCHEMA_VERSION}")
        self.conn.commit()
        self._depth = 0

    @contextmanager
    def batch(self) -> Iterator[None]:
        """Commit once at the end instead of once per write (28 s -> 0.5 s for 10k rows)."""
        self._depth += 1
        try:
            yield
        except BaseException:
            self._depth -= 1
            self.conn.rollback()
            raise
        self._depth -= 1
        self._commit()

    def _commit(self) -> None:
        if self._depth == 0:
            self.conn.commit()

    # entities
    def get(self, canonical_id: str) -> Optional[Entity]:
        row = self.conn.execute(
            "SELECT body FROM entities WHERE canonical_id = ?", (canonical_id,)
        ).fetchone()
        return Entity.from_json(row[0]) if row else None

    def find(self, platform, native_id, kind=EntityKind.COMPANY) -> Optional[Entity]:
        row = self.conn.execute(
            "SELECT e.body FROM refs r JOIN entities e USING (canonical_id) "
            "WHERE r.kind = ? AND r.platform = ? AND r.native_id = ?",
            (EntityKind.coerce(kind).value, platform, str(native_id)),
        ).fetchone()
        return Entity.from_json(row[0]) if row else None

    def save(self, entity: Entity) -> Entity:
        self.check_refs_free(entity)
        cid = entity.canonical_id
        self.conn.execute(
            "INSERT INTO entities VALUES (?, ?, ?) ON CONFLICT(canonical_id) "
            "DO UPDATE SET kind = excluded.kind, body = excluded.body",
            (cid, entity.kind.value, entity.to_json()),
        )
        self.conn.execute("DELETE FROM refs WHERE canonical_id = ?", (cid,))
        self.conn.executemany(
            "INSERT INTO refs VALUES (?, ?, ?, ?)", [(*r.key, cid) for r in entity.refs]
        )
        self._commit()
        return Entity.from_json(entity.to_json())

    def delete(self, canonical_id: str) -> None:
        self.conn.execute("DELETE FROM entities WHERE canonical_id = ?", (canonical_id,))
        self.conn.execute(
            "DELETE FROM relationships WHERE from_id = ? OR to_id = ?",
            (canonical_id, canonical_id),
        )
        self._commit()

    def iter_entities(self, kind=None) -> Iterator[Entity]:
        if kind is None:
            rows = self.conn.execute("SELECT body FROM entities ORDER BY rowid")
        else:
            rows = self.conn.execute(
                "SELECT body FROM entities WHERE kind = ? ORDER BY rowid",
                (EntityKind.coerce(kind).value,),
            )
        for (body,) in rows.fetchall():  # one query, not one per entity
            yield Entity.from_json(body)

    # decisions
    def save_decision(self, decision: Decision) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO decisions VALUES (?, ?, ?)",
            (json.dumps(decision.key), decision.kind.value, decision.to_json()),
        )
        self._commit()

    def delete_decision(self, decision: Decision) -> None:
        self.conn.execute("DELETE FROM decisions WHERE key = ?", (json.dumps(decision.key),))
        self._commit()

    def iter_decisions(self, kind=None) -> Iterator[Decision]:
        sql, args = "SELECT body FROM decisions", ()
        if kind is not None:
            sql, args = sql + " WHERE kind = ?", (EntityKind.coerce(kind).value,)
        for (body,) in self.conn.execute(sql, args).fetchall():
            yield Decision.from_json(body)

    # relationships
    def save_relationship(self, relationship: Relationship) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO relationships VALUES (?, ?, ?, ?)",
            (*relationship.key, relationship.to_json()),
        )
        self._commit()

    def delete_relationship(self, relationship: Relationship) -> None:
        self.conn.execute(
            "DELETE FROM relationships WHERE from_id = ? AND relation = ? AND to_id = ?",
            relationship.key,
        )
        self._commit()

    def iter_relationships(self) -> Iterator[Relationship]:
        for (body,) in self.conn.execute("SELECT body FROM relationships").fetchall():
            yield Relationship.from_json(body)

    def close(self) -> None:
        self.conn.commit()
        self.conn.close()
```

Prove it with the contract suite, in your own tests:

```python
from mspcrosswalk.testing import StoreContract

class TestSQLiteStore(StoreContract):
    def make_store(self):
        return SQLiteStore(":memory:")
```

Use it:

```python
from mspcrosswalk import Crosswalk
from mspcrosswalk.mappers import ncentral

store = SQLiteStore("crosswalk.db")
cw = Crosswalk(store, fill_order=["itglue"])
with store.batch():
    cw.ingest(ncentral.company_ref(c) for c in nc.get_customers())
store.close()
```

Notes:

- Bodies are JSON text. On Postgres, use a `jsonb` column and `to_dict()` instead of
  `to_json()`; the shape is the same.
- If you change the table layout, bump `SCHEMA_VERSION` and migrate. The models carry their own
  `_v`, so a newer `mspcrosswalk` reading older rows either upgrades them or says why it can't.
- Back up the `decisions` table. Everything else can be rebuilt from the platforms; confirmed
  and rejected matches can't.
