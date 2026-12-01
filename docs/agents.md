# Using mspcrosswalk from an AI agent

This guide is for LLM agents (and the people wiring them up) that use `mspcrosswalk` to answer
questions like "which clients have no RMM site?" or "do agent counts match contracts?".

## What the library does and doesn't do

- It **reads and writes only its own mapping store** (a SQLite or JSON file). It never calls a
  platform API and never writes back into a platform.
- It holds no credentials. Platform data reaches it through adapters built on other clients.
- The mapping store is shared state. A wrong link silently corrupts every later report, so treat
  `confirm()`, `link()`, `unlink()` and `delete()` as write actions that need a human's approval.

## Safe-by-default rules for agents

1. **Never auto-confirm fuzzy suggestions.** `MatchSuggestion.auto_apply is False` means a human
   decides. Present them; don't call `Crosswalk.confirm()` on your own judgement.
2. **Prefer `create_unmatched=False`** when ingesting on someone's behalf. You get
   `result.unmatched` to report instead of new entities appearing in the store.
3. **Don't fill in `reason`.** The reconciliation `reason` column is for a human's explanation.
   You may draft a suggested reason in your reply, but leave the field blank unless told otherwise.
4. **Report numbers from the report, not from memory.** Quote `row.observed`, `row.contracted`
   and `row.variance` exactly.

## Read-only operations (fine to call freely)

| Task | Call |
|---|---|
| Translate an ID between platforms | `cw.resolve("rmm", "site-a", "psa")` |
| Which entities have no ref on a platform | `cw.missing_on("security")` |
| Look up one entity | `cw.store.find(platform, native_id, kind)` / `cw.store.get(canonical_id)` |
| List everything | `cw.store.all("company")` |
| Candidate matches for one record | `cw.suggest(PlatformRef(...))` |
| Count devices per company | `counts_by_company(refs, store=cw.store, target_platform="psa")` |
| Variance report | `reconcile(observed, contracted, names=..., tolerance=...)` |
| Read a reviewed CSV | `read_csv(path)` |

## Write operations (ask first)

| Task | Call |
|---|---|
| Ingest refs (may auto-link deterministic matches and create entities) | `cw.ingest(refs)` |
| Accept a suggestion | `cw.confirm(suggestion)` |
| Reject a suggestion (ref becomes its own entity) | `cw.reject(suggestion)` |
| Manual link / unlink | `cw.store.link(canonical_id, ref)` / `cw.store.unlink(ref)` |
| Write a CSV report | `to_csv(report, path)` |

## Presenting suggestions

Group by the unmapped ref and show the candidate, matcher, confidence and reason:

```text
Unmapped docs record "Smith Jones Accountants" (9002):
  -> "Smith & Jones Accounting" (psa 101)  fuzzy 0.86  'smith jones accountants' ~ 'smith and jones accounting'
Confirm? (yes / no / pick another)
```

Deterministic suggestions that land in `needs_review` mean two or more entities matched equally
well, which usually points at a duplicate in the source platform. Say so instead of picking one.

## Typical flows

**"Which clients are missing from the security platform?"**

```python
cw = Crosswalk(SQLiteStore(path))
missing = cw.missing_on("security")
```

**"Reconcile this month's agent counts."**

```python
observed = counts_by_company(rmm_devices, store=cw.store, target_platform="psa")
report = reconcile(observed, contracted, names=names, tolerance=0)
report = apply_reasons(report, read_csv(last_month_csv))
```

Summarise `report.unexplained` first: those are the rows a person still needs to look at.
Counts under the `__unmapped__` key are devices whose company isn't mapped yet; resolve the
mapping before treating them as a billing variance.

## Errors

| Exception | Meaning |
|---|---|
| `MappingConflictError` | The ref is already linked to a different entity. Show both; don't unlink to force it. |
| `NotFoundError` | No entity with that canonical ID. |
| `ValidationError` | Bad input: empty IDs, unknown kind, negative tolerance, CSV without required columns. |

All inherit from `CrosswalkError`.
