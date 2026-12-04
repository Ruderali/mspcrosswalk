import enum
import json
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Optional

import pytest

from mspcrosswalk import (
    Address,
    Agent,
    Company,
    CompanyRole,
    Conflict,
    Decision,
    Device,
    DeviceType,
    Entity,
    EntityKind,
    Firmware,
    Hardware,
    MatchSuggestion,
    Model,
    NetworkInterfaces,
    OperatingSystem,
    Ownership,
    PlatformRef,
    Relationship,
    Subunit,
    SubunitKind,
    ValidationError,
    Verdict,
    json_safe,
)
from mspcrosswalk.models import is_json_native, registered_types
from mspcrosswalk.testing import (
    sample_company,
    sample_device,
    sample_entities,
    sample_merged_device,
    sample_subunit,
)


def _samples():
    a, b = PlatformRef("psa", "1", "A"), PlatformRef("rmm", "r", "B", attributes={"x": [1]})
    return {
        "address": Address(city="Sydney", country="Australia"),
        "agent": Agent(agent_version="1", online=False, last_user="u"),
        "company": sample_company(),
        "decision": Decision.between(a, b, Verdict.SAME, note="checked"),
        "device": sample_merged_device(),
        "entity": sample_entities()[2],
        "firmware": Firmware(version="7.2"),
        "hardware": Hardware(ram_bytes=1024, warranty_expiry=date(2027, 1, 2), virtual=True),
        "match_suggestion": MatchSuggestion(a, b, "name", 0.9, entity_id="e1", reason="r"),
        "network_interfaces": NetworkInterfaces(ip_addresses=[], mac_addresses=["aa"]),
        "operating_system": OperatingSystem(name="Linux", architecture="arm64"),
        "platform_ref": PlatformRef("rmm", "d1", record=sample_device(), attributes={"a": 1}),
        "relationship": Relationship("x", "company", "y", role="primary"),
        "subunit": sample_subunit(),
    }


def test_every_registered_model_has_a_sample():
    library_types = {
        name
        for name, cls in registered_types().items()
        if cls.__module__.startswith("mspcrosswalk")
    }
    assert library_types == set(_samples())


@pytest.mark.parametrize("type_name", sorted(_samples()))
def test_round_trip_is_lossless(type_name):
    obj = _samples()[type_name]
    cls = type(obj)
    data = obj.to_dict()
    assert data["_type"] == type_name and data["_v"] == cls.VERSION
    assert is_json_native(data)
    assert json.loads(json.dumps(data)) == data
    assert cls.from_dict(data) == obj
    assert cls.from_json(obj.to_json()) == obj
    assert Model.from_dict(data) == obj  # dispatch on _type
    assert cls.from_dict(json.loads(obj.to_json(sort_keys=True, indent=2))) == obj


def test_empty_models_round_trip():
    for cls in (Company, Subunit, Device, Hardware, Agent):
        assert cls.from_dict(cls().to_dict()) == cls()


def test_values_are_json_safe():
    d = Device(
        device_type=DeviceType.SERVER,
        last_seen=datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        hardware=Hardware(warranty_expiry=date(2027, 1, 1)),
    )
    data = d.to_dict()
    assert data["device_type"] == "server"
    assert data["last_seen"] == "2026-01-02T03:04:05+00:00"
    assert data["hardware"]["warranty_expiry"] == "2027-01-01"
    assert data["hardware"]["_type"] == "hardware"


def test_naive_datetime_stays_naive():
    d = Device(last_seen=datetime(2026, 1, 2, 3, 4, 5))
    assert Device.from_dict(d.to_dict()).last_seen.tzinfo is None


def test_z_suffix_is_accepted():
    d = Device.from_dict({"_type": "device", "_v": 1, "last_seen": "2026-01-02T03:04:05Z"})
    assert d.last_seen == datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def test_conflicts_serialise_as_lists_and_compare_as_tuples():
    d = Device(conflicts=[Conflict("os.name", "ncentral", "itglue")])
    assert d.to_dict()["conflicts"] == [["os.name", "ncentral", "itglue"]]
    assert Device.from_dict(d.to_dict()).conflicts == [("os.name", "ncentral", "itglue")]


