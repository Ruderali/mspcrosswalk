"""Test helpers for code built on mspcrosswalk, chiefly the store contract suite.

Prove a custom :class:`~mspcrosswalk.MappingStore` with pytest::

    from mspcrosswalk.testing import StoreContract

    class TestPostgresStore(StoreContract):
        def make_store(self):
            return PostgresStore(dsn=..., schema="crosswalk_test")   # a fresh, empty store

Or without pytest::

    from mspcrosswalk.testing import run_store_contract
    failures = run_store_contract(lambda: MyStore(...))
    assert not failures, failures

The suite checks the backend methods and the link/unlink helpers, that a ref never
belongs to two entities, that every model round-trips losslessly through the store
(datetimes, enums, facets and the raw tail included), and that decisions and
relationships persist. It needs nothing but the standard library.
"""

from __future__ import annotations

import traceback
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone
from typing import Callable

from mspcrosswalk.exceptions import MappingConflictError
from mspcrosswalk.models.archetypes import (
    Company,
    CompanyRole,
    Conflict,
    Device,
    DeviceType,
    Ownership,
    Subunit,
    SubunitKind,
)
from mspcrosswalk.models.entity import Entity, EntityKind, PlatformRef
from mspcrosswalk.models.facets import (
    Address,
    Agent,
    Firmware,
    Hardware,
    NetworkInterfaces,
    OperatingSystem,
)
from mspcrosswalk.models.links import REL_COMPANY, Decision, Relationship, Verdict
from mspcrosswalk.stores.base import MappingStore

AEST = timezone(timedelta(hours=10))


def sample_company() -> Company:
    """A company with every field set, for round-trip tests."""
    c = Company(
        name="Acme Pty Ltd",
        role=CompanyRole.CLIENT,
        identifier="ACME",
        primary_domain="acme.example",
        domains=["acme.example", "acme-mail.example"],
        website="https://acme.example",
        phone="+61 2 5550 0100",
        active=True,
        address=Address(
            street1="1 Example St",
            street2="Level 2",
            city="Sydney",
            region="NSW",
            postal_code="2000",
            country="Australia",
        ),
    )
    c.set_raw("psa", {"companyType": 1, "tags": ["a", "b"], "nested": {"x": None, "y": 1.5}})
    return c


def sample_subunit() -> Subunit:
    """A subunit with every field set."""
    s = Subunit(
        name="Head office",
        kind=SubunitKind.LOCATION,
        description="Main site",
        company_id="c" * 32,
        parent="p" * 32,
        location_id="l" * 32,
    )
    s.set_raw("rmm", {"siteUid": "abc-123", "onDemand": False})
    return s


def sample_device() -> Device:
    """A device with every field and facet set, including an aware datetime."""
    d = Device(
        hostname="ACME-PC01",
        serial="5CG1234XYZ",
        device_type=DeviceType.DESKTOP,
        ownership=Ownership.LEASED,
        description="Reception PC",
        company_id="c" * 32,
        subunit_id="s" * 32,
        last_seen=datetime(2026, 12, 1, 9, 30, 15, 120000, tzinfo=AEST),
        hardware=Hardware(
            manufacturer="HP",
            model="EliteDesk 800",
            cpu="Intel Core i5",
            ram_bytes=17179869184,
            purchase_date=date(2025, 6, 30),
            warranty_start=date(2025, 7, 1),
            warranty_expiry=date(2028, 6, 30),
            end_of_life=date(2030, 1, 1),
            end_of_support=date(2031, 1, 1),
            virtual=False,
        ),
        os=OperatingSystem(
            name="Windows 11 Pro",
            version="23H2",
            build="22631",
            edition="Pro",
            architecture="x64",
        ),
        network=NetworkInterfaces(
            ip_addresses=["10.0.0.10", "fe80::1"],
            mac_addresses=["aa:bb:cc:dd:ee:01"],
            external_ip="203.0.113.5",
            domain="acme.local",
        ),
        agent=Agent(agent_version="2026.1", online=True, last_user="ACME\\jsmith"),
        firmware=Firmware(version="1.2.3"),
    )
    d.set_raw("rmm", {"udf1": "x", "cagVersion": "4.4", "patch": {"pending": 3}})
    d.set_raw("edr", {"mode": "Secure"})
    return d


def sample_merged_device() -> Device:
    """A device as a lookup returns it: sources, field sources, conflicts, unlinked."""
    d = sample_device()
    other = Device(hostname="acme-pc01", serial="5CG1234XYZ", os=OperatingSystem(name="Win 10"))
    d.entity_id = "e" * 32
    d.sources = {"rmm": sample_device(), "edr": other}
    d.field_sources = {"hostname": "rmm", "os.name": "rmm", "agent.online": "manual"}
    d.conflicts = [Conflict("os.name", "rmm", "edr")]
    d.unlinked_platforms = ["docs"]
    return d


