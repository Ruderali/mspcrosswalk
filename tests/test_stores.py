import json

import pytest

from mspcrosswalk import (
    Entity,
    EntityKind,
    JSONStore,
    MappingConflictError,
    MemoryStore,
    NotFoundError,
    PlatformRef,
    SQLiteStore,
)


@pytest.fixture(params=["memory", "sqlite", "json"])
def store(request, tmp_path):
    if request.param == "memory":
        s = MemoryStore()
    elif request.param == "sqlite":
        s = SQLiteStore(tmp_path / "map.db")
    else:
        s = JSONStore(tmp_path / "map.json")
    yield s
    s.close()


def test_create_find_get(store):
    e = store.create(PlatformRef("psa", 42, "Acme", attributes={"domain": "acme.com"}))
    assert e.name == "Acme"
    found = store.find("psa", "42")
    assert found is not None and found.canonical_id == e.canonical_id
    assert found.refs[0].attributes == {"domain": "acme.com"}
    assert store.get(e.canonical_id).name == "Acme"
    assert store.find("psa", "43") is None


def test_link_resolve_and_missing_on(store):
    e = store.create(PlatformRef("psa", "1", "Acme"))
    other = store.create(PlatformRef("psa", "2", "Beta"))
    store.link(e.canonical_id, PlatformRef("rmm", "site-a", "ACME"))
    assert store.resolve("rmm", "site-a", "psa") == "1"
    assert store.resolve("psa", "1", "rmm") == "site-a"
    assert store.resolve("psa", "2", "rmm") is None
    assert [m.canonical_id for m in store.missing_on("rmm")] == [other.canonical_id]


def test_relink_same_entity_updates_attributes(store):
    e = store.create(PlatformRef("psa", "1", "Acme"))
    store.link(e.canonical_id, PlatformRef("psa", "1", "Acme Ltd", attributes={"x": 1}))
    got = store.require(e.canonical_id)
    assert len(got.refs) == 1
    assert got.refs[0].name == "Acme Ltd"


def test_link_conflict(store):
    a = store.create(PlatformRef("psa", "1", "A"))
    store.create(PlatformRef("psa", "2", "B"))
    with pytest.raises(MappingConflictError):
        store.link(a.canonical_id, PlatformRef("psa", "2", "B"))
    with pytest.raises(MappingConflictError):
        store.create(PlatformRef("psa", "1", "dupe"))


def test_kind_separates_namespaces(store):
    store.create(PlatformRef("rmm", "1", "Acme"))
    store.create(PlatformRef("rmm", "1", "PC-01", kind=EntityKind.DEVICE))
    assert store.find("rmm", "1").kind == EntityKind.COMPANY
    assert store.find("rmm", "1", "device").name == "PC-01"
    assert len(store.all("device")) == 1
    assert len(store.all()) == 2


def test_unlink_and_delete(store):
    e = store.create(PlatformRef("psa", "1", "A"))
    store.link(e.canonical_id, PlatformRef("rmm", "r", "A"))
    store.unlink(PlatformRef("rmm", "r"))
    assert store.find("rmm", "r") is None
    assert store.unlink(PlatformRef("rmm", "r")) is None
    store.delete(e.canonical_id)
    assert store.find("psa", "1") is None
    store.delete("nope")
    with pytest.raises(NotFoundError):
        store.require(e.canonical_id)


def test_returned_entities_are_copies(store):
    e = store.create(PlatformRef("psa", "1", "A"))
    e.refs.clear()
    assert store.find("psa", "1") is not None


def test_sqlite_persists(tmp_path):
    path = tmp_path / "m.db"
    with SQLiteStore(path) as s:
        s.save(Entity(name="Acme", refs=[PlatformRef("psa", "1", "Acme")], notes="vip"))
    with SQLiteStore(path) as s:
        e = s.find("psa", "1")
        assert e.notes == "vip"


def test_json_persists_and_is_readable(tmp_path):
    path = tmp_path / "m.json"
    s = JSONStore(path)
    e = s.create(PlatformRef("psa", "1", "Acme"))
    data = json.loads(path.read_text())
    assert data["format"] == 1
    assert data["entities"][0]["canonical_id"] == e.canonical_id
    s2 = JSONStore(path)
    assert s2.resolve("psa", "1", "psa") == "1"


def test_json_no_autosave_flushes_on_close(tmp_path):
    path = tmp_path / "m.json"
    with JSONStore(path, autosave=False) as s:
        s.create(PlatformRef("psa", "1", "Acme"))
        assert not path.exists()
    assert JSONStore(path).find("psa", "1") is not None


def test_entity_from_dict_tolerant():
    e = Entity.from_dict(
        {"kind": "Company", "name": "A", "junk": 1, "refs": [{"platform": "p", "native_id": 5}]}
    )
    assert e.kind == EntityKind.COMPANY
    assert e.refs[0].native_id == "5"
