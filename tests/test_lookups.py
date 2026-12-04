import warnings
from datetime import datetime, timezone

import pytest

from mspcrosswalk import (
    CROSSWALK,
    MANUAL,
    REL_COMPANY,
    REL_PARENT,
    UNMAPPED,
    Company,
    Crosswalk,
    Device,
    Entity,
    EntityKind,
    Hardware,
    IdentityConflictWarning,
    NetworkInterfaces,
    NotFoundError,
    OperatingSystem,
    PlatformRef,
    Subunit,
    ValidationError,
)


def device_ref(platform, native_id, **fields):
    company = fields.pop("company_id", None)
    raw = fields.pop("raw", None)
    record = Device(**fields)
    if raw:
        record.set_raw(platform, raw)
    attrs = {"company_id": company} if company else {}
    return PlatformRef(platform, native_id, fields.get("hostname"), record=record, attributes=attrs)


@pytest.fixture
def cw():
    cw = Crosswalk(fill_order=["itglue", "threatlocker"])
    nc = device_ref(
        "ncentral",
        "123",
        hostname="ACME-PC01",
        serial="5CG1",
        os=OperatingSystem(name="Windows 11 Pro"),
        raw={"deviceClass": "Workstations - Windows"},
    )
    entity = cw.store.create(nc)
    cw.store.link(
        entity.canonical_id,
        device_ref(
            "itglue",
            "9001",
            hostname="acme-pc01",
            serial="5CG1",
            os=OperatingSystem(name="Windows 10 Pro", version="22H2"),
            hardware=Hardware(manufacturer="HP"),
            raw={"configuration_type": "Workstation"},
        ),
    )
    return cw


def test_anchor_wins_and_gaps_are_filled(cw):
    d = cw.get_device(ncentral="123")
    assert isinstance(d, Device)
    assert d.hostname == "ACME-PC01" and d.source_of("hostname") == "ncentral"
    assert d.os.name == "Windows 11 Pro" and d.source_of("os.name") == "ncentral"
    assert d.os.version == "22H2" and d.source_of("os.version") == "itglue"
    assert d.hardware.manufacturer == "HP" and d.source_of("hardware.manufacturer") == "itglue"
    assert d.sources["itglue"].os.name == "Windows 10 Pro"
    assert d.sources["ncentral"].os.name == "Windows 11 Pro"
    assert ("os.name", "ncentral", "itglue") in d.conflicts
    assert ("hostname", "ncentral", "itglue") in d.conflicts
    assert d.unlinked_platforms == ["threatlocker"]
    assert set(d.raw) == {"ncentral", "itglue"}
    assert d.entity_id == cw.store.find("ncentral", "123", "device").canonical_id


def test_other_anchor_flips_precedence(cw):
    d = cw.get_device(itglue="9001", fill_order=["ncentral"])
    assert d.os.name == "Windows 10 Pro" and d.source_of("os.name") == "itglue"
    assert d.conflicts[0].kept == "itglue"


def test_fill_order_override_and_anchor_only(cw):
    d = cw.get_device(ncentral="123", fill_order=[])
    assert d.os.version is None and d.sources.keys() == {"ncentral"}
    assert d.unlinked_platforms == [] and d.conflicts == []
    d = cw.get_device(ncentral="123", fill_order=["threatlocker", "ncentral"])
    assert d.unlinked_platforms == ["threatlocker"]


def test_result_round_trips(cw):
    d = cw.get_device(ncentral="123")
    assert Device.from_json(d.to_json()) == d


def test_missing_anchor_raises_and_never_searches(cw):
    with pytest.raises(NotFoundError):
        cw.get_device(ncentral="999")
    with pytest.raises(NotFoundError):
        cw.get_device(threatlocker="123")  # not linked there: no guessing
    with pytest.raises(NotFoundError):
        cw.get_company(ncentral="123")  # it's a device, not a company


def test_exactly_one_platform_id(cw):
    with pytest.raises(ValidationError):
        cw.get_device()
    with pytest.raises(ValidationError):
        cw.get_device(ncentral="123", itglue="9001")


def test_identity_conflict_warns():
    cw = Crosswalk(fill_order=["edr"])
    e = cw.store.create(
        device_ref(
            "rmm", "1", serial="AAA", network=NetworkInterfaces(mac_addresses=["aa:bb:cc:00:00:01"])
        )
    )
    cw.store.link(
        e.canonical_id,
        device_ref(
            "edr", "x", serial="BBB", network=NetworkInterfaces(mac_addresses=["AA-BB-CC-00-00-02"])
        ),
    )
    with pytest.warns(IdentityConflictWarning) as caught:
        d = cw.get_device(rmm="1")
    messages = " ".join(str(w.message) for w in caught)
    assert "serial" in messages and "network.mac_addresses" in messages
    assert d.serial == "AAA"
    assert {c.path for c in d.identity_conflicts} == {"serial", "network.mac_addresses"}