def sample_entities() -> list[Entity]:
    """Entities of every kind, carrying every archetype as a ref record."""
    company = Entity(
        kind=EntityKind.COMPANY,
        name="Acme Pty Ltd",
        notes="Seeded from the PSA",
        refs=[
            PlatformRef("psa", "100", "Acme Pty Ltd", record=sample_company()),
            PlatformRef(
                "rmm",
                "site-a",
                "ACME",
                kind=EntityKind.COMPANY,
                attributes={"domain": "acme.example", "count": 3, "flags": [True, None]},
            ),
        ],
        manual={"role": "client"},
    )
    subunit = Entity(
        kind=EntityKind.SUBUNIT,
        name="Head office",
        refs=[
            PlatformRef(
                "rmm",
                "site-1",
                "Head office",
                record=sample_subunit(),
                attributes={"company_id": "site-a"},
            )
        ],
    )
    device = Entity(
        kind=EntityKind.DEVICE,
        name="ACME-PC01",
        refs=[
            PlatformRef("rmm", "dev-1", "ACME-PC01", record=sample_merged_device()),
            PlatformRef("edr", "e-77", "acme-pc01", record=Device(hostname="acme-pc01")),
        ],
        manual={"hardware.warranty_expiry": "2029-01-01"},
    )
    user = Entity(
        kind=EntityKind.USER, name="jsmith", refs=[PlatformRef("idp", "u1", kind=EntityKind.USER)]
    )
    return [company, subunit, device, user]


