"""Match suggestions produced by matchers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from mspcrosswalk.models._serial import Model
from mspcrosswalk.models.entity import PlatformRef


@dataclass
class MatchSuggestion(Model):
    """A proposed link between an unmapped ref and a candidate ref (and its entity, if any).

    ``auto_apply`` is True only for deterministic matchers (exact ID, serial, MAC,
    normalised company name, domain). Fuzzy and hostname suggestions always have
    ``auto_apply=False`` and need a human to confirm.
    """

    TYPE = "match_suggestion"

    ref: PlatformRef
    candidate: PlatformRef
    matcher: str
    confidence: float
    entity_id: Optional[str] = None
    auto_apply: bool = False
    reason: str = ""

    def __post_init__(self) -> None:
        self.confidence = max(0.0, min(1.0, float(self.confidence)))
