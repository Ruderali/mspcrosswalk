"""The pluggable ``MappingStore`` interface."""

from __future__ import annotations

import abc
from collections.abc import Iterator
from typing import Optional, Union

from mspcrosswalk.exceptions import MappingConflictError, NotFoundError
from mspcrosswalk.models.entity import Entity, EntityKind, PlatformRef

KindLike = Union[EntityKind, str]


class MappingStore(abc.ABC):
    """Persists entities and their platform refs.

    Backends implement the five abstract methods; linking, unlinking and lookups by
    platform are built on top of them. A ``(kind, platform, native_id)`` triple may be
    linked to at most one entity.
    """

    # -- backend contract ---------------------------------------------------------------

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
        """Insert or replace ``entity`` and all its refs."""

    @abc.abstractmethod
    def delete(self, canonical_id: str) -> None:
        """Remove an entity and its refs. Missing IDs are ignored."""

    @abc.abstractmethod
    def iter_entities(self, kind: Optional[KindLike] = None) -> Iterator[Entity]:
        """Yield every entity, optionally filtered by kind."""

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
        self._check_free(ref, None)
        entity = Entity(kind=ref.kind, name=name or ref.name, refs=[ref])
        return self.save(entity)

    def link(self, canonical_id: str, ref: PlatformRef) -> Entity:
        """Attach ``ref`` to an existing entity.

        Re-linking a ref already on the same entity updates its name and attributes.
        Raises ``MappingConflictError`` if it belongs to another entity.
        """
        entity = self.require(canonical_id)
        self._check_free(ref, canonical_id)
        entity.refs = [r for r in entity.refs if r.key != ref.key]
        entity.refs.append(ref)
        return self.save(entity)

    def unlink(self, ref: PlatformRef) -> Optional[Entity]:
        """Detach ``ref`` from whatever entity holds it. Returns that entity, if any."""
        entity = self.find(ref.platform, ref.native_id, ref.kind)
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

    def _check_free(self, ref: PlatformRef, canonical_id: Optional[str]) -> None:
        owner = self.find(ref.platform, ref.native_id, ref.kind)
        if owner is not None and owner.canonical_id != canonical_id:
            raise MappingConflictError(
                f"{ref.platform}:{ref.native_id} is already linked to {owner.canonical_id}"
            )

    def close(self) -> None:  # noqa: B027 - optional hook
        """Release resources. No-op by default."""

    def __enter__(self) -> MappingStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
