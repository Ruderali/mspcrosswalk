# API reference

Everything below is importable from the top-level `mspcrosswalk` package.

## Models

### `EntityKind`

`str` enum: `COMPANY = "company"`, `DEVICE = "device"`, `USER = "user"`. Anywhere a kind is
accepted, the plain string works too.

### `PlatformRef(platform, native_id, name=None, kind=COMPANY, attributes={})`

One platform's record. `native_id` is always stored as a string. `attributes` is free-form;
matchers read `domain`, `domains`, `website`, `url`, `email`, `primary_domain`, and whatever
`ExactIdMatcher` is configured with. `counts_by_company` reads `company_id` by default.

- `key -> (kind, platform, native_id)`: unique within a store.
- `from_dict(data)` / `to_dict()`: unknown keys are ignored.

### `Entity(kind=COMPANY, canonical_id=<uuid hex>, name=None, refs=[], notes=None)`

- `ref_for(platform) -> PlatformRef | None`
- `native_id(platform) -> str | None`
- `platforms -> set[str]`
- `from_dict(data)` / `to_dict()`

### `MatchSuggestion`

`ref`, `candidate`, `matcher`, `confidence` (0–1), `entity_id` (candidate's entity),
`auto_apply` (False for fuzzy), `reason`.

### `VarianceRow` / `ReconciliationReport`

`VarianceRow(company_id, company_name, observed, contracted, variance, status, reason)`.
`variance = observed - contracted`.

`ReconciliationReport(rows, label, tolerance)` with `variances`, `unexplained`,
`total_observed`, `total_contracted`, `total_variance` and `row(company_id)`.

## Stores

### `MappingStore` (abstract)

Backends implement `get`, `find(platform, native_id, kind)`, `save`, `delete`, `iter_entities(kind)`.
Built on those:

| Method | Notes |
|---|---|
| `all(kind=None)` | List of entities. |
| `require(canonical_id)` | Like `get`, raises `NotFoundError`. |
| `create(ref, name=None)` | New entity seeded from `ref`. Raises `MappingConflictError` if `ref` is mapped. |
| `link(canonical_id, ref)` | Attach or refresh `ref`. Raises `MappingConflictError` if another entity holds it. |
| `unlink(ref)` | Detach; returns the entity or None. |
| `resolve(platform, native_id, target_platform, kind)` | Native ID on the target platform, or None. |
| `missing_on(platform, kind)` | Entities with no ref on `platform`. |
| `close()` / context manager | Release resources. |

### `SQLiteStore(path=":memory:")`, `JSONStore(path, autosave=True, indent=2)`, `MemoryStore()`

`JSONStore.flush()` writes immediately; with `autosave=False` it flushes on `close()`.

## Matchers

| Class | Confidence | `auto_apply` |
|---|---|---|
| `ExactIdMatcher(ref_attr, candidate_attr=None, candidate_platform=None, case_sensitive=False)` | 1.0 | True |
| `NameMatcher()` | 0.95 | True |
| `DomainMatcher(ignore=())` (webmail domains always ignored) | 0.9 | True |
| `FuzzyMatcher(threshold=0.75)` | similarity | **False** |

`Matcher.match(ref, candidates)` only compares refs of the same kind on a different platform.
Subclass `Matcher` and implement `score(ref, candidate) -> (confidence, reason) | None` to add one.

`default_matchers()` returns `[NameMatcher(), DomainMatcher(), FuzzyMatcher()]`.

Helpers: `normalise_name(name)`, `normalise_domain(value)`.

## Crosswalk

### `Crosswalk(store=None, matchers=None)`

Defaults: `MemoryStore()` and `default_matchers()`.

- `ingest(refs, create_unmatched=True) -> IngestResult`
- `ingest_adapter(adapter, companies=True, devices=False, create_unmatched=True) -> IngestResult`
- `suggest(ref) -> list[MatchSuggestion]`
- `confirm(suggestion) -> Entity`
- `reject(suggestion) -> Entity`
- `resolve(...)`, `missing_on(...)`: delegate to the store.

`IngestResult`: `already_mapped`, `linked`, `created`, `suggestions` (alias `needs_review`),
`unmatched`.

## Adapters

- `PlatformAdapter`: runtime-checkable `Protocol` with `platform`, `list_companies()`,
  `list_devices()`.
- `RecordAdapter(platform, companies=None, devices=None, company_fields=None, device_fields=None)`:
  field specs are dotted paths (dict keys or attributes) or callables.
- `StaticAdapter(platform, companies=(), devices=())`.

## Reconciliation

- `reconcile(source_counts, contract_counts, names=None, tolerance=0, reasons=None, label=None)`
- `counts_by_company(refs, company_attr="company_id", store=None, source_platform=None, target_platform=None, unmapped_key="__unmapped__")`
- `to_csv(report, dest=None) -> str`; columns: `company_id, company_name, observed, contracted, variance, status, reason`
- `read_csv(src) -> ReconciliationReport`
- `apply_reasons(report, previous, only_if_unchanged=True)`
- `carry_forward_reasons(previous) -> dict[str, str]`

Statuses: `match`, `over`, `under`, `missing_contract`, `missing_source`.

## Exceptions

`CrosswalkError` → `NotFoundError`, `MappingConflictError`, `ValidationError`.
