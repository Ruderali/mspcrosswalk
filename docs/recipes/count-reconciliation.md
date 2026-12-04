# Recipe: monthly count reconciliation

"Do the agent (or licence, or device) counts match what we bill?" The identity part is plumbing
and lives in the library as `Crosswalk.count_by`. The comparison, the statuses and the monthly
review workflow are business process, so they live here. This replaces phase one's
`reconcile()`, `to_csv`, `read_csv`, `apply_reasons` and `carry_forward_reasons`.

## 1. Count by company, on the billing platform's IDs

Devices from the RMM carry the RMM's own company ID in `attributes["company_id"]` (every mapper
sets it). `count_by` translates each through the identity table and counts under the PSA's ID:

```python
from mspcrosswalk import Crosswalk, UNMAPPED
from mspcrosswalk.mappers import ncentral

cw = Crosswalk(store)
devices = [ncentral.device_ref(d) for d in nc.get_devices()]
observed = cw.count_by(devices, to="psa")          # {"100": 12, "102": 5, "__unmapped__": 1}
```

Refs whose company isn't mapped to the PSA count under `UNMAPPED` (`"__unmapped__"`). Treat that
bucket as work: it's devices nobody is billing for.

## 2. Compare against contracted units

```python
import csv
from dataclasses import asdict, dataclass

COLUMNS = ["company_id", "company_name", "observed", "contracted", "variance", "status", "reason"]


@dataclass
class Row:
    company_id: str
    company_name: str
    observed: int
    contracted: int
    variance: int
    status: str
    reason: str = ""


def reconcile(observed, contracted, names=None, tolerance=0):
    """Compare two {company_id: count} dicts keyed on the same platform's IDs."""
    names = names or {}
    rows = []
    for cid in sorted(set(observed) | set(contracted)):
        seen, billed = observed.get(cid, 0), contracted.get(cid, 0)
        variance = seen - billed
        if cid not in contracted and seen:
            status = "missing_contract"  # in use, no contract line
        elif cid not in observed and billed:
            status = "missing_source"  # billed, nothing observed
        elif abs(variance) <= tolerance:
            status = "match"
        else:
            status = "over" if variance > 0 else "under"
        rows.append(Row(cid, names.get(cid, ""), seen, billed, variance, status))
    rows.sort(key=lambda r: abs(r.variance), reverse=True)
    return rows


def write_csv(rows, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(asdict(r) for r in rows)


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return [
            Row(
                **{
                    **r,
                    "observed": int(r["observed"]),
                    "contracted": int(r["contracted"]),
                    "variance": int(r["variance"]),
                }
            )
            for r in csv.DictReader(f)
        ]


def carry_forward(rows, last_month):
    """Copy last month's reason wherever the same company has the same variance."""
    previous = {r.company_id: r for r in last_month}
    for row in rows:
        old = previous.get(row.company_id)
        if old and old.reason and old.variance == row.variance and old.status == row.status:
            row.reason = old.reason
    return rows
```

```python
contracted = {"100": 10, "101": 4, "102": 5}       # from your PSA's contract units
names = {e.native_id("psa"): e.name for e in cw.find_companies(linked_on="psa")}
rows = reconcile(observed, contracted, names, tolerance=0)
write_csv(rows, "agents-2026-12.csv")
```

```csv
company_id,company_name,observed,contracted,variance,status,reason
101,Smith & Jones Accounting,0,4,-4,missing_source,
100,Acme Pty Ltd,12,10,2,over,
102,"Northwind Traders, Inc.",5,5,0,match,
```

Statuses: `match` (within tolerance), `over` (more in use than billed), `under`,
`missing_contract` (in use, no contract line) and `missing_source` (billed, nothing observed).

## 3. Reasons, carried forward

Someone fills in the `reason` column ("RMM not deployed yet", "2 lab PCs, not billable"). Next
month, keep those reasons wherever the variance hasn't moved, so people only explain what
changed:

```python
rows = carry_forward(reconcile(observed, contracted, names), read_csv("agents-2026-12.csv"))
unexplained = [r for r in rows if r.status != "match" and not r.reason]
```

Things two MSPs would do differently, and so are yours to decide: the tolerance, whether a
`missing_source` row is a problem or a lead, which device types count as billable (filter
`devices` on `ref.record.device_type` first), and where the CSV goes.
