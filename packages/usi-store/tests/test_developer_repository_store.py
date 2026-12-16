"""Engine-level tests for DeveloperRepositoryStore (real JSON in tmp_path, tiny real subclass for the hooks)."""
import json

from usi_store import developer_index
from usi_store.developer_repository import DeveloperRepositoryStore


class _Repo(DeveloperRepositoryStore):
    """Minimal real subclass: deterministic id hook, identity enrichment."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.next_ids = []

    def generate_usi_id(self, prefix):
        return self.next_ids.pop(0) if self.next_ids else f"{prefix}-000001"

    def _enrich_with_master(self, dev, identifiers=None):
        return dev


def _repo(tmp_path):
    return _Repo(tmp_path / "USIdata", tmp_path / "USIdev")


def test_constructor_creates_dirs_and_attributes(tmp_path):
    r = _repo(tmp_path)
    assert (tmp_path / "USIdev" / "raw").is_dir()
    assert r.dev_raw_dir == tmp_path / "USIdev" / "raw"
    assert r.counters_path is None and r.tech_manager is None


def test_constructor_default_dev_dir_is_sibling_usidev(tmp_path):
    r = DeveloperRepositoryStore(str(tmp_path / "USIdata"))
    assert r.dev_dir == tmp_path / "USIdev"
    assert r.data_dir == tmp_path / "USIdata"


def test_path_helpers(tmp_path):
    r = _repo(tmp_path)
    d = tmp_path / "USIdev"
    assert r._dev_file_path("acme", "DEV-1") == d / "acme" / "usi_dev_DEV-1_acme.json"
    assert r._dev_file_path_old_canonical("acme") == d / "acme" / "usi_dev_acme.json"
    assert r._dev_file_path_legacy("acme") == d / "usi_dev_acme.json"
    assert r._dev_master_path("DM-1", "acme") == d / "acme" / "dev_master_DM-1.json"
    assert r._dev_file_path("acme") is None


def test_create_developer_file_layout_and_strip(tmp_path):
    r = _repo(tmp_path)
    r.next_ids = ["DEV-000007"]
    p = r.create_developer_file({
        "developer_slug": "acme",
        "portal_mapping": {"rp": {"id": "55"}},
        "events": [1], "merged_from": [2], "resources": {}, "crawler": {"last_maintenance": "x"},
    })
    assert p == tmp_path / "USIdev" / "acme" / "usi_dev_rp_55.json"
    saved = json.loads(p.read_text(encoding="utf-8"))
    assert saved["usi_dev_id"] == "DEV-000007"
    assert saved["last_maintenance"] == "x"
    for k in ("events", "merged_from", "resources", "crawler"):
        assert k not in saved
    assert saved["audit"]["created_at"] and saved["audit"]["updated_at"]


def test_create_developer_file_requires_slug(tmp_path):
    try:
        _repo(tmp_path).create_developer_file({})
    except ValueError as e:
        assert "developer_slug" in str(e)
    else:
        raise AssertionError("expected ValueError")


def test_create_without_portal_mapping_writes_unknown_file(tmp_path):
    # SUSPECT: no portal_mapping -> usi_dev_unknown_unknown.json, and a second call allocates a new id
    # because _dev_file_path globs usi_dev_*_{slug}.json which never matches that file name.
    r = _repo(tmp_path)
    r.next_ids = ["DEV-000001", "DEV-000002"]
    p1 = r.create_developer_file({"developer_slug": "acme"})
    p2 = r.create_developer_file({"developer_slug": "acme"})
    assert p1 == p2 == tmp_path / "USIdev" / "acme" / "usi_dev_unknown_unknown.json"
    assert json.loads(p2.read_text(encoding="utf-8"))["usi_dev_id"] == "DEV-000002"


def test_get_developer_by_id_and_anchor_roundtrip(tmp_path):
    r = _repo(tmp_path)
    r.next_ids = ["DEV-000009"]
    p = r.create_developer_file({"developer_slug": "acme", "name": "Acme",
                                 "portal_mapping": {"rp": {"id": "9"}}})
    assert r._find_anchor_by_id("DEV-000009") == p
    dev = r.get_developer_by_id("DEV-000009")
    assert dev["name"] == "Acme"
    assert dev["resources"]["base_dir"] == str(tmp_path / "USIdev" / "acme")
    assert dev["resources"]["files"]["anchor"] == str(p)


def test_unknown_ids_return_none(tmp_path):
    r = _repo(tmp_path)
    assert r._find_anchor_by_id("") is None
    assert r._find_anchor_by_id("DEV-404") is None
    assert r.get_developer_by_id("DEV-404") is None
    assert r.get_developer("not-a-dev-id") is None
    assert r.get_developer_resources("DEV-404") is None
    assert r.log_event("DEV-404", {"type": "x"}) is False


def test_find_anchor_ignores_flat_legacy_files(tmp_path):
    # SUSPECT: _find_anchor_by_id only scans */usi_dev_*.json; flat dev_dir/usi_dev_*.json is invisible.
    r = _repo(tmp_path)
    (tmp_path / "USIdev" / "usi_dev_flat.json").write_text(json.dumps({"usi_dev_id": "DEV-5"}), encoding="utf-8")
    assert r._find_anchor_by_id("DEV-5") is None


def test_get_developer_resources_files(tmp_path):
    r = _repo(tmp_path)
    r.next_ids = ["DEV-000003"]
    p = r.create_developer_file({"developer_slug": "acme", "portal_mapping": {"rp": {"id": "3"}}})
    r.append_dev_log("acme", {"type": "seen"})
    res = r.get_developer_resources("DEV-000003")
    assert res["id"] == "DEV-000003" and res["type"] == "developer"
    assert res["base_dir"] == tmp_path / "USIdev" / "acme"
    assert res["files"]["anchor"] == p
    assert res["files"]["master"] is None
    assert res["files"]["logs"] == [tmp_path / "USIdev" / "acme" / "dev_log_acme.txt"]
    assert res["metadata"]["slug"] == "acme"


def test_dev_log_append_and_log_event(tmp_path):
    r = _repo(tmp_path)
    r.next_ids = ["DEV-000004"]
    r.create_developer_file({"developer_slug": "acme", "portal_mapping": {"rp": {"id": "4"}}})
    r.append_dev_log("acme", {"type": "a"})
    assert r.log_event("DEV-000004", {"type": "b"}) is True
    r._append_event({"developer_slug": "acme"}, {"type": "c"})
    r._append_event({}, {"type": "ignored"})
    lines = (tmp_path / "USIdev" / "acme" / "dev_log_acme.txt").read_text(encoding="utf-8").splitlines()
    entries = [json.loads(x) for x in lines]
    assert [e["type"] for e in entries] == ["a", "b", "c"]
    assert all("at" in e for e in entries)


def test_dev_master_save_and_read(tmp_path):
    r = _repo(tmp_path)
    master = {"dev_master_id": "DM-000001", "master_usi_dev_id": "DEV-1", "merged_from": [], "dismissed": []}
    r._save_dev_master(master, "acme")
    path = tmp_path / "USIdev" / "acme" / "dev_master_DM-000001.json"
    assert json.loads(path.read_text(encoding="utf-8")) == master
    assert r._read_dev_master("DM-000001") == master
    assert r._read_dev_master("DM-404") is None


def test_get_or_create_dev_master_uses_hook(tmp_path):
    r = _repo(tmp_path)
    r.next_ids = ["DM-000042"]
    md = {"usi_dev_id": "DEV-1"}
    m = r._get_or_create_dev_master("acme", md)
    assert m == {"dev_master_id": "DM-000042", "master_usi_dev_id": "DEV-1",
                 "master_slug": "acme", "merged_from": [], "dismissed": []}
    assert md["master_id"] == "DM-000042"
    r._save_dev_master(m, "acme")
    assert r._get_or_create_dev_master("acme", md) == m


def test_index_module_is_shared_state(tmp_path):
    # create_developer_file goes through the same usi_store.developer_index module (no index file -> no-op).
    r = _repo(tmp_path)
    r.next_ids = ["DEV-000001"]
    r.create_developer_file({"developer_slug": "acme", "portal_mapping": {"rp": {"id": "1"}}})
    assert not developer_index.index_path(tmp_path / "USIdev").exists()
