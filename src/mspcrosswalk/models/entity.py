"""The identity table: canonical entities and the per-platform refs that point at them."""

from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

from mspcrosswalk.exceptions import ValidationError
from mspcrosswalk.models._serial import Model, json_safe
from mspcrosswalk.models.archetypes import Archetype


class EntityKind(str, enum.Enum):
    """What an entity represents. Values match the archetype ``_type`` names."""

    COMPANY = "company"
    SUBUNIT = "subunit"
    DEVICE = "device"
    USER = "user"

    @classmethod
    def coerce(cls, value: Any) -> EntityKind:
        if isinstance(value, cls):
            return value
        try:
            return cls(str(value).lower())
        except ValueError as exc:
            raise ValidationError(f"Unknown entity kind: {value!r}") from exc


@dataclass
class PlatformRef(Model):
    """One platform's view of an entity: native ID, display name, attributes and record.

    ``record`` is the typed archetype a mapper built from the platform's own model (a
    :class:`~mspcrosswalk.Company`, :class:`~mspcrosswalk.Subunit` or
    :class:`~mspcrosswalk.Device`). ``attributes`` carries loose values matchers and
    lookups use, notably the platform's own ``company_id`` / ``subunit_id`` / ``parent_id``
    for the thing this ref belongs to. Attributes are converted with
    :func:`~mspcrosswalk.json_safe` on the way in.

    ``kind`` defaults to the record's type, or ``company`` when there is no record.
    """

    TYPE = "platform_ref"

    platform: str
    native_id: str
    name: Optional[str] = None
    kind: Optional[EntityKind] = None
    attributes: dict[str, Any] = field(default_factory=dict)
    record: Optional[Archetype] = None

    def __post_init__(self) -> None:
        if not self.platform:
            raise ValidationError("PlatformRef.platform must not be empty")
        if self.native_id is None or str(self.native_id) == "":
            raise ValidationError("PlatformRef.native_id must not be empty")
        self.native_id = str(self.native_id)
        if self.kind is None:
            self.kind = EntityKind(self.record.TYPE) if self.record is not None else None
        self.kind = EntityKind.coerce(self.kind or EntityKind.COMPANY)
        if self.record is not None and self.record.TYPE != self.kind.value:
            raise ValidationError(
                f"A {self.kind.value} ref cannot carry a {self.record.TYPE} record"
            )
        safe = json_safe(self.attributes or {})
        self.attributes = safe if isinstance(safe, dict) else {}

    @property
    def entity_kind(self) -> EntityKind:
        """``kind``, typed as never None (it is always set after construction)."""
        return EntityKind.coerce(self.kind)

    @property
    def key(self) -> tuple[str, str, str]:
        """Unique key of this reference: ``(kind, platform, native_id)``."""
        return (self.entity_kind.value, self.platform, self.native_id)


@dataclass
class Entity(Model):
    """A real-world company, subunit, device or user, with every platform ref linked to it.

    ``manual`` holds values a human set by hand, by dotted field path
    (see :meth:`Crosswalk.set_manual <mspcrosswalk.Crosswalk.set_manual>`).
    """

    TYPE = "entity"

    kind: EntityKind = EntityKind.COMPANY
    canonical_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    name: Optional[str] = None
    refs: list[PlatformRef] = field(default_factory=list)
    notes: Optional[str] = None
    manual: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.kind = EntityKind.coerce(self.kind)

    def ref_for(self, platform: str) -> Optional[PlatformRef]:
        """First ref on ``platform``, or None."""
        for ref in self.refs:
            if ref.platform == platform:
                return ref
        return None

    def refs_for(self, platform: str) -> list[PlatformRef]:
        """Every ref on ``platform``."""
        return [r for r in self.refs if r.platform == platform]

    def native_id(self, platform: str) -> Optional[str]:
        ref = self.ref_for(platform)
        return ref.native_id if ref else None

    @property
    def platforms(self) -> set[str]:
        return {r.platform for r in self.refs}


__all__ = ["Entity", "EntityKind", "PlatformRef"]
