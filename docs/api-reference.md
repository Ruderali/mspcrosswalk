# API reference

Everything below is importable from `mspcrosswalk` unless a module is named.

## Crosswalk

```python
Crosswalk(store=None, matchers=None, fill_order=())
```

The identity table plus matching, lookups and precedence. `store` defaults to `MemoryStore()`,
`matchers` to `default_matchers()`, `fill_order` (the default gap-filling order for lookups) to
none: anchor only.

### Lookups

| Method | Returns |
|---|---|
| `get_company(fill_order=None, **{platform: id})` | `Company` |
| `get_subunit(fill_order=None, **{platform: id})` | `Subunit` |
| `get_device(fill_order=None, **{platform: id})` | `Device` |
| `get(kind, platform, native_id, fill_order=None)` | the archetype for `kind` |
| `assemble(entity, anchor, fill_order=None)` | builds the archetype from an `Entity`; `anchor` is a platform name or one of its refs |

Exactly one platform ID per call (`ValidationError` otherwise). `NotFoundError` if that platform
has no such ID for that kind; no other platform is searched. Precedence:

1. the anchor's record fills first, and wins every field it fills;
2. each `fill_order` platform, in order, fills only empty fields (`None`, `""`, `[]`); platforms
   the entity isn't linked on go to `unlinked_platforms`;
3. a differing value from a later platform is recorded in `conflicts`; on an identity field
   (`Device.serial`, `Device.network.mac_addresses`, `Company.primary_domain`) that still differs
   after normalising, `IdentityConflictWarning` is raised too.

Then relation fields (`company_id`, `subunit_id`, `parent`) are filled from stored relationships
(source `"crosswalk"`; a `primary` role wins) or from native IDs on the refs (source: that
platform), and finally manual values fill what is left (source `"manual"`).

### Filters and counts

| Method | Notes |
|---|---|
| `find(kind, name_like=None, linked_on=None, not_linked_on=None, **{"<platform>_id": id})` | Identity table only. `name_like` is a case-insensitive glob over entity and ref names (exact without a wildcard). `linked_on` / `not_linked_on` take a platform or a list. Returns `list[Entity]`, sorted by name |
| `find_companies(**filters)`, `find_subunits(...)`, `find_devices(...)` | `find` for one kind |
| `count_by(refs, attr="company_id", to=None, kind="company")` | Counts keyed on the owner's native ID on `to` (or its canonical ID when `to` is None); owners not mapped, or not on `to`, count under `UNMAPPED` (`"__unmapped__"`) |
| `resolve(platform, native_id, target_platform, kind="company")` | Translate an ID, or None |
| `missing_on(platform, kind="company")` | Entities with no ref on `platform` |

### Matching and decisions

| Method | Notes |
|---|---|
| `suggest(ref)` | Suggestions best first; skips the entity already holding `ref` and any entity holding a ref a human rejected against it; one per matcher per entity |
| `ingest(refs, create_unmatched=True)` | Returns `IngestResult`. See the README for the decision order |
| `ingest_adapter(adapter, companies=True, devices=False, subunits=False, create_unmatched=True)` | Pull refs from an adapter |
| `confirm(suggestion, note=None)` | Links the ref and stores a `same` decision. Returns the entity |
| `reject(suggestion, note=None)` | Stores a `different` decision; unlinks the ref if it was on the candidate's entity. Returns the entity holding the ref |
| `decide(ref_a, ref_b, verdict, note=None)` | Store a decision without changing links |

`IngestResult`: `already_mapped`, `linked` (suggestions applied, including `matcher="decision"`
for human-confirmed pairs), `created`, `suggestions` (alias `needs_review`), `unmatched`.

### Relationships and manual values

| Method | Notes |
|---|---|
| `relate(from_id, relation, to_id, role=None)` | Both entities must exist |
| `unrelate(from_id, relation, to_id)` | |
| `sync_relationships(kind=None)` | Creates relationships from refs' native `company_id` / `subunit_id` / `parent_id` attributes where both ends are mapped; keeps existing ones. Returns the new ones |
| `subunits_of(company_id, role=None)` | Subunit entities related to a company |
| `set_manual(entity_id, path, value)` | Persist a hand-set value (`None` removes it). Validated against the archetype |

Relations: `REL_COMPANY` (`"company"`, subunit or device → company), `REL_PARENT` (`"parent"`,
subunit → subunit), `REL_SUBUNIT` (`"subunit"`, device → subunit).

## Archetypes

All are dataclasses; every field is optional. Shared bookkeeping on every archetype:

