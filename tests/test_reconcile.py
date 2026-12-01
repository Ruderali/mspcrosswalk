import io

import pytest

from mspcrosswalk import (
    EntityKind,
    MemoryStore,
    PlatformRef,
    ValidationError,
    apply_reasons,
    carry_forward_reasons,
    counts_by_company,
    read_csv,
    reconcile,
    to_csv,
)


def test_reconcile_statuses_and_sort():
    report = reconcile(
        {"a": 10, "b": 8, "c": 5, "d": 3},
        {"a": 10, "b": 10, "c": 4, "e": 7},
        names={"a": "Acme"},
        tolerance=1,
    )
    by = {r.company_id: r for r in report.rows}
    assert by["a"].status == "match" and by["a"].company_name == "Acme"
    assert by["b"].status == "under" and by["b"].variance == -2
    assert by["c"].status == "match"  # within tolerance
    assert by["d"].status == "missing_contract"
    assert by["e"].status == "missing_source" and by["e"].variance == -7
    assert report.rows[0].company_id == "e"
    assert {r.company_id for r in report.variances} == {"b", "d", "e"}
    assert report.total_variance == 26 - 31
    assert len(report.unexplained) == 3


def test_reconcile_over_and_reasons():
    report = reconcile({"a": 12}, {"a": 10}, reasons={"a": "two lab machines"})
    row = report.row("a")
    assert row.status == "over"
    assert report.unexplained == []


def test_negative_tolerance_rejected():
    with pytest.raises(ValidationError):
        reconcile({}, {}, tolerance=-1)


def test_csv_round_trip_with_human_reason(tmp_path):
    report = reconcile({"a": 12, "b": 3}, {"a": 10, "b": 3}, names={"a": "Acme, Inc"})
    path = tmp_path / "r.csv"
    text = to_csv(report, path)
    assert (
        text.splitlines()[0] == "company_id,company_name,observed,contracted,variance,status,reason"
    )
    # A human fills in the reason column
    edited = path.read_text().replace("over,", "over,awaiting contract change")
    path.write_text(edited)
    back = read_csv(path)
    assert back.row("a").reason == "awaiting contract change"
    assert back.row("a").company_name == "Acme, Inc"
    assert back.row("a").variance == 2
    assert carry_forward_reasons(back) == {"a": "awaiting contract change"}


def test_to_csv_file_object():
    buf = io.StringIO()
    to_csv(reconcile({"a": 1}, {"a": 1}), buf)
    assert "a,,1,1,0,match," in buf.getvalue()


def test_read_csv_missing_columns():
    with pytest.raises(ValidationError):
        read_csv(io.StringIO("foo,bar\n1,2\n"))


def test_apply_reasons_only_when_variance_unchanged():
    last = reconcile({"a": 12, "b": 5}, {"a": 10, "b": 4})
    last.row("a").reason = "known"
    last.row("b").reason = "also known"
    now = reconcile({"a": 12, "b": 7}, {"a": 10, "b": 4})
    apply_reasons(now, last)
    assert now.row("a").reason == "known"
    assert now.row("b").reason == ""


def test_counts_by_company_translates_ids():
    store = MemoryStore()
    e = store.create(PlatformRef("psa", "100", "Acme"))
    store.link(e.canonical_id, PlatformRef("rmm", "site-a", "Acme"))
    devices = [
        PlatformRef("rmm", f"d{i}", kind=EntityKind.DEVICE, attributes={"company_id": "site-a"})
        for i in range(3)
    ] + [
        PlatformRef("rmm", "x", kind=EntityKind.DEVICE, attributes={"company_id": "site-z"}),
        PlatformRef("rmm", "y", kind=EntityKind.DEVICE),
    ]
    counts = counts_by_company(devices, store=store, target_platform="psa")
    assert counts == {"100": 3, "__unmapped__": 2}
    raw = counts_by_company(devices, unmapped_key=None)
    assert raw == {"site-a": 3, "site-z": 1}
