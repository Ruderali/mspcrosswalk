import pytest

from mspcrosswalk import (
    DomainMatcher,
    EntityKind,
    ExactIdMatcher,
    FuzzyMatcher,
    NameMatcher,
    PlatformRef,
    normalise_domain,
    normalise_name,
)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Acme Pty Ltd", "acme"),
        ("ACME PTY. LTD.", "acme"),
        ("The Acme Widget Co. Pty. Ltd.", "acme widget"),
        ("Smith & Jones Accounting", "smith and jones accounting"),
        ("Café Nero Limited", "cafe nero"),
        ("Northwind Traders, Inc.", "northwind traders"),
        ("", ""),
        (None, ""),
    ],
)
def test_normalise_name(raw, expected):
    assert normalise_name(raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("https://www.Example.com/about", "example.com"),
        ("admin@example.com.au", "example.com.au"),
        ("example.org:443", "example.org"),
        ("", ""),
    ],
)
def test_normalise_domain(raw, expected):
    assert normalise_domain(raw) == expected


def ref(platform, native_id, name=None, **attrs):
    return PlatformRef(platform, native_id, name, attributes=attrs)


def test_exact_id_matcher_uses_cross_reference_attribute():
    rmm = ref("rmm", "site-1", "Whatever", psa_company_id="42")
    psa_hit = ref("psa", "42", "Acme")
    psa_miss = ref("psa", "43", "Other")
    out = ExactIdMatcher("psa_company_id", candidate_platform="psa").match(rmm, [psa_hit, psa_miss])
    assert [s.candidate.native_id for s in out] == ["42"]
    assert out[0].confidence == 1.0 and out[0].auto_apply


def test_exact_id_matcher_attribute_to_attribute():
    a = ref("rmm", "d1", serial="ABC123")
    b = ref("edr", "x9", serial="abc123")
    out = ExactIdMatcher("serial", candidate_attr="serial").match(a, [b])
    assert len(out) == 1


def test_name_matcher_ignores_same_platform_and_other_kinds():
    a = ref("psa", "1", "Acme Pty Ltd")
    same_platform = ref("psa", "2", "ACME")
    device = PlatformRef("rmm", "3", "Acme", kind=EntityKind.DEVICE)
    hit = ref("rmm", "4", "acme limited")
    out = NameMatcher().match(a, [same_platform, device, hit])
    assert [s.candidate.native_id for s in out] == ["4"]
    assert out[0].auto_apply


def test_domain_matcher_shared_and_ignored():
    a = ref("psa", "1", "A", website="https://www.acme.com", email="x@gmail.com")
    b = ref("docs", "2", "B", domains=["acme.com", "acme.net"])
    c = ref("docs", "3", "C", email="y@gmail.com")
    out = DomainMatcher().match(a, [b, c])
    assert [s.candidate.native_id for s in out] == ["2"]
    assert "acme.com" in out[0].reason


def test_fuzzy_matcher_is_suggest_only():
    a = ref("psa", "1", "Smith & Jones Accounting")
    b = ref("docs", "2", "Smith Jones Accountants")
    out = FuzzyMatcher().match(a, [b])
    assert len(out) == 1
    assert out[0].auto_apply is False
    assert 0.75 <= out[0].confidence < 1.0


def test_fuzzy_matcher_threshold_and_exact_skip():
    a = ref("psa", "1", "Acme")
    far = ref("docs", "2", "Zenith Logistics")
    exact = ref("docs", "3", "ACME Pty Ltd")
    assert FuzzyMatcher().match(a, [far, exact]) == []


def test_fuzzy_word_order_swap():
    assert FuzzyMatcher.similarity("jones smith", "smith jones") == 1.0


# -- devices -------------------------------------------------------------------------

from mspcrosswalk import (  # noqa: E402
    Crosswalk,
    Device,
    HostnameMatcher,
    MacMatcher,
    MemoryStore,
    NetworkInterfaces,
    SerialMatcher,
    Verdict,
    normalise_hostname,
    normalise_mac,
    normalise_serial,
)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("ACME-CO", "acme-co"),  # the company normaliser would strip "co"
        (" PC01.corp.example ", "pc01"),
        ("10.0.0.5", "10.0.0.5"),
        ("", ""),
        (None, ""),
    ],
)
def test_normalise_hostname(raw, expected):
    assert normalise_hostname(raw) == expected


def test_company_normaliser_mangles_hostnames():
    assert normalise_name("ACME-CO") == "acme"


@pytest.mark.parametrize(
    "raw, expected",
    [(" 5cg 12 ", "5CG12"), ("To be filled by O.E.M.", ""), ("Default string", ""), (None, "")],
)
def test_normalise_serial(raw, expected):
    assert normalise_serial(raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("AA-BB-CC-DD-EE-FF", "aa:bb:cc:dd:ee:ff"),
        ("aabb.ccdd.eeff", "aa:bb:cc:dd:ee:ff"),
        ("00:00:00:00:00:00", ""),
        ("nonsense", ""),
        (None, ""),
    ],
)
def test_normalise_mac(raw, expected):
    assert normalise_mac(raw) == expected


def dev(platform, native_id, hostname=None, serial=None, macs=None, **attrs):
    net = NetworkInterfaces(mac_addresses=macs) if macs else None
    record = Device(hostname=hostname, serial=serial, network=net)
    return PlatformRef(platform, native_id, hostname, record=record, attributes=attrs)


