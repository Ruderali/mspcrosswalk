"""Matchers: propose links between a ref and candidate refs from other platforms.

Deterministic matchers emit suggestions with ``auto_apply=True``:

* companies: :class:`ExactIdMatcher`, :class:`NameMatcher` (normalised name),
  :class:`DomainMatcher`;
* devices: :class:`SerialMatcher` and :class:`MacMatcher` (exact, after normalising).

:class:`FuzzyMatcher` (companies and subunits) and :class:`HostnameMatcher` (devices) only
ever suggest: hostnames like ``RECEPTION`` or ``DESKTOP-1A2B3C`` repeat across clients.

Each matcher declares the entity ``kinds`` it applies to, so a company-name normaliser
never touches a hostname. Matchers are stateless about human decisions: the
:class:`~mspcrosswalk.Crosswalk` drops suggestions a stored rejection rules out before
anyone sees them.
"""

from __future__ import annotations

import abc
import difflib
import re
import unicodedata
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, ClassVar, Optional

from mspcrosswalk.models.entity import EntityKind, PlatformRef
from mspcrosswalk.models.match import MatchSuggestion

if TYPE_CHECKING:
    from mspcrosswalk.stores.base import MappingStore

# Legal-form and filler words removed by normalise_name(). Multi-word forms first.
_SUFFIXES = (
    "proprietary limited",
    "pty ltd",
    "pty limited",
    "pvt ltd",
    "private limited",
    "co ltd",
    "limited",
    "ltd",
    "pty",
    "incorporated",
    "inc",
    "llc",
    "llp",
    "plc",
    "gmbh",
    "corporation",
    "corp",
    "company",
    "co",
)
_SUFFIX_RE = re.compile(r"(?:\s+(?:" + "|".join(re.escape(s) for s in _SUFFIXES) + r"))+$")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")

# Serials that firmware ships unset; matching on them would link unrelated machines.
_PLACEHOLDER_SERIALS = frozenset(
    {
        "",
        "0",
        "00000000",
        "0000000000",
        "123456789",
        "1234567890",
        "DEFAULTSTRING",
        "NONE",
        "NA",
        "N/A",
        "NULL",
        "SYSTEMSERIALNUMBER",
        "TOBEFILLEDBYO.E.M.",
        "TOBEFILLEDBYOEM",
        "CHASSISSERIALNUMBER",
        "INVALID",
        "UNKNOWN",
        "NOTAPPLICABLE",
        "NOTSPECIFIED",
        "OEM",
    }
)


def normalise_name(name: Optional[str]) -> str:
    """Normalise a company name for comparison.

    Lowercases, strips accents and punctuation, turns ``&`` into ``and``, drops a leading
    "the" and trailing legal forms (Pty Ltd, Limited, Inc, LLC, ...). Never use it on
    hostnames: it turns ``ACME-CO`` into ``acme``. Use :func:`normalise_hostname`.

    >>> normalise_name("The Acme Widget Co. Pty. Ltd.")
    'acme widget'
    """
    if not name:
        return ""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    text = text.lower().replace("&", " and ").replace("+", " and ")
    text = _NON_ALNUM.sub(" ", text).strip()
    text = re.sub(r"^the\s+", "", text)
    text = _SUFFIX_RE.sub("", text).strip()
    return re.sub(r"\s+", " ", text)


def normalise_hostname(name: Optional[str]) -> str:
    """Normalise a hostname: lowercase, trimmed, DNS suffix dropped. Hyphens are kept.

    >>> normalise_hostname(" ACME-CO-PC01.corp.example ")
    'acme-co-pc01'
    """
    if not name:
        return ""
    text = str(name).strip().lower()
    if re.fullmatch(r"[0-9.]+", text):  # an IPv4 address, not a hostname
        return text
    return text.split(".", 1)[0].strip()


def normalise_serial(serial: Optional[str]) -> str:
    """Uppercase, whitespace removed; firmware placeholders become ``""``.

    >>> normalise_serial(" 5cg 123 ")
    '5CG123'
    >>> normalise_serial("To be filled by O.E.M.")
    ''
    """
    if serial is None:
        return ""
    text = re.sub(r"\s+", "", str(serial)).upper()
    return "" if text in _PLACEHOLDER_SERIALS else text


