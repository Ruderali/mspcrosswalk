# mspcrosswalk

Cross-platform company and device identity mapping, plus count reconciliation, for MSP tooling.

Every platform an MSP runs has its own ID for the same client: the PSA company ID, the RMM site
ID, the documentation platform's organisation ID, the security agent's tenant ID, the
distributor's customer number. `mspcrosswalk` keeps one mapping table across all of them,
suggests matches for records that aren't mapped yet, and turns "do the agent counts match what
we bill?" into a single function call.

- **Entities and refs.** An `Entity` (company, device or user) holds one `PlatformRef` per
  platform: native ID, name and free-form attributes.
- **Pluggable storage.** `MappingStore` with SQLite, JSON (git-friendly) and in-memory backends.
- **Matchers.** Exact cross-reference ID, normalised name (drops "Pty Ltd", "Inc", punctuation,
  case), shared domain, and fuzzy name similarity with a confidence score. Fuzzy matches are
  suggestions only: they are never applied without a human confirming them.
- **Adapters.** A `Protocol` with `list_companies()` / `list_devices()`. Any platform client can
  plug in; `mspcrosswalk` depends on none of them.
- **Reconciliation.** `reconcile(observed, contracted)` gives a per-company variance report as
  dataclasses and CSV, with a `reason` column for a human to fill in, and carries reasons
  forward to next month while the variance is unchanged.

Standard library only. Python 3.9+.

## Installation

```bash
pip install git+https://github.com/Ruderali/mspcrosswalk.git
```

For development:

```bash
git clone https://github.com/Ruderali/mspcrosswalk.git
cd mspcrosswalk
python -m venv .venv
.venv/bin/pip install -e ".[dev]"   # .venv\Scripts\pip on Windows
pytest
```

## Credentials

None. `mspcrosswalk` never calls a platform API itself. You fetch records with whichever client
you already use and hand them over as refs (or through an adapter), so credentials stay in those
clients.

## Configuration

There's nothing to configure through the environment; you choose the store in code. These are
conventions the examples use, not variables the library reads:

| Variable | Used for | Example |
|---|---|---|
| `CROSSWALK_DB` | Path to the SQLite mapping database | `./crosswalk.db` |
| `CROSSWALK_JSON` | Path to a JSON mapping file kept in git | `./mapping/companies.json` |

## Worked example: align companies, then reconcile agent counts

Three platforms, each with its own view of the same clients:

```python
from mspcrosswalk import Crosswalk, PlatformRef, SQLiteStore, StaticAdapter

cw = Crosswalk(SQLiteStore("crosswalk.db"))

# 1. The PSA is the source of truth for companies. Seed from it.
psa = StaticAdapter("psa", companies=[
    PlatformRef("psa", "100", "Acme Pty Ltd", attributes={"website": "https://acme.example"}),
    PlatformRef("psa", "101", "Smith & Jones Accounting"),
    PlatformRef("psa", "102", "Northwind Traders, Inc."),
])
cw.ingest_adapter(psa)            # three new entities

# 2. RMM sites: names differ in case and legal suffix, so the name matcher links them.
rmm = StaticAdapter("rmm", companies=[
    PlatformRef("rmm", "site-a", "ACME"),
    PlatformRef("rmm", "site-n", "Northwind Traders"),
])
result = cw.ingest_adapter(rmm)
print([(s.ref.native_id, s.matcher) for s in result.linked])
# [('site-a', 'name'), ('site-n', 'name')]

# 3. Documentation platform: one domain match (auto), one fuzzy match (needs review).
docs = StaticAdapter("docs", companies=[
    PlatformRef("docs", "9001", "Acme Widgets", attributes={"domain": "acme.example"}),
    PlatformRef("docs", "9002", "Smith Jones Accountants"),
])
result = cw.ingest_adapter(docs)
for s in result.needs_review:
    print(f"{s.ref.name!r} -> {s.candidate.name!r}  {s.matcher} {s.confidence:.2f}")
# 'Smith Jones Accountants' -> 'Smith & Jones Accounting'  fuzzy 0.86
cw.confirm(result.needs_review[0])  # a human said yes

# Translate IDs between any two platforms
cw.resolve("docs", "9002", "psa")     # '101'
[e.name for e in cw.missing_on("rmm")]  # ['Smith & Jones Accounting']
```

