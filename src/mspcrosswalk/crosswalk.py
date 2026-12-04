"""The ``Crosswalk``: the identity table plus matching, lookups and precedence."""

from __future__ import annotations

import copy
import fnmatch
import json
import warnings
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Optional, TypeVar, Union

from mspcrosswalk.adapters import PlatformAdapter
from mspcrosswalk.exceptions import IdentityConflictWarning, NotFoundError, ValidationError
from mspcrosswalk.matchers import (
    Matcher,
    default_matchers,
    normalise_domain,
    normalise_mac,
    normalise_serial,
)
from mspcrosswalk.models._serial import json_safe
from mspcrosswalk.models.archetypes import (
    MANUAL,
    Archetype,
    Company,
    Conflict,
    Device,
    Subunit,
    is_gap,
)
from mspcrosswalk.models.entity import Entity, EntityKind, PlatformRef
from mspcrosswalk.models.links import (
    REL_COMPANY,
    REL_PARENT,
    REL_SUBUNIT,
    Decision,
    Relationship,
    Verdict,
)
from mspcrosswalk.models.match import MatchSuggestion
from mspcrosswalk.stores.base import KindLike, MappingStore
from mspcrosswalk.stores.memory import MemoryStore

A = TypeVar("A", bound=Archetype)

UNMAPPED = "__unmapped__"
"""The :meth:`Crosswalk.count_by` bucket for refs whose owner isn't mapped."""

CROSSWALK = "crosswalk"
"""The source recorded for fields filled from stored relationships."""

ARCHETYPES: dict[EntityKind, type[Archetype]] = {
    EntityKind.COMPANY: Company,
    EntityKind.SUBUNIT: Subunit,
    EntityKind.DEVICE: Device,
}

# Archetype field -> (relation, kind of the related entity, ref attribute with its native ID)
RELATION_FIELDS: dict[EntityKind, dict[str, tuple[str, EntityKind, str]]] = {
    EntityKind.SUBUNIT: {
        "company_id": (REL_COMPANY, EntityKind.COMPANY, "company_id"),
        "parent": (REL_PARENT, EntityKind.SUBUNIT, "parent_id"),
    },
    EntityKind.DEVICE: {
        "company_id": (REL_COMPANY, EntityKind.COMPANY, "company_id"),
        "subunit_id": (REL_SUBUNIT, EntityKind.SUBUNIT, "subunit_id"),
    },
}

PlatformList = Union[str, Iterable[str], None]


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


def _platforms(value: PlatformList) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, list) and isinstance(b, list):
        dump = [json.dumps(json_safe(v), sort_keys=True) for v in a]
        other = [json.dumps(json_safe(v), sort_keys=True) for v in b]
        return sorted(dump) == sorted(other)
    return bool(a == b)


def _identity_disagrees(path: str, a: Any, b: Any) -> bool:
    """True when identity values differ even after normalising (MAC lists: no overlap)."""
    if path == "serial":
        return normalise_serial(a) != normalise_serial(b)
    if path == "primary_domain":
        return normalise_domain(a) != normalise_domain(b)
    if path == "network.mac_addresses":
        ma = {normalise_mac(m) for m in a or []} - {""}
        mb = {normalise_mac(m) for m in b or []} - {""}
        return bool(ma and mb and not ma & mb)
    return not _same(a, b)


