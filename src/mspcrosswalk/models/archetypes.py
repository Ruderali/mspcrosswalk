"""Archetypes: the shared, typed models every platform maps to.

An archetype is a small core of fields almost every platform has, plus optional
:mod:`facets <mspcrosswalk.models.facets>`. Composition, not inheritance: a firewall is a
:class:`Device` with both a ``network`` and a ``firmware`` facet, not a subclass.

Every field is nullable. Fields no mapper fills stay ``None`` until a caller fills them
(:meth:`Archetype.set_field`, :meth:`Archetype.fill_field`, or
:meth:`Crosswalk.set_manual <mspcrosswalk.Crosswalk.set_manual>` to persist the value).
Vendor fields that weren't mapped travel in ``raw``, keyed by platform, untouched.

An archetype returned by a ``Crosswalk.get_*`` lookup also carries where each value came
from (``field_sources``), every platform's own record (``sources``), the disagreements
between them (``conflicts``) and the ``fill_order`` platforms the entity isn't linked on
(``unlinked_platforms``).
"""

from __future__ import annotations

import dataclasses
import enum
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar, NamedTuple, Optional

from mspcrosswalk.exceptions import ValidationError
from mspcrosswalk.models._serial import Model, _decode, _hints, _unwrap_optional, json_safe
from mspcrosswalk.models.facets import (
    Address,
    Agent,
    Facet,
    Firmware,
    Hardware,
    NetworkInterfaces,
    OperatingSystem,
)

MANUAL = "manual"
"""The source name recorded for values set by hand."""


class CompanyRole(str, enum.Enum):
    """The role a company plays for the MSP. "Customer" is the ``client`` role."""

    CLIENT = "client"
    VENDOR = "vendor"
    PROSPECT = "prospect"
    SELF = "self"


class SubunitKind(str, enum.Enum):
    """What an MSP means by a particular subunit."""

    LOCATION = "location"
    DEVICE_CLASS = "device_class"
    DEPARTMENT = "department"
    OTHER = "other"


class DeviceType(str, enum.Enum):
    """Device category, fine-grained enough for hardware-lifecycle work.

    ``workstation`` and ``network`` are the coarse fallbacks for platforms that don't say
    whether a workstation is a laptop or a desktop, or which kind of network device it is.
    Mappers leave the field ``None`` when a platform's class is unknown, and use ``other``
    only when the platform itself says "other".
    """

    LAPTOP = "laptop"
    DESKTOP = "desktop"
    WORKSTATION = "workstation"
    SERVER = "server"
    HYPERVISOR_HOST = "hypervisor_host"
    VIRTUAL_MACHINE = "virtual_machine"
    FIREWALL = "firewall"
    SWITCH = "switch"
    ROUTER = "router"
    WIRELESS_AP = "wireless_ap"
    NETWORK = "network"
    STORAGE = "storage"
    UPS = "ups"
    PRINTER = "printer"
    MOBILE = "mobile"
    OTHER = "other"

    # 0.2.0 names, kept as aliases so existing code keeps working.
    VIRTUAL = "virtual_machine"
    HYPERVISOR = "hypervisor_host"


class Ownership(str, enum.Enum):
    """Who owns a device."""

    OWNED = "owned"
    LEASED = "leased"
    CLIENT_SUPPLIED = "client_supplied"
    OTHER = "other"


# DeviceType values renamed in Device schema version 2.
_DEVICE_TYPE_V1 = {"virtual": "virtual_machine", "hypervisor": "hypervisor_host"}


class Conflict(NamedTuple):
    """Two platforms disagree on a field: ``kept`` supplied the value, ``other`` differs."""

    path: str
    kept: str
    other: str


META_FIELDS = frozenset(
    {"entity_id", "raw", "sources", "field_sources", "conflicts", "unlinked_platforms"}
)


def is_gap(value: Any) -> bool:
    """True for values precedence treats as missing: ``None``, ``""`` and ``[]``."""
    return value is None or value == "" or value == []