def normalise_mac(mac: Optional[str]) -> str:
    """``AA-BB-CC-DD-EE-FF`` / ``aabb.ccdd.eeff`` → ``aa:bb:cc:dd:ee:ff``; invalid → ``""``.

    All-zero and broadcast addresses become ``""``.
    """
    if not mac:
        return ""
    digits = re.sub(r"[^0-9a-f]", "", str(mac).lower())
    if len(digits) != 12 or digits in ("000000000000", "ffffffffffff"):
        return ""
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


def normalise_domain(value: Optional[str]) -> str:
    """Reduce an email address, URL or domain to a bare lowercase domain."""
    if not value:
        return ""
    text = str(value).strip().lower()
    if "@" in text:
        text = text.rsplit("@", 1)[1]
    text = re.sub(r"^[a-z][a-z0-9+.-]*://", "", text)
    text = text.split("/", 1)[0].split(":", 1)[0]
    if text.startswith("www."):
        text = text[4:]
    return text.strip(".")


def _record_value(ref: PlatformRef, path: str) -> Any:
    if ref.record is None:
        return None
    try:
        return ref.record.get_field(path)
    except Exception:  # noqa: BLE001 - path not on this archetype
        return None


def ref_value(ref: PlatformRef, name: str) -> Any:
    """``ref.attributes[name]``, else the record's field at dotted path ``name``."""
    value = ref.attributes.get(name)
    return value if value is not None else _record_value(ref, name)


def ref_domains(ref: PlatformRef) -> set[str]:
    """Domains from the record (primary domain, domains, website) and attributes."""
    found: set[str] = set()
    values: list[Any] = []
    for key in ("primary_domain", "domains", "website"):
        values.append(_record_value(ref, key))
    for key in ("domain", "domains", "website", "url", "email", "primary_domain"):
        values.append(ref.attributes.get(key))
    for value in values:
        for v in value if isinstance(value, (list, tuple, set)) else [value]:
            d = normalise_domain(v)
            if d:
                found.add(d)
    return found


def ref_hostname(ref: PlatformRef) -> str:
    """Normalised hostname from the record, ``hostname`` attribute, or ref name."""
    return normalise_hostname(
        _record_value(ref, "hostname") or ref.attributes.get("hostname") or ref.name
    )


def ref_serial(ref: PlatformRef) -> str:
    """Normalised serial from the record or the ``serial`` / ``serial_number`` attribute."""
    return normalise_serial(
        _record_value(ref, "serial")
        or ref.attributes.get("serial")
        or ref.attributes.get("serial_number")
    )


def ref_macs(ref: PlatformRef) -> set[str]:
    """Normalised MACs from the record and ``mac_address(es)`` attributes."""
    values: list[Any] = [
        _record_value(ref, "network.mac_addresses"),
        ref.attributes.get("mac_addresses"),
        ref.attributes.get("mac_address"),
    ]
    out: set[str] = set()
    for value in values:
        for v in value if isinstance(value, (list, tuple, set)) else [value]:
            m = normalise_mac(v)
            if m:
                out.add(m)
    return out


class Matcher(abc.ABC):
    """Compares one ref to many candidates of the same kind on other platforms."""

    name: str = "matcher"
    auto_apply: bool = True
    kinds: ClassVar[Optional[frozenset[EntityKind]]] = None
    """Entity kinds this matcher applies to; None means every kind."""

    store: Optional[MappingStore] = None

    def bind(self, store: MappingStore) -> None:
        """Called by :class:`~mspcrosswalk.Crosswalk` so matchers can resolve IDs."""
        self.store = store

    def applies_to(self, kind: EntityKind) -> bool:
        return self.kinds is None or kind in self.kinds

    @abc.abstractmethod
    def score(self, ref: PlatformRef, candidate: PlatformRef) -> Optional[tuple[float, str]]:
        """Return ``(confidence, reason)`` if ``candidate`` matches ``ref``, else None."""

    def match(self, ref: PlatformRef, candidates: Iterable[PlatformRef]) -> list[MatchSuggestion]:
        """Score every candidate of the same kind on a different platform; best first."""
        if not self.applies_to(ref.entity_kind):
            return []
        out = []
        for cand in candidates:
            if cand.kind != ref.kind or cand.platform == ref.platform:
                continue
            result = self.score(ref, cand)
            if result is None:
                continue
            confidence, reason = result
            out.append(
                MatchSuggestion(
                    ref=ref,
                    candidate=cand,
                    matcher=self.name,
                    confidence=confidence,
                    auto_apply=self.auto_apply,
                    reason=reason,
                )
            )
        out.sort(key=lambda s: s.confidence, reverse=True)
        return out


