"""Map ``avepointpy`` models to archetypes. Needs ``mspcrosswalk[avepoint]``.

==================  ================  ==========================
avepointpy          Archetype         Ref attributes
==================  ================  ==========================
``Customer``        :class:`Company`  ``tenant_ids``
==================  ================  ==========================

An AvePoint customer can hold several Microsoft 365 tenants. Tenants aren't an archetype
yet, so their IDs travel in ``attributes["tenant_ids"]`` and the raw tail.
"""

from __future__ import annotations

try:
    from avepointpy.models import Customer
except ImportError as exc:  # pragma: no cover - depends on the extra
    raise ImportError(
        "mspcrosswalk.mappers.avepoint needs avepointpy: pip install 'mspcrosswalk[avepoint]'"
    ) from exc

from mspcrosswalk.mappers._common import attrs, facet, text, with_raw
from mspcrosswalk.models.archetypes import Company
from mspcrosswalk.models.entity import PlatformRef
from mspcrosswalk.models.facets import Address

PLATFORM = "avepoint"


def to_company(customer: Customer, platform: str = PLATFORM) -> Company:
    """An AvePoint customer as a :class:`Company`."""
    record = Company(
        name=text(customer.organization),
        address=facet(Address, country=text(customer.country_or_region)),
    )
    with_raw(record, platform, customer, ("id", "organization", "country_or_region"))
    return record


def company_ref(customer: Customer, platform: str = PLATFORM) -> PlatformRef:
    """A company ref for ``Crosswalk.ingest``."""
    return PlatformRef(
        platform,
        str(customer.id),
        text(customer.organization),
        record=to_company(customer, platform),
        attributes=attrs(tenant_ids=[t.id for t in customer.tenants]),
    )


__all__ = ["PLATFORM", "company_ref", "to_company"]
