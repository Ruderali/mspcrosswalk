"""Map ``threatlockerpy`` models to archetypes. Needs ``mspcrosswalk[threatlocker]``.

==================  ================  ===============================
threatlockerpy      Archetype         Ref attributes
==================  ================  ===============================
``Organization``    :class:`Company`
``Computer``        :class:`Device`   ``company_id`` (organization ID)
==================  ================  ===============================

A ThreatLocker *organization* is a company, never a tenant. ThreatLocker often omits
serials, so computers usually match other platforms on hostname plus company, as a
suggestion for a human to confirm.
"""

from __future__ import annotations

try:
    from threatlockerpy.models import Computer, Organization
except ImportError as exc:  # pragma: no cover - depends on the extra
    raise ImportError(
        "mspcrosswalk.mappers.threatlocker needs threatlockerpy: "
        "pip install 'mspcrosswalk[threatlocker]'"
    ) from exc

from mspcrosswalk.mappers._common import attrs, facet, native_id, text, to_datetime, with_raw
from mspcrosswalk.models.archetypes import Company, Device
from mspcrosswalk.models.entity import PlatformRef
from mspcrosswalk.models.facets import Agent

PLATFORM = "threatlocker"


def to_company(organization: Organization, platform: str = PLATFORM) -> Company:
    """A ThreatLocker organization as a :class:`Company`."""
    record = Company(name=text(organization.name))
    with_raw(record, platform, organization, ("organization_id", "name"))
    return record


def company_ref(organization: Organization, platform: str = PLATFORM) -> PlatformRef:
    """A company ref for ``Crosswalk.ingest``."""
    return PlatformRef(
        platform,
        str(organization.organization_id),
        text(organization.name),
        record=to_company(organization, platform),
    )


def to_device(computer: Computer, platform: str = PLATFORM) -> Device:
    """A ThreatLocker computer as a :class:`Device`."""
    record = Device(
        hostname=text(computer.computer_name),
        last_seen=to_datetime(computer.last_checkin),
        agent=facet(Agent, agent_version=text(computer.threatlocker_version)),
    )
    mapped = ("computer_id", "computer_name", "last_checkin", "threatlocker_version")
    with_raw(record, platform, computer, mapped)
    return record


def device_ref(computer: Computer, platform: str = PLATFORM) -> PlatformRef:
    """A device ref; ``attributes["company_id"]`` is the organization ID."""
    return PlatformRef(
        platform,
        str(computer.computer_id),
        text(computer.computer_name),
        record=to_device(computer, platform),
        attributes=attrs(company_id=native_id(computer.organization_id)),
    )


__all__ = ["PLATFORM", "company_ref", "device_ref", "to_company", "to_device"]
