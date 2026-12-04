# Recipe: a JSON file store kept in git

Keep the identity table in a JSON file in a repository, so every confirmation, rejection and
manual value is reviewed as a diff in a pull request. This replaces phase one's `JSONStore`,
which rewrote the whole file after every change (O(n²) writes during an ingest).

The trick is to reuse `MemoryStore` for everything and only add loading and saving: load once
when the store opens, write once on `flush()`, with stable ordering so diffs stay small.

```python
import json
import os
from pathlib import Path

from mspcrosswalk import Decision, Entity, MemoryStore, Relationship

FORMAT = 1


class JSONFileStore(MemoryStore):
    """A MemoryStore loaded from one JSON file, written back only on ``flush()``."""

    def __init__(self, path) -> None:
        super().__init__()
        self.path = Path(path)
        if self.path.exists() and self.path.stat().st_size:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data.get("format") != FORMAT:
                raise ValueError(f"{self.path}: unknown format {data.get('format')!r}")
            for raw in data["entities"]:
                self.save(Entity.from_dict(raw))
            for raw in data["decisions"]:
                self.save_decision(Decision.from_dict(raw))
            for raw in data["relationships"]:
                self.save_relationship(Relationship.from_dict(raw))

    def flush(self) -> None:
        """Write everything, sorted, so the file diffs cleanly in a pull request."""
        payload = {
            "format": FORMAT,
            "entities": [
                e.to_dict()
                for e in sorted(
                    self.iter_entities(),
                    key=lambda e: (e.kind.value, (e.name or "").lower(), e.canonical_id),
                )
            ],
            "decisions": [d.to_dict() for d in sorted(self.iter_decisions(), key=lambda d: d.key)],
            "relationships": [
                r.to_dict() for r in sorted(self.iter_relationships(), key=lambda r: r.key)
            ],
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)  # atomic: a crash never leaves half a file

    def close(self) -> None:
        self.flush()
```

Use it:

```python
store = JSONFileStore("mapping/crosswalk.json")
cw = Crosswalk(store)
result = cw.ingest(refs)
for s in result.needs_review:
    ...                      # confirm or reject
store.flush()                # one write; commit the file and open a pull request
```

It passes `mspcrosswalk.testing.StoreContract` unchanged (each `make_store()` should point at a
new file). It suits estates up to a few thousand entities; beyond that, the
[SQLite recipe](sqlite-store.md) loads faster.

A middle path many teams like: keep the identity table in SQLite (it can be rebuilt), and write
only the decisions to a JSON file in git:

```python
decisions = [d.to_dict() for d in sorted(store.iter_decisions(), key=lambda d: d.key)]
Path("mapping/decisions.json").write_text(json.dumps(decisions, indent=2, sort_keys=True))
```

and on a rebuild, `store.save_decision(Decision.from_dict(d))` for each before ingesting.
Confirmed pairs relink and rejected pairs stay apart.
