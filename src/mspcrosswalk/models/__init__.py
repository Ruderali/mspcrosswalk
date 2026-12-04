"""Models: the identity table, archetypes, facets and decisions. All serialisable."""

from mspcrosswalk.models._serial import (
    Model,
    is_json_native,
    json_safe,
    parse_datetime,
    registered_types,
)
from mspcrosswalk.models.archetypes import (
    MANUAL,
    Archetype,
    Company,
    CompanyRole,
    Conflict,
    Device,
    DeviceType,
    Ownership,
    Subunit,
    SubunitKind,
    is_gap,
)
from mspcrosswalk.models.entity import Entity, EntityKind, PlatformRef
from mspcrosswalk.models.facets import (
    Address,
    Agent,
    Facet,
    Firmware,
    Hardware,
    NetworkInterfaces,
    OperatingSystem,
)
from mspcrosswalk.models.links import (
    REL_COMPANY,
    REL_PARENT,
    REL_SUBUNIT,
    Decision,
    RefKey,
    Relationship,
    Verdict,
)
from mspcrosswalk.models.match import MatchSuggestion

__all__ = [
    "MANUAL",
    "REL_COMPANY",
    "REL_PARENT",
    "REL_SUBUNIT",
    "Address",
    "Agent",
    "Archetype",
    "Company",
    "CompanyRole",
    "Conflict",
    "Decision",
    "Device",
    "DeviceType",
    "Ownership",
    "Entity",
    "EntityKind",
    "Facet",
    "Firmware",
    "Hardware",
    "MatchSuggestion",
    "Model",
    "NetworkInterfaces",
    "OperatingSystem",
    "PlatformRef",
    "RefKey",
    "Relationship",
    "Subunit",
    "SubunitKind",
    "Verdict",
    "is_gap",
    "is_json_native",
    "json_safe",
    "parse_datetime",
    "registered_types",
]
