"""Map ``ConnectPyse-Manage`` models to archetypes. Needs ``mspcrosswalk[cwmanage]``.

======================  ================  ===============================
ConnectPyse model       Archetype         Ref attributes
======================  ================  ===============================
``Company``             :class:`Company`  ``identifier``
``Configuration``       :class:`Device`   ``company_id``
======================  ================  ===============================

``purchase_date`` takes ``purchaseDate``, or ``installationDate`` when there is none.

A ConnectWise Manage configuration is a *configuration item*: a documented asset record
that may describe a device, or a licence, a domain, anything. Map only the configuration
types that are devices, by your own rule::

    device_types = {"Workstation", "Server", "Firewall"}
    refs = [device_ref(c) for c in configs if c.type.get("name") in device_types]
"""

from __future__ import annotations

from typing import Any, Optional

try:
    from connectwise.models import Company as CwCompany
    from connectwise.models import Configuration
except ImportError as exc:  # pragma: no cover - depends on the extra
    raise ImportError(
        "mspcrosswalk.mappers.cwmanage needs ConnectPyse-Manage: "
        "pip install 'mspcrosswalk[cwmanage]'"
    ) from exc

from mspcrosswalk.mappers._common import (
    attrs,
    facet,
    id_of,
    macs,
    name_of,
    text,
    texts,
    to_date,
    with_raw,
)
from mspcrosswalk.models.archetypes import Company, Device
from mspcrosswalk.models.entity import PlatformRef
from mspcrosswalk.models.facets import (
    Address,
    Agent,
    Hardware,
    NetworkInterfaces,
    OperatingSystem,
)

PLATFORM = "cwmanage"


def _active(company: CwCompany) -> Optional[bool]:
    flag: Any = getattr(company, "deletedFlag", None)
    return None if flag is None else not bool(flag)


def to_company(company: CwCompany, platform: str = PLATFORM) -> Company:
    """A ConnectWise Manage company as a :class:`Company`.

    ``role`` is left empty: Manage company types are configured per MSP. Read them from
    the raw tail and set the role with your own rule.
    """
    record = Company(
        name=text(company.name),
        identifier=text(company.identifier),
        website=text(company.website),
        phone=text(company.phoneNumber),
        active=_active(company),
        address=facet(
            Address,
            street1=text(company.addressLine1),
            city=text(company.city),
            region=text(company.state),
            postal_code=text(company.zip),
            country=name_of(company.country),
        ),
    )
    mapped = (
        "id",
        "name",
        "identifier",
        "website",
        "phoneNumber",
        "deletedFlag",
        "addressLine1",
        "city",
        "state",
        "zip",
        "country",
    )
    with_raw(record, platform, company, mapped)
    return record


def company_ref(company: CwCompany, platform: str = PLATFORM) -> PlatformRef:
    """A company ref for ``Crosswalk.ingest``."""
    return PlatformRef(
        platform,
        str(company.id),
        text(company.name),
        record=to_company(company, platform),
        attributes=attrs(identifier=text(company.identifier), website=text(company.website)),
    )


def to_device(configuration: Configuration, platform: str = PLATFORM) -> Device:
    """A device-like configuration item as a :class:`Device`."""
    record = Device(
        hostname=text(configuration.name),
        serial=text(configuration.serialNumber),
        hardware=facet(
            Hardware,
            manufacturer=name_of(configuration.manufacturer),
            model=text(configuration.modelNumber),
            purchase_date=to_date(configuration.purchaseDate)
            or to_date(configuration.installationDate),
            warranty_expiry=to_date(configuration.warrantyExpirationDate),
        ),
        os=facet(OperatingSystem, name=text(configuration.osType)),
        network=facet(
            NetworkInterfaces,
            ip_addresses=texts([configuration.ipAddress]),
            mac_addresses=macs([configuration.macAddress]),
        ),
        agent=facet(Agent, last_user=text(configuration.lastLoginName)),
    )
    mapped = (
        "id",
        "name",
        "serialNumber",
        "manufacturer",
        "modelNumber",
        "purchaseDate",
        "warrantyExpirationDate",
        "osType",
        "ipAddress",
        "macAddress",
        "lastLoginName",
    )
    with_raw(record, platform, configuration, mapped)
    return record


def device_ref(configuration: Configuration, platform: str = PLATFORM) -> PlatformRef:
    """A device ref; ``attributes["company_id"]`` is the configuration's company ID."""
    return PlatformRef(
        platform,
        str(configuration.id),
        text(configuration.name),
        record=to_device(configuration, platform),
        attributes=attrs(company_id=id_of(configuration.company)),
    )


__all__ = ["PLATFORM", "company_ref", "device_ref", "to_company", "to_device"]