def test_identity_fields_that_agree_after_normalising_do_not_warn():
    cw = Crosswalk(fill_order=["edr"])
    e = cw.store.create(
        device_ref(
            "rmm",
            "1",
            serial="5cg 1",
            network=NetworkInterfaces(mac_addresses=["aa:bb:cc:00:00:01", "aa:bb:cc:00:00:09"]),
        )
    )
    cw.store.link(
        e.canonical_id,
        device_ref(
            "edr",
            "x",
            serial="5CG1",
            network=NetworkInterfaces(mac_addresses=["AA-BB-CC-00-00-01"]),
        ),
    )
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        d = cw.get_device(rmm="1")
    assert len(d.conflicts) == 2  # still reported, just not a likely mislink


def test_company_primary_domain_conflict_warns():
    cw = Crosswalk(fill_order=["docs"])
    e = cw.store.create(PlatformRef("psa", "1", record=Company(name="A", primary_domain="a.com")))
    cw.store.link(
        e.canonical_id, PlatformRef("docs", "2", record=Company(primary_domain="www.b.com"))
    )
    with pytest.warns(IdentityConflictWarning):
        cw.get_company(psa="1")


def test_refs_without_records_still_assemble():
    cw = Crosswalk(fill_order=["rmm"])
    e = cw.store.create(PlatformRef("psa", "1", "Acme Pty Ltd"))
    cw.store.link(e.canonical_id, PlatformRef("rmm", "s", "ACME"))
    c = cw.get_company(psa="1")
    assert c.name == "Acme Pty Ltd" and c.source_of("name") == "psa"
    assert c.conflicts == [("name", "psa", "rmm")]
    d = Crosswalk().store.create(PlatformRef("rmm", "d", "PC-1", kind="device"))
    assert d.kind is EntityKind.DEVICE


def test_user_kind_has_no_archetype_yet():
    cw = Crosswalk()
    cw.store.create(PlatformRef("idp", "u", kind=EntityKind.USER))
    with pytest.raises(ValidationError):
        cw.get(EntityKind.USER, "idp", "u")


def test_assemble_with_explicit_anchor_ref_and_missing_platform(cw):
    entity = cw.store.find("ncentral", "123", "device")
    assert cw.assemble(entity, entity.refs[1], fill_order=[]).os.name == "Windows 10 Pro"
    with pytest.raises(NotFoundError):
        cw.assemble(entity, "datto")


# -- manual values ----------------------------------------------------------------------


def test_manual_values_fill_gaps_and_persist(cw):
    entity = cw.store.find("ncentral", "123", "device")
    cw.set_manual(entity.canonical_id, "hardware.warranty_expiry", "2028-06-30")
    cw.set_manual(entity.canonical_id, "os.name", "Windows 12")  # anchor already has one
    cw.set_manual(entity.canonical_id, "last_seen", datetime(2026, 1, 1, tzinfo=timezone.utc))
    d = cw.get_device(ncentral="123")
    assert str(d.hardware.warranty_expiry) == "2028-06-30"
    assert d.source_of("hardware.warranty_expiry") == MANUAL
    assert d.last_seen == datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert d.os.name == "Windows 11 Pro"
    assert ("os.name", "ncentral", MANUAL) in d.conflicts
    cw.set_manual(entity.canonical_id, "os.name", None)
    assert "os.name" not in cw.store.require(entity.canonical_id).manual
    with pytest.raises(ValidationError):
        cw.set_manual(entity.canonical_id, "nope", 1)


# -- relationships ----------------------------------------------------------------------


@pytest.fixture
def estate():
    """One company on the PSA and RMM; three RMM sites (subunits); devices under them."""
    cw = Crosswalk()
    company = cw.store.create(PlatformRef("psa", "100", "Acme", record=Company(name="Acme")))
    cw.store.link(company.canonical_id, PlatformRef("rmm", "acct-1", "Acme"))
    sites = []
    for i, name in enumerate(["Head office", "Warehouse", "Lab"]):
        sites.append(
            cw.store.create(
                PlatformRef(
                    "rmm",
                    f"site-{i}",
                    name,
                    record=Subunit(name=name),
                    attributes={"company_id": "acct-1"},
                )
            )
        )
    cw.store.save(
        Entity(
            kind="subunit",
            canonical_id=sites[2].canonical_id,
            name="Lab",
            refs=[
                PlatformRef(
                    "rmm",
                    "site-2",
                    "Lab",
                    record=Subunit(name="Lab"),
                    attributes={"company_id": "acct-1", "parent_id": "site-0"},
                )
            ],
        )
    )
    dev = cw.store.create(
        PlatformRef(
            "rmm",
            "d1",
            "PC1",
            record=Device(hostname="PC1"),
            attributes={"company_id": "acct-1", "subunit_id": "site-1"},
        )
    )
    return cw, company, sites, dev