Now reconcile RMM agents against contracted units. Devices carry their RMM site ID, so
`counts_by_company` translates them to PSA company IDs first:

```python
from mspcrosswalk import EntityKind, counts_by_company, reconcile, to_csv

devices = [
    PlatformRef("rmm", f"dev-{i}", kind=EntityKind.DEVICE, attributes={"company_id": "site-a"})
    for i in range(12)
] + [
    PlatformRef("rmm", f"nw-{i}", kind=EntityKind.DEVICE, attributes={"company_id": "site-n"})
    for i in range(5)
]
observed = counts_by_company(devices, store=cw.store, target_platform="psa")
contracted = {"100": 10, "101": 4, "102": 5}   # from your PSA contracts
names = {e.native_id("psa"): e.name for e in cw.store.all("company")}

report = reconcile(observed, contracted, names=names, tolerance=0, label="2026-12 agents")
for row in report.variances:
    print(row.company_name, row.observed, row.contracted, row.variance, row.status)
# Smith & Jones Accounting 0 4 -4 missing_source
# Acme Pty Ltd 12 10 2 over

to_csv(report, "agents-2026-12.csv")
```

`agents-2026-12.csv`:

```csv
company_id,company_name,observed,contracted,variance,status,reason
101,Smith & Jones Accounting,0,4,-4,missing_source,
100,Acme Pty Ltd,12,10,2,over,
102,"Northwind Traders, Inc.",5,5,0,match,
```

Someone fills in the `reason` column ("RMM not deployed yet", "2 lab PCs, not billable"). Next
month, carry those reasons over wherever the variance hasn't moved:

```python
from mspcrosswalk import apply_reasons, read_csv

last = read_csv("agents-2026-12.csv")
report = apply_reasons(reconcile(observed, contracted, names=names), last)
print(len(report.unexplained), "variances still need a reason")
```

Statuses: `match` (within `tolerance`), `over` (more in use than contracted), `under`,
`missing_contract` (in use, no contract line) and `missing_source` (billed, nothing observed).

## Plugging in a platform client

Anything with a `platform` attribute and `list_companies()` / `list_devices()` returning
`PlatformRef`s is an adapter. For clients that return their own models or dicts, map fields
with `RecordAdapter` (dotted paths or callables; extra keys become attributes):

```python
from mspcrosswalk import RecordAdapter

psa_adapter = RecordAdapter(
    "psa",
    companies=lambda: psa_client.list_companies(active=True),
    company_fields={"native_id": "id", "name": "company_name", "website": "web_address"},
)
rmm_adapter = RecordAdapter(
    "rmm",
    companies=lambda: rmm_client.list_sites(),
    devices=lambda: rmm_client.list_devices(),
    company_fields={"native_id": "uid", "name": "name", "psa_id": "variables.psa_company_id"},
    device_fields={"native_id": "uid", "name": "hostname", "company_id": "site_uid",
                   "serial": "serial_number"},
)
```

If one platform stores another's ID (a site variable, a custom field), add an `ExactIdMatcher`
so those links are made with full confidence:

```python
from mspcrosswalk import Crosswalk, ExactIdMatcher, default_matchers

cw = Crosswalk(store, matchers=[ExactIdMatcher("psa_id", candidate_platform="psa"),
                                *default_matchers()])
```

## How ingest decides

For each ref passed to `Crosswalk.ingest()`:

1. Already mapped: refresh its name and attributes.
2. Deterministic matchers (exact ID, name, domain) all point at **one** entity: link it.
3. Otherwise, if any matcher (including fuzzy) found candidates: return them in
   `result.needs_review` and leave the ref unmapped. Use `cw.confirm(s)` or `cw.reject(s)`.
4. No candidates at all: create a new entity (or list it in `result.unmatched` with
   `create_unmatched=False`).

## Stores

| Store | When |
|---|---|
| `SQLiteStore(path)` | Default choice. Indexed lookups, one file, fine for thousands of devices. |
| `JSONStore(path)` | Small estates; keep the mapping in git and review changes as diffs. |
| `MemoryStore()` | Tests and one-off scripts. |

Write your own by subclassing `MappingStore` and implementing `get`, `find`, `save`, `delete`
and `iter_entities`.

## Documentation

- [docs/api-reference.md](docs/api-reference.md): every public class and function.
- [docs/agents.md](docs/agents.md): guidance for AI agents using this library.

## Licence

MIT. See [LICENSE](LICENSE).