| Field / method | Meaning |
|---|---|
| `entity_id` | Canonical ID, set by lookups |
| `raw` | `{platform: {field: value}}`, unmapped vendor fields, JSON-native |
| `sources` | `{platform: archetype}`, each used platform's own record (lookups only) |
| `field_sources`, `source_of(path)` | Where each value came from |
| `conflicts` | `list[Conflict]`; `Conflict(path, kept, other)` is a named tuple |
| `identity_conflicts` | Conflicts on the class's `IDENTITY_FIELDS` |
| `unlinked_platforms` | `fill_order` platforms the entity isn't on |
| `get_field(path)` | Value at a dotted path (`"os.name"`) |
| `set_field(path, value, source="manual")` | Set, creating facets, converting by type |
| `fill_field(path, value, source="manual")` | Set only if empty; returns whether it did |
| `set_raw(platform, data)` | Store data through `json_safe` |
| `leaves()` | `{path: value}` of every non-empty data field |

| Archetype | Fields | Identity fields |
|---|---|---|
| `Company` | `name`, `role` (`CompanyRole`: client / vendor / prospect / self), `identifier`, `primary_domain`, `domains`, `website`, `phone`, `active`, `address` | `primary_domain` |
| `Subunit` | `name`, `kind` (`SubunitKind`: location / device_class / department / other), `description`, `company_id`, `parent`, `location_id` | |
| `Device` | `hostname`, `serial`, `device_type` (`DeviceType`), `ownership` (`Ownership`: owned / leased / client_supplied / other), `description`, `company_id`, `subunit_id`, `last_seen`, `hardware`, `os`, `network`, `agent`, `firmware` | `serial`, `network.mac_addresses` |

`DeviceType`: laptop, desktop, workstation, server, hypervisor_host, virtual_machine, firewall,
switch, router, wireless_ap, network, storage, ups, printer, mobile, other. `workstation` and
`network` are coarse fallbacks for platforms that don't say more; mappers leave the field `None`
for classes they don't recognise. `VIRTUAL` and `HYPERVISOR` remain as aliases of the 0.2.0 names.
ID fields on archetypes (`company_id`, `subunit_id`, `parent`, `location_id`) hold canonical IDs,
never platform IDs.

### Facets

| Facet | Fields |
|---|---|
| `Hardware` | `manufacturer`, `model`, `cpu`, `ram_bytes`, `purchase_date`, `warranty_start`, `warranty_expiry`, `end_of_life`, `end_of_support` (all dates), `virtual` |
| `OperatingSystem` | `name`, `version`, `build`, `edition`, `architecture` |
| `NetworkInterfaces` | `ip_addresses`, `mac_addresses` (normalised `aa:bb:..`), `external_ip`, `domain` |
| `Agent` | `agent_version`, `online`, `last_user` |
| `Firmware` | `version` |
| `Address` | `street1`, `street2`, `city`, `region`, `postal_code`, `country` |

## Identity table

`EntityKind`: `company`, `subunit`, `device`, `user`.

`PlatformRef(platform, native_id, name=None, kind=None, attributes={}, record=None)`: one
platform's record. `kind` defaults to the record's type, else `company`. `attributes` are passed
through `json_safe`; mappers put the platform's own related IDs there (`company_id`,
`subunit_id`, `parent_id`) plus cross-IDs for matchers (`external_id`, `psa_id`, ...). `key` is
`(kind, platform, native_id)`.

`Entity(kind, canonical_id, name, refs, notes, manual)`: `ref_for(platform)`,
`refs_for(platform)`, `native_id(platform)`, `platforms`.

`Decision(kind, platform_a, native_id_a, platform_b, native_id_b, verdict, decided_at, note)`:
`Decision.between(ref_a, ref_b, verdict, note)`. The pair is stored sorted, so one decision per
pair. `Verdict`: `same`, `different`.

`Relationship(from_id, relation, to_id, role=None)`.

`MatchSuggestion(ref, candidate, matcher, confidence, entity_id, auto_apply, reason)`.

## Serialisation

Every model above has `to_dict()`, `to_json(**json_kwargs)`, `Cls.from_dict(data)` and
`Cls.from_json(text)`. `Model.from_dict` dispatches on `_type`.

- Output is JSON-native: ISO 8601 datetimes and dates, enum values, nested models as dicts with
  their own `_type` and `_v`, `Conflict` as a list.
- `from_dict(x.to_dict()) == x` for every model.
- `ValidationError` for a different `_type`, a `_v` newer than the library's, unknown keys, or
  values that don't fit the field. An older `_v` goes through `Cls.upgrade(data, from_version)`.
- Fields typed `Any` (raw tails, attributes, manual values) must hold JSON-native values;
  `json_safe(value)` converts client data (datetimes, enums, dataclasses, tuples, sets).

## Stores

`MappingStore` (abstract):

| Group | Methods |
|---|---|
| Entities (abstract) | `get`, `find(platform, native_id, kind)`, `save`, `delete`, `iter_entities(kind=None)` |
| Decisions (abstract) | `save_decision`, `delete_decision`, `iter_decisions(kind=None)` |
| Relationships (abstract) | `save_relationship`, `delete_relationship`, `iter_relationships()` |
| Helpers | `all`, `require`, `create`, `link`, `unlink`, `resolve`, `missing_on`, `check_refs_free`, `decisions_for`, `rejected_keys`, `relationships_of`, `close`, context manager |

