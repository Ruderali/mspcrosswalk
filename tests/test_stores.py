import pytest

from mspcrosswalk import MappingStore, MemoryStore
from mspcrosswalk.testing import StoreContract, run_store_contract


class TestMemoryStore(StoreContract):
    def make_store(self) -> MappingStore:
        return MemoryStore()


def test_run_store_contract_without_pytest():
    assert run_store_contract(MemoryStore) == {}


class _BrokenStore(MemoryStore):
    """Forgets to enforce one-ref-one-entity and loses records."""

    def check_refs_free(self, entity):
        return None

    def get(self, canonical_id):
        entity = super().get(canonical_id)
        if entity is not None:
            for ref in entity.refs:
                ref.record = None
        return entity


def test_contract_catches_a_broken_store():
    failures = run_store_contract(_BrokenStore)
    assert "test_ref_cannot_belong_to_two_entities" in failures
    assert "test_entities_round_trip_losslessly" in failures


def test_store_is_a_context_manager():
    with MemoryStore() as store:
        assert store.all() == []


def test_require_raises():
    from mspcrosswalk import NotFoundError

    with pytest.raises(NotFoundError):
        MemoryStore().require("missing")
