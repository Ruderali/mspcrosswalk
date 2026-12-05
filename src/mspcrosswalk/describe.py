"""Describe one company, subunit or device as a JSON-safe dict.

Plain functions with explicit parameters, so they can be handed to anything that builds a
schema from a signature (an agent tool registry, an HTTP handler, a CLI) without wrappers
that hide arguments behind ``**kwargs``. Each returns the merged view under the usual
precedence rules, every used platform's own record, the field provenance, the conflicts and
the platforms the entity isn't linked on.

They read the identity table only; they never call a platform API.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Optional

from mspcrosswalk.models._serial import TYPE_KEY, VERSION_KEY
from mspcrosswalk.models.archetypes import META_FIELDS, Archetype
from mspcrosswalk.models.entity import EntityKind

__all__ = ["describe_company", "describe_device", "describe_subunit"]


def _data(record: Archetype) -> dict[str, Any]:
    """An archetype's data fields as JSON-native values, without bookkeeping."""
    out = record.to_dict()
    for key in (TYPE_KEY, VERSION_KEY, *META_FIELDS):
        out.pop(key, None)
    return out


def _describe(
    cw: Any,
    kind: EntityKind,
    platform: str,
    native_id: str,
    fill_order: Optional[Sequence[str]],
    include_raw: bool,
) -> dict[str, Any]:
    result = cw.get(kind, platform, str(native_id), fill_order=fill_order)
    out: dict[str, Any] = {
        "kind": kind.value,
        "entity_id": result.entity_id,
        "anchor": {"platform": platform, "native_id": str(native_id)},
        "merged": _data(result),
        "field_sources": dict(sorted(result.field_sources.items())),
        "sources": {name: _data(record) for name, record in result.sources.items()},
        "conflicts": [{"path": c.path, "kept": c.kept, "other": c.other} for c in result.conflicts],
        "unlinked_platforms": list(result.unlinked_platforms),
    }
    if include_raw:
        out["raw"] = result.raw
    return out


def describe_company(
    cw: Any,
    platform: str,
    native_id: str,
    fill_order: Optional[list[str]] = None,
    include_raw: bool = False,
) -> dict[str, Any]:
    """Describe a company across every platform it is linked on.

    Args:
        cw: The Crosswalk to read from.
        platform: The platform to anchor on, e.g. "ncentral". Its values win.
        native_id: That platform's ID for the company.
        fill_order: Platforms that fill gaps, in order. None uses the crosswalk's default;
            an empty list means the anchor alone.
        include_raw: Also return each platform's unmapped vendor fields.

    Returns:
        A JSON-safe dict: kind, entity_id, anchor, merged (the merged company),
        field_sources, sources (each platform's own record), conflicts and
        unlinked_platforms.

    Raises:
        NotFoundError: ``platform`` has no company with ``native_id`` in the identity table.
    """
    return _describe(cw, EntityKind.COMPANY, platform, native_id, fill_order, include_raw)


def describe_subunit(
    cw: Any,
    platform: str,
    native_id: str,
    fill_order: Optional[list[str]] = None,
    include_raw: bool = False,
) -> dict[str, Any]:
    """Describe a subunit (an N-central or Datto site, say) across every platform it is linked on.

    Args:
        cw: The Crosswalk to read from.
        platform: The platform to anchor on, e.g. "dattormm". Its values win.
        native_id: That platform's ID for the subunit.
        fill_order: Platforms that fill gaps, in order. None uses the crosswalk's default;
            an empty list means the anchor alone.
        include_raw: Also return each platform's unmapped vendor fields.

    Returns:
        A JSON-safe dict with the same keys as :func:`describe_company`; ``merged`` is the
        subunit, including its canonical ``company_id`` when known.

    Raises:
        NotFoundError: ``platform`` has no subunit with ``native_id`` in the identity table.
    """
    return _describe(cw, EntityKind.SUBUNIT, platform, native_id, fill_order, include_raw)


def describe_device(
    cw: Any,
    platform: str,
    native_id: str,
    fill_order: Optional[list[str]] = None,
    include_raw: bool = False,
) -> dict[str, Any]:
    """Describe a device across every platform it is linked on.

    Args:
        cw: The Crosswalk to read from.
        platform: The platform to anchor on, e.g. "ncentral". Its values win.
        native_id: That platform's ID for the device.
        fill_order: Platforms that fill gaps, in order. None uses the crosswalk's default;
            an empty list means the anchor alone.
        include_raw: Also return each platform's unmapped vendor fields.

    Returns:
        A JSON-safe dict with the same keys as :func:`describe_company`; ``merged`` is the
        device, with its facets (hardware, os, network, agent, firmware) as nested dicts.

    Raises:
        NotFoundError: ``platform`` has no device with ``native_id`` in the identity table.
    """
    return _describe(cw, EntityKind.DEVICE, platform, native_id, fill_order, include_raw)
