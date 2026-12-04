"""Lossless, JSON-safe serialisation shared by every model.

Each model is a dataclass that subclasses :class:`Model` and sets two class variables:
``TYPE`` (the ``_type`` written into every payload) and ``VERSION`` (the ``_v``). The codec
works from type hints, so model fields must be spelled with ``Optional[...]`` rather than
``X | None`` to stay evaluable on Python 3.9.

Rules the codec enforces:

* ``to_dict`` output contains only JSON-native values: ``str``, ``int``, ``float``, ``bool``,
  ``None``, ``list`` and ``dict`` with string keys. Datetimes and dates become ISO 8601
  strings, enums their string values, nested models dicts with their own ``_type``/``_v``.
* ``from_dict(x.to_dict()) == x`` for every model.
* ``from_dict`` rejects a payload of another type, a newer schema version, or keys the
  model doesn't declare, with :class:`~mspcrosswalk.exceptions.ValidationError`. An older
  version goes through :meth:`Model.upgrade` (which raises until a model needs one).
* Fields typed ``Any`` (the raw tail, ref attributes, manual values) must already be
  JSON-native. :func:`json_safe` converts arbitrary client data into that shape.
"""

from __future__ import annotations

import dataclasses
import enum
import json
import typing
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any, ClassVar, TypeVar, Union

from mspcrosswalk.exceptions import ValidationError

M = TypeVar("M", bound="Model")

TYPE_KEY = "_type"
VERSION_KEY = "_v"

_REGISTRY: dict[str, type[Model]] = {}
_HINTS: dict[type, dict[str, Any]] = {}
_NoneType = type(None)


def registered_types() -> dict[str, type[Model]]:
    """Every model class by its ``_type`` name."""
    return dict(_REGISTRY)


def _hints(cls: type) -> dict[str, Any]:
    if cls not in _HINTS:
        _HINTS[cls] = typing.get_type_hints(cls)
    return _HINTS[cls]


def _unwrap_optional(tp: Any) -> Any:
    if typing.get_origin(tp) is Union:
        args = [a for a in typing.get_args(tp) if a is not _NoneType]
        if len(args) == 1:
            return args[0]
    return tp


def _is_named_tuple(tp: Any) -> bool:
    return isinstance(tp, type) and issubclass(tp, tuple) and hasattr(tp, "_fields")


def is_json_native(value: Any) -> bool:
    """True if ``value`` survives ``json.loads(json.dumps(value))`` unchanged."""
    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, float):
        return value == value and value not in (float("inf"), float("-inf"))
    if isinstance(value, list):
        return all(is_json_native(v) for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and is_json_native(v) for k, v in value.items())
    return False


def json_safe(value: Any) -> Any:
    """Convert client data into JSON-native values, for the raw tail and attributes.

    Datetimes and dates become ISO strings, enums their values, dataclasses and mappings
    dicts (dropping keys that start with ``_``, which clients use for private state such
    as a client reference), tuples and sets lists, and anything else unknown its ``str()``.
    This is deliberately one-way: it runs when data enters a model, so the model's own
    round trip stays lossless.
    """
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if is_json_native(value) else str(value)
    if isinstance(value, enum.Enum):
        return json_safe(value.value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Model):
        return value.to_dict()
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            f.name: json_safe(getattr(value, f.name))
            for f in dataclasses.fields(value)
            if not f.name.startswith("_")
        }
    if isinstance(value, Mapping):
        return {str(k): json_safe(v) for k, v in value.items() if not str(k).startswith("_")}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = [json_safe(v) for v in value]
        if isinstance(value, (set, frozenset)):
            items.sort(key=lambda v: json.dumps(v, sort_keys=True))
        return items
    return str(value)


def parse_datetime(value: Any) -> datetime:
    """Parse an ISO 8601 string (``Z`` suffix allowed) into a datetime."""
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        raise ValidationError(f"Expected an ISO 8601 datetime string, got {value!r}")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValidationError(f"Not an ISO 8601 datetime: {value!r}") from exc


def _parse_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise ValidationError(f"Expected an ISO 8601 date string, got {value!r}")
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError as exc:
        raise ValidationError(f"Not an ISO 8601 date: {value!r}") from exc


def _encode(value: Any, tp: Any, where: str) -> Any:
    if value is None:
        return None
    tp = _unwrap_optional(tp)
    if tp is Any:
        if not is_json_native(value):
            raise ValidationError(
                f"{where} holds a value that is not JSON-native ({type(value).__name__}); "
                "pass it through mspcrosswalk.json_safe() first"
            )
        return value
    if isinstance(value, Model):
        return value.to_dict()
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if _is_named_tuple(type(value)):
        return [_encode(v, Any, where) for v in value]
    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if origin is list and isinstance(value, list):
        return [_encode(v, args[0] if args else Any, where) for v in value]
    if origin is dict and isinstance(value, dict):
        sub = args[1] if len(args) == 2 else Any
        return {str(k): _encode(v, sub, where) for k, v in value.items()}
    if not is_json_native(value):
        raise ValidationError(
            f"{where} holds a value that is not JSON-native ({type(value).__name__}); "
            "pass it through mspcrosswalk.json_safe() first"
        )
    return value


