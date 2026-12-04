"""Mapping store interface and the in-memory default.

Persistent stores (SQLite, a JSON file kept in git, Postgres) are docs recipes, proven
with :class:`mspcrosswalk.testing.StoreContract`.
"""

from mspcrosswalk.stores.base import KindLike, MappingStore
from mspcrosswalk.stores.memory import MemoryStore

__all__ = ["KindLike", "MappingStore", "MemoryStore"]
