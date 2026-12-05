# Using mspcrosswalk from an AI agent

This guide is for LLM agents (and the people wiring them up) that use `mspcrosswalk` to answer
questions like "tell me everything about this device", "which clients have no security agent?"
or "do agent counts match contracts?".

## What the library does and doesn't do

- It **reads and writes only its own store**. It never calls a platform API and never writes
  back into a platform. Platform data reaches it through mappers over each platform's client.
- It holds no credentials.
- The store is shared state. A wrong link silently corrupts every later answer, so treat
  `confirm()`, `reject()`, `relate()`, `set_manual()`, `store.link()`, `store.unlink()` and
  `store.delete()` as write actions that need a human's approval.

## Safe-by-default rules for agents

1. **Never confirm suggestions on your own judgement.** `auto_apply is False` (fuzzy names,
   hostnames) means a human decides. Present them.
2. **Prefer `create_unmatched=False`** when ingesting on someone's behalf, and report
   `result.unmatched` instead of creating entities.
3. **Say where each value came from.** Quote `model.source_of(path)` alongside values, and
   mention `conflicts` when platforms disagree. Never pick a side the lookup didn't pick.
4. **Treat `IdentityConflictWarning` as a finding.** A serial or MAC disagreement means two
   different machines may be linked. Report it; don't unlink to "fix" it.
5. **Don't guess IDs.** `get_*` raises `NotFoundError` when the anchor platform has no such ID.
   Use `find_*` to search the table, then ask which one was meant.

## Read-only operations (fine to call freely)

| Task | Call |
|---|---|
| Everything about one device | `cw.get_device(ncentral="1001", fill_order=[...])` |
| The same, as a JSON-safe dict | `describe_device(cw, "ncentral", "1001")` (also `describe_company`, `describe_subunit`) |
| One company / subunit | `cw.get_company(psa="100")`, `cw.get_subunit(ncentral="501")` |
| Search the table | `cw.find_devices(name_like="acme-*")`, `cw.find_companies(ncentral_id="100")` |
| Coverage gaps | `cw.find_companies(linked_on="psa", not_linked_on="threatlocker")` |
| Translate an ID | `cw.resolve("ncentral", "100", "psa")` |
| A company's subunits | `cw.subunits_of(company.entity_id)` |
| Count devices per company | `cw.count_by(device_refs, to="psa")` |
| Candidate matches for one record | `cw.suggest(ref)` |
| Stored human decisions | `list(cw.store.iter_decisions())` |

## Write operations (ask first)

| Task | Call |
|---|---|
| Ingest refs (may auto-link and create entities) | `cw.ingest(refs)` |
| Accept / reject a suggestion | `cw.confirm(s)` / `cw.reject(s)` |
| Link related entities | `cw.relate(...)`, `cw.sync_relationships()` |
| Hand-set a field | `cw.set_manual(entity_id, path, value)` |
| Manual link / unlink | `cw.store.link(canonical_id, ref)` / `cw.store.unlink(ref)` |

## Describing a device or company

```python
d = cw.get_device(ncentral="1001", fill_order=["cloudradial", "threatlocker", "itglue"])
facts = {path: (value, d.source_of(path)) for path, value in d.leaves().items()}
```

Then say what's missing: `d.unlinked_platforms` lists platforms in `fill_order` the device isn't
on, which is often the most useful part of the answer ("not protected by ThreatLocker").

If you're calling the library through a tool layer, `describe_device(cw, platform, native_id)`
returns the same thing as one JSON-safe dict: `merged`, `field_sources`, `sources` (each
platform's own record), `conflicts` and `unlinked_platforms`. `describe_company` and
`describe_subunit` work the same way. All three take explicit parameters (no `**kwargs`), so a
schema builder can see every argument once `cw` is bound.

## Presenting suggestions

Group by the unmapped ref and show the candidate, matcher, confidence and reason:

```text
Unmapped ThreatLocker computer "acme-pc01" (c-9):
  -> N-central device "ACME-PC01" (1001)  hostname 0.80  hostname 'acme-pc01', same company
Confirm? (yes / no)
```

Deterministic suggestions that land in `needs_review` mean two or more entities matched equally
well, which usually points at a duplicate in a source platform. Say so instead of picking one.

## Errors

| Exception | Meaning |
|---|---|
| `NotFoundError` | No such ID on the anchor platform (or no such entity). |
| `MappingConflictError` | The ref is already linked to a different entity. Show both; don't unlink to force it. |
| `ValidationError` | Bad input: two platform IDs in one lookup, an unknown field path, a malformed payload. |

All inherit from `CrosswalkError`. `IdentityConflictWarning` is a warning, not an error.
