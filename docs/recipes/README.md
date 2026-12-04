# Recipes

Things every MSP builds a little differently, so they're recipes rather than library code. Each
is small enough to copy into a project and own.

| Recipe | What it gives you |
|---|---|
| [A SQLite store](sqlite-store.md) | A complete `MappingStore` on one SQLite file, batched commits, lossless |
| [A JSON file store kept in git](json-file-store.md) | Review confirmations and rejections as pull-request diffs |
| [Monthly count reconciliation](count-reconciliation.md) | Agents or licences against contracted units, with a CSV for reasons |
| [Per-field precedence](per-field-precedence.md) | "Warranty from IT Glue, IPs from the RMM", built on `sources` |
| [Stack coverage and migration backlogs](stack-coverage-and-migration.md) | Which clients or devices are missing a platform; RMM migration progress |

Snapshots need no recipe:

```python
json.dump([cw.get_company(psa=e.native_id("psa")).to_dict()
           for e in cw.find_companies(linked_on="psa")], f)
```