def test_serial_and_mac_match_exactly_and_auto_apply():
    a = dev("rmm", "1", serial="5cg 123", macs=["AA-BB-CC-DD-EE-01"])
    b = dev("edr", "x", serial="5CG123")
    c = dev("docs", "y", macs=["aa:bb:cc:dd:ee:01"])
    d = PlatformRef("psa", "z", kind="device", attributes={"serial_number": "5CG123"})
    [s] = SerialMatcher().match(a, [b, c])
    assert s.candidate is b and s.auto_apply and s.confidence == 1.0
    [m] = MacMatcher().match(a, [b, c])
    assert m.candidate is c and m.auto_apply
    assert len(SerialMatcher().match(a, [d])) == 1  # attributes work too


def test_placeholder_serials_never_match():
    a = dev("rmm", "1", serial="To be filled by O.E.M.")
    b = dev("edr", "x", serial="To be filled by O.E.M.")
    assert SerialMatcher().match(a, [b]) == []


def test_device_matchers_ignore_companies_and_vice_versa():
    company = PlatformRef("psa", "1", "PC01")
    device = dev("rmm", "2", hostname="PC01")
    assert NameMatcher().match(device, [dev("edr", "3", hostname="PC01")]) == []
    assert SerialMatcher().match(company, [PlatformRef("rmm", "2", "PC01")]) == []
    assert FuzzyMatcher().match(device, [dev("edr", "3", hostname="PC01")]) == []


def test_hostname_matches_are_suggestions_scoped_by_company():
    cw = Crosswalk()
    acme = cw.store.create(PlatformRef("rmm", "c1", "Acme"))
    cw.store.link(acme.canonical_id, PlatformRef("edr", "o1", "Acme"))
    cw.store.create(PlatformRef("edr", "o2", "Beta"))
    hm = HostnameMatcher()
    hm.bind(cw.store)
    a = dev("rmm", "d1", hostname="RECEPTION", company_id="c1")
    same = dev("edr", "x1", hostname="reception.acme.local", company_id="o1")
    other = dev("edr", "x2", hostname="RECEPTION", company_id="o2")
    unknown = dev("edr", "x3", hostname="Reception")
    out = {s.candidate.native_id: s for s in hm.match(a, [same, other, unknown])}
    assert set(out) == {"x1", "x3"}
    assert out["x1"].confidence == 0.8 and not out["x1"].auto_apply
    assert out["x3"].confidence == 0.5


def test_ingest_devices_serial_links_hostname_only_suggests():
    cw = Crosswalk()
    cw.ingest([dev("rmm", "1", hostname="DESKTOP-AB12", serial="S1")])
    linked = cw.ingest([dev("edr", "x", hostname="desktop-ab12", serial="S1")])
    assert [s.matcher for s in linked.linked] == ["serial"]
    # no serial: hostname only, so a suggestion, never a link
    result = cw.ingest([dev("docs", "y", hostname="DESKTOP-AB12")])
    assert result.linked == [] and [s.matcher for s in result.suggestions] == ["hostname"]
    assert cw.resolve("docs", "y", "rmm", kind="device") is None


def test_rejections_are_stored_and_survive_a_rebuild():
    store = MemoryStore()
    cw = Crosswalk(store)
    cw.ingest([PlatformRef("psa", "1", "Smith & Jones Accounting")])
    [s] = cw.ingest([PlatformRef("docs", "9", "Smith Jones Accountants")]).suggestions
    cw.reject(s, note="different firms")
    assert cw.ingest([PlatformRef("docs", "9", "Smith Jones Accountants")]).suggestions == []
    [decision] = store.iter_decisions()
    assert decision.verdict is Verdict.DIFFERENT and decision.note == "different firms"

    # Rebuild the identity table from scratch, keeping only the decisions.
    rebuilt = MemoryStore()
    rebuilt.save_decision(decision)
    cw2 = Crosswalk(rebuilt)
    cw2.ingest([PlatformRef("psa", "1", "Smith & Jones Accounting")])
    result = cw2.ingest([PlatformRef("docs", "9", "Smith Jones Accountants")])
    assert result.suggestions == [] and len(result.created) == 1


def test_confirmations_relink_after_a_rebuild():
    cw = Crosswalk()
    cw.ingest([PlatformRef("psa", "1", "Smith & Jones Accounting")])
    [s] = cw.ingest([PlatformRef("docs", "9", "Smith Jones Accountants")]).suggestions
    cw.confirm(s)
    [decision] = cw.store.iter_decisions()
    assert decision.verdict is Verdict.SAME

    rebuilt = MemoryStore()
    rebuilt.save_decision(decision)
    cw2 = Crosswalk(rebuilt)
    cw2.ingest([PlatformRef("psa", "1", "Smith & Jones Accounting")])
    result = cw2.ingest([PlatformRef("docs", "9", "Smith Jones Accountants")])
    assert [s.matcher for s in result.linked] == ["decision"]
    assert cw2.resolve("docs", "9", "psa") == "1"


def test_reject_unlinks_an_automatic_link():
    cw = Crosswalk()
    cw.ingest([dev("rmm", "1", serial="CLONED")])
    r = cw.ingest([dev("edr", "x", serial="CLONED")])  # a cloned VM: false link
    [s] = r.linked
    entity = cw.reject(s)
    assert entity.platforms == {"edr"}
    assert cw.resolve("edr", "x", "rmm", kind="device") is None
    assert cw.suggest(dev("edr", "x", serial="CLONED")) == []


def test_reject_when_ref_already_elsewhere_keeps_it():
    cw = Crosswalk()
    a = cw.store.create(PlatformRef("psa", "1", "Smith & Jones Accounting"))
    cw.store.create(PlatformRef("docs", "9", "Smith Jones Accountants"))
    [s] = cw.suggest(PlatformRef("docs", "9", "Smith Jones Accountants"))
    assert s.entity_id == a.canonical_id
    kept = cw.reject(s)
    assert kept.native_id("docs") == "9" and len(cw.store.all()) == 2
