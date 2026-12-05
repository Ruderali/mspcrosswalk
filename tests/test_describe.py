import inspect
import json
from datetime import date

import pytest

from mspcrosswalk import (
    Company,
    Crosswalk,
    Device,
    Hardware,
    NotFoundError,
    OperatingSystem,
    PlatformRef,
    Subunit,
    describe_company,
    describe_device,
    describe_subunit,
)


@pytest.fixture
def cw():
    cw = Crosswalk(fill_order=["itglue", "threatlocker"])
    company = cw.store.create(PlatformRef("ncentral", "100", "Acme", record=Company(name="Acme")))
    cw.store.link(
        company.canonical_id,
        PlatformRef(
            "itglue",
            "7",
            "Acme Pty Ltd",
            record=Company(name="Acme Pty Ltd", primary_domain="acme.example"),
        ),
    )
    site = PlatformRef(
        "ncentral",
        "501",
        "Head Office",
        record=Subunit(name="Head Office"),
        attributes={"company_id": "100"},
    )
    cw.store.create(site)
    nc = Device(hostname="ACME-PC01", serial="5CG1", os=OperatingSystem(name="Windows 11 Pro"))
    nc.set_raw("ncentral", {"deviceClass": "Workstations - Windows"})
    device = cw.store.create(
        PlatformRef("ncentral", "123", "ACME-PC01", record=nc, attributes={"company_id": "100"})
    )
    cw.store.link(
        device.canonical_id,
        PlatformRef(
            "itglue",
            "9001",
            "acme-pc01",
            record=Device(
                hostname="acme-pc01",
                serial="5CG1",
                os=OperatingSystem(name="Windows 10 Pro", version="22H2"),
                hardware=Hardware(manufacturer="HP", purchase_date=date(2022, 3, 1)),
            ),
        ),
    )
    cw.sync_relationships()
    return cw


def test_describe_device_merges_and_reports(cw):
    out = describe_device(cw, "ncentral", "123")
    assert out["kind"] == "device"
    assert out["anchor"] == {"platform": "ncentral", "native_id": "123"}
    assert out["merged"]["hostname"] == "ACME-PC01"
    assert out["merged"]["os"]["version"] == "22H2"
    assert out["merged"]["hardware"]["purchase_date"] == "2022-03-01"
    assert out["field_sources"]["os.version"] == "itglue"
    assert out["field_sources"]["hostname"] == "ncentral"
    assert set(out["sources"]) == {"ncentral", "itglue"}
    assert out["sources"]["itglue"]["hostname"] == "acme-pc01"
    assert {"path": "hostname", "kept": "ncentral", "other": "itglue"} in out["conflicts"]
    assert out["unlinked_platforms"] == ["threatlocker"]
    assert out["merged"]["company_id"] == describe_company(cw, "ncentral", "100")["entity_id"]
    assert "raw" not in out


def test_results_are_json_safe(cw):
    for out in (
        describe_device(cw, "ncentral", "123", include_raw=True),
        describe_company(cw, "ncentral", "100"),
        describe_subunit(cw, "ncentral", "501"),
    ):
        assert json.loads(json.dumps(out)) == out
        assert "_type" not in out["merged"] and "sources" not in out["merged"]


def test_raw_on_request(cw):
    out = describe_device(cw, "ncentral", "123", include_raw=True)
    assert out["raw"]["ncentral"]["deviceClass"] == "Workstations - Windows"


def test_fill_order_override(cw):
    out = describe_device(cw, "ncentral", "123", fill_order=[])
    assert set(out["sources"]) == {"ncentral"}
    assert out["unlinked_platforms"] == []
    assert "version" not in out["merged"]["os"] or out["merged"]["os"]["version"] is None


def test_describe_company_and_subunit(cw):
    company = describe_company(cw, "itglue", "7")
    assert company["merged"]["name"] == "Acme Pty Ltd"
    assert company["merged"]["primary_domain"] == "acme.example"
    assert set(company["sources"]) == {"itglue"}
    sub = describe_subunit(cw, "ncentral", "501")
    assert sub["merged"]["name"] == "Head Office"
    assert sub["merged"]["company_id"] == describe_company(cw, "ncentral", "100")["entity_id"]


@pytest.mark.parametrize(
    "fn,kind_id", [(describe_company, "999"), (describe_subunit, "999"), (describe_device, "999")]
)
def test_unknown_anchor_raises(cw, fn, kind_id):
    with pytest.raises(NotFoundError):
        fn(cw, "ncentral", kind_id)


def test_wrong_kind_raises(cw):
    with pytest.raises(NotFoundError):
        describe_device(cw, "ncentral", "100")  # that's a company ID


def test_native_id_accepts_int(cw):
    assert describe_device(cw, "ncentral", 123)["anchor"]["native_id"] == "123"


def test_signatures_are_explicit():
    for fn in (describe_company, describe_subunit, describe_device):
        params = inspect.signature(fn).parameters
        assert list(params) == ["cw", "platform", "native_id", "fill_order", "include_raw"]
        assert all(p.kind is p.POSITIONAL_OR_KEYWORD for p in params.values())
        assert fn.__doc__ and "Raises:" in fn.__doc__
