"""JSON file store: the whole mapping in one human-readable, diffable file."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Union

from mspcrosswalk.exceptions import ValidationError
from mspcrosswalk.models.entity import Entity
from mspcrosswalk.stores.memory import MemoryStore

FORMAT_VERSION = 1


class JSONStore(MemoryStore):
    """Loads the file on open and rewrites it atomically after every change.

    Good for small estates and for keeping the mapping in git. Set ``autosave=False`` and
    call :meth:`flush` yourself when loading thousands of refs in one go.
    """

    def __init__(self, path: Union[str, Path], autosave: bool = True, indent: int = 2) -> None:
        super().__init__()
        self.path = Path(path)
        self.autosave = autosave
        self.indent = indent
        self._loading = True
        if self.path.exists() and self.path.stat().st_size:
            self._load()
        self._loading = False

    def _load(self) -> None:
        try:
            data: Any = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValidationError(f"{self.path} is not valid JSON: {exc}") from exc
        for raw in data.get("entities", []):
            self.save(Entity.from_dict(raw))

    def flush(self) -> None:
        """Write the current state to disk."""
        payload = {
            "format": FORMAT_VERSION,
            "entities": [e.to_dict() for e in sorted(self.iter_entities(), key=_sort_key)],
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=self.indent, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.path)

    def _changed(self) -> None:
        if self.autosave and not self._loading:
            self.flush()

    def close(self) -> None:
        if not self.autosave:
            self.flush()


def _sort_key(entity: Entity) -> tuple[str, str, str]:
    return (entity.kind.value, (entity.name or "").lower(), entity.canonical_id)