class StoreContract:
    """Subclass as ``Test<Something>`` and implement :meth:`make_store`.

    ``make_store`` must return a fresh, empty store each time it is called.
    """

    def make_store(self) -> MappingStore:
        raise NotImplementedError("Return a fresh, empty store")

    # -- entities ---------------------------------------------------------------------

    def test_get_and_find_missing(self) -> None:
        store = self.make_store()
        assert store.get("nope") is None
        assert store.find("psa", "1", EntityKind.COMPANY) is None
        assert list(store.iter_entities()) == []

    def test_entities_round_trip_losslessly(self) -> None:
        store = self.make_store()
        for entity in sample_entities():
            store.save(entity)
            assert store.get(entity.canonical_id) == entity, entity.kind
        assert len(store.all()) == 4

    def test_find_by_ref_and_kind(self) -> None:
        store = self.make_store()
        entities = sample_entities()
        for e in entities:
            store.save(e)
        company, subunit, device, user = entities
        assert store.find("psa", "100", "company") == company
        assert store.find("rmm", "site-1", EntityKind.SUBUNIT) == subunit
        assert store.find("edr", "e-77", EntityKind.DEVICE) == device
        assert store.find("idp", "u1", EntityKind.USER) == user
        # the same platform and ID under another kind is a different ref
        assert store.find("rmm", "site-1", EntityKind.COMPANY) is None

    def test_iter_entities_filters_by_kind(self) -> None:
        store = self.make_store()
        for e in sample_entities():
            store.save(e)
        assert {e.kind for e in store.iter_entities()} == set(EntityKind)
        assert [e.kind for e in store.iter_entities(EntityKind.DEVICE)] == [EntityKind.DEVICE]
        assert [e.kind for e in store.iter_entities("subunit")] == [EntityKind.SUBUNIT]

    def test_save_replaces_refs(self) -> None:
        store = self.make_store()
        e = store.create(PlatformRef("psa", "1", "One"))
        e.refs = [PlatformRef("rmm", "r1", "One")]
        store.save(e)
        assert store.find("psa", "1") is None
        assert store.find("rmm", "r1") == e

    def test_returned_entities_are_copies(self) -> None:
        store = self.make_store()
        e = store.create(PlatformRef("psa", "1", "One"))
        e.name = "changed"
        e.refs.append(PlatformRef("rmm", "r1"))
        fresh = store.require(e.canonical_id)
        assert fresh.name == "One"
        assert len(fresh.refs) == 1

    def test_delete(self) -> None:
        store = self.make_store()
        e = store.create(PlatformRef("psa", "1", "One"))
        store.delete(e.canonical_id)
        store.delete(e.canonical_id)  # missing IDs are ignored
        assert store.get(e.canonical_id) is None
        assert store.find("psa", "1") is None
        store.create(PlatformRef("psa", "1", "One again"))  # the ref is free again

    # -- one ref, one entity ----------------------------------------------------------

    def test_ref_cannot_belong_to_two_entities(self) -> None:
        store = self.make_store()
        store.create(PlatformRef("psa", "1", "One"))
        other = Entity(name="Other", refs=[PlatformRef("psa", "1", "One")])
        _raises(MappingConflictError, lambda: store.save(other))
        b = store.create(PlatformRef("psa", "2", "Two"))
        _raises(MappingConflictError, lambda: store.link(b.canonical_id, PlatformRef("psa", "1")))
        _raises(MappingConflictError, lambda: store.create(PlatformRef("psa", "1")))
        assert store.require(b.canonical_id).refs == [PlatformRef("psa", "2", "Two")]

    def test_link_relinks_and_unlink(self) -> None:
        store = self.make_store()
        e = store.create(PlatformRef("psa", "1", "One"))
        store.link(e.canonical_id, PlatformRef("rmm", "r1", "ONE", attributes={"v": 1}))
        store.link(e.canonical_id, PlatformRef("rmm", "r1", "ONE", attributes={"v": 2}))
        got = store.require(e.canonical_id)
        assert [r.attributes for r in got.refs_for("rmm")] == [{"v": 2}]
        assert store.resolve("psa", "1", "rmm") == "r1"
        assert [x.canonical_id for x in store.missing_on("edr")] == [e.canonical_id]
        after = store.unlink(PlatformRef("rmm", "r1"))
        assert after is not None and after.platforms == {"psa"}
        assert store.unlink(PlatformRef("rmm", "r1")) is None

    # -- decisions --------------------------------------------------------------------

    def test_decisions_persist(self) -> None:
        store = self.make_store()
        a, b = PlatformRef("psa", "1"), PlatformRef("rmm", "r1")
        rejection = Decision.between(b, a, Verdict.DIFFERENT, note="Two clients, one name")
        store.save_decision(rejection)
        assert list(store.iter_decisions()) == [rejection]
        assert list(store.iter_decisions(EntityKind.DEVICE)) == []
        assert store.rejected_keys(a) == {b.key}
        confirmation = Decision.between(a, b, Verdict.SAME)
        store.save_decision(confirmation)  # same pair: replaces
        assert list(store.iter_decisions()) == [confirmation]
        assert store.rejected_keys(a) == set()
        store.delete_decision(confirmation)
        store.delete_decision(confirmation)
        assert list(store.iter_decisions()) == []

    def test_decisions_survive_entity_changes(self) -> None:
        store = self.make_store()
        e = store.create(PlatformRef("psa", "1"))
        d = Decision.between(PlatformRef("psa", "1"), PlatformRef("rmm", "r9"))
        store.save_decision(d)
        store.delete(e.canonical_id)
        assert list(store.iter_decisions()) == [d]

    # -- relationships ----------------------------------------------------------------

    def test_relationships_persist(self) -> None:
        store = self.make_store()
        company = store.create(PlatformRef("psa", "1", "Acme"))
        sites = [
            store.create(PlatformRef("rmm", f"s{i}", f"Site {i}", kind=EntityKind.SUBUNIT))
            for i in range(3)
        ]
        rels = [
            Relationship(s.canonical_id, REL_COMPANY, company.canonical_id, role)
            for s, role in zip(sites, ["primary", "branch", None])
        ]
        for rel in rels:
            store.save_relationship(rel)
        assert sorted(store.iter_relationships(), key=lambda r: r.from_id) == sorted(
            rels, key=lambda r: r.from_id
        )
        assert len(store.relationships_of(to_id=company.canonical_id)) == 3
        changed = Relationship(sites[2].canonical_id, REL_COMPANY, company.canonical_id, "branch")
        store.save_relationship(changed)  # same key: replaces
        assert store.relationships_of(from_id=sites[2].canonical_id) == [changed]
        store.delete_relationship(changed)
        store.delete_relationship(changed)
        assert len(list(store.iter_relationships())) == 2

    def test_delete_drops_relationships(self) -> None:
        store = self.make_store()
        company = store.create(PlatformRef("psa", "1", "Acme"))
        site = store.create(PlatformRef("rmm", "s1", kind=EntityKind.SUBUNIT))
        store.save_relationship(Relationship(site.canonical_id, REL_COMPANY, company.canonical_id))
        store.delete(company.canonical_id)
        assert list(store.iter_relationships()) == []


def _raises(exc: type[BaseException], fn: Callable[[], object]) -> None:
    try:
        fn()
    except exc:
        return
    raise AssertionError(f"expected {exc.__name__}")


def _contract_tests() -> Iterator[str]:
    for name in sorted(dir(StoreContract)):
        if name.startswith("test_"):
            yield name


def run_store_contract(factory: Callable[[], MappingStore]) -> dict[str, str]:
    """Run every contract check without pytest. Returns ``{test name: traceback}``.

    An empty dict means the store passes. ``factory`` must return a fresh, empty store.
    """

    class _Runner(StoreContract):
        def make_store(self) -> MappingStore:
            return factory()

    runner = _Runner()
    failures: dict[str, str] = {}
    for name in _contract_tests():
        try:
            getattr(runner, name)()
        except Exception:  # noqa: BLE001 - report every failure
            failures[name] = traceback.format_exc()
    return failures


__all__ = [
    "StoreContract",
    "run_store_contract",
    "sample_company",
    "sample_device",
    "sample_entities",
    "sample_merged_device",
    "sample_subunit",
]
