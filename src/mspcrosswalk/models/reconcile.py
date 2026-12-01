"""Reconciliation report models."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Optional

from mspcrosswalk.models._base import known_fields

STATUS_MATCH = "match"
STATUS_OVER = "over"
STATUS_UNDER = "under"
STATUS_MISSING_CONTRACT = "missing_contract"
STATUS_MISSING_SOURCE = "missing_source"


@dataclass
class VarianceRow:
    """One company's observed vs contracted count.

    ``variance`` is ``observed - contracted``: positive means more in use than billed.
    ``reason`` is left blank for a human to fill in.
    """

    company_id: str
    company_name: Optional[str] = None
    observed: int = 0
    contracted: int = 0
    variance: int = 0
    status: str = STATUS_MATCH
    reason: str = ""

    @property
    def within_tolerance(self) -> bool:
        return self.status == STATUS_MATCH

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> VarianceRow:
        kwargs = known_fields(cls, data)
        for key in ("observed", "contracted", "variance"):
            if kwargs.get(key) not in (None, ""):
                kwargs[key] = int(kwargs[key])
            else:
                kwargs.pop(key, None)
        kwargs["reason"] = kwargs.get("reason") or ""
        kwargs["company_name"] = kwargs.get("company_name") or None
        return cls(**kwargs)


@dataclass
class ReconciliationReport:
    """Per-company variance rows plus totals."""

    rows: list[VarianceRow] = field(default_factory=list)
    label: Optional[str] = None
    tolerance: int = 0

    @property
    def variances(self) -> list[VarianceRow]:
        """Rows outside tolerance."""
        return [r for r in self.rows if not r.within_tolerance]

    @property
    def unexplained(self) -> list[VarianceRow]:
        """Rows outside tolerance with no reason filled in yet."""
        return [r for r in self.variances if not r.reason.strip()]

    @property
    def total_observed(self) -> int:
        return sum(r.observed for r in self.rows)

    @property
    def total_contracted(self) -> int:
        return sum(r.contracted for r in self.rows)

    @property
    def total_variance(self) -> int:
        return self.total_observed - self.total_contracted

    def row(self, company_id: str) -> Optional[VarianceRow]:
        for r in self.rows:
            if r.company_id == company_id:
                return r
        return None