def test_wrong_type_is_rejected():
    with pytest.raises(ValidationError, match="_type 'company'"):
        Device.from_dict(Company().to_dict())
    with pytest.raises(ValidationError):
        Model.from_dict({"_type": "nope", "_v": 1})
    with pytest.raises(ValidationError, match="abstract"):
        Model.from_dict({"x": 1})


def test_newer_version_is_rejected():
    data = Device().to_dict()
    data["_v"] = 99
    with pytest.raises(ValidationError, match="newer"):
        Device.from_dict(data)


def test_older_version_without_migration_is_rejected():
    data = Device().to_dict()
    data["_v"] = 0
    with pytest.raises(ValidationError, match="no migration"):
        Device.from_dict(data)


def test_unknown_keys_are_rejected():
    data = Device().to_dict()
    data["hostnme"] = "typo"
    with pytest.raises(ValidationError, match="hostnme"):
        Device.from_dict(data)


def test_bad_values_are_rejected():
    with pytest.raises(ValidationError):
        Device.from_dict({"device_type": "toaster"})
    with pytest.raises(ValidationError):
        Device.from_dict({"last_seen": "yesterday"})
    with pytest.raises(ValidationError):
        Device.from_dict({"hardware": "HP"})
    with pytest.raises(ValidationError):
        Device.from_json("{not json")
    with pytest.raises(ValidationError):
        Device.from_dict([])  # type: ignore[arg-type]


def test_non_json_native_raw_is_refused_on_to_dict():
    d = Device()
    d.raw["x"] = {"when": datetime(2026, 1, 1)}
    with pytest.raises(ValidationError, match="json_safe"):
        d.to_dict()


def test_set_raw_converts_with_json_safe():
    class Colour(enum.Enum):
        RED = "red"

    @dataclass
    class ClientModel:
        id: int
        seen: datetime
        colour: Colour
        tags: tuple
        _client: Optional[object] = None

    d = Device()
    d.set_raw("rmm", ClientModel(1, datetime(2026, 1, 1), Colour.RED, ("a",), object()))
    assert d.raw["rmm"] == {"id": 1, "seen": "2026-01-01T00:00:00", "colour": "red", "tags": ["a"]}
    assert Device.from_dict(d.to_dict()) == d
    with pytest.raises(ValidationError):
        d.set_raw("x", [1, 2])


def test_json_safe_odds_and_ends():
    assert json_safe({1: {3, 2}, "_private": 1}) == {"1": [2, 3]}
    assert json_safe(float("nan")) == "nan"
    assert json_safe(object.__new__(type("X", (), {"__str__": lambda s: "x"}))) == "x"
    assert json_safe(Firmware(version="1")) == {"_type": "firmware", "_v": 1, "version": "1"}


def test_set_field_creates_facets_and_records_source():
    d = Device()
    d.set_field("os.name", "Windows 11 Pro")
    d.set_field("last_seen", "2026-01-01T00:00:00+00:00", source="ncentral")
    d.set_field("device_type", "server")
    assert d.os == OperatingSystem(name="Windows 11 Pro")
    assert d.last_seen == datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert d.device_type is DeviceType.SERVER
    assert d.source_of("os.name") == "manual"
    assert d.source_of("last_seen") == "ncentral"
    d.set_field("os.name", None)
    assert d.source_of("os.name") is None


def test_fill_field_only_fills_gaps():
    c = Company(name="Acme")
    assert c.fill_field("name", "Other") is False
    assert c.fill_field("phone", "") is False
    assert c.fill_field("phone", "123") is True
    assert c.phone == "123" and c.source_of("phone") == "manual"
    assert c.fill_field("address.city", "Perth") is True
    assert c.address == Address(city="Perth")


def test_bad_paths():
    d = Device()
    for path in ("nope", "os.nope", "hostname.x", "sources", "os"):
        with pytest.raises(ValidationError):
            d.set_field(path, "x")
    with pytest.raises(ValidationError):
        d.get_field("nope")
    assert d.get_field("os.name") is None


