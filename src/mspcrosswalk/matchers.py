"""Matchers: propose links between a ref and candidate refs from other platforms.

Deterministic matchers (exact ID, normalised name, domain) emit suggestions with
``auto_apply=True``. :class:`FuzzyMatcher` never does: its output is for a human to confirm.
"""

from __future__ import annotations

import abc
import difflib
import re
import unicodedata
from collections.abc import Iterable
from typing import Any, Optional

from mspcrosswalk.models.entity import PlatformRef
from mspcrosswalk.models.match import MatchSuggestion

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


def normalise_name(name: Optional[str]) -> str:
    """Normalise a company name for comparison.

    Lowercases, strips accents and punctuation, turns ``&`` into ``and``, drops a leading
    "the" and trailing legal forms (Pty Ltd, Limited, Inc, LLC, ...).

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


def ref_domains(ref: PlatformRef) -> set[str]:
    """Domains found in a ref's ``domain``, ``domains``, ``website`` or ``email`` attributes."""
    found: set[str] = set()
    for key in ("domain", "domains", "website", "url", "email", "primary_domain"):
        value: Any = ref.attributes.get(key)
        values = value if isinstance(value, (list, tuple, set)) else [value]
        for v in values:
            d = normalise_domain(v)
            if d:
                found.add(d)
    return found


class Matcher(abc.ABC):
    """Compares one ref to many candidates."""

    name: str = "matcher"
    auto_apply: bool = True

    @abc.abstractmethod
    def score(self, ref: PlatformRef, candidate: PlatformRef) -> Optional[tuple[float, str]]:
        """Return ``(confidence, reason)`` if ``candidate`` matches ``ref``, else None."""

    def match(self, ref: PlatformRef, candidates: Iterable[PlatformRef]) -> list[MatchSuggestion]:
        """Score every candidate of the same kind on a different platform; best first."""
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


class ExactIdMatcher(Matcher):
    """Matches when one platform stores another platform's ID.

    ``ExactIdMatcher(ref_attr="psa_company_id", candidate_platform="psa")`` links an RMM
    site whose ``attributes["psa_company_id"]`` equals a PSA company's ``native_id``.
    With ``candidate_attr`` set, compares two attributes instead (e.g. serial numbers).
    """

    name = "exact_id"

    def __init__(
        self,
        ref_attr: str,
        candidate_attr: Optional[str] = None,
        candidate_platform: Optional[str] = None,
        case_sensitive: bool = False,
    ) -> None:
        self.ref_attr = ref_attr
        self.candidate_attr = candidate_attr
        self.candidate_platform = candidate_platform
        self.case_sensitive = case_sensitive

    def _norm(self, value: Any) -> str:
        text = "" if value is None else str(value).strip()
        return text if self.case_sensitive else text.lower()

    def score(self, ref: PlatformRef, candidate: PlatformRef) -> Optional[tuple[float, str]]:
        if self.candidate_platform and candidate.platform != self.candidate_platform:
            return None
        mine = self._norm(ref.attributes.get(self.ref_attr))
        if not mine:
            return None
        theirs = self._norm(
            candidate.attributes.get(self.candidate_attr)
            if self.candidate_attr
            else candidate.native_id
        )
        if mine == theirs:
            return 1.0, f"{self.ref_attr} = {mine}"
        return None


class NameMatcher(Matcher):
    """Equal names after :func:`normalise_name`."""

    name = "name"

    def score(self, ref: PlatformRef, candidate: PlatformRef) -> Optional[tuple[float, str]]:
        a, b = normalise_name(ref.name), normalise_name(candidate.name)
        if a and a == b:
            return 0.95, f"normalised name '{a}'"
        return None


class DomainMatcher(Matcher):
    """At least one shared domain (from domain/domains/website/email attributes)."""

    name = "domain"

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
    """Similarity of normalised names. Suggest-only: ``auto_apply`` is always False.

    Confidence is the larger of a character ratio and a token-overlap ratio, so
    "Smith & Jones Accounting" vs "Smith Jones Accountants" scores high, as does a
    word-order swap. Candidates below ``threshold`` are dropped.
    """

    name = "fuzzy"
    auto_apply = False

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
        if a and a == b:
            return None  # NameMatcher's job
        sim = self.similarity(a, b)
        if sim >= self.threshold:
            return round(sim, 3), f"'{a}' ~ '{b}'"
        return None


def default_matchers() -> list[Matcher]:
    """Name, domain and fuzzy matchers. Add ExactIdMatchers for your own cross-ID fields."""
    return [NameMatcher(), DomainMatcher(), FuzzyMatcher()]
