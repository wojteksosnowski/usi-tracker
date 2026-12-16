import json
import os

from usi_store import developer_index as di


def _w(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _setup(tmp_path):
    data_dir, dev_dir = tmp_path / "data", tmp_path / "dev"
    data_dir.mkdir()
    dev_dir.mkdir()
    _w(dev_dir / "a" / "usi_dev_A.json", {"usi_dev_id": "A", "name": "Alpha"})
    _w(dev_dir / "usi_dev_B.json", {"usi_dev_id": "B", "name": "Beta"})
    _w(data_dir / "c" / "usi_dev_C.json", {"usi_dev_id": "C", "name": "Gamma"})
    _w(data_dir / "c2" / "usi_dev_A.json", {"usi_dev_id": "A", "name": "AlphaDup"})
    return data_dir, dev_dir


def _by_id(entries):
    return {e["usi_dev_id"]: e for e in entries}


def test_rebuild_without_enrich_dedups_three_locations(tmp_path):
    data_dir, dev_dir = _setup(tmp_path)
    assert di.rebuild(data_dir, dev_dir) == 3
    entries = _by_id(di.load(dev_dir))
    assert set(entries) == {"A", "B", "C"}
    assert entries["A"]["name"] == "Alpha"


def test_rebuild_with_enrich_adds_field_and_falsy_uses_raw(tmp_path):
    data_dir, dev_dir = _setup(tmp_path)

    def enrich(d):
        return {**d, "extra": 7} if d["usi_dev_id"] != "B" else None

    di.rebuild(data_dir, dev_dir, enrich=enrich)
    entries = _by_id(di.load(dev_dir))
    assert entries["A"]["extra"] == 7
    assert "extra" not in entries["B"]


def test_upsert_via_get_developer_and_missing_callable(tmp_path):
    data_dir, dev_dir = _setup(tmp_path)
    assert di.upsert(data_dir, dev_dir, "d", "D", get_developer=lambda i: {"usi_dev_id": i}) is False  # no index yet
    di.rebuild(data_dir, dev_dir)
    assert di.upsert(data_dir, dev_dir, "d", "D") is False
    assert di.upsert(data_dir, dev_dir, "d", "D", get_developer=lambda i: None) is False
    assert di.upsert(data_dir, dev_dir, "d", "D", get_developer=lambda i: {"usi_dev_id": i, "name": "Delta"}) is True
    assert _by_id(di.load(dev_dir))["D"]["name"] == "Delta"
    assert di.upsert(data_dir, dev_dir, "b", "B", get_developer=lambda i: {"usi_dev_id": i, "name": "Beta2"}) is True
    entries = di.load(dev_dir)
    assert len(entries) == 4
    assert _by_id(entries)["B"]["name"] == "Beta2"


def test_remove(tmp_path):
    data_dir, dev_dir = _setup(tmp_path)
    di.rebuild(data_dir, dev_dir)
    assert di.remove(dev_dir, "B") is True
    assert set(_by_id(di.load(dev_dir))) == {"A", "C"}
    assert di.remove(dev_dir, "B") is False


def test_load_missing_is_none_and_cache_follows_mtime(tmp_path):
    data_dir, dev_dir = _setup(tmp_path)
    assert di.load(dev_dir) is None
    di.rebuild(data_dir, dev_dir)
    first = di.load(dev_dir)
    assert di.load(dev_dir) is first
    p = di.index_path(dev_dir)
    p.write_text(json.dumps({"entries": [{"usi_dev_id": "Z"}]}), encoding="utf-8")
    st = p.stat()
    os.utime(p, (st.st_atime, st.st_mtime + 10))
    assert di.load(dev_dir) == [{"usi_dev_id": "Z"}]


def test_shared_index_reloads_on_mtime(tmp_path):
    data_dir, dev_dir = _setup(tmp_path)
    di.rebuild(data_dir, dev_dir)
    snap = di.get_shared_developer_index(dev_dir)
    assert {e["usi_dev_id"] for e in snap.list_developers()} == {"A", "B", "C"}
    assert di.get_shared_developer_index(dev_dir) is snap
    assert snap.get_developer("C")["name"] == "Gamma"
    di.remove(dev_dir, "C")
    p = di.index_path(dev_dir)
    st = p.stat()
    os.utime(p, (st.st_atime, st.st_mtime + 10))
    snap2 = di.get_shared_developer_index(dev_dir)
    assert snap2 is not snap
    assert snap2.get_developer("C") is None


def test_master_index_roundtrip(tmp_path):
    dev_dir = tmp_path / "dev"
    _w(dev_dir / "folder1" / "dev_master_M1.json", {"dev_master_id": "M1", "master_usi_dev_id": "X"})
    assert di.load_master_index(dev_dir) is None
    assert di.rebuild_master_index(dev_dir) == {"M1": {"path": "folder1", "master_usi_dev_id": "X"}}
    assert di.upsert_master(dev_dir, {"dev_master_id": "M2", "master_usi_dev_id": "Y"}, "folder2") is True
    assert di.load_master_index(dev_dir)["M2"] == {"path": "folder2", "master_usi_dev_id": "Y"}