@dataclass
class Archetype(Model):
    """Shared plumbing for every archetype: raw tail, provenance and manual fill."""

    IDENTITY_FIELDS: ClassVar[tuple[str, ...]] = ()

    entity_id: Optional[str] = None
    raw: dict[str, dict[str, Any]] = field(default_factory=dict, repr=False)
    sources: dict[str, Archetype] = field(default_factory=dict, repr=False)
    field_sources: dict[str, str] = field(default_factory=dict, repr=False)
    conflicts: list[Conflict] = field(default_factory=list, repr=False)
    unlinked_platforms: list[str] = field(default_factory=list, repr=False)

    # -- paths --------------------------------------------------------------------------

    def get_field(self, path: str) -> Any:
        """Value at a dotted path such as ``"os.name"``; None if any facet is missing."""
        value: Any = self
        for part in path.split("."):
            if value is None:
                return None
            if not dataclasses.is_dataclass(value) or part not in _field_names(type(value)):
                raise ValidationError(f"{type(self).__name__} has no field {path!r}")
            value = getattr(value, part)
        return value

    def set_field(self, path: str, value: Any, source: str = MANUAL) -> None:
        """Set a field by dotted path, creating facets as needed, and record its source.

        The value is converted by the field's type, so ISO strings work for datetimes
        and plain strings for enums.
        """
        parts = path.split(".")
        target: Any = self
        for part in parts[:-1]:
            hint = self._hint(target, part, path)
            child = getattr(target, part)
            if child is None:
                facet_cls = _unwrap_optional(hint)
                if not (isinstance(facet_cls, type) and issubclass(facet_cls, Facet)):
                    raise ValidationError(f"{path!r}: {part} is not a facet")
                child = facet_cls()
                setattr(target, part, child)
            target = child
        last = parts[-1]
        hint = self._hint(target, last, path)
        if isinstance(_unwrap_optional(hint), type) and issubclass(_unwrap_optional(hint), Facet):
            raise ValidationError(f"{path!r} is a facet; set its fields instead")
        if path.split(".")[0] in META_FIELDS:
            raise ValidationError(f"{path!r} is bookkeeping, not a data field")
        setattr(target, last, _decode(value, hint, path))
        if value is None:
            self.field_sources.pop(path, None)
        else:
            self.field_sources[path] = source

    def fill_field(self, path: str, value: Any, source: str = MANUAL) -> bool:
        """Set a field only if it is currently empty. Returns True if it was set."""
        if not is_gap(self.get_field(path)) or is_gap(value):
            return False
        self.set_field(path, value, source)
        return True

    def set_raw(self, platform: str, data: Any) -> None:
        """Store a platform's unmapped fields, converted with :func:`json_safe`."""
        safe = json_safe(data)
        if not isinstance(safe, dict):
            raise ValidationError("raw data must be a mapping")
        self.raw[platform] = safe

    def source_of(self, path: str) -> Optional[str]:
        """Which platform (or ``"manual"``) supplied the value at ``path``."""
        return self.field_sources.get(path)

    def leaves(self) -> dict[str, Any]:
        """Every non-empty data field by dotted path (facets flattened, bookkeeping left out)."""
        return dict(self._iter_leaves(self, ""))

    @property
    def identity_conflicts(self) -> list[Conflict]:
        """Conflicts on identity fields (serial, MAC, primary domain): likely mislinks."""
        return [c for c in self.conflicts if c.path in self.IDENTITY_FIELDS]

    # -- internals ----------------------------------------------------------------------

    @staticmethod
    def _hint(target: Any, name: str, path: str) -> Any:
        if name not in _field_names(type(target)):
            raise ValidationError(f"No field {path!r}")
        return _hints(type(target))[name]

    @classmethod
    def _iter_leaves(cls, obj: Any, prefix: str) -> Iterator[tuple[str, Any]]:
        for f in dataclasses.fields(obj):
            if not prefix and f.name in META_FIELDS:
                continue
            value = getattr(obj, f.name)
            path = prefix + f.name
            if isinstance(value, Facet):
                yield from cls._iter_leaves(value, path + ".")
            elif not is_gap(value):
                yield path, value


def _field_names(cls: type) -> set[str]:
    return {f.name for f in dataclasses.fields(cls)}


@dataclass
class Company(Archetype):
    """An organisation the MSP holds a record for: a client, vendor, prospect, or itself."""

    TYPE = "company"
    IDENTITY_FIELDS = ("primary_domain",)

    name: Optional[str] = None
    role: Optional[CompanyRole] = None
    identifier: Optional[str] = None
    primary_domain: Optional[str] = None
    domains: Optional[list[str]] = None
    website: Optional[str] = None
    phone: Optional[str] = None
    active: Optional[bool] = None
    address: Optional[Address] = None


@dataclass
class Subunit(Archetype):
    """A subdivision of a company that holds devices, defined however the MSP chooses.

    ``company_id``, ``parent`` (another subunit) and ``location_id`` hold crosswalk
    canonical IDs, never platform IDs.
    """

    TYPE = "subunit"

    name: Optional[str] = None
    kind: Optional[SubunitKind] = None
    description: Optional[str] = None
    company_id: Optional[str] = None
    parent: Optional[str] = None
    location_id: Optional[str] = None


@dataclass
class Device(Archetype):
    """A physical or virtual machine an agent or scanner observes directly.

    ``company_id`` and ``subunit_id`` hold crosswalk canonical IDs, never platform IDs.
    """

    TYPE = "device"
    VERSION = 2
    IDENTITY_FIELDS = ("serial", "network.mac_addresses")

    hostname: Optional[str] = None
    serial: Optional[str] = None
    device_type: Optional[DeviceType] = None
    ownership: Optional[Ownership] = None
    description: Optional[str] = None
    company_id: Optional[str] = None
    subunit_id: Optional[str] = None
    last_seen: Optional[datetime] = None
    hardware: Optional[Hardware] = None
    os: Optional[OperatingSystem] = None
    network: Optional[NetworkInterfaces] = None
    agent: Optional[Agent] = None
    firmware: Optional[Firmware] = None

    @classmethod
    def upgrade(cls, data: dict[str, Any], from_version: int) -> dict[str, Any]:
        """Version 1 (0.2.0) to 2: renamed device types; ``ownership`` added."""
        if from_version == 1:
            out = dict(data)
            kind = out.get("device_type")
            out["device_type"] = _DEVICE_TYPE_V1.get(kind, kind) if kind else kind
            return out
        return super().upgrade(data, from_version)


__all__ = [
    "MANUAL",
    "Archetype",
    "Company",
    "CompanyRole",
    "Conflict",
    "Device",
    "DeviceType",
    "Ownership",
    "Subunit",
    "SubunitKind",
    "is_gap",
]
