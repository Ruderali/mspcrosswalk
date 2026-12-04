"""Map ``npycentral`` models to archetypes. Needs ``pip install mspcrosswalk[ncentral]``.

=====================  ================  =============================================
npycentral model       Archetype         Ref attributes
=====================  ================  =============================================
``Customer``           :class:`Company`  ``external_id``, ``external_id2``
``Site``               :class:`Subunit`  ``company_id`` (the customer ID)
``Device``             :class:`Device`   ``company_id``, ``subunit_id`` (site ID)
=====================  ================  =============================================

N-central's ``externalId`` fields often hold a PSA company ID: pair them with an
:class:`~mspcrosswalk.ExactIdMatcher` (``ExactIdMatcher("external_id",
candidate_platform="psa")``) to link on it.

Devices map the fields of the device list call. If the device's assets were loaded
(``device.load_assets()``, one API call per device), serial, hardware (including warranty
expiry), OS and network fields are filled from them too; the mapper never loads them itself.
"""

from __future__ import annotations

import re
from typing import Any, Optional

try:
    from npycentral.models import Customer, Site
    from npycentral.models import Device as NcDevice
except ImportError as exc:  # pragma: no cover - depends on the extra
    raise ImportError(
        "mspcrosswalk.mappers.ncentral needs npycentral: pip install 'mspcrosswalk[ncentral]'"
    ) from exc

from mspcrosswalk.mappers._common import (
    attrs,
    facet,
    macs,
    native_id,
    text,
    texts,
    to_date,
    to_datetime,
    to_int,
    with_raw,
)
from mspcrosswalk.models.archetypes import Company, Device, DeviceType, Subunit
from mspcrosswalk.models.entity import PlatformRef
from mspcrosswalk.models.facets import (
    Address,
    Agent,
    Hardware,
    NetworkInterfaces,
    OperatingSystem,
)

PLATFORM = "ncentral"

_ADDRESS_FIELDS = ("street1", "street2", "city", "stateProv", "postalCode", "country")

# Checked in order against the lower-cased deviceClass / deviceClassLabel, as whole words.
_DEVICE_CLASSES: tuple[tuple[str, DeviceType], ...] = (
    (r"virtual", DeviceType.VIRTUAL_MACHINE),
    (r"esxi?|hyper-v|hypervisor", DeviceType.HYPERVISOR_HOST),
    (r"servers?", DeviceType.SERVER),
    (r"laptops?|notebooks?", DeviceType.LAPTOP),
    (r"desktops?", DeviceType.DESKTOP),
    (r"workstations?", DeviceType.WORKSTATION),
    (r"firewalls?", DeviceType.FIREWALL),
    (r"switch(es)?", DeviceType.SWITCH),
    (r"routers?", DeviceType.ROUTER),
    (r"wireless|access points?|wap", DeviceType.WIRELESS_AP),
    (r"ups|power", DeviceType.UPS),
    (r"printers?", DeviceType.PRINTER),
    (r"mobile|phones?|tablets?", DeviceType.MOBILE),
    (r"nas|san|storage", DeviceType.STORAGE),
    (r"network", DeviceType.NETWORK),
    (r"other", DeviceType.OTHER),
)
_DEVICE_CLASS_RES = tuple((re.compile(r"\b(?:" + p + r")\b"), kind) for p, kind in _DEVICE_CLASSES)


def device_type(device_class: Optional[str]) -> Optional[DeviceType]:
    """Map an N-central device class name to a :class:`DeviceType` (None if unknown).

    "Switch/Router" maps to ``switch``: the first match in a fixed order wins.
    """
    lowered = (device_class or "").lower()
    for pattern, kind in _DEVICE_CLASS_RES:
        if pattern.search(lowered):
            return kind
    return None


def _address(obj: Any) -> Optional[Address]:
    result: Optional[Address] = facet(
        Address,
        street1=text(obj.street1),
        street2=text(obj.street2),
        city=text(obj.city),
        region=text(obj.stateProv),
        postal_code=text(obj.postalCode),
        country=text(obj.country),
    )
    return result


def to_company(customer: Customer, platform: str = PLATFORM) -> Company:
    """An N-central customer as a :class:`Company`."""
    company = Company(
        name=text(customer.customerName),
        phone=text(customer.phone),
        address=_address(customer),
    )
    mapped = ("customerId", "customerName", "phone", *_ADDRESS_FIELDS)
    with_raw(company, platform, customer, mapped)
    return company


