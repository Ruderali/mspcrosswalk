"""The ``Crosswalk``: a store plus matchers, with an ingest workflow on top."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Optional

from mspcrosswalk.adapters import PlatformAdapter
from mspcrosswalk.matchers import Matcher, default_matchers
from mspcrosswalk.models.entity import Entity, EntityKind, PlatformRef
from mspcrosswalk.models.match import MatchSuggestion
from mspcrosswalk.stores.base import KindLike, MappingStore
from mspcrosswalk.stores.memory import MemoryStore


@dataclass
class IngestResult:
    """What happened to each ref passed to :meth:`Crosswalk.ingest`."""

    already_mapped: list[PlatformRef] = field(default_factory=list)
    linked: list[MatchSuggestion] = field(default_factory=list)
    created: list[Entity] = field(default_factory=list)
    suggestions: list[MatchSuggestion] = field(default_factory=list)
    unmatched: list[PlatformRef] = field(default_factory=list)

    @property
    def needs_review(self) -> list[MatchSuggestion]:
        """Suggestions a human must confirm or reject."""
        return self.suggestions


class Crosswalk:
    """Keeps the mapping table and proposes links for unmapped refs.

    Deterministic matches are applied automatically when they point at exactly one
    entity. Fuzzy matches, and deterministic matches that disagree with each other, are
    returned as suggestions and never applied without :meth:`confirm`.
    """

    def __init__(
        self,
        store: Optional[MappingStore] = None,
        matchers: Optional[Sequence[Matcher]] = None,
    ) -> None:
        self.store = store if store is not None else MemoryStore()
        self.matchers = list(matchers) if matchers is not None else default_matchers()

    # -- lookups ------------------------------------------------------------------------

    def resolve(
        self,
        platform: str,
        native_id: str,
        target_platform: str,
        kind: KindLike = EntityKind.COMPANY,
    ) -> Optional[str]:
        """Translate an ID from one platform to another, or None if unmapped."""
        return self.store.resolve(platform, native_id, target_platform, kind)

    def missing_on(self, platform: str, kind: KindLike = EntityKind.COMPANY) -> list[Entity]:
        """Entities that exist elsewhere but have no ref on ``platform``."""
        return self.store.missing_on(platform, kind)

    # -- matching -----------------------------------------------------------------------

    def suggest(self, ref: PlatformRef) -> list[MatchSuggestion]:
        """All matcher suggestions for ``ref`` against mapped refs, best first."""
        candidates: list[tuple[PlatformRef, str]] = [
            (r, e.canonical_id) for e in self.store.iter_entities(ref.kind) for r in e.refs
        ]
        owner = {id(r): cid for r, cid in candidates}
        out: list[MatchSuggestion] = []
        for matcher in self.matchers:
            for s in matcher.match(ref, [r for r, _ in candidates]):
                s.entity_id = owner[id(s.candidate)]
                out.append(s)
        out.sort(key=lambda s: (s.auto_apply, s.confidence), reverse=True)
        return out

    def ingest(
        self,
        refs: Iterable[PlatformRef],
        create_unmatched: bool = True,
    ) -> IngestResult:
        """Map a batch of refs from one or more platforms.

        - Already mapped: the stored ref's name and attributes are refreshed.
        - One entity from deterministic matchers: linked automatically.
        - Otherwise any suggestions go to ``result.suggestions`` for review, and the ref
          is left unmapped.
        - No suggestions at all: a new entity is created (unless ``create_unmatched``
          is False, in which case it lands in ``result.unmatched``).
        """
        result = IngestResult()
        for ref in refs:
            owner = self.store.find(ref.platform, ref.native_id, ref.kind)
            if owner is not None:
                self.store.link(owner.canonical_id, ref)
                result.already_mapped.append(ref)
                continue

            suggestions = self.suggest(ref)
            auto = [s for s in suggestions if s.auto_apply]
            targets = {s.entity_id for s in auto}
            if len(targets) == 1:
                best = auto[0]
                entity = self.store.get(best.entity_id or "")
                if entity is not None and entity.ref_for(ref.platform) is None:
                    self.store.link(entity.canonical_id, ref)
                    result.linked.append(best)
                    continue
            if suggestions:
                result.suggestions.extend(suggestions)
            elif create_unmatched:
                result.created.append(self.store.create(ref))
            else:
                result.unmatched.append(ref)
        return result

    def ingest_adapter(
        self,
        adapter: PlatformAdapter,
        companies: bool = True,
        devices: bool = False,
        create_unmatched: bool = True,
    ) -> IngestResult:
        """Pull refs from an adapter and :meth:`ingest` them."""
        refs: list[PlatformRef] = []
        if companies:
            refs.extend(adapter.list_companies())
        if devices:
            refs.extend(adapter.list_devices())
        return self.ingest(refs, create_unmatched=create_unmatched)

    def confirm(self, suggestion: MatchSuggestion) -> Entity:
        """Apply a reviewed suggestion: link ``suggestion.ref`` to the candidate's entity."""
        entity_id = suggestion.entity_id
        if entity_id is None:
            owner = self.store.find(
                suggestion.candidate.platform,
                suggestion.candidate.native_id,
                suggestion.candidate.kind,
            )
            entity_id = owner.canonical_id if owner else None
        if entity_id is None:
            entity = self.store.create(suggestion.candidate)
            entity_id = entity.canonical_id
        return self.store.link(entity_id, suggestion.ref)

    def reject(self, suggestion: MatchSuggestion) -> Entity:
        """Record that ``suggestion.ref`` is its own entity (creates it if unmapped)."""
        owner = self.store.find(
            suggestion.ref.platform, suggestion.ref.native_id, suggestion.ref.kind
        )
        return owner if owner is not None else self.store.create(suggestion.ref)