class Crosswalk:
    """Keeps the identity table, proposes links, and assembles archetypes across platforms.

    Matching: deterministic matches are applied automatically when they point at exactly
    one entity. Fuzzy and hostname matches, and deterministic matches that disagree, are
    returned as suggestions and never applied without :meth:`confirm`. :meth:`reject`
    stores a decision that keeps the suggestion from coming back.

    Lookups (``get_company`` / ``get_subunit`` / ``get_device``) follow three rules:

    1. the anchor platform (the one you look up by) wins every field it fills;
    2. ``fill_order`` platforms only fill gaps, in order; unlinked ones are skipped and
       listed in ``unlinked_platforms``;
    3. disagreements are recorded in ``conflicts``, never resolved silently, and identity
       disagreements also raise :class:`~mspcrosswalk.IdentityConflictWarning`.

    ``fill_order`` given here is the default for every lookup; a lookup can override it.
    The default default is ``()``: anchor only.
    """

    def __init__(
        self,
        store: Optional[MappingStore] = None,
        matchers: Optional[Sequence[Matcher]] = None,
        fill_order: Sequence[str] = (),
    ) -> None:
        self.store = store if store is not None else MemoryStore()
        self.matchers = list(matchers) if matchers is not None else default_matchers()
        self.fill_order = list(fill_order)
        for matcher in self.matchers:
            matcher.bind(self.store)

    # -- identity translation -------------------------------------------------------------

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

    # -- matching -------------------------------------------------------------------------

    def suggest(self, ref: PlatformRef) -> list[MatchSuggestion]:
        """Matcher suggestions for ``ref`` against mapped refs, best first.

        Candidates on the entity that already holds ``ref`` are skipped, and so is any
        entity holding a ref a human rejected against ``ref``. Each matcher suggests an
        entity at most once (its best-scoring ref).
        """
        rejected = self.store.rejected_keys(ref)
        candidates: list[tuple[PlatformRef, str]] = []
        for entity in self.store.iter_entities(ref.entity_kind):
            keys = {r.key for r in entity.refs}
            if ref.key in keys or keys & rejected:
                continue
            candidates.extend((r, entity.canonical_id) for r in entity.refs)
        owner = {id(r): cid for r, cid in candidates}
        best: dict[tuple[str, str], MatchSuggestion] = {}
        for matcher in self.matchers:
            for s in matcher.match(ref, [r for r, _ in candidates]):
                s.entity_id = owner[id(s.candidate)]
                key = (s.entity_id, s.matcher)  # one per matcher per entity
                if key not in best or s.confidence > best[key].confidence:
                    best[key] = s
        out = list(best.values())
        out.sort(key=lambda s: (s.auto_apply, s.confidence), reverse=True)
        return out

    def ingest(
        self,
        refs: Iterable[PlatformRef],
        create_unmatched: bool = True,
    ) -> IngestResult:
        """Map a batch of refs from one or more platforms.

        - Already mapped: the stored ref (name, attributes, record) is refreshed.
        - A stored "same" decision points at a mapped ref: linked to that entity.
        - One entity from deterministic matchers, with no ref on this platform yet:
          linked automatically.
        - Otherwise any suggestions go to ``result.suggestions`` for review, and the ref
          is left unmapped.
        - No suggestions at all: a new entity is created (unless ``create_unmatched``
          is False, in which case it lands in ``result.unmatched``).
        """
        result = IngestResult()
        for ref in refs:
            owner = self.store.find(ref.platform, ref.native_id, ref.entity_kind)
            if owner is not None:
                self.store.link(owner.canonical_id, ref)
                result.already_mapped.append(ref)
                continue

            decided = self._decided_same(ref)
            if decided is not None:
                entity, candidate = decided
                self.store.link(entity.canonical_id, ref)
                result.linked.append(
                    MatchSuggestion(
                        ref=ref,
                        candidate=candidate,
                        matcher="decision",
                        confidence=1.0,
                        entity_id=entity.canonical_id,
                        auto_apply=True,
                        reason="confirmed by a human",
                    )
                )
                continue

            suggestions = self.suggest(ref)
            auto = [s for s in suggestions if s.auto_apply]
            targets = {s.entity_id for s in auto}
            if len(targets) == 1:
                best = auto[0]
                entity_or_none = self.store.get(best.entity_id or "")
                if entity_or_none is not None and entity_or_none.ref_for(ref.platform) is None:
                    self.store.link(entity_or_none.canonical_id, ref)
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
        subunits: bool = False,
        create_unmatched: bool = True,
    ) -> IngestResult:
        """Pull refs from an adapter and :meth:`ingest` them (companies, subunits, devices)."""
        refs: list[PlatformRef] = []
        if companies:
            refs.extend(adapter.list_companies())
        if subunits:
            lister = getattr(adapter, "list_subunits", None)
            if lister is None:
                raise ValidationError(f"Adapter for {adapter.platform} has no list_subunits()")
            refs.extend(lister())
        if devices:
            refs.extend(adapter.list_devices())
        return self.ingest(refs, create_unmatched=create_unmatched)

    def decide(
        self,
        ref_a: PlatformRef,
        ref_b: PlatformRef,
        verdict: Union[Verdict, str],
        note: Optional[str] = None,
    ) -> Decision:
        """Store a human decision about two refs without changing any links."""
        decision = Decision.between(ref_a, ref_b, Verdict(verdict), note=note)
        self.store.save_decision(decision)
        return decision

    def confirm(self, suggestion: MatchSuggestion, note: Optional[str] = None) -> Entity:
        """Apply a reviewed suggestion: link ``suggestion.ref`` to the candidate's entity.

        Also stores a "same" decision, so a rebuild of the table links them again.
        """
        entity_id = suggestion.entity_id
        if entity_id is None:
            owner = self.store.find(
                suggestion.candidate.platform,
                suggestion.candidate.native_id,
                suggestion.candidate.entity_kind,
            )
            entity_id = owner.canonical_id if owner else None
        if entity_id is None:
            entity_id = self.store.create(suggestion.candidate).canonical_id
        self.decide(suggestion.ref, suggestion.candidate, Verdict.SAME, note)
        return self.store.link(entity_id, suggestion.ref)

    def reject(self, suggestion: MatchSuggestion, note: Optional[str] = None) -> Entity:
        """Record that ``suggestion.ref`` is not the candidate, and keep them apart.

        Stores a "different" decision, so the suggestion never comes back, even after a
        rebuild. If the ref is linked to the candidate's entity, it is unlinked. Returns
        the entity that holds the ref afterwards (created if needed).
        """
        self.decide(suggestion.ref, suggestion.candidate, Verdict.DIFFERENT, note)
        ref = suggestion.ref
        owner = self.store.find(ref.platform, ref.native_id, ref.entity_kind)
        if owner is not None:
            candidate_keys = {suggestion.candidate.key}
            if not any(r.key in candidate_keys for r in owner.refs):
                return owner
            self.store.unlink(ref)
        return self.store.create(ref)

    def _decided_same(self, ref: PlatformRef) -> Optional[tuple[Entity, PlatformRef]]:
        for decision in self.store.decisions_for(ref):
            other = decision.other(ref.key)
            if decision.verdict is not Verdict.SAME or other is None:
                continue
            entity = self.store.find(other[1], other[2], other[0])
            if entity is not None:
                for r in entity.refs:
                    if r.key == other:
                        return entity, r
        return None

    # -- relationships ------------------------------------------------------------------

    def relate(
        self, from_id: str, relation: str, to_id: str, role: Optional[str] = None
    ) -> Relationship:
        """Store a relationship between two entities (both must exist)."""
        self.store.require(from_id)
        self.store.require(to_id)
        rel = Relationship(from_id=from_id, relation=relation, to_id=to_id, role=role)
        self.store.save_relationship(rel)
        return rel

    def unrelate(self, from_id: str, relation: str, to_id: str) -> None:
        """Remove a relationship, if present."""
        self.store.delete_relationship(Relationship(from_id, relation, to_id))

    def sync_relationships(self, kind: Optional[KindLike] = None) -> list[Relationship]:
        """Create relationships from the native IDs refs carry, where both ends are mapped.

        A subunit ref with ``attributes["company_id"]`` (its platform's own company ID)
        gets a ``company`` relationship to the entity holding that company ref; likewise
        ``parent_id`` for subunits and ``company_id`` / ``subunit_id`` for devices. An
        entity that already has a relationship of that type keeps it. Returns the new ones.
        """
        kinds = [EntityKind.coerce(kind)] if kind is not None else list(RELATION_FIELDS)
        created: list[Relationship] = []
        existing = {(r.from_id, r.relation) for r in self.store.iter_relationships()}
        for k in kinds:
            for entity in self.store.iter_entities(k):
                for relation, target_kind, attr in RELATION_FIELDS.get(k, {}).values():
                    if (entity.canonical_id, relation) in existing:
                        continue
                    target = self._native_owner(entity.refs, attr, target_kind)
                    if target is None or target[0] == entity.canonical_id:
                        continue
                    rel = Relationship(entity.canonical_id, relation, target[0])
                    self.store.save_relationship(rel)
                    existing.add((entity.canonical_id, relation))
                    created.append(rel)
        return created

    def subunits_of(self, company_id: str, role: Optional[str] = None) -> list[Entity]:
        """Subunit entities with a ``company`` relationship to ``company_id``."""
        rels = self.store.relationships_of(relation=REL_COMPANY, to_id=company_id)
        out = []
        for rel in rels:
            if role is not None and rel.role != role:
                continue
            entity = self.store.get(rel.from_id)
            if entity is not None and entity.kind is EntityKind.SUBUNIT:
                out.append(entity)
        return sorted(out, key=lambda e: ((e.name or "").lower(), e.canonical_id))

    def _native_owner(
        self, refs: Iterable[PlatformRef], attr: str, target_kind: EntityKind
    ) -> Optional[tuple[str, str]]:
        """``(canonical_id, platform)`` of the first ref attribute that resolves."""
        for ref in refs:
            native = ref.attributes.get(attr)
            if native is None or native == "":
                continue
            owner = self.store.find(ref.platform, str(native), target_kind)
            if owner is not None:
                return owner.canonical_id, ref.platform
        return None

    # -- lookups ------------------------------------------------------------------------

    def get_company(
        self, fill_order: Optional[Sequence[str]] = None, **platform_id: Any
    ) -> Company:
        """``cw.get_company(ncentral="123")``: the company, anchored on that platform."""
        return self._get(Company, EntityKind.COMPANY, fill_order, platform_id)

    def get_subunit(
        self, fill_order: Optional[Sequence[str]] = None, **platform_id: Any
    ) -> Subunit:
        """``cw.get_subunit(ncentral="456")``: the subunit, anchored on that platform."""
        return self._get(Subunit, EntityKind.SUBUNIT, fill_order, platform_id)

    def get_device(self, fill_order: Optional[Sequence[str]] = None, **platform_id: Any) -> Device:
        """``cw.get_device(ncentral="789")``: the device, anchored on that platform."""
        return self._get(Device, EntityKind.DEVICE, fill_order, platform_id)

    def get(
        self,
        kind: KindLike,
        platform: str,
        native_id: Any,
        fill_order: Optional[Sequence[str]] = None,
    ) -> Archetype:
        """Generic form of the ``get_*`` lookups.

        Raises :class:`~mspcrosswalk.NotFoundError` if ``platform`` has no such ID in the
        identity table. It never searches other platforms for a likely match.
        """
        k = EntityKind.coerce(kind)
        native = str(native_id)
        entity = self.store.find(platform, native, k)
        if entity is None:
            raise NotFoundError(f"No {k.value} with {platform} ID {native!r}")
        anchor = next(r for r in entity.refs if r.key == (k.value, platform, native))
        return self.assemble(entity, anchor, fill_order)

    def _get(
        self,
        cls: type[A],
        kind: EntityKind,
        fill_order: Optional[Sequence[str]],
        platform_id: dict[str, Any],
    ) -> A:
        if len(platform_id) != 1:
            raise ValidationError(
                f"Look up a {kind.value} by exactly one platform ID, e.g. ncentral='123'; "
                f"got {sorted(platform_id) or 'none'}"
            )
        ((platform, native_id),) = platform_id.items()
        result = self.get(kind, platform, native_id, fill_order)
        assert isinstance(result, cls)
        return result

    def assemble(
        self,
        entity: Entity,
        anchor: Union[str, PlatformRef],
        fill_order: Optional[Sequence[str]] = None,
    ) -> Archetype:
        """Build one archetype from an entity's records under the precedence rules.

        ``anchor`` is a platform name (its first ref on the entity) or a specific ref.
        Every value records its source; every used platform's record stays in
        ``sources``; disagreements land in ``conflicts``.
        """
        cls = ARCHETYPES.get(entity.kind)
        if cls is None:
            raise ValidationError(f"There is no {entity.kind.value} archetype yet")
        if isinstance(anchor, PlatformRef):
            anchor_ref: Optional[PlatformRef] = anchor
        else:
            anchor_ref = entity.ref_for(anchor)
        if anchor_ref is None:
            raise NotFoundError(f"Entity {entity.canonical_id} has no ref on {anchor}")
        order = list(self.fill_order if fill_order is None else fill_order)

        used: list[tuple[str, Archetype]] = [(anchor_ref.platform, self._record(anchor_ref, cls))]
        unlinked: list[str] = []
        for platform in order:
            if any(p == platform for p, _ in used):
                continue
            ref = entity.ref_for(platform)
            if ref is None:
                unlinked.append(platform)
                continue
            used.append((platform, self._record(ref, cls)))

        result = cls()
        for platform, record in used:
            for path, value in record.leaves().items():
                current = result.get_field(path)
                if is_gap(current):
                    result.set_field(path, copy.deepcopy(value), source=platform)
                elif not _same(current, value):
                    kept = result.source_of(path) or ""
                    result.conflicts.append(Conflict(path, kept, platform))
                    if path in cls.IDENTITY_FIELDS and _identity_disagrees(path, current, value):
                        warnings.warn(
                            f"{entity.kind.value} {entity.canonical_id}: {kept} and "
                            f"{platform} disagree on {path} ({current!r} vs {value!r}); "
                            "they may be two different things linked by mistake",
                            IdentityConflictWarning,
                            stacklevel=3,
                        )
            for key, raw in record.raw.items():
                result.raw.setdefault(key, copy.deepcopy(raw))

        self._fill_relations(result, entity, [p for p, _ in used])
        for path, value in sorted(entity.manual.items()):
            if not result.fill_field(path, value, MANUAL):
                current = result.get_field(path)
                probe = cls()
                probe.set_field(path, value)
                if not _same(current, probe.get_field(path)):
                    result.conflicts.append(Conflict(path, result.source_of(path) or "", MANUAL))

        result.entity_id = entity.canonical_id
        result.sources = dict(used)
        result.unlinked_platforms = unlinked
        return result

    def _record(self, ref: PlatformRef, cls: type[Archetype]) -> Archetype:
        if ref.record is not None:
            record = copy.deepcopy(ref.record)
            record.sources, record.field_sources = {}, {}
            record.conflicts, record.unlinked_platforms = [], []
            record.entity_id = None
            return record
        record = cls()
        name_field = "hostname" if cls is Device else "name"
        if ref.name:
            record.set_field(name_field, ref.name, source=ref.platform)
            record.field_sources = {}
        return record

    def _fill_relations(self, result: Archetype, entity: Entity, platforms: list[str]) -> None:
        fields = RELATION_FIELDS.get(entity.kind, {})
        for name, (relation, target_kind, attr) in fields.items():
            if not is_gap(result.get_field(name)):
                continue
            rels = self.store.relationships_of(from_id=entity.canonical_id, relation=relation)
            if rels:
                rels.sort(key=lambda r: (r.role != "primary", r.to_id))
                result.set_field(name, rels[0].to_id, source=CROSSWALK)
                continue
            ordered = [r for p in platforms for r in entity.refs_for(p)]
            found = self._native_owner(ordered, attr, target_kind)
            if found is not None:
                result.set_field(name, found[0], source=found[1])

    def set_manual(self, entity_id: str, path: str, value: Any) -> Entity:
        """Persist a hand-set value on an entity. ``None`` removes it.

        Manual values fill gaps after every ``fill_order`` platform, with source
        ``"manual"``; they never override a platform's value (a difference shows up in
        ``conflicts``).
        """
        entity = self.store.require(entity_id)
        cls = ARCHETYPES.get(entity.kind)
        if cls is None:
            raise ValidationError(f"There is no {entity.kind.value} archetype yet")
        if value is None:
            entity.manual.pop(path, None)
        else:
            probe = cls()
            probe.set_field(path, value)  # validates the path and converts the value
            entity.manual[path] = json_safe(probe.get_field(path))
        return self.store.save(entity)

    # -- identity-table filters -----------------------------------------------------------

    def find(
        self,
        kind: KindLike,
        name_like: Optional[str] = None,
        linked_on: PlatformList = None,
        not_linked_on: PlatformList = None,
        **platform_ids: Any,
    ) -> list[Entity]:
        """Filter the identity table. No API calls, no cache, no query language.

        - ``name_like``: case-insensitive glob (``*``, ``?``, ``[...]``) against the
          entity name and every ref name. Without a wildcard it is an exact match.
        - ``linked_on`` / ``not_linked_on``: a platform or list; all must / none may be
          linked.
        - ``<platform>_id="..."``: has that native ID on that platform.

        Returns entities sorted by name. Pass one to :meth:`assemble` for the full model.
        """
        k = EntityKind.coerce(kind)
        must = _platforms(linked_on)
        must_not = _platforms(not_linked_on)
        ids: list[tuple[str, str]] = []
        for key, value in platform_ids.items():
            if not key.endswith("_id") or len(key) <= 3:
                raise ValidationError(f"Unknown filter {key!r}; use <platform>_id=...")
            ids.append((key[:-3], str(value)))
        pattern = name_like.lower() if name_like else None

        out: list[Entity] = []
        for entity in self.store.iter_entities(k):
            platforms = entity.platforms
            if any(p not in platforms for p in must) or any(p in platforms for p in must_not):
                continue
            if any(
                not any(r.platform == p and r.native_id == i for r in entity.refs) for p, i in ids
            ):
                continue
            if pattern is not None:
                names = [entity.name] + [r.name for r in entity.refs]
                if not any(n and fnmatch.fnmatchcase(n.lower(), pattern) for n in names):
                    continue
            out.append(entity)
        return sorted(out, key=lambda e: ((e.name or "").lower(), e.canonical_id))

    def find_companies(self, **filters: Any) -> list[Entity]:
        """:meth:`find` for companies."""
        return self.find(EntityKind.COMPANY, **filters)

    def find_subunits(self, **filters: Any) -> list[Entity]:
        """:meth:`find` for subunits."""
        return self.find(EntityKind.SUBUNIT, **filters)

    def find_devices(self, **filters: Any) -> list[Entity]:
        """:meth:`find` for devices."""
        return self.find(EntityKind.DEVICE, **filters)

    # -- counting -----------------------------------------------------------------------

    def count_by(
        self,
        refs: Iterable[PlatformRef],
        attr: str = "company_id",
        to: Optional[str] = None,
        kind: KindLike = EntityKind.COMPANY,
    ) -> dict[str, int]:
        """Count refs by the entity they belong to, keyed on platform ``to``.

        Each ref's ``attributes[attr]`` is its own platform's ID for the owner (a device's
        ``company_id``, say). That is looked up as a ``kind`` entity on the ref's platform
        and counted under its native ID on ``to`` (or its canonical ID when ``to`` is
        None). Refs whose owner isn't mapped, or isn't on ``to``, count under
        :data:`UNMAPPED`.

        >>> cw.count_by(rmm_devices, to="psa")          # doctest: +SKIP
        {'100': 12, '102': 5, '__unmapped__': 1}
        """
        k = EntityKind.coerce(kind)
        counts: dict[str, int] = {}
        cache: dict[tuple[str, str], str] = {}
        for ref in refs:
            native = ref.attributes.get(attr)
            bucket = UNMAPPED
            if native is not None and native != "":
                key = (ref.platform, str(native))
                if key not in cache:
                    owner = self.store.find(ref.platform, str(native), k)
                    target = None
                    if owner is not None:
                        target = owner.native_id(to) if to else owner.canonical_id
                    cache[key] = target or UNMAPPED
                bucket = cache[key]
            counts[bucket] = counts.get(bucket, 0) + 1
        return dict(sorted(counts.items()))