def _decode(value: Any, tp: Any, where: str) -> Any:
    if value is None:
        return None
    tp = _unwrap_optional(tp)
    if tp is Any:
        return value
    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if origin is list:
        if not isinstance(value, list):
            raise ValidationError(f"{where}: expected a list, got {type(value).__name__}")
        return [_decode(v, args[0] if args else Any, where) for v in value]
    if origin is dict:
        if not isinstance(value, dict):
            raise ValidationError(f"{where}: expected an object, got {type(value).__name__}")
        sub = args[1] if len(args) == 2 else Any
        return {k: _decode(v, sub, where) for k, v in value.items()}
    if not isinstance(tp, type):
        return value
    if issubclass(tp, Model):
        if isinstance(value, tp):
            return value
        if not isinstance(value, Mapping):
            raise ValidationError(f"{where}: expected an object, got {type(value).__name__}")
        return tp.from_dict(value)
    if _is_named_tuple(tp):
        if not isinstance(value, (list, tuple)):
            raise ValidationError(f"{where}: expected a list, got {type(value).__name__}")
        return tp(*value)
    if issubclass(tp, enum.Enum):
        try:
            return tp(value)
        except ValueError as exc:
            raise ValidationError(f"{where}: {value!r} is not a valid {tp.__name__}") from exc
    if tp is datetime:
        return parse_datetime(value)
    if tp is date:
        return _parse_date(value)
    if tp is float and isinstance(value, int) and not isinstance(value, bool):
        return float(value)
    return value


def _is_dataclass_type(cls: type) -> bool:
    return dataclasses.is_dataclass(cls)


class Model:
    """Base for every serialisable model. Subclasses are dataclasses.

    Set ``TYPE`` and ``VERSION`` on each concrete subclass. Subclasses register themselves
    so :meth:`Model.from_dict` on the base class can dispatch on ``_type``.
    """

    TYPE: ClassVar[str] = ""
    VERSION: ClassVar[int] = 1

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        name = cls.__dict__.get("TYPE")
        if name:
            existing = _REGISTRY.get(name)
            if existing is not None and existing.__qualname__ != cls.__qualname__:
                raise TypeError(f"Model type {name!r} is already registered by {existing}")
            _REGISTRY[name] = cls

    # -- serialisation -----------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """JSON-native dict with ``_type`` and ``_v`` keys."""
        cls = type(self)
        hints = _hints(cls)
        out: dict[str, Any] = {TYPE_KEY: cls.TYPE, VERSION_KEY: cls.VERSION}
        for f in dataclasses.fields(self):  # type: ignore[arg-type]
            out[f.name] = _encode(
                getattr(self, f.name), hints.get(f.name, Any), f"{cls.__name__}.{f.name}"
            )
        return out

    def to_json(self, **kwargs: Any) -> str:
        """``json.dumps(self.to_dict(), **kwargs)``."""
        return json.dumps(self.to_dict(), **kwargs)

    @classmethod
    def from_dict(cls: type[M], data: Mapping[str, Any]) -> M:
        """Rebuild a model from :meth:`to_dict` output.

        Called on :class:`Model` itself (or any base), dispatches on ``_type``.
        """
        if not isinstance(data, Mapping):
            raise ValidationError(f"Expected a mapping, got {type(data).__name__}")
        target: type[Model] = cls
        type_name = data.get(TYPE_KEY)
        if type_name is not None and type_name != cls.TYPE:
            found = _REGISTRY.get(str(type_name))
            if found is None or not issubclass(found, cls):
                raise ValidationError(
                    f"Payload has _type {type_name!r}; expected {cls.TYPE or cls.__name__!r}"
                )
            target = found
        if not target.TYPE or not _is_dataclass_type(target):
            raise ValidationError(f"Cannot build abstract model {target.__name__} without _type")
        payload = dict(data)
        version = payload.pop(VERSION_KEY, target.VERSION)
        payload.pop(TYPE_KEY, None)
        if not isinstance(version, int) or isinstance(version, bool):
            raise ValidationError(f"{target.__name__}: _v must be an integer, got {version!r}")
        if version > target.VERSION:
            raise ValidationError(
                f"{target.__name__} payload is schema version {version}, newer than this "
                f"library's version {target.VERSION}; upgrade mspcrosswalk to read it"
            )
        if version < target.VERSION:
            payload = target.upgrade(payload, version)
        hints = _hints(target)
        fields = {f.name: f for f in dataclasses.fields(target) if f.init}  # type: ignore[arg-type]
        unknown = sorted(set(payload) - set(fields))
        if unknown:
            raise ValidationError(f"{target.__name__} has no field(s) {', '.join(unknown)}")
        kwargs = {
            name: _decode(value, hints.get(name, Any), f"{target.__name__}.{name}")
            for name, value in payload.items()
        }
        return typing.cast(M, target(**kwargs))

    @classmethod
    def from_json(cls: type[M], text: str) -> M:
        """``cls.from_dict(json.loads(text))``."""
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValidationError(f"Not valid JSON: {exc}") from exc
        return cls.from_dict(data)

    @classmethod
    def upgrade(cls, data: dict[str, Any], from_version: int) -> dict[str, Any]:
        """Migrate an older payload (without ``_type``/``_v``) to the current version.

        Override when ``VERSION`` is bumped. The default refuses, with a clear error.
        """
        raise ValidationError(
            f"{cls.__name__} payload is schema version {from_version}; this library reads "
            f"version {cls.VERSION} and has no migration from {from_version}"
        )


__all__ = [
    "Model",
    "is_json_native",
    "json_safe",
    "parse_datetime",
    "registered_types",
]