_COMPANY = frozenset({EntityKind.COMPANY})
_DEVICE = frozenset({EntityKind.DEVICE})


class ExactIdMatcher(Matcher):
    """Matches when one platform stores another platform's ID.

    ``ExactIdMatcher(ref_attr="psa_company_id", candidate_platform="psa")`` links an RMM
    company whose ``attributes["psa_company_id"]`` equals a PSA company's ``native_id``.
    With ``candidate_attr`` set, compares two values instead. Values are read from
    ``attributes`` first, then from the record by dotted path. Applies to every kind
    unless ``kinds`` is given.
    """

    name = "exact_id"

    def __init__(
        self,
        ref_attr: str,
        candidate_attr: Optional[str] = None,
        candidate_platform: Optional[str] = None,
        case_sensitive: bool = False,
        kinds: Optional[Iterable[EntityKind]] = None,
    ) -> None:
        self.ref_attr = ref_attr
        self.candidate_attr = candidate_attr
        self.candidate_platform = candidate_platform
        self.case_sensitive = case_sensitive
        self._kinds = frozenset(EntityKind.coerce(k) for k in kinds) if kinds else None

    def applies_to(self, kind: EntityKind) -> bool:
        return self._kinds is None or kind in self._kinds

    def _norm(self, value: Any) -> str:
        text = "" if value is None else str(value).strip()
        return text if self.case_sensitive else text.lower()

    def score(self, ref: PlatformRef, candidate: PlatformRef) -> Optional[tuple[float, str]]:
        if self.candidate_platform and candidate.platform != self.candidate_platform:
            return None
        mine = self._norm(ref_value(ref, self.ref_attr))
        if not mine:
            return None
        theirs = self._norm(
            ref_value(candidate, self.candidate_attr)
            if self.candidate_attr
            else candidate.native_id
        )
        if mine == theirs:
            return 1.0, f"{self.ref_attr} = {mine}"
        return None


class NameMatcher(Matcher):
    """Companies with equal names after :func:`normalise_name`."""

    name = "name"
    kinds = _COMPANY

    def score(self, ref: PlatformRef, candidate: PlatformRef) -> Optional[tuple[float, str]]:
        a, b = normalise_name(ref.name), normalise_name(candidate.name)
        if a and a == b:
            return 0.95, f"normalised name '{a}'"
        return None


class DomainMatcher(Matcher):
    """Companies sharing at least one domain (record domains, website, email, ...)."""

    name = "domain"
    kinds = _COMPANY

    def __init__(self, ignore: Iterable[str] = ()) -> None:
        # Shared webmail or the MSP's own domain would link everything to everything.
        self.ignore = {normalise_domain(d) for d in ignore} | {
            "gmail.com",
            "outlook.com",
            "hotmail.com",
            "yahoo.com",
            "icloud.com",
            "bigpond.com",
            "onmicrosoft.com",
        }

    def score(self, ref: PlatformRef, candidate: PlatformRef) -> Optional[tuple[float, str]]:
        shared = (ref_domains(ref) & ref_domains(candidate)) - self.ignore
        if shared:
            return 0.9, "shared domain " + ", ".join(sorted(shared))
        return None