def test_relations_resolve_from_native_ids_without_sync(estate):
    cw, company, sites, dev = estate
    s = cw.get_subunit(rmm="site-2")
    assert s.company_id == company.canonical_id and s.source_of("company_id") == "rmm"
    assert s.parent == sites[0].canonical_id
    d = cw.get_device(rmm="d1")
    assert d.company_id == company.canonical_id
    assert d.subunit_id == sites[1].canonical_id


def test_sync_relationships_and_subunits_of(estate):
    cw, company, sites, dev = estate
    created = cw.sync_relationships()
    assert {(r.from_id, r.relation) for r in created} == {
        (sites[0].canonical_id, REL_COMPANY),
        (sites[1].canonical_id, REL_COMPANY),
        (sites[2].canonical_id, REL_COMPANY),
        (sites[2].canonical_id, REL_PARENT),
        (dev.canonical_id, REL_COMPANY),
        (dev.canonical_id, "subunit"),
    }
    assert cw.sync_relationships() == []  # idempotent
    assert [e.name for e in cw.subunits_of(company.canonical_id)] == [
        "Head office",
        "Lab",
        "Warehouse",
    ]
    s = cw.get_subunit(rmm="site-0")
    assert s.company_id == company.canonical_id and s.source_of("company_id") == CROSSWALK


def test_roles_on_one_to_many_links(estate):
    cw, company, sites, _ = estate
    other = cw.store.create(PlatformRef("psa", "200", "Acme Holdings"))
    cw.relate(sites[0].canonical_id, REL_COMPANY, company.canonical_id, role="primary")
    cw.relate(sites[1].canonical_id, REL_COMPANY, company.canonical_id, role="branch")
    cw.relate(sites[1].canonical_id, REL_COMPANY, other.canonical_id, role="primary")
    assert [e.name for e in cw.subunits_of(company.canonical_id, role="branch")] == ["Warehouse"]
    # several company links: the primary one wins
    assert cw.get_subunit(rmm="site-1").company_id == other.canonical_id
    cw.unrelate(sites[1].canonical_id, REL_COMPANY, other.canonical_id)
    assert cw.get_subunit(rmm="site-1").company_id == company.canonical_id
    with pytest.raises(NotFoundError):
        cw.relate("missing", REL_COMPANY, company.canonical_id)


# -- find and count -------------------------------------------------------------------


@pytest.fixture
def table():
    cw = Crosswalk()
    a = cw.store.create(PlatformRef("ncentral", "1", "BCorp Pty Ltd"))
    cw.store.link(a.canonical_id, PlatformRef("threatlocker", "t1", "B Corp"))
    cw.store.create(PlatformRef("ncentral", "2", "bcorp holdings"))
    cw.store.create(PlatformRef("psa", "3", "Acme"))
    return cw


def test_find_companies(table):
    names = lambda es: [e.name for e in es]  # noqa: E731
    assert names(table.find_companies(name_like="bcorp*")) == ["bcorp holdings", "BCorp Pty Ltd"]
    assert names(table.find_companies(name_like="b corp")) == ["BCorp Pty Ltd"]  # ref name
    assert names(table.find_companies(name_like="bcorp")) == []  # no wildcard: exact
    assert names(table.find_companies(linked_on="ncentral", not_linked_on="threatlocker")) == [
        "bcorp holdings"
    ]
    assert names(table.find_companies(linked_on=["ncentral", "threatlocker"])) == ["BCorp Pty Ltd"]
    assert names(table.find_companies(ncentral_id="1")) == ["BCorp Pty Ltd"]
    assert names(table.find_companies(ncentral_id=2)) == ["bcorp holdings"]
    assert table.find_devices() == [] and table.find_subunits() == []
    with pytest.raises(ValidationError):
        table.find_companies(ncentral="1")


def test_count_by(table):
    devices = [
        PlatformRef("ncentral", f"d{i}", kind="device", attributes={"company_id": "1"})
        for i in range(3)
    ] + [
        PlatformRef("ncentral", "d9", kind="device", attributes={"company_id": "2"}),
        PlatformRef("ncentral", "dx", kind="device", attributes={"company_id": "404"}),
        PlatformRef("ncentral", "dy", kind="device"),
    ]
    assert table.count_by(devices, to="threatlocker") == {"t1": 3, UNMAPPED: 3}
    by_canonical = table.count_by(devices)
    assert sorted(by_canonical.values()) == [1, 2, 3]
