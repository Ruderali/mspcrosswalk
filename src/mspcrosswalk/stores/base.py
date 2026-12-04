"""The pluggable ``MappingStore`` interface.

A store persists three things: entities (with their refs and records), human match
decisions, and relationships between entities. The library guarantees the *shape* of the
data (every model has a lossless ``to_dict``); the store decides *where* it lives.

Run :class:`mspcrosswalk.testing.StoreContract` against a custom store to prove it.
"""

from __future__ import annotations

import abc
from collections.abc import Iterator
from typing import Optional, Union

from mspcrosswalk.exceptions import MappingConflictError, NotFoundError
from mspcrosswalk.models.entity import Entity, EntityKind, PlatformRef
from mspcrosswalk.models.links import Decision, RefKey, Relationship, Verdict

KindLike = Union[EntityKind, str]


class MappingStore(abc.ABC):
    """Persists entities, decisions and relationships.

    Backends implement the abstract methods; linking, unlinking and lookups by platform
    are built on top of them. Contract every backend must honour:

    * a ``(kind, platform, native_id)`` ref belongs to at most one entity: ``save`` raises
      :class:`~mspcrosswalk.MappingConflictError` rather than steal a ref;
    * what goes in comes back equal (``get(e.canonical_id) == e`` after ``save(e)``),
      records, datetimes and raw tails included;
    * ``delete`` also drops relationships to or from the entity;
    * one decision per pair of refs and one relationship per ``(from_id, relation, to_id)``:
      saving again replaces.
    """

    # -- backend contract: entities -----------------------------------------------------

    @abc.abstractmethod
    def get(self, canonical_id: str) -> Optional[Entity]:
        """Return the entity with ``canonical_id``, or None."""

    @abc.abstractmethod
    def find(
        self, platform: str, native_id: str, kind: KindLike = EntityKind.COMPANY
    ) -> Optional[Entity]:
        """Return the entity that has a ref ``(kind, platform, native_id)``, or None."""

    @abc.abstractmethod
    def save(self, entity: Entity) -> Entity:
        """Insert or replace ``entity`` and all its refs. Call :meth:`check_refs_free`."""

    @abc.abstractmethod
    def delete(self, canonical_id: str) -> None:
        """Remove an entity, its refs and its relationships. Missing IDs are ignored."""

    @abc.abstractmethod
    def iter_entities(self, kind: Optional[KindLike] = None) -> Iterator[Entity]:
        """Yield every entity, optionally filtered by kind."""

    # -- backend contract: decisions and relationships ----------------------------------

    @abc.abstractmethod
    def save_decision(self, decision: Decision) -> None:
        """Insert or replace the decision for its pair of refs."""

    @abc.abstractmethod
    def delete_decision(self, decision: Decision) -> None:
        """Remove the decision for this pair of refs, if any."""

    @abc.abstractmethod
    def iter_decisions(self, kind: Optional[KindLike] = None) -> Iterator[Decision]:
        """Yield every stored decision, optionally filtered by kind."""

    @abc.abstractmethod
    def save_relationship(self, relationship: Relationship) -> None:
        """Insert or replace a relationship (keyed by ``from_id, relation, to_id``)."""

    @abc.abstractmethod
    def delete_relationship(self, relationship: Relationship) -> None:
        """Remove a relationship, if present."""

    @abc.abstractmethod
    def iter_relationships(self) -> Iterator[Relationship]:
        """Yield every relationship."""

    # -- helpers built on the contract --------------------------------------------------

    def all(self, kind: Optional[KindLike] = None) -> list[Entity]:
        return list(self.iter_entities(kind))

    def require(self, canonical_id: str) -> Entity:
        entity = self.get(canonical_id)
        if entity is None:
            raise NotFoundError(f"No entity with canonical_id {canonical_id!r}")
        return entity

    def create(self, ref: PlatformRef, name: Optional[str] = None) -> Entity:
        """Create a new entity seeded from ``ref``."""
        entity = Entity(kind=ref.entity_kind, name=name or ref.name, refs=[ref])
        return self.save(entity)

    def link(self, canonical_id: str, ref: PlatformRef) -> Entity:
        """Attach ``ref`` to an existing entity.

        Re-linking a ref already on the same entity replaces it (refreshing its name,
        attributes and record). Raises ``MappingConflictError`` if it belongs to another
        entity.
        """
        entity = self.require(canonical_id)
        entity.refs = [r for r in entity.refs if r.key != ref.key]
        entity.refs.append(ref)
        return self.save(entity)

    def unlink(self, ref: PlatformRef) -> Optional[Entity]:
        """Detach ``ref`` from whatever entity holds it. Returns that entity, if any."""
        entity = self.find(ref.platform, ref.native_id, ref.entity_kind)
        if entity is None:
            return None
        entity.refs = [r for r in entity.refs if r.key != ref.key]
        return self.save(entity)

    def resolve(
        self,
        platform: str,
        native_id: str,
        target_platform: str,
        kind: KindLike = EntityKind.COMPANY,
    ) -> Optional[str]:
        """Translate a native ID on ``platform`` to the native ID on ``target_platform``."""
        entity = self.find(platform, str(native_id), kind)
        return entity.native_id(target_platform) if entity else None

    def missing_on(self, platform: str, kind: KindLike = EntityKind.COMPANY) -> list[Entity]:
        """Entities of ``kind`` that have no ref on ``platform``."""
        return [e for e in self.iter_entities(kind) if platform not in e.platforms]

    def check_refs_free(self, entity: Entity) -> None:
        """Raise ``MappingConflictError`` if any of ``entity``'s refs belongs to another."""
        seen: set[tuple[str, str, str]] = set()
        for ref in entity.refs:
            if ref.key in seen:
                raise MappingConflictError(
                    f"{ref.platform}:{ref.native_id} appears twice on {entity.canonical_id}"
                )
            seen.add(ref.key)
            owner = self.find(ref.platform, ref.native_id, ref.entity_kind)
            if owner is not None and owner.canonical_id != entity.canonical_id:
                raise MappingConflictError(
                    f"{ref.platform}:{ref.native_id} is already linked to {owner.canonical_id}"
                )

    def decisions_for(self, ref: PlatformRef) -> list[Decision]:
        """Every stored decision that involves ``ref``."""
        return [d for d in self.iter_decisions(ref.entity_kind) if d.other(ref.key) is not None]

    def rejected_keys(self, ref: PlatformRef) -> set[RefKey]:
        """Keys of refs a human said are *not* the same thing as ``ref``."""
        out: set[RefKey] = set()
        for d in self.decisions_for(ref):
            other = d.other(ref.key)
            if d.verdict is Verdict.DIFFERENT and other is not None:
                out.add(other)
        return out

    def relationships_of(
        self,
        from_id: Optional[str] = None,
        relation: Optional[str] = None,
        to_id: Optional[str] = None,
    ) -> list[Relationship]:
        """Relationships matching every given filter."""
        return [
            r
            for r in self.iter_relationships()
            if (from_id is None or r.from_id == from_id)
            and (relation is None or r.relation == relation)
            and (to_id is None or r.to_id == to_id)
        ]

    def close(self) -> None:  # noqa: B027 - optional hook
        """Release resources. No-op by default."""

    def __enter__(self) -> MappingStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
