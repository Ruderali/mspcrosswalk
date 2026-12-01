"""Adapter protocol: how platform clients feed refs into a crosswalk.

``mspcrosswalk`` depends on no platform client. Anything with a ``platform`` name and
``list_companies()`` / ``list_devices()`` methods that yield :class:`PlatformRef` works.
For clients that return their own models or dicts, wrap them in :class:`RecordAdapter`.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from typing import (
    Any,
    Callable,
    Optional,
    Protocol,
    Union,
    runtime_checkable,
)

from mspcrosswalk.models.entity import EntityKind, PlatformRef

FieldSpec = Union[str, Callable[[Any], Any]]


@runtime_checkable
class PlatformAdapter(Protocol):
    """Structural type every adapter satisfies."""

    platform: str

    def list_companies(self) -> Iterable[PlatformRef]: ...

    def list_devices(self) -> Iterable[PlatformRef]: ...


def _get(record: Any, spec: FieldSpec) -> Any:
    if callable(spec):
        return spec(record)
    value = record
    for part in spec.split("."):
        if value is None:
            return None
        if isinstance(value, Mapping):
            value = value.get(part)
        else:
            value = getattr(value, part, None)
    return value


class RecordAdapter:
    """Turns any client's records (dicts, dataclasses, objects) into refs.

    ``companies`` / ``devices`` are zero-argument callables returning iterables of
    records. ``*_fields`` map ref fields to a dotted attribute path or a callable::

        adapter = RecordAdapter(
            "psa",
            companies=lambda: psa.companies.list(active=True),
            company_fields={"native_id": "id", "name": "companyName",
                            "domain": "webAddress"},
        )

    Keys other than ``native_id`` and ``name`` become ``attributes``.
    """

    def __init__(
        self,
        platform: str,
        companies: Optional[Callable[[], Iterable[Any]]] = None,
        devices: Optional[Callable[[], Iterable[Any]]] = None,
        company_fields: Optional[Mapping[str, FieldSpec]] = None,
        device_fields: Optional[Mapping[str, FieldSpec]] = None,
    ) -> None:
        self.platform = platform
        self._companies = companies
        self._devices = devices
        self.company_fields = dict(company_fields or {"native_id": "id", "name": "name"})
        self.device_fields = dict(
            device_fields or {"native_id": "id", "name": "hostname", "company_id": "company_id"}
        )

    def _convert(
        self, records: Iterable[Any], fields: Mapping[str, FieldSpec], kind: EntityKind
    ) -> Iterator[PlatformRef]:
        for record in records:
            attrs = {k: _get(record, spec) for k, spec in fields.items()}
            native_id = attrs.pop("native_id", None)
            if native_id is None:
                continue
            name = attrs.pop("name", None)
            yield PlatformRef(
                platform=self.platform,
                native_id=str(native_id),
                name=name,
                kind=kind,
                attributes={k: v for k, v in attrs.items() if v is not None},
            )

    def list_companies(self) -> Iterable[PlatformRef]:
        if self._companies is None:
            return []
        return list(self._convert(self._companies(), self.company_fields, EntityKind.COMPANY))

    def list_devices(self) -> Iterable[PlatformRef]:
        if self._devices is None:
            return []
        return list(self._convert(self._devices(), self.device_fields, EntityKind.DEVICE))


class StaticAdapter:
    """Adapter over fixed lists of refs: handy for CSV exports and tests."""

    def __init__(
        self,
        platform: str,
        companies: Sequence[PlatformRef] = (),
        devices: Sequence[PlatformRef] = (),
    ) -> None:
        self.platform = platform
        self._companies = list(companies)
        self._devices = list(devices)

    def list_companies(self) -> Iterable[PlatformRef]:
        return list(self._companies)

    def list_devices(self) -> Iterable[PlatformRef]:
        return list(self._devices)