def company_ref(customer: Customer, platform: str = PLATFORM) -> PlatformRef:
    """A company ref for ``Crosswalk.ingest``."""
    return PlatformRef(
        platform,
        str(customer.customerId),
        text(customer.customerName),
        record=to_company(customer, platform),
        attributes=attrs(
            external_id=text(customer.externalId),
            external_id2=text(customer.externalId2),
        ),
    )


def to_subunit(site: Site, platform: str = PLATFORM) -> Subunit:
    """An N-central site as a :class:`Subunit`. ``kind`` is left for the MSP to set."""
    subunit = Subunit(name=text(site.siteName))
    with_raw(subunit, platform, site, ("siteId", "siteName"))
    return subunit


def subunit_ref(site: Site, platform: str = PLATFORM) -> PlatformRef:
    """A subunit ref; ``attributes["company_id"]`` is the site's customer ID."""
    return PlatformRef(
        platform,
        str(site.siteId),
        text(site.siteName),
        record=to_subunit(site, platform),
        attributes=attrs(
            company_id=native_id(site.parentId),
            external_id=text(site.externalId),
            external_id2=text(site.externalId2),
        ),
    )


def _assets(device: NcDevice, record: Device) -> None:
    assets = getattr(device, "assets", None)
    data = getattr(assets, "data", None)
    if data is None:
        return
    system = getattr(data, "computersystem", None)
    adapters = list(getattr(data, "networkadapter", None) or [])
    processor = getattr(data, "processor", None)
    os_info = getattr(data, "os", None)
    detailed = getattr(getattr(data, "_extra", None), "device", None)
    warranty = to_date(text(getattr(detailed, "warrantyexpirydate", None)))
    if system is not None:
        record.serial = text(getattr(system, "serialnumber", None))
    record.hardware = facet(
        Hardware,
        manufacturer=text(getattr(system, "manufacturer", None)),
        model=text(getattr(system, "model", None)),
        cpu=text(getattr(processor, "name", None)),
        ram_bytes=to_int(getattr(system, "totalphysicalmemory", None)),
        warranty_expiry=warranty,
    )
    ips = texts(getattr(a, "ipaddress", None) for a in adapters)
    found_macs = macs(getattr(a, "macaddress", None) for a in adapters)
    record.network = facet(NetworkInterfaces, ip_addresses=ips, mac_addresses=found_macs)
    if os_info is not None:
        record.os = record.os or OperatingSystem()
        record.os.name = record.os.name or text(getattr(os_info, "reportedos", None))
        record.os.version = text(getattr(os_info, "version", None))
        record.os.architecture = text(getattr(os_info, "osarchitecture", None))


def to_device(device: NcDevice, platform: str = PLATFORM) -> Device:
    """An N-central device as a :class:`Device`."""
    last_seen = to_datetime(device.last_checkin_datetime)
    record = Device(
        hostname=text(device.discoveredName) or text(device.longName),
        device_type=device_type(device.deviceClass) or device_type(device.deviceClassLabel),
        description=text(device.description),
        last_seen=last_seen,
        os=facet(OperatingSystem, name=text(device.supportedOsLabel)),
        agent=facet(Agent, last_user=text(device.lastLoggedInUser)),
    )
    _assets(device, record)
    mapped = (
        "deviceId",
        "discoveredName",
        "description",
        "lastApplianceCheckinTime",
        "supportedOsLabel",
        "lastLoggedInUser",
        "timezone",
        "assets",
    )
    with_raw(record, platform, device, mapped)
    return record


def device_ref(device: NcDevice, platform: str = PLATFORM) -> PlatformRef:
    """A device ref; ``company_id`` is the customer ID and ``subunit_id`` the site ID."""
    return PlatformRef(
        platform,
        str(device.deviceId),
        text(device.longName) or text(device.discoveredName),
        record=to_device(device, platform),
        attributes=attrs(
            company_id=native_id(device.customerId),
            subunit_id=native_id(device.siteId),
        ),
    )


__all__ = [
    "PLATFORM",
    "company_ref",
    "device_ref",
    "device_type",
    "subunit_ref",
    "to_company",
    "to_device",
    "to_subunit",
]
