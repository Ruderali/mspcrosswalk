"""In-memory store; also the base of the JSON store."""

from __future__ import annotations

import copy
from collections.abc import Iterator
from typing import Optional

from mspcrosswalk.models.entity import Entity, EntityKind
from mspcrosswalk.stores.base import KindLike, MappingStore


class MemoryStore(MappingStore):
    """Dict-backed store. Returns copies so callers can't mutate stored state by accident."""

    def __init__(self) -> None:
        self._entities: dict[str, Entity] = {}
        self._index: dict[tuple[str, str, str], str] = {}

    def get(self, canonical_id: str) -> Optional[Entity]:
        entity = self._entities.get(canonical_id)
        return copy.deepcopy(entity) if entity else None

    def find(
        self, platform: str, native_id: str, kind: KindLike = EntityKind.COMPANY
    ) -> Optional[Entity]:
        key = (EntityKind.coerce(kind).value, platform, str(native_id))
        cid = self._index.get(key)
        return self.get(cid) if cid else None

    def save(self, entity: Entity) -> Entity:
        self._drop_index(entity.canonical_id)
        stored = copy.deepcopy(entity)
        self._entities[stored.canonical_id] = stored
        for ref in stored.refs:
            self._index[ref.key] = stored.canonical_id
        self._changed()
        return copy.deepcopy(stored)

    def delete(self, canonical_id: str) -> None:
        if canonical_id in self._entities:
            self._drop_index(canonical_id)
            del self._entities[canonical_id]
            self._changed()

    def iter_entities(self, kind: Optional[KindLike] = None) -> Iterator[Entity]:
        want = EntityKind.coerce(kind) if kind is not None else None
        for entity in list(self._entities.values()):
            if want is None or entity.kind == want:
                yield copy.deepcopy(entity)

    def _drop_index(self, canonical_id: str) -> None:
        old = self._entities.get(canonical_id)
        if old:
            for ref in old.refs:
                self._index.pop(ref.key, None)

    def _changed(self) -> None:
        """Hook for subclasses that persist on write."""
