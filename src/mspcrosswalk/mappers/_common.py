"""Helpers shared by the mappers."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping
from datetime import date, datetime
from typing import Any, Optional

from mspcrosswalk.matchers import normalise_mac
from mspcrosswalk.models._serial import json_safe, parse_datetime
from mspcrosswalk.models.archetypes import Archetype
from mspcrosswalk.models.facets import Facet


def text(value: Any) -> Optional[str]:
    """Strip a value to text; empty strings and None become None."""
    if value is None:
        return None
    out = str(value).strip()
    return out or None


def native_id(value: Any) -> Optional[str]:
    """A platform ID as text, or None for missing / empty / zero-like placeholders."""
    out = text(value)
    return None if out in (None, "0", "-1") else out


def to_int(value: Any) -> Optional[int]:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def to_datetime(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    try:
        return parse_datetime(value)
    except Exception:  # noqa: BLE001 - unparseable client values stay in the raw tail
        return None


def to_date(value: Any) -> Optional[date]:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    parsed = to_datetime(value)
    if parsed is not None:
        return parsed.date()
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def macs(values: Iterable[Any]) -> Optional[list[str]]:
    """Normalised, de-duplicated MAC addresses in input order, or None."""
    out: list[str] = []
    for v in values:
        m = normalise_mac(v)
        if m and m not in out:
            out.append(m)
    return out or None


def texts(values: Iterable[Any]) -> Optional[list[str]]:
    out: list[str] = []
    for v in values:
        t = text(v)
        if t and t not in out:
            out.append(t)
    return out or None


def facet(cls: type[Facet], **values: Any) -> Any:
    """Build a facet, or return None if every value is empty."""
    if all(v is None or v == [] for v in values.values()):
        return None
    return cls(**values)


def unmapped(obj: Any, mapped: Iterable[str]) -> dict[str, Any]:
    """The client model's fields that a mapper didn't map, JSON-safe.

    Private fields (leading ``_``) are dropped. If the client kept the original API
    payload on a ``raw`` mapping, it is included under ``"payload"``.
    """
    skip = set(mapped)
    out: dict[str, Any] = {}
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        for f in dataclasses.fields(obj):
            if f.name in skip or f.name.startswith("_") or f.name == "raw":
                continue
            out[f.name] = json_safe(getattr(obj, f.name))
    payload = getattr(obj, "raw", None)
    if isinstance(payload, Mapping) and payload:
        out["payload"] = json_safe(payload)
    return out


def with_raw(record: Archetype, platform: str, obj: Any, mapped: Iterable[str]) -> Archetype:
    record.set_raw(platform, unmapped(obj, mapped))
    return record


def name_of(value: Any) -> Optional[str]:
    """``value["name"]`` for the ``{"id": .., "name": ..}`` references some APIs return."""
    if isinstance(value, Mapping):
        return text(value.get("name"))
    return text(value) if isinstance(value, str) else None


def id_of(value: Any) -> Optional[str]:
    """``value["id"]`` for ``{"id": .., "name": ..}`` references."""
    if isinstance(value, Mapping):
        return native_id(value.get("id"))
    return None


def attrs(**values: Any) -> dict[str, Any]:
    """Ref attributes with empty values dropped."""
    return {k: v for k, v in values.items() if v is not None and v != [] and v != ""}
