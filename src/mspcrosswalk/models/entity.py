"""Canonical entities and the per-platform references that point at them."""

from __future__ import annotations

import enum
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Optional

from mspcrosswalk.exceptions import ValidationError
from mspcrosswalk.models._base import known_fields


class EntityKind(str, enum.Enum):
    """What an entity represents."""

    COMPANY = "company"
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
class PlatformRef:
    """One platform's view of an entity: native ID, display name and loose attributes.

    ``attributes`` carries anything a matcher may use, e.g. ``domain``, ``domains``,
    ``serial_number``, ``hostname``, ``company_id`` (the company a device belongs to).
    """

    platform: str
    native_id: str
    name: Optional[str] = None
    kind: EntityKind = EntityKind.COMPANY
    attributes: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.platform:
            raise ValidationError("PlatformRef.platform must not be empty")
        if self.native_id is None or str(self.native_id) == "":
            raise ValidationError("PlatformRef.native_id must not be empty")
        self.native_id = str(self.native_id)
        self.kind = EntityKind.coerce(self.kind)

    @property
    def key(self) -> tuple[str, str, str]:
        """Unique key of this reference: ``(kind, platform, native_id)``."""
        return (self.kind.value, self.platform, self.native_id)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> PlatformRef:
        kwargs = known_fields(cls, data)
        kwargs["attributes"] = dict(kwargs.get("attributes") or {})
        return cls(**kwargs)

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "native_id": self.native_id,
            "name": self.name,
            "kind": self.kind.value,
            "attributes": dict(self.attributes),
        }


@dataclass
class Entity:
    """A real-world company, device or user, with every platform ref linked to it."""

    kind: EntityKind = EntityKind.COMPANY
    canonical_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    name: Optional[str] = None
    refs: list[PlatformRef] = field(default_factory=list)
    notes: Optional[str] = None

    def __post_init__(self) -> None:
        self.kind = EntityKind.coerce(self.kind)

    def ref_for(self, platform: str) -> Optional[PlatformRef]:
        """First ref on ``platform``, or None."""
        for ref in self.refs:
            if ref.platform == platform:
                return ref
        return None

    def native_id(self, platform: str) -> Optional[str]:
        ref = self.ref_for(platform)
        return ref.native_id if ref else None

    @property
    def platforms(self) -> set[str]:
        return {r.platform for r in self.refs}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Entity:
        kwargs = known_fields(cls, data)
        kwargs["refs"] = [
            r if isinstance(r, PlatformRef) else PlatformRef.from_dict(r)
            for r in kwargs.get("refs") or []
        ]
        return cls(**kwargs)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind.value,
            "canonical_id": self.canonical_id,
            "name": self.name,
            "notes": self.notes,
            "refs": [r.to_dict() for r in self.refs],
        }
