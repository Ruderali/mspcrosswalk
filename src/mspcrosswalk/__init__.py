"""Cross-platform company and device identity mapping and reconciliation for MSPs."""

from mspcrosswalk._version import __version__
from mspcrosswalk.adapters import PlatformAdapter, RecordAdapter, StaticAdapter
from mspcrosswalk.crosswalk import Crosswalk, IngestResult
from mspcrosswalk.exceptions import (
    CrosswalkError,
    MappingConflictError,
    NotFoundError,
    ValidationError,
)
from mspcrosswalk.matchers import (
    DomainMatcher,
    ExactIdMatcher,
    FuzzyMatcher,
    Matcher,
    NameMatcher,
    default_matchers,
    normalise_domain,
    normalise_name,
)
from mspcrosswalk.models import (
    Entity,
    EntityKind,
    MatchSuggestion,
    PlatformRef,
    ReconciliationReport,
    VarianceRow,
)
from mspcrosswalk.reconcile import (
    apply_reasons,
    carry_forward_reasons,
    counts_by_company,
    read_csv,
    reconcile,
    to_csv,
)
from mspcrosswalk.stores import JSONStore, MappingStore, MemoryStore, SQLiteStore

__all__ = [
    "Crosswalk",
    "CrosswalkError",
    "DomainMatcher",
    "Entity",
    "EntityKind",
    "ExactIdMatcher",
    "FuzzyMatcher",
    "IngestResult",
    "JSONStore",
    "MappingConflictError",
    "MappingStore",
    "MatchSuggestion",
    "Matcher",
    "MemoryStore",
    "NameMatcher",
    "NotFoundError",
    "PlatformAdapter",
    "PlatformRef",
    "RecordAdapter",
    "ReconciliationReport",
    "SQLiteStore",
    "StaticAdapter",
    "ValidationError",
    "VarianceRow",
    "__version__",
    "apply_reasons",
    "carry_forward_reasons",
    "counts_by_company",
    "default_matchers",
    "normalise_domain",
    "normalise_name",
    "read_csv",
    "reconcile",
    "to_csv",
]
