"""In-memory store: the default, and the only concrete store in the library."""

from __future__ import annotations

import copy
from collections.abc import Iterator
from typing import Optional

from mspcrosswalk.models.entity import Entity, EntityKind
from mspcrosswalk.models.links import Decision, Relationship
from mspcrosswalk.stores.base import KindLike, MappingStore


class MemoryStore(MappingStore):
    """Dict-backed store. Returns copies so callers can't mutate stored state by accident.

    Nothing persists when the process ends. Save decisions somewhere durable (see the
    store recipes in the docs): they are the one part of the table a rebuild can't recover.
    """

    def __init__(self) -> None:
        self._entities: dict[str, Entity] = {}
        self._index: dict[tuple[str, str, str], str] = {}
        self._decisions: dict[tuple[str, str, str, str, str], Decision] = {}
        self._relationships: dict[tuple[str, str, str], Relationship] = {}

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
        self.check_refs_free(entity)
        self._drop_index(entity.canonical_id)
        stored = copy.deepcopy(entity)
        self._entities[stored.canonical_id] = stored
        for ref in stored.refs:
            self._index[ref.key] = stored.canonical_id
        return copy.deepcopy(stored)

    def delete(self, canonical_id: str) -> None:
        if canonical_id in self._entities:
            self._drop_index(canonical_id)
            del self._entities[canonical_id]
        for key, rel in list(self._relationships.items()):
            if canonical_id in (rel.from_id, rel.to_id):
                del self._relationships[key]

    def iter_entities(self, kind: Optional[KindLike] = None) -> Iterator[Entity]:
        want = EntityKind.coerce(kind) if kind is not None else None
        for entity in list(self._entities.values()):
            if want is None or entity.kind == want:
                yield copy.deepcopy(entity)

    def save_decision(self, decision: Decision) -> None:
        self._decisions[decision.key] = copy.deepcopy(decision)

    def delete_decision(self, decision: Decision) -> None:
        self._decisions.pop(decision.key, None)

    def iter_decisions(self, kind: Optional[KindLike] = None) -> Iterator[Decision]:
        want = EntityKind.coerce(kind) if kind is not None else None
        for decision in list(self._decisions.values()):
            if want is None or decision.kind == want:
                yield copy.deepcopy(decision)

    def save_relationship(self, relationship: Relationship) -> None:
        self._relationships[relationship.key] = copy.deepcopy(relationship)

    def delete_relationship(self, relationship: Relationship) -> None:
        self._relationships.pop(relationship.key, None)

    def iter_relationships(self) -> Iterator[Relationship]:
        for rel in list(self._relationships.values()):
            yield copy.deepcopy(rel)

    def _drop_index(self, canonical_id: str) -> None:
        old = self._entities.get(canonical_id)
        if old:
            for ref in old.refs:
                self._index.pop(ref.key, None)