def test_leaves_flatten_facets_and_skip_bookkeeping():
    d = Device(
        hostname="pc", os=OperatingSystem(name="x"), network=NetworkInterfaces(ip_addresses=[])
    )
    d.entity_id = "e"
    d.raw["p"] = {"a": 1}
    assert d.leaves() == {"hostname": "pc", "os.name": "x"}


def test_platform_ref_kind_follows_record():
    assert PlatformRef("p", "1", record=Device()).kind is EntityKind.DEVICE
    assert PlatformRef("p", "1").kind is EntityKind.COMPANY
    assert PlatformRef("p", 7).native_id == "7"
    with pytest.raises(ValidationError):
        PlatformRef("p", "1", kind="company", record=Device())
    with pytest.raises(ValidationError):
        PlatformRef("", "1")
    with pytest.raises(ValidationError):
        PlatformRef("p", "")
    with pytest.raises(ValidationError):
        EntityKind.coerce("planet")


def test_ref_attributes_are_made_json_safe():
    r = PlatformRef("p", "1", attributes={"when": date(2026, 1, 1), "ids": (1, 2)})
    assert r.attributes == {"when": "2026-01-01", "ids": [1, 2]}


def test_decision_pair_is_sorted_and_validated():
    a, b = PlatformRef("rmm", "1"), PlatformRef("psa", "2")
    d1, d2 = Decision.between(a, b), Decision.between(b, a)
    assert d1.key == d2.key
    assert d1.verdict is Verdict.DIFFERENT
    assert d1.other(a.key) == b.key and d1.other(("company", "x", "y")) is None
    with pytest.raises(ValidationError):
        Decision.between(a, PlatformRef("rmm", "1"))
    with pytest.raises(ValidationError):
        Decision.between(a, PlatformRef("psa", "2", kind="device"))


def test_relationship_validation():
    with pytest.raises(ValidationError):
        Relationship("a", "company", "a")
    with pytest.raises(ValidationError):
        Relationship("a", "", "b")


def test_enums_have_vocabulary_values():
    assert [r.value for r in CompanyRole] == ["client", "vendor", "prospect", "self"]
    assert [k.value for k in SubunitKind] == ["location", "device_class", "department", "other"]


def test_entity_helpers():
    e = Entity(refs=[PlatformRef("a", "1"), PlatformRef("a", "2"), PlatformRef("b", "3")])
    assert e.native_id("a") == "1" and e.native_id("z") is None
    assert [r.native_id for r in e.refs_for("a")] == ["1", "2"]
    assert e.platforms == {"a", "b"}


def test_device_v1_payloads_upgrade():
    """0.2.0 wrote Device and Hardware as version 1, with older device type names."""
    old = {
        "_type": "device",
        "_v": 1,
        "hostname": "vm1",
        "device_type": "virtual",
        "hardware": {"_type": "hardware", "_v": 1, "model": "VMware7,1", "virtual": True},
        "sources": {"rmm": {"_type": "device", "_v": 1, "device_type": "hypervisor"}},
    }
    d = Device.from_dict(old)
    assert d.device_type is DeviceType.VIRTUAL_MACHINE
    assert d.hardware.model == "VMware7,1" and d.hardware.end_of_life is None
    assert d.sources["rmm"].device_type is DeviceType.HYPERVISOR_HOST
    assert d.ownership is None
    assert d.to_dict()["_v"] == 2 and d.to_dict()["hardware"]["_v"] == 2
    assert Device.from_dict({"_type": "device", "_v": 1, "device_type": None}).device_type is None


def test_lifecycle_fields_round_trip_and_record_sources():
    d = Device()
    d.set_field("ownership", "client_supplied", source="psa")
    d.set_field("hardware.end_of_support", "2031-01-01")
    d.set_field("device_type", "wireless_ap")
    assert d.ownership is Ownership.CLIENT_SUPPLIED and d.source_of("ownership") == "psa"
    assert d.hardware.end_of_support == date(2031, 1, 1)
    assert d.source_of("hardware.end_of_support") == "manual"
    assert Device.from_json(d.to_json()) == d
    assert DeviceType.VIRTUAL is DeviceType.VIRTUAL_MACHINE  # 0.2.0 alias
    assert [o.value for o in Ownership] == ["owned", "leased", "client_supplied", "other"]