`save` must call `check_refs_free` (a ref belongs to one entity); `delete` must also drop the
entity's relationships. `MemoryStore()` is the in-memory implementation.

### mspcrosswalk.testing

- `StoreContract`: subclass as `Test...`, implement `make_store()` returning a fresh, empty store.
- `run_store_contract(factory) -> {test name: traceback}`: the same checks without pytest.
- `sample_company()`, `sample_subunit()`, `sample_device()`, `sample_merged_device()`,
  `sample_entities()`: fully populated models for your own round-trip tests.

## Matchers

`Matcher` (abstract): `name`, `auto_apply`, `kinds`, `bind(store)`, `score(ref, candidate)`,
`match(ref, candidates)`. Values are read from the ref's record first, then its attributes.

| Matcher | Kinds | Auto | Notes |
|---|---|---|---|
| `ExactIdMatcher(ref_attr, candidate_attr=None, candidate_platform=None, case_sensitive=False, kinds=None)` | any | yes | Attribute equals the candidate's native ID (or `candidate_attr`) |
| `NameMatcher()` | company | yes | `normalise_name` equal |
| `DomainMatcher(ignore=())` | company | yes | Shared domain; webmail ignored |
| `FuzzyMatcher(threshold=0.75)` | company, subunit | no | Name similarity |
| `SerialMatcher()` | device | yes | `normalise_serial` equal; placeholders ignored |
| `MacMatcher()` | device | yes | A shared `normalise_mac` address |
| `HostnameMatcher()` | device | no | 0.8 same company, 0.5 company unknown, nothing for different companies |

`default_company_matchers()`, `default_device_matchers()`, `default_matchers()` (both).

Normalisers: `normalise_name`, `normalise_domain`, `normalise_hostname`, `normalise_serial`,
`normalise_mac`.

## Mappers

`mspcrosswalk.mappers.<platform>`, each needing its extra. Same shape everywhere: `PLATFORM`,
`to_<archetype>(obj, platform=PLATFORM)`, `<archetype>_ref(obj, platform=PLATFORM)`.

| Module | Functions | Ref attributes |
|---|---|---|
| `ncentral` | `to_company` / `company_ref` (Customer), `to_subunit` / `subunit_ref` (Site), `to_device` / `device_ref` (Device; uses loaded assets if present, including warranty expiry), `device_type(device_class)` | `external_id`, `external_id2`; sites `company_id`; devices `company_id`, `subunit_id` |
| `cwmanage` | `to_company` / `company_ref` (Company), `to_device` / `device_ref` (Configuration; call only for device-like types; purchase date falls back to installation date) | `identifier`, `website`; devices `company_id` |
| `threatlocker` | `to_company` / `company_ref` (Organization), `to_device` / `device_ref` (Computer) | devices `company_id` |
| `cloudradial` | `to_company` / `company_ref` (Company), `to_device` / `device_ref` (Endpoint) | `psa_id`, `psa_identifier`; devices `company_id` |
| `avepoint` | `to_company` / `company_ref` (Customer) | `tenant_ids` |

## Adapters

`PlatformAdapter` protocol (`platform`, `list_companies()`, `list_devices()`, optionally
`list_subunits()`); `RecordAdapter(platform, companies=, devices=, subunits=, company_fields=,
device_fields=, subunit_fields=)` for records no mapper covers; `StaticAdapter(platform,
companies=, devices=, subunits=)` over fixed lists.

## Describe functions

```python
describe_company(cw, platform, native_id, fill_order=None, include_raw=False) -> dict
describe_subunit(cw, platform, native_id, fill_order=None, include_raw=False) -> dict
describe_device(cw, platform, native_id, fill_order=None, include_raw=False) -> dict
```

`cw.get(kind, platform, native_id, fill_order)` returned as a JSON-safe dict, for tool layers and
handlers that build schemas from signatures (every parameter is explicit). Keys:

| Key | Contents |
|---|---|
| `kind`, `entity_id`, `anchor` | What was described, its canonical ID, and `{"platform", "native_id"}` |
| `merged` | The merged archetype's data fields (facets as nested dicts, ISO dates, enum values) |
| `field_sources` | Dotted path → platform (or `"manual"` / `"crosswalk"`) that supplied it |
| `sources` | Each used platform's own record, same shape as `merged` |
| `conflicts` | `[{"path", "kept", "other"}]` |
| `unlinked_platforms` | `fill_order` platforms the entity isn't linked on |
| `raw` | Only with `include_raw=True`: each platform's unmapped vendor fields |

`native_id` is converted with `str()`. Raises `NotFoundError` when `platform` has no record of
that kind with that ID, like `get`.

## Exceptions and warnings

`CrosswalkError` → `NotFoundError`, `MappingConflictError`, `ValidationError`.
`IdentityConflictWarning` (a `UserWarning`).
