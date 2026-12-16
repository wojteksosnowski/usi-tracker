"""Characterization tests for the public file-IO API of python_worker.developer_index.

Pins the current behaviour of rebuild, load, upsert, remove, rebuild_master_index,
upsert_master, load_master_index, and on_change against real files under isolated_runtime
(get_shared_developer_index is intentionally skipped — covered in test_developer_id_resolution.py).
"""
import json
import os
from datetime import datetime
from pathlib import Path

import pytest

from python_worker import developer_index
from python_worker.developer_manager import DeveloperManager


@pytest.fixture
def dev_env(isolated_runtime):
    """Real data_dir, dev_dir, and DeveloperManager inside isolated_runtime's tmp tree."""
    data_dir = isolated_runtime["data_dir"]
    dev_dir = isolated_runtime["public"] / "USIdev"
    dev_dir.mkdir(parents=True, exist_ok=True)
    dm = DeveloperManager(data_dir, dev_dir)
    return {
        "data_dir": data_dir,
        "dev_dir": dev_dir,
        "dm": dm,
        "tmp_root": isolated_runtime["public"].parent,
    }


def _write_json(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# rebuild()
# ---------------------------------------------------------------------------


def test_rebuild_scans_all_three_locations(dev_env):
    data_dir, dev_dir, dm = dev_env["data_dir"], dev_env["dev_dir"], dev_env["dm"]

    # 1. Canonical subdir format: dev_dir/<slug>/usi_dev_*.json
    dm.create_developer_file({
        "usi_dev_id": "DEV-0001",
        "developer_slug": "subdir-dev",
        "name": "Subdir Developer",
        "portal_mapping": {"rp": {"id": "101"}},
    })
    # 2. Legacy flat format: dev_dir/usi_dev_*.json
    _write_json(dev_dir / "usi_dev_flat-dev.json", {
        "usi_dev_id": "DEV-0002",
        "developer_slug": "flat-dev",
        "name": "Flat Developer",
        "portal_mapping": {"rp": None, "oto": {"agency_id": "202"}, "to": None},
    })
    # 3. Legacy data_dir format: data_dir/<x>/usi_dev_*.json
    _write_json(data_dir / "legacy-x" / "usi_dev_legacy-x.json", {
        "usi_dev_id": "DEV-0003",
        "developer_slug": "legacy-x",
        "name": "Legacy Developer",
        "portal_mapping": {"rp": None, "oto": None, "to": {"id": "303"}},
    })

    count = developer_index.rebuild(data_dir, dev_dir)

    assert count == 3
    entries = developer_index.load(dev_dir)
    assert entries is not None
    assert {e["usi_dev_id"]: e["name"] for e in entries} == {
        "DEV-0001": "Subdir Developer",
        "DEV-0002": "Flat Developer",
        "DEV-0003": "Legacy Developer",
    }


def test_rebuild_deduplicates_by_usi_dev_id(dev_env):
    data_dir, dev_dir, dm = dev_env["data_dir"], dev_env["dev_dir"], dev_env["dm"]

    # Subdir format is scanned first and wins over flat and data_dir duplicates
    dm.create_developer_file({
        "usi_dev_id": "DEV-DUP",
        "developer_slug": "dup-sub",
        "name": "Subdir Winner",
        "portal_mapping": {"rp": {"id": "501"}},
    })
    _write_json(dev_dir / "usi_dev_dup-flat.json", {
        "usi_dev_id": "DEV-DUP",
        "developer_slug": "dup-flat",
        "name": "Flat Duplicate",
    })
    _write_json(data_dir / "dup-legacy" / "usi_dev_dup-legacy.json", {
        "usi_dev_id": "DEV-DUP",
        "developer_slug": "dup-legacy",
        "name": "Legacy Duplicate",
    })
    dm.create_developer_file({
        "usi_dev_id": "DEV-OTHER",
        "developer_slug": "other-dev",
        "name": "Other Developer",
        "portal_mapping": {"rp": {"id": "502"}},
    })

    count = developer_index.rebuild(data_dir, dev_dir)

    assert count == 2
    entries = developer_index.load(dev_dir)
    assert len(entries) == 2
    by_id = {e["usi_dev_id"]: e for e in entries}
    assert set(by_id.keys()) == {"DEV-DUP", "DEV-OTHER"}
    assert by_id["DEV-DUP"]["name"] == "Subdir Winner"
    assert by_id["DEV-OTHER"]["name"] == "Other Developer"


def test_rebuild_skips_files_without_usi_dev_id_and_unreadable_files(dev_env):
    data_dir, dev_dir, dm = dev_env["data_dir"], dev_env["dev_dir"], dev_env["dm"]

    dm.create_developer_file({
        "usi_dev_id": "DEV-VALID",
        "developer_slug": "valid-dev",
        "name": "Valid Developer",
        "portal_mapping": {"rp": {"id": "701"}},
    })
    # Missing usi_dev_id key
    _write_json(dev_dir / "missing-id" / "usi_dev_missing-id.json", {
        "developer_slug": "missing-id",
        "name": "No ID Developer",
    })
    # Empty usi_dev_id value
    _write_json(dev_dir / "usi_dev_empty-id.json", {
        "usi_dev_id": "",
        "developer_slug": "empty-id",
        "name": "Empty ID Developer",
    })
    # Malformed JSON file
    broken = dev_dir / "broken-dev" / "usi_dev_broken-dev.json"
    broken.parent.mkdir(parents=True, exist_ok=True)
    broken.write_text("{not valid json", encoding="utf-8")

    count = developer_index.rebuild(data_dir, dev_dir)

    assert count == 1
    entries = developer_index.load(dev_dir)
    assert [(e["usi_dev_id"], e["name"]) for e in entries] == [("DEV-VALID", "Valid Developer")]


def test_rebuild_returns_count_and_writes_expected_index_schema(dev_env):
    data_dir, dev_dir, dm = dev_env["data_dir"], dev_env["dev_dir"], dev_env["dm"]

    dm.create_developer_file({
        "usi_dev_id": "DEV-101",
        "developer_slug": "alpha-dev",
        "name": "Alpha",
        "portal_mapping": {"rp": {"id": "11"}},
    })
    dm.create_developer_file({
        "usi_dev_id": "DEV-102",
        "developer_slug": "beta-dev",
        "name": "Beta",
        "portal_mapping": {"oto": {"agency_id": "22"}},
    })

    count = developer_index.rebuild(data_dir, dev_dir)

    assert count == 2
    index_file = dev_dir / "_dev_index.json"
    assert index_file.exists()
    raw = json.loads(index_file.read_text(encoding="utf-8"))
    assert set(raw.keys()) == {"built_at", "count", "entries"}
    assert isinstance(raw["built_at"], str)
    datetime.fromisoformat(raw["built_at"])
    assert raw["count"] == 2
    assert isinstance(raw["entries"], list)
    assert len(raw["entries"]) == 2
    by_id = {e["usi_dev_id"]: e for e in raw["entries"]}
    assert set(by_id.keys()) == {"DEV-101", "DEV-102"}
    assert by_id["DEV-101"]["developer_slug"] == "alpha-dev"
    assert by_id["DEV-101"]["investments_count"] == 0
    assert by_id["DEV-101"]["merged_from"] == []
    assert by_id["DEV-102"]["developer_slug"] == "beta-dev"


# ---------------------------------------------------------------------------
# load()
# ---------------------------------------------------------------------------


def test_load_returns_entries(dev_env):
    data_dir, dev_dir, dm = dev_env["data_dir"], dev_env["dev_dir"], dev_env["dm"]

    dm.create_developer_file({
        "usi_dev_id": "DEV-A",
        "developer_slug": "alpha",
        "name": "Alpha Dev",
        "portal_mapping": {"rp": {"id": "1"}},
    })
    dm.create_developer_file({
        "usi_dev_id": "DEV-B",
        "developer_slug": "beta",
        "name": "Beta Dev",
        "portal_mapping": {"rp": {"id": "2"}},
    })
    developer_index.rebuild(data_dir, dev_dir)

    entries = developer_index.load(dev_dir)

    assert isinstance(entries, list)
    assert len(entries) == 2
    assert {e["usi_dev_id"]: e["name"] for e in entries} == {
        "DEV-A": "Alpha Dev",
        "DEV-B": "Beta Dev",
    }


def test_load_returns_none_when_no_index(dev_env):
    dev_dir = dev_env["dev_dir"]
    assert not (dev_dir / "_dev_index.json").exists()
    assert developer_index.load(dev_dir) is None


def test_load_serves_changed_file_after_rewrite_with_new_mtime(dev_env):
    data_dir, dev_dir, dm = dev_env["data_dir"], dev_env["dev_dir"], dev_env["dm"]

    dm.create_developer_file({
        "usi_dev_id": "DEV-1",
        "developer_slug": "first-dev",
        "name": "First Name",
        "portal_mapping": {"rp": {"id": "10"}},
    })
    developer_index.rebuild(data_dir, dev_dir)

    first_load = developer_index.load(dev_dir)
    assert [(e["usi_dev_id"], e["name"]) for e in first_load] == [("DEV-1", "First Name")]

    # Write a second developer directly on disk and rebuild the index
    _write_json(dev_dir / "second-dev" / "usi_dev_rp_20.json", {
        "usi_dev_id": "DEV-2",
        "developer_slug": "second-dev",
        "name": "Second Name",
        "portal_mapping": {"rp": {"id": "20"}, "oto": None, "to": None},
    })
    developer_index.rebuild(data_dir, dev_dir)

    # SUSPECT: rebuild() does not invalidate _dev_index_cache (unlike upsert() and
    # rebuild_master_index()), so load() relies solely on st_mtime advancing.
    # Bump mtime explicitly to test mtime-based reload deterministically on coarse clocks.
    idx_path = dev_dir / "_dev_index.json"
    st = idx_path.stat()
    os.utime(idx_path, (st.st_atime, st.st_mtime + 5))

    second_load = developer_index.load(dev_dir)
    assert {e["usi_dev_id"]: e["name"] for e in second_load} == {
        "DEV-1": "First Name",
        "DEV-2": "Second Name",
    }


def test_load_keeps_separate_results_for_two_dev_dirs(dev_env):
    tmp_root = dev_env["tmp_root"]
    data_a = tmp_root / "data_a"
    dev_a = tmp_root / "dev_a"
    data_b = tmp_root / "data_b"
    dev_b = tmp_root / "dev_b"
    for d in (data_a, dev_a, data_b, dev_b):
        d.mkdir(parents=True, exist_ok=True)

    DeveloperManager(data_a, dev_a).create_developer_file({
        "usi_dev_id": "DEV-DIR-A",
        "developer_slug": "shared-slug",
        "name": "Dir A Developer",
        "portal_mapping": {"rp": {"id": "1"}},
    })
    DeveloperManager(data_b, dev_b).create_developer_file({
        "usi_dev_id": "DEV-DIR-B",
        "developer_slug": "shared-slug",
        "name": "Dir B Developer",
        "portal_mapping": {"rp": {"id": "2"}},
    })

    developer_index.rebuild(data_a, dev_a)
    developer_index.rebuild(data_b, dev_b)

    # Force identical mtimes so cache isolation depends on path, not timestamp
    stamp = (dev_a / "_dev_index.json").stat().st_mtime_ns
    os.utime(dev_b / "_dev_index.json", ns=(stamp, stamp))

    assert [(e["usi_dev_id"], e["name"]) for e in developer_index.load(dev_a)] == [
        ("DEV-DIR-A", "Dir A Developer")
    ]
    assert [(e["usi_dev_id"], e["name"]) for e in developer_index.load(dev_b)] == [
        ("DEV-DIR-B", "Dir B Developer")
    ]
    assert [(e["usi_dev_id"], e["name"]) for e in developer_index.load(dev_a)] == [
        ("DEV-DIR-A", "Dir A Developer")
    ]


# ---------------------------------------------------------------------------
# upsert()
# ---------------------------------------------------------------------------


def test_upsert_returns_false_when_no_index(dev_env):
    data_dir, dev_dir, dm = dev_env["data_dir"], dev_env["dev_dir"], dev_env["dm"]

    dm.create_developer_file({
        "usi_dev_id": "DEV-NOIDX",
        "developer_slug": "noidx-dev",
        "name": "No Index Dev",
        "portal_mapping": {"rp": {"id": "10"}},
    })
    assert not (dev_dir / "_dev_index.json").exists()

    assert developer_index.upsert(data_dir, dev_dir, "noidx-dev", "DEV-NOIDX") is False
    assert not (dev_dir / "_dev_index.json").exists()


def test_upsert_replaces_entry_with_same_usi_dev_id(dev_env):
    data_dir, dev_dir, dm = dev_env["data_dir"], dev_env["dev_dir"], dev_env["dm"]

    dev1_path = dm.create_developer_file({
        "usi_dev_id": "DEV-1",
        "developer_slug": "slug-one",
        "name": "Before Update",
        "portal_mapping": {"rp": {"id": "101"}},
    })
    dm.create_developer_file({
        "usi_dev_id": "DEV-2",
        "developer_slug": "slug-two",
        "name": "Unchanged",
        "portal_mapping": {"rp": {"id": "102"}},
    })
    developer_index.rebuild(data_dir, dev_dir)

    # Edit file directly on disk (bypassing create_developer_file's own upsert call)
    payload = json.loads(dev1_path.read_text(encoding="utf-8"))
    payload["name"] = "After Update"
    _write_json(dev1_path, payload)

    assert {e["usi_dev_id"]: e["name"] for e in developer_index.load(dev_dir)} == {
        "DEV-1": "Before Update",
        "DEV-2": "Unchanged",
    }

    assert developer_index.upsert(data_dir, dev_dir, "slug-one", "DEV-1") is True

    raw = json.loads((dev_dir / "_dev_index.json").read_text(encoding="utf-8"))
    assert raw["count"] == 2
    assert "updated_at" in raw
    entries = developer_index.load(dev_dir)
    assert len(entries) == 2
    assert {e["usi_dev_id"]: e["name"] for e in entries} == {
        "DEV-1": "After Update",
        "DEV-2": "Unchanged",
    }


def test_upsert_appends_new_developer(dev_env):
    data_dir, dev_dir, dm = dev_env["data_dir"], dev_env["dev_dir"], dev_env["dm"]

    dm.create_developer_file({
        "usi_dev_id": "DEV-1",
        "developer_slug": "existing-dev",
        "name": "Existing",
        "portal_mapping": {"rp": {"id": "11"}},
    })
    developer_index.rebuild(data_dir, dev_dir)

    # Write a new developer file directly on disk so it is not yet in the index.
    # SUSPECT: upsert() delegates to dm.get_developer_by_id(), whose _find_anchor_by_id()
    # only scans dev_dir/*/usi_dev_*.json (not flat dev_dir/ or legacy data_dir/ files).
    _write_json(dev_dir / "new-dev" / "usi_dev_rp_22.json", {
        "usi_dev_id": "DEV-2",
        "developer_slug": "new-dev",
        "name": "Appended Dev",
        "portal_mapping": {"rp": {"id": "22"}, "oto": None, "to": None},
    })
    assert [e["usi_dev_id"] for e in developer_index.load(dev_dir)] == ["DEV-1"]

    assert developer_index.upsert(data_dir, dev_dir, "new-dev", "DEV-2") is True

    raw = json.loads((dev_dir / "_dev_index.json").read_text(encoding="utf-8"))
    assert raw["count"] == 2
    assert {e["usi_dev_id"]: e["name"] for e in developer_index.load(dev_dir)} == {
        "DEV-1": "Existing",
        "DEV-2": "Appended Dev",
    }


def test_upsert_replaces_entry_lacking_usi_dev_id_via_slug_fallback(dev_env):
    data_dir, dev_dir = dev_env["data_dir"], dev_env["dev_dir"]

    # Real developer file on disk with both usi_dev_id and developer_slug
    _write_json(dev_dir / "fallback-slug" / "usi_dev_rp_300.json", {
        "usi_dev_id": "DEV-FB",
        "developer_slug": "fallback-slug",
        "name": "Canonical Name",
        "portal_mapping": {"rp": {"id": "300"}, "oto": None, "to": None},
    })
    # Pre-existing index containing a legacy entry without usi_dev_id
    _write_json(dev_dir / "_dev_index.json", {
        "built_at": "2026-01-01T00:00:00",
        "count": 2,
        "entries": [
            {"developer_slug": "fallback-slug", "name": "Legacy No-ID Entry"},
            {"usi_dev_id": "DEV-KEEP", "developer_slug": "keep-slug", "name": "Keep Name"},
        ],
    })

    assert developer_index.upsert(data_dir, dev_dir, "fallback-slug", "DEV-FB") is True

    raw = json.loads((dev_dir / "_dev_index.json").read_text(encoding="utf-8"))
    assert raw["count"] == 2
    entries = developer_index.load(dev_dir)
    assert len(entries) == 2
    assert {e["usi_dev_id"]: e["name"] for e in entries} == {
        "DEV-FB": "Canonical Name",
        "DEV-KEEP": "Keep Name",
    }


def test_upsert_refreshes_cache_so_next_load_sees_update(dev_env):
    data_dir, dev_dir, dm = dev_env["data_dir"], dev_env["dev_dir"], dev_env["dm"]

    dev_path = dm.create_developer_file({
        "usi_dev_id": "DEV-CACHE",
        "developer_slug": "cache-dev",
        "name": "Cached V1",
        "portal_mapping": {"rp": {"id": "400"}},
    })
    developer_index.rebuild(data_dir, dev_dir)

    # Prime load() cache and capture original index mtime
    idx_path = dev_dir / "_dev_index.json"
    assert [(e["usi_dev_id"], e["name"]) for e in developer_index.load(dev_dir)] == [
        ("DEV-CACHE", "Cached V1")
    ]
    orig_stat = idx_path.stat()

    payload = json.loads(dev_path.read_text(encoding="utf-8"))
    payload["name"] = "Cached V2"
    _write_json(dev_path, payload)

    assert developer_index.upsert(data_dir, dev_dir, "cache-dev", "DEV-CACHE") is True

    # Restore the exact previous mtime so load() can only see Cached V2 if upsert() cleared the cache
    os.utime(idx_path, ns=(orig_stat.st_atime_ns, orig_stat.st_mtime_ns))

    assert [(e["usi_dev_id"], e["name"]) for e in developer_index.load(dev_dir)] == [
        ("DEV-CACHE", "Cached V2")
    ]


def test_upsert_returns_false_when_developer_not_on_disk(dev_env):
    data_dir, dev_dir, dm = dev_env["data_dir"], dev_env["dev_dir"], dev_env["dm"]

    dm.create_developer_file({
        "usi_dev_id": "DEV-REAL",
        "developer_slug": "real-dev",
        "name": "Real Dev",
        "portal_mapping": {"rp": {"id": "1"}},
    })
    developer_index.rebuild(data_dir, dev_dir)

    assert developer_index.upsert(data_dir, dev_dir, "ghost-dev", "DEV-GHOST") is False
    assert [e["usi_dev_id"] for e in developer_index.load(dev_dir)] == ["DEV-REAL"]


# ---------------------------------------------------------------------------
# remove()
# ---------------------------------------------------------------------------


def test_remove_deletes_only_given_id(dev_env):
    data_dir, dev_dir, dm = dev_env["data_dir"], dev_env["dev_dir"], dev_env["dm"]

    dm.create_developer_file({
        "usi_dev_id": "DEV-DEL",
        "developer_slug": "del-dev",
        "name": "To Delete",
        "portal_mapping": {"rp": {"id": "11"}},
    })
    dm.create_developer_file({
        "usi_dev_id": "DEV-STAY",
        "developer_slug": "stay-dev",
        "name": "To Stay",
        "portal_mapping": {"rp": {"id": "12"}},
    })
    developer_index.rebuild(data_dir, dev_dir)

    # SUSPECT: remove() never clears _dev_index_cache/_dev_index_cache_mtime/_dev_index_cache_path
    # (unlike upsert()). If load(dev_dir) ran immediately before remove() within the same mtime tick,
    # a subsequent load(dev_dir) would return stale cached entries still containing the removed ID.
    assert developer_index.remove(dev_dir, "DEV-DEL") is True

    raw = json.loads((dev_dir / "_dev_index.json").read_text(encoding="utf-8"))
    assert raw["count"] == 1
    assert "updated_at" in raw
    assert [e["usi_dev_id"] for e in raw["entries"]] == ["DEV-STAY"]
    assert [(e["usi_dev_id"], e["name"]) for e in developer_index.load(dev_dir)] == [
        ("DEV-STAY", "To Stay")
    ]


def test_remove_returns_false_when_no_index(dev_env):
    dev_dir = dev_env["dev_dir"]
    assert not (dev_dir / "_dev_index.json").exists()
    assert developer_index.remove(dev_dir, "DEV-1") is False


def test_remove_returns_false_when_id_absent(dev_env):
    data_dir, dev_dir, dm = dev_env["data_dir"], dev_env["dev_dir"], dev_env["dm"]

    dm.create_developer_file({
        "usi_dev_id": "DEV-ONLY",
        "developer_slug": "only-dev",
        "name": "Only Dev",
        "portal_mapping": {"rp": {"id": "99"}},
    })
    developer_index.rebuild(data_dir, dev_dir)

    assert developer_index.remove(dev_dir, "DEV-NOT-PRESENT") is False
    raw = json.loads((dev_dir / "_dev_index.json").read_text(encoding="utf-8"))
    assert raw["count"] == 1
    assert [e["usi_dev_id"] for e in raw["entries"]] == ["DEV-ONLY"]


# ---------------------------------------------------------------------------
# on_change()
# ---------------------------------------------------------------------------


def test_on_change_callback_invoked_after_rebuild(dev_env):
    data_dir, dev_dir, dm = dev_env["data_dir"], dev_env["dev_dir"], dev_env["dm"]

    dm.create_developer_file({
        "usi_dev_id": "DEV-CB-R",
        "developer_slug": "cb-rebuild",
        "name": "CB Rebuild",
        "portal_mapping": {"rp": {"id": "601"}},
    })

    # Note: developer_index provides no unregister API for on_change callbacks;
    # this closure appends only to a local list and its leak is intentionally accepted.
    events: list[str] = []
    developer_index.on_change(lambda: events.append("rebuild"))

    developer_index.rebuild(data_dir, dev_dir)

    assert events == ["rebuild"]


def test_on_change_callback_invoked_after_upsert(dev_env):
    data_dir, dev_dir, dm = dev_env["data_dir"], dev_env["dev_dir"], dev_env["dm"]

    dev_path = dm.create_developer_file({
        "usi_dev_id": "DEV-CB-U",
        "developer_slug": "cb-upsert",
        "name": "CB Upsert V1",
        "portal_mapping": {"rp": {"id": "602"}},
    })
    developer_index.rebuild(data_dir, dev_dir)

    # Note: developer_index provides no unregister API for on_change callbacks;
    # this closure appends only to a local list and its leak is intentionally accepted.
    # SUSPECT: upsert() invokes _notify_change() while still holding _index_lock(dev_dir)
    # (unlike rebuild() and remove(), which notify after releasing the lock), risking deadlock
    # if a callback performs an index write on the same dev_dir.
    events: list[str] = []
    developer_index.on_change(lambda: events.append("upsert"))

    payload = json.loads(dev_path.read_text(encoding="utf-8"))
    payload["name"] = "CB Upsert V2"
    _write_json(dev_path, payload)

    assert developer_index.upsert(data_dir, dev_dir, "cb-upsert", "DEV-CB-U") is True
    assert events == ["upsert"]


# ---------------------------------------------------------------------------
# Master index: load_master_index(), upsert_master(), rebuild_master_index()
# ---------------------------------------------------------------------------


def test_load_master_index_returns_none_when_absent(dev_env):
    dev_dir = dev_env["dev_dir"]
    assert not (dev_dir / "_dev_master_index.json").exists()
    assert developer_index.load_master_index(dev_dir) is None


def test_upsert_master_then_load_master_index_round_trips(dev_env):
    dev_dir = dev_env["dev_dir"]

    # upsert_master is a no-op (False) until _dev_master_index.json exists
    master_record = {
        "dev_master_id": "DM-0001",
        "master_usi_dev_id": "DEV-10",
    }
    assert developer_index.upsert_master(dev_dir, master_record, "alpha-master") is False

    # Initialize empty master index on disk
    assert developer_index.rebuild_master_index(dev_dir) == {}
    assert developer_index.upsert_master(dev_dir, master_record, "alpha-master") is True

    # SUSPECT: load_master_index() caches only by mtime (omitting path from its cache key,
    # unlike load()), so two different dev_dirs sharing an identical mtime would collide.
    loaded = developer_index.load_master_index(dev_dir)
    assert loaded == {
        "DM-0001": {
            "path": "alpha-master",
            "master_usi_dev_id": "DEV-10",
        }
    }


def test_upsert_master_same_id_updates_without_duplicating(dev_env):
    dev_dir = dev_env["dev_dir"]

    developer_index.rebuild_master_index(dev_dir)
    assert developer_index.upsert_master(
        dev_dir,
        {"dev_master_id": "DM-0001", "master_usi_dev_id": "DEV-10"},
        "old-folder",
    ) is True
    assert developer_index.upsert_master(
        dev_dir,
        {"dev_master_id": "DM-0002", "master_usi_dev_id": "DEV-20"},
        "other-folder",
    ) is True
    assert developer_index.upsert_master(
        dev_dir,
        {"dev_master_id": "DM-0001", "master_usi_dev_id": "DEV-99"},
        "new-folder",
    ) is True

    expected = {
        "DM-0001": {"path": "new-folder", "master_usi_dev_id": "DEV-99"},
        "DM-0002": {"path": "other-folder", "master_usi_dev_id": "DEV-20"},
    }
    loaded = developer_index.load_master_index(dev_dir)
    assert loaded == expected

    raw = json.loads((dev_dir / "_dev_master_index.json").read_text(encoding="utf-8"))
    assert "updated_at" in raw
    assert raw["entries"] == expected


def test_rebuild_master_index_builds_from_real_master_files(dev_env):
    dev_dir, dm = dev_env["dev_dir"], dev_env["dm"]

    # Create a real Level 3 dev_master file through DeveloperManager.merge_by_id()
    dm.create_developer_file({
        "usi_dev_id": "DEV-M1",
        "developer_slug": "master-alpha",
        "name": "Master Alpha",
        "portal_mapping": {"rp": {"id": "801"}},
    })
    dm.create_developer_file({
        "usi_dev_id": "DEV-C1",
        "developer_slug": "child-alpha",
        "name": "Child Alpha",
        "portal_mapping": {"oto": {"agency_id": "802"}},
    })
    assert dm.merge_by_id("DEV-M1", "DEV-C1") is True

    # Second real master file in its own developer directory
    _write_json(dev_dir / "master-beta" / "dev_master_DM-0042.json", {
        "dev_master_id": "DM-0042",
        "master_usi_dev_id": "DEV-M2",
        "master_slug": "master-beta",
        "merged_from": [],
        "dismissed": [],
    })
    # Files that rebuild_master_index must skip: corrupt JSON, missing dev_master_id, flat location
    corrupt_master = dev_dir / "broken-master" / "dev_master_DM-BAD.json"
    corrupt_master.parent.mkdir(parents=True, exist_ok=True)
    corrupt_master.write_text("{corrupt", encoding="utf-8")
    _write_json(dev_dir / "no-id-master" / "dev_master_DM-NOID.json", {
        "master_usi_dev_id": "DEV-NOID",
    })
    _write_json(dev_dir / "dev_master_DM-FLAT.json", {
        "dev_master_id": "DM-FLAT",
        "master_usi_dev_id": "DEV-FLAT",
    })

    result = developer_index.rebuild_master_index(dev_dir)

    expected = {
        "DM-0001": {"path": "master-alpha", "master_usi_dev_id": "DEV-M1"},
        "DM-0042": {"path": "master-beta", "master_usi_dev_id": "DEV-M2"},
    }
    assert result == expected

    raw = json.loads((dev_dir / "_dev_master_index.json").read_text(encoding="utf-8"))
    assert set(raw.keys()) == {"built_at", "entries"}
    datetime.fromisoformat(raw["built_at"])
    assert raw["entries"] == expected
    assert developer_index.load_master_index(dev_dir) == expected


# ---------------------------------------------------------------------------
# Corrupted index files
# ---------------------------------------------------------------------------


def test_corrupted_index_does_not_crash_load(dev_env):
    dev_dir = dev_env["dev_dir"]
    idx_path = dev_dir / "_dev_index.json"

    idx_path.write_text("{corrupt json", encoding="utf-8")
    assert developer_index.load(dev_dir) is None

    # Valid JSON that is not a dict is also caught inside load()'s try/except
    idx_path.write_text("[]", encoding="utf-8")
    st = idx_path.stat()
    os.utime(idx_path, (st.st_atime, st.st_mtime + 5))
    assert developer_index.load(dev_dir) is None


def test_corrupted_index_does_not_crash_upsert(dev_env):
    data_dir, dev_dir, dm = dev_env["data_dir"], dev_env["dev_dir"], dev_env["dm"]

    dm.create_developer_file({
        "usi_dev_id": "DEV-CORRUPT",
        "developer_slug": "corrupt-dev",
        "name": "Corrupt Test Dev",
        "portal_mapping": {"rp": {"id": "901"}},
    })
    idx_path = dev_dir / "_dev_index.json"
    idx_path.write_text("{corrupt json", encoding="utf-8")

    # SUSPECT: upsert() only wraps json.loads() in try/except; valid non-dict JSON (e.g. "[]")
    # raises AttributeError on index.get("entries", []) outside the try block.
    assert developer_index.upsert(data_dir, dev_dir, "corrupt-dev", "DEV-CORRUPT") is False
    assert idx_path.read_text(encoding="utf-8") == "{corrupt json"


def test_corrupted_index_does_not_crash_remove(dev_env):
    dev_dir = dev_env["dev_dir"]
    idx_path = dev_dir / "_dev_index.json"
    idx_path.write_text("{corrupt json", encoding="utf-8")

    # SUSPECT: remove() only wraps json.loads() in try/except; valid non-dict JSON (e.g. "[]")
    # raises AttributeError on index.get("entries", []) outside the try block.
    assert developer_index.remove(dev_dir, "DEV-ANY") is False
    assert idx_path.read_text(encoding="utf-8") == "{corrupt json"


def test_corrupted_master_index_does_not_crash_load_and_upsert(dev_env):
    dev_dir = dev_env["dev_dir"]
    master_idx_path = dev_dir / "_dev_master_index.json"
    master_idx_path.write_text("{corrupt json", encoding="utf-8")
    # Advance mtime so load_master_index() cannot collide with an earlier test's mtime-only cache
    st = master_idx_path.stat()
    os.utime(master_idx_path, (st.st_atime, st.st_mtime + 30))

    # SUSPECT: upsert_master() also only wraps json.loads() in try/except; valid non-dict JSON
    # (e.g. "[]") raises AttributeError on data.setdefault("entries", {}) outside the try block.
    assert developer_index.load_master_index(dev_dir) is None
    assert developer_index.upsert_master(
        dev_dir,
        {"dev_master_id": "DM-1", "master_usi_dev_id": "DEV-1"},
        "any-slug",
    ) is False
    assert master_idx_path.read_text(encoding="utf-8") == "{corrupt json"
