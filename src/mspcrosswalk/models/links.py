"""Human match decisions and relationships between entities.

Both are kept apart from identity. A :class:`Decision` records what a human said about two
refs ("same thing" or "different things"); it is the one piece of state that can't be
rebuilt from the platforms. A :class:`Relationship` records that one entity *belongs to*
another (a subunit to its company), which is not the same as two refs *being* one entity.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from mspcrosswalk.exceptions import ValidationError
from mspcrosswalk.models._serial import Model
from mspcrosswalk.models.entity import EntityKind, PlatformRef

RefKey = tuple[str, str, str]

REL_COMPANY = "company"
"""Relation: the subject (subunit or device) belongs to this company."""
REL_PARENT = "parent"
"""Relation: the subject subunit sits under this parent subunit."""
REL_SUBUNIT = "subunit"
"""Relation: the subject device belongs to this subunit."""


class Verdict(str, enum.Enum):
    """A human's verdict on two refs."""

    SAME = "same"
    DIFFERENT = "different"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


@dataclass
class Decision(Model):
    """A human decision about two refs of the same kind. The pair is stored sorted."""

    TYPE = "decision"

    kind: EntityKind
    platform_a: str
    native_id_a: str
    platform_b: str
    native_id_b: str
    verdict: Verdict = Verdict.DIFFERENT
    decided_at: Optional[datetime] = field(default_factory=_now)
    note: Optional[str] = None

    def __post_init__(self) -> None:
        self.kind = EntityKind.coerce(self.kind)
        self.verdict = Verdict(self.verdict)
        self.native_id_a, self.native_id_b = str(self.native_id_a), str(self.native_id_b)
        a = (self.platform_a, self.native_id_a)
        b = (self.platform_b, self.native_id_b)
        if a == b:
            raise ValidationError("A decision needs two different refs")
        if b < a:
            self.platform_a, self.native_id_a, self.platform_b, self.native_id_b = (*b, *a)

    @classmethod
    def between(
        cls,
        ref_a: PlatformRef,
        ref_b: PlatformRef,
        verdict: Verdict = Verdict.DIFFERENT,
        note: Optional[str] = None,
    ) -> Decision:
        if ref_a.entity_kind != ref_b.entity_kind:
            raise ValidationError("A decision needs two refs of the same kind")
        return cls(
            kind=ref_a.entity_kind,
            platform_a=ref_a.platform,
            native_id_a=ref_a.native_id,
            platform_b=ref_b.platform,
            native_id_b=ref_b.native_id,
            verdict=verdict,
            note=note,
        )

    @property
    def ref_keys(self) -> tuple[RefKey, RefKey]:
        k = self.kind.value
        return (k, self.platform_a, self.native_id_a), (k, self.platform_b, self.native_id_b)

    @property
    def key(self) -> tuple[str, str, str, str, str]:
        """Unique key: one decision per pair of refs."""
        return (
            self.kind.value,
            self.platform_a,
            self.native_id_a,
            self.platform_b,
            self.native_id_b,
        )

    def other(self, ref_key: RefKey) -> Optional[RefKey]:
        """The other ref's key if ``ref_key`` is one side of this decision, else None."""
        a, b = self.ref_keys
        if ref_key == a:
            return b
        if ref_key == b:
            return a
        return None


@dataclass
class Relationship(Model):
    """``from_id`` belongs to ``to_id`` under ``relation``, with an optional ``role``.

    Example: a subunit's relationship ``company`` to its company, with role ``primary``
    or ``branch``. Several subunits can point at one company; that is the one-to-many link.
    """

    TYPE = "relationship"

    from_id: str
    relation: str
    to_id: str
    role: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.from_id or not self.to_id or not self.relation:
            raise ValidationError("A relationship needs from_id, relation and to_id")
        if self.from_id == self.to_id:
            raise ValidationError("An entity cannot be related to itself")

    @property
    def key(self) -> tuple[str, str, str]:
        """Unique key: ``(from_id, relation, to_id)``."""
        return (self.from_id, self.relation, self.to_id)


__all__ = [
    "REL_COMPANY",
    "REL_PARENT",
    "REL_SUBUNIT",
    "Decision",
    "RefKey",
    "Relationship",
    "Verdict",
]