class FuzzyMatcher(Matcher):
    """Similarity of normalised names, for companies and subunits. Suggest-only.

    Confidence is the larger of a character ratio and a token-overlap ratio, so
    "Smith & Jones Accounting" vs "Smith Jones Accountants" scores high, as does a
    word-order swap. Candidates below ``threshold`` are dropped.
    """

    name = "fuzzy"
    auto_apply = False
    kinds = frozenset({EntityKind.COMPANY, EntityKind.SUBUNIT})

    def __init__(self, threshold: float = 0.75) -> None:
        self.threshold = threshold

    @staticmethod
    def similarity(a: str, b: str) -> float:
        if not a or not b:
            return 0.0
        char = difflib.SequenceMatcher(None, a, b).ratio()
        ta, tb = set(a.split()), set(b.split())
        token = len(ta & tb) / max(len(ta | tb), 1)
        sorted_ratio = difflib.SequenceMatcher(
            None, " ".join(sorted(ta)), " ".join(sorted(tb))
        ).ratio()
        return max(char, token, sorted_ratio)

    def score(self, ref: PlatformRef, candidate: PlatformRef) -> Optional[tuple[float, str]]:
        a, b = normalise_name(ref.name), normalise_name(candidate.name)
        if a and a == b and ref.entity_kind is EntityKind.COMPANY:
            return None  # NameMatcher's job
        sim = 1.0 if a and a == b else self.similarity(a, b)
        if sim >= self.threshold:
            return round(sim, 3), f"'{a}' ~ '{b}'"
        return None


class SerialMatcher(Matcher):
    """Devices with the same serial after :func:`normalise_serial`.

    Known false link: cloned virtual machines can share a serial (and BIOS UUID). Unlink
    and :meth:`~mspcrosswalk.Crosswalk.reject` such pairs; the rejection is remembered.
    """

    name = "serial"
    kinds = _DEVICE

    def score(self, ref: PlatformRef, candidate: PlatformRef) -> Optional[tuple[float, str]]:
        a = ref_serial(ref)
        if a and a == ref_serial(candidate):
            return 1.0, f"serial {a}"
        return None


class MacMatcher(Matcher):
    """Devices sharing a MAC address after :func:`normalise_mac`."""

    name = "mac"
    kinds = _DEVICE

    def score(self, ref: PlatformRef, candidate: PlatformRef) -> Optional[tuple[float, str]]:
        shared = ref_macs(ref) & ref_macs(candidate)
        if shared:
            return 0.98, "shared MAC " + ", ".join(sorted(shared))
        return None


class HostnameMatcher(Matcher):
    """Devices with the same normalised hostname. Suggest-only, never applied automatically.

    When both refs say which company they belong to (a ``company_id`` attribute holding the
    platform's own company ID) and the crosswalk maps both to the same company, confidence
    is 0.8. Different companies: no suggestion. Unknown on either side: 0.5.
    """

    name = "hostname"
    auto_apply = False
    kinds = _DEVICE

    def _company(self, ref: PlatformRef) -> Optional[str]:
        native = ref.attributes.get("company_id")
        if native is None or self.store is None:
            return None
        owner = self.store.find(ref.platform, str(native), EntityKind.COMPANY)
        return owner.canonical_id if owner else None

    def score(self, ref: PlatformRef, candidate: PlatformRef) -> Optional[tuple[float, str]]:
        a = ref_hostname(ref)
        if not a or a != ref_hostname(candidate):
            return None
        mine, theirs = self._company(ref), self._company(candidate)
        if mine and theirs:
            if mine != theirs:
                return None
            return 0.8, f"hostname '{a}', same company"
        return 0.5, f"hostname '{a}', company unknown"


def default_company_matchers() -> list[Matcher]:
    """Name, domain and fuzzy matchers."""
    return [NameMatcher(), DomainMatcher(), FuzzyMatcher()]


def default_device_matchers() -> list[Matcher]:
    """Serial and MAC (automatic), hostname (suggestion only)."""
    return [SerialMatcher(), MacMatcher(), HostnameMatcher()]


def default_matchers() -> list[Matcher]:
    """Company and device defaults. Add ExactIdMatchers for your own cross-ID fields."""
    return default_company_matchers() + default_device_matchers()
