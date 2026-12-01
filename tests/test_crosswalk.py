from dataclasses import dataclass

from mspcrosswalk import (
    Crosswalk,
    ExactIdMatcher,
    FuzzyMatcher,
    NameMatcher,
    PlatformAdapter,
    PlatformRef,
    RecordAdapter,
    SQLiteStore,
    StaticAdapter,
)


def test_ingest_creates_then_auto_links_deterministic():
    cw = Crosswalk(SQLiteStore())
    r1 = cw.ingest([PlatformRef("psa", "1", "Acme Pty Ltd"), PlatformRef("psa", "2", "Beta")])
    assert len(r1.created) == 2
    r2 = cw.ingest([PlatformRef("rmm", "s1", "ACME")])
    assert [s.matcher for s in r2.linked] == ["name"]
    assert cw.resolve("rmm", "s1", "psa") == "1"
    # second run: already mapped
    r3 = cw.ingest([PlatformRef("rmm", "s1", "ACME renamed")])
    assert len(r3.already_mapped) == 1


def test_fuzzy_is_never_auto_applied_and_confirm_links():
    cw = Crosswalk()
    cw.ingest([PlatformRef("psa", "1", "Smith & Jones Accounting")])
    result = cw.ingest([PlatformRef("docs", "9", "Smith Jones Accountants")])
    assert result.linked == [] and result.created == []
    [s] = result.needs_review
    assert s.matcher == "fuzzy" and not s.auto_apply
    assert cw.resolve("docs", "9", "psa") is None
    cw.confirm(s)
    assert cw.resolve("docs", "9", "psa") == "1"


def test_reject_creates_own_entity():
    cw = Crosswalk()
    cw.ingest([PlatformRef("psa", "1", "Smith & Jones Accounting")])
    [s] = cw.ingest([PlatformRef("docs", "9", "Smith Jones Accountants")]).suggestions
    e = cw.reject(s)
    assert e.native_id("docs") == "9" and e.native_id("psa") is None


def test_ambiguous_deterministic_matches_go_to_review():
    cw = Crosswalk(matchers=[NameMatcher()])
    cw.ingest([PlatformRef("psa", "1", "Acme"), PlatformRef("docs", "2", "Acme Ltd")])
    # psa 1 and docs 2 auto-linked into one entity; add a second psa Acme as its own entity
    cw.store.create(PlatformRef("psa", "3", "ACME Inc"))
    result = cw.ingest([PlatformRef("rmm", "s", "acme")])
    assert result.linked == []
    assert {s.entity_id for s in result.suggestions} and len(
        {s.entity_id for s in result.suggestions}
    ) == 2


def test_create_unmatched_false():
    cw = Crosswalk()
    result = cw.ingest([PlatformRef("psa", "1", "Solo")], create_unmatched=False)
    assert [r.native_id for r in result.unmatched] == ["1"]


def test_exact_id_matcher_in_crosswalk():
    cw = Crosswalk(matchers=[ExactIdMatcher("psa_id", candidate_platform="psa"), FuzzyMatcher()])
    cw.ingest([PlatformRef("psa", "77", "Totally Different Name")])
    r = cw.ingest([PlatformRef("rmm", "s", "Site 1", attributes={"psa_id": 77})])
    assert r.linked and cw.resolve("psa", "77", "rmm") == "s"


@dataclass
class FakeCompany:
    id: int
    companyName: str  # noqa: N815 - mirrors a vendor camelCase model
    web: str


def test_record_adapter_and_protocol():
    adapter = RecordAdapter(
        "psa",
        companies=lambda: [FakeCompany(1, "Acme", "acme.com"), {"id": 2, "companyName": "B"}],
        devices=lambda: [{"id": "d1", "hostname": "PC1", "company_id": 1}],
        company_fields={"native_id": "id", "name": "companyName", "domain": "web"},
    )
    assert isinstance(adapter, PlatformAdapter)
    companies = list(adapter.list_companies())
    assert companies[0].attributes == {"domain": "acme.com"}
    assert companies[1].attributes == {}
    [dev] = adapter.list_devices()
    assert dev.kind.value == "device" and dev.attributes["company_id"] == 1

    cw = Crosswalk()
    res = cw.ingest_adapter(adapter, devices=True)
    assert len(res.created) == 3
    docs = StaticAdapter(
        "docs", companies=[PlatformRef("docs", "x", "Docs", attributes={"domain": "acme.com"})]
    )
    res = cw.ingest_adapter(docs)
    assert res.linked and res.linked[0].matcher == "domain"
