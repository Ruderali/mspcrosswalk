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
