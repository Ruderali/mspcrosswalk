"""Map ``cloudradialpy`` models to archetypes. Needs ``mspcrosswalk[cloudradial]``.

==================  ================  ======================================
cloudradialpy       Archetype         Ref attributes
==================  ================  ======================================
``Company``         :class:`Company`  ``psa_id`` (``psaKey``), ``psa_identifier``
``Endpoint``        :class:`Device`   ``company_id``
==================  ================  ======================================

CloudRadial stores the PSA's company key: ``ExactIdMatcher("psa_id",
candidate_platform="autotask")`` (or your PSA's platform name) links on it exactly.
"""

from __future__ import annotations

try:
    from cloudradialpy.models import Company as CrCompany
    from cloudradialpy.models import Endpoint
except ImportError as exc:  # pragma: no cover - depends on the extra
    raise ImportError(
        "mspcrosswalk.mappers.cloudradial needs cloudradialpy: "
        "pip install 'mspcrosswalk[cloudradial]'"
    ) from exc

from mspcrosswalk.mappers._common import (
    attrs,
    facet,
    macs,
    native_id,
    text,
    texts,
    to_datetime,
    with_raw,
)
from mspcrosswalk.models.archetypes import Company, Device, DeviceType
from mspcrosswalk.models.entity import PlatformRef
from mspcrosswalk.models.facets import Agent, Hardware, NetworkInterfaces, OperatingSystem

PLATFORM = "cloudradial"


def to_company(company: CrCompany, platform: str = PLATFORM) -> Company:
    """A CloudRadial company as a :class:`Company` (CloudRadial companies are clients)."""
    record = Company(name=text(company.name))
    with_raw(record, platform, company, ("company_id", "name"))
    return record


def company_ref(company: CrCompany, platform: str = PLATFORM) -> PlatformRef:
    """A company ref for ``Crosswalk.ingest``."""
    return PlatformRef(
        platform,
        str(company.company_id),
        text(company.name),
        record=to_company(company, platform),
        attributes=attrs(
            psa_id=native_id(company.psa_key),
            psa_identifier=text(company.psa_identifier),
        ),
    )


def to_device(endpoint: Endpoint, platform: str = PLATFORM) -> Device:
    """A CloudRadial endpoint as a :class:`Device`."""
    kind = None
    if endpoint.is_virtual:
        kind = DeviceType.VIRTUAL_MACHINE
    elif endpoint.is_server is not None:
        kind = DeviceType.SERVER if endpoint.is_server else DeviceType.WORKSTATION
    record = Device(
        hostname=text(endpoint.machine_name) or text(endpoint.name),
        serial=text(endpoint.serial_number),
        device_type=kind,
        last_seen=to_datetime(endpoint.last_check_in),
        hardware=facet(
            Hardware,
            manufacturer=text(endpoint.manufacturer),
            model=text(endpoint.model),
            virtual=endpoint.is_virtual,
        ),
        os=facet(
            OperatingSystem,
            name=text(endpoint.os),
            version=text(endpoint.os_version),
            edition=text(endpoint.edition),
        ),
        network=facet(
            NetworkInterfaces,
            ip_addresses=texts([endpoint.internal_ip]),
            mac_addresses=macs([endpoint.mac_address]),
            external_ip=text(endpoint.external_ip),
        ),
        agent=facet(
            Agent,
            agent_version=text(endpoint.agent_version),
            last_user=text(endpoint.user_name),
        ),
    )
    mapped = (
        "company_endpoint_id",
        "company_id",
        "machine_name",
        "name",
        "serial_number",
        "is_server",
        "last_check_in",
        "manufacturer",
        "model",
        "is_virtual",
        "os",
        "os_version",
        "edition",
        "internal_ip",
        "mac_address",
        "external_ip",
        "agent_version",
        "user_name",
    )
    with_raw(record, platform, endpoint, mapped)
    return record


def device_ref(endpoint: Endpoint, platform: str = PLATFORM) -> PlatformRef:
    """A device ref; ``attributes["company_id"]`` is the CloudRadial company ID."""
    return PlatformRef(
        platform,
        str(endpoint.company_endpoint_id),
        text(endpoint.machine_name) or text(endpoint.name),
        record=to_device(endpoint, platform),
        attributes=attrs(company_id=native_id(endpoint.company_id)),
    )


__all__ = ["PLATFORM", "company_ref", "device_ref", "to_company", "to_device"]
