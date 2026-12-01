"""Count reconciliation: observed (agents, devices, licences) vs contracted units."""

from __future__ import annotations

import csv
import io
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import IO, Optional, Union

from mspcrosswalk.exceptions import ValidationError
from mspcrosswalk.models.entity import PlatformRef
from mspcrosswalk.models.reconcile import (
    STATUS_MATCH,
    STATUS_MISSING_CONTRACT,
    STATUS_MISSING_SOURCE,
    STATUS_OVER,
    STATUS_UNDER,
    ReconciliationReport,
    VarianceRow,
)
from mspcrosswalk.stores.base import MappingStore

CSV_COLUMNS = [
    "company_id",
    "company_name",
    "observed",
    "contracted",
    "variance",
    "status",
    "reason",
]

PathOrFile = Union[str, Path, IO[str]]


def reconcile(
    source_counts: Mapping[str, int],
    contract_counts: Mapping[str, int],
    names: Optional[Mapping[str, str]] = None,
    tolerance: int = 0,
    reasons: Optional[Mapping[str, str]] = None,
    label: Optional[str] = None,
) -> ReconciliationReport:
    """Compare observed counts to contracted counts per company.

    Both mappings are keyed by the same company ID (translate first with
    :func:`counts_by_company` if the source uses a different platform's IDs).

    ``tolerance`` is the absolute variance treated as a match. ``reasons`` pre-fills the
    human ``reason`` column, e.g. from last month's reviewed CSV (see :func:`read_csv`).
    Rows are sorted by absolute variance, largest first.
    """
    if tolerance < 0:
        raise ValidationError("tolerance must be >= 0")
    names = names or {}
    reasons = reasons or {}
    rows: list[VarianceRow] = []
    for cid in set(source_counts) | set(contract_counts):
        observed = int(source_counts.get(cid, 0) or 0)
        contracted = int(contract_counts.get(cid, 0) or 0)
        variance = observed - contracted
        if cid not in contract_counts and observed:
            status = STATUS_MISSING_CONTRACT
        elif cid not in source_counts and contracted:
            status = STATUS_MISSING_SOURCE
        elif abs(variance) <= tolerance:
            status = STATUS_MATCH
        else:
            status = STATUS_OVER if variance > 0 else STATUS_UNDER
        rows.append(
            VarianceRow(
                company_id=str(cid),
                company_name=names.get(cid),
                observed=observed,
                contracted=contracted,
                variance=variance,
                status=status,
                reason=reasons.get(cid, ""),
            )
        )
    rows.sort(key=lambda r: (-abs(r.variance), (r.company_name or r.company_id).lower()))
    return ReconciliationReport(rows=rows, label=label, tolerance=tolerance)


def counts_by_company(
    refs: Iterable[PlatformRef],
    company_attr: str = "company_id",
    store: Optional[MappingStore] = None,
    source_platform: Optional[str] = None,
    target_platform: Optional[str] = None,
    unmapped_key: Optional[str] = "__unmapped__",
) -> dict[str, int]:
    """Count device (or licence) refs per company.

    Each ref's ``attributes[company_attr]`` names its company on the source platform.
    With ``store`` and ``target_platform`` set, that ID is translated so the counts line
    up with contract IDs. Refs whose company can't be translated are counted under
    ``unmapped_key`` (or dropped if it is None) so they show up in the report.
    """
    counts: Counter[str] = Counter()
    for ref in refs:
        company = ref.attributes.get(company_attr)
        if company is None:
            key: Optional[str] = unmapped_key
        elif store is not None and target_platform:
            key = store.resolve(source_platform or ref.platform, str(company), target_platform)
            if key is None:
                key = unmapped_key
        else:
            key = str(company)
        if key is not None:
            counts[key] += 1
    return dict(counts)


def to_csv(report: ReconciliationReport, dest: Optional[PathOrFile] = None) -> str:
    """Write the report as CSV (to ``dest`` if given) and return the CSV text."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for r in report.rows:
        writer.writerow(
            {
                "company_id": r.company_id,
                "company_name": r.company_name or "",
                "observed": r.observed,
                "contracted": r.contracted,
                "variance": r.variance,
                "status": r.status,
                "reason": r.reason,
            }
        )
    text = buf.getvalue()
    if isinstance(dest, (str, Path)):
        Path(dest).write_text(text, encoding="utf-8", newline="")
    elif dest is not None:
        dest.write(text)
    return text


def read_csv(src: PathOrFile) -> ReconciliationReport:
    """Read a (possibly human-edited) report CSV back into a report."""
    if isinstance(src, (str, Path)):
        text = Path(src).read_text(encoding="utf-8-sig")
    else:
        text = src.read()
    reader = csv.DictReader(io.StringIO(text))
    missing = {"company_id", "reason"} - set(reader.fieldnames or [])
    if missing:
        raise ValidationError(f"CSV is missing columns: {sorted(missing)}")
    return ReconciliationReport(rows=[VarianceRow.from_dict(row) for row in reader])


def carry_forward_reasons(previous: ReconciliationReport) -> dict[str, str]:
    """Every non-blank reason from a reviewed report, for ``reconcile(..., reasons=...)``.

    This copies reasons unconditionally. Use :func:`apply_reasons` to keep a reason only
    while the variance it explained is unchanged.
    """
    return {r.company_id: r.reason for r in previous.rows if r.reason.strip()}


def apply_reasons(
    report: ReconciliationReport,
    previous: ReconciliationReport,
    only_if_unchanged: bool = True,
) -> ReconciliationReport:
    """Copy reasons from ``previous`` onto ``report`` rows that still have no reason."""
    old = {r.company_id: r for r in previous.rows if r.reason.strip()}
    for row in report.rows:
        prev = old.get(row.company_id)
        if prev is None or row.reason.strip():
            continue
        if only_if_unchanged and prev.variance != row.variance:
            continue
        row.reason = prev.reason
    return report


__all__ = [
    "CSV_COLUMNS",
    "STATUS_MATCH",
    "STATUS_MISSING_CONTRACT",
    "STATUS_MISSING_SOURCE",
    "STATUS_OVER",
    "STATUS_UNDER",
    "apply_reasons",
    "carry_forward_reasons",
    "counts_by_company",
    "read_csv",
    "reconcile",
    "to_csv",
]
