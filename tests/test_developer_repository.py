"""Characterization tests pinning the current public & semi-public behaviour
of python_worker.developer_repository.DeveloperRepository against real files
under isolated_runtime.
"""
import json
from datetime import datetime
from pathlib import Path

import pytest

from python_worker import developer_index
from python_worker.developer_repository import DeveloperRepository
from python_worker.investment_index import get_investment_index


@pytest.fixture
def repo_env(isolated_runtime):
    """Real data_dir, dev_dir, and DeveloperRepository inside isolated_runtime."""
    data_dir = isolated_runtime["data_dir"]
    dev_dir = isolated_runtime["public"] / "USIdev"
    repo = DeveloperRepository(data_dir, dev_dir)
    return {
        "public": isolated_runtime["public"],
        "data_dir": data_dir,
        "dev_dir": dev_dir,
        "tmp_root": isolated_runtime["public"].parent,
        "repo": repo,
    }


def _write_json(path: Path, payload: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _write_investment(
    data_dir: Path,
    *,
    usi_inv_id: str,
    dev_slug: str,
    inv_slug: str,
    portal: str,
    portal_id: str,
    usi_dev_id: str | None = None,
    sources: dict | None = None,
    coords: list[float] | None = None,
    last_updated_ts: int | float | None = None,
    source: str | None = None,
) -> Path:
    payload: dict = {
        "usi_inv_id": usi_inv_id,
        "developer_slug": dev_slug,
        "investment_slug": inv_slug,
        "name": f"Inwestycja {inv_slug}",
        "portal": portal,
        "portal_id": portal_id,
        "sources": sources if sources is not None else {portal: {"id": portal_id}},
    }
    if usi_dev_id is not None:
        payload["usi_dev_id"] = usi_dev_id
    if coords is not None:
        payload["coords"] = coords
    if last_updated_ts is not None:
        payload["last_updated_ts"] = last_updated_ts
    if source is not None:
        payload["source"] = source
    return _write_json(data_dir / dev_slug / inv_slug / f"usi_{portal}_{portal_id}.json", payload)


# ---------------------------------------------------------------------------
# Path helpers: _dev_file_path, _dev_file_path_old_canonical, _dev_file_path_legacy
# ---------------------------------------------------------------------------


def test_dev_file_path_with_explicit_id_returns_id_slug_path(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]

    result = repo._dev_file_path("acme-dev", "DEV-0001")

    assert result == dev_dir / "acme-dev" / "usi_dev_DEV-0001_acme-dev.json"
    assert not result.exists()


def test_dev_file_path_without_id_globs_sorted_id_slug_files(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]
    p2 = _write_json(dev_dir / "acme-dev" / "usi_dev_DEV-0002_acme-dev.json", {"usi_dev_id": "DEV-0002"})
    p1 = _write_json(dev_dir / "acme-dev" / "usi_dev_DEV-0001_acme-dev.json", {"usi_dev_id": "DEV-0001"})

    result = repo._dev_file_path("acme-dev")

    assert p2.exists()
    assert result == p1


def test_dev_file_path_without_id_returns_none_when_missing_or_portal_named(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]

    assert repo._dev_file_path("nonexistent-dev") is None

    # SUSPECT: _dev_file_path() globs usi_dev_*_{dev_slug}.json, which does not match
    # create_developer_file()'s actual usi_dev_{portal}_{portal_id}.json filenames.
    _write_json(dev_dir / "acme-dev" / "usi_dev_rp_101.json", {
        "usi_dev_id": "DEV-0001",
        "developer_slug": "acme-dev",
    })
    assert repo._dev_file_path("acme-dev") is None


def test_dev_file_path_old_canonical_returns_subdir_slug_path(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]

    assert repo._dev_file_path_old_canonical("acme-dev") == dev_dir / "acme-dev" / "usi_dev_acme-dev.json"


def test_dev_file_path_legacy_returns_flat_path(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]

    assert repo._dev_file_path_legacy("acme-dev") == dev_dir / "usi_dev_acme-dev.json"


# ---------------------------------------------------------------------------
# generate_usi_id & counter isolation
# ---------------------------------------------------------------------------


def test_generate_usi_id_formats_prefixes_and_increments_counters(repo_env):
    repo, tmp_root = repo_env["repo"], repo_env["tmp_root"]

    assert repo.generate_usi_id("DEV") == "DEV-0001"
    assert repo.generate_usi_id("DEV") == "DEV-0002"
    assert repo.generate_usi_id("DM") == "DM-0001"
    assert repo.generate_usi_id("INV") == "INV-0001"
    assert repo.generate_usi_id("IM") == "IM-0001"

    counters_file = tmp_root / "usi_counters.json"
    assert counters_file.exists()
    assert json.loads(counters_file.read_text(encoding="utf-8")) == {
        "dev": 2,
        "inv": 1,
        "dm": 1,
        "im": 1,
    }


def test_generate_usi_id_unknown_prefix_shares_dev_counter(repo_env):
    repo = repo_env["repo"]

    assert repo.generate_usi_id("DEV") == "DEV-0001"
    assert repo.generate_usi_id("CUSTOM") == "CUSTOM-0002"


def test_generate_usi_id_uses_isolated_counters_without_touching_real_file(repo_env):
    repo, tmp_root = repo_env["repo"], repo_env["tmp_root"]
    real_counters = Path(__file__).resolve().parent.parent / "python_worker" / "data" / "usi_counters.json"
    before = real_counters.read_text(encoding="utf-8") if real_counters.exists() else None

    generated = repo.generate_usi_id("DEV")

    assert generated == "DEV-0001"
    assert repo.counters_path == tmp_root / "usi_counters.json"
    assert repo.counters_path.exists()
    after = real_counters.read_text(encoding="utf-8") if real_counters.exists() else None
    assert after == before


# ---------------------------------------------------------------------------
# create_developer_file
# ---------------------------------------------------------------------------


def test_create_developer_file_requires_developer_slug(repo_env):
    repo = repo_env["repo"]

    with pytest.raises(ValueError, match="developer_slug is required"):
        repo.create_developer_file({"name": "Missing Slug"})


def test_create_developer_file_creates_portal_file_assigns_id_flattens_crawler_and_strips_level3(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]
    payload = {
        "developer_slug": "acme-dev",
        "name": "Acme Development",
        "parent_id": "DEV-PARENT",
        "portal_mapping": {"rp": {"id": "101"}, "oto": None, "to": None},
        "crawler": {
            "last_maintenance": "2026-01-15T10:00:00",
            "new_since_review": 4,
            "maintenance_success": True,
        },
        "events": [{"type": "old"}],
        "merged_from": [{"usi_dev_id": "DEV-9999"}],
        "is_master": True,
        "is_child": False,
        "original_portal_mapping": {"rp": {"id": "101"}},
        "investments_count": 7,
        "resources": {"base_dir": "/tmp/fake"},
        "suggestions": [{"usi_dev_id": "DEV-8888"}],
    }

    out_path = repo.create_developer_file(payload)

    assert out_path == dev_dir / "acme-dev" / "usi_dev_rp_101.json"
    assert out_path.exists()
    saved = json.loads(out_path.read_text(encoding="utf-8"))
    assert saved["usi_dev_id"] == "DEV-0001"
    assert saved["developer_slug"] == "acme-dev"
    assert saved["name"] == "Acme Development"
    assert saved["parent_id"] == "DEV-PARENT"
    assert saved["portal_mapping"] == {"rp": {"id": "101"}, "oto": None, "to": None}
    assert saved["last_maintenance"] == "2026-01-15T10:00:00"
    assert saved["new_since_review"] == 4
    assert saved["maintenance_success"] is True
    datetime.fromisoformat(saved["audit"]["created_at"])
    datetime.fromisoformat(saved["audit"]["updated_at"])
    for stripped_key in (
        "crawler",
        "events",
        "merged_from",
        "is_master",
        "is_child",
        "original_portal_mapping",
        "investments_count",
        "resources",
        "suggestions",
    ):
        assert stripped_key not in saved


def test_create_developer_file_without_portal_mapping_writes_unknown_unknown(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]

    out_path = repo.create_developer_file({"developer_slug": "bare-dev", "name": "Bare Dev"})

    assert out_path == dev_dir / "bare-dev" / "usi_dev_unknown_unknown.json"
    saved = json.loads(out_path.read_text(encoding="utf-8"))
    assert saved["usi_dev_id"] == "DEV-0001"
    assert saved["portal_mapping"] == {"rp": None, "oto": None, "to": None}


def test_create_developer_file_idempotency_with_explicit_id_vs_without_id(repo_env):
    repo, tmp_root = repo_env["repo"], repo_env["tmp_root"]

    first_path = repo.create_developer_file({
        "developer_slug": "idem-dev",
        "name": "Idem V1",
        "portal_mapping": {"rp": {"id": "55"}},
    })
    second_path = repo.create_developer_file({
        "usi_dev_id": "DEV-0001",
        "developer_slug": "idem-dev",
        "name": "Idem V2",
        "portal_mapping": {"rp": {"id": "55"}},
    })

    assert first_path == second_path
    assert json.loads(second_path.read_text(encoding="utf-8"))["usi_dev_id"] == "DEV-0001"
    assert json.loads(second_path.read_text(encoding="utf-8"))["name"] == "Idem V2"
    assert json.loads((tmp_root / "usi_counters.json").read_text(encoding="utf-8"))["dev"] == 1

    # SUSPECT: create_developer_file() searches subdir.glob(f"usi_dev_*_{dev_slug}.json"),
    # so it fails to match its own usi_dev_rp_55.json output and allocates a new DEV-0002
    # when called again without an explicit usi_dev_id.
    third_path = repo.create_developer_file({
        "developer_slug": "idem-dev",
        "name": "Idem V3",
        "portal_mapping": {"rp": {"id": "55"}},
    })
    assert third_path == first_path
    assert json.loads(third_path.read_text(encoding="utf-8"))["usi_dev_id"] == "DEV-0002"
    assert json.loads((tmp_root / "usi_counters.json").read_text(encoding="utf-8"))["dev"] == 2


def test_create_developer_file_migrates_old_id_slug_file_preserving_id_audit_and_master(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]
    old_file = _write_json(dev_dir / "mig-dev" / "usi_dev_DEV-0777_mig-dev.json", {
        "usi_dev_id": "DEV-0777",
        "developer_slug": "mig-dev",
        "name": "Old Name",
        "master_id": "DM-0009",
        "portal_mapping": {"rp": {"id": "77"}, "oto": None, "to": None},
        "audit": {
            "created_at": "2025-01-01T00:00:00",
            "updated_at": "2025-01-01T00:00:00",
        },
    })

    new_file = repo.create_developer_file({
        "developer_slug": "mig-dev",
        "name": "Migrated Name",
        "portal_mapping": {"rp": {"id": "77"}},
    })

    assert new_file == dev_dir / "mig-dev" / "usi_dev_rp_77.json"
    assert new_file.exists()
    assert not old_file.exists()
    saved = json.loads(new_file.read_text(encoding="utf-8"))
    assert saved["usi_dev_id"] == "DEV-0777"
    assert saved["master_id"] == "DM-0009"
    assert saved["audit"]["created_at"] == "2025-01-01T00:00:00"
    assert saved["audit"]["updated_at"] != "2025-01-01T00:00:00"


def test_create_developer_file_without_portal_mapping_inherits_existing_but_writes_unknown(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]
    old_file = _write_json(dev_dir / "inherit-dev" / "usi_dev_DEV-0010_inherit-dev.json", {
        "usi_dev_id": "DEV-0010",
        "developer_slug": "inherit-dev",
        "name": "Before",
        "portal_mapping": {"rp": {"id": "10"}, "oto": None, "to": None},
    })

    # SUSPECT: incoming_portal is computed before existing_data["portal_mapping"] is inherited,
    # so omitting portal_mapping writes usi_dev_unknown_unknown.json (and deletes the old file)
    # even though the saved JSON retains rp={"id": "10"}.
    out_path = repo.create_developer_file({
        "developer_slug": "inherit-dev",
        "name": "After",
    })

    assert out_path == dev_dir / "inherit-dev" / "usi_dev_unknown_unknown.json"
    assert not old_file.exists()
    saved = json.loads(out_path.read_text(encoding="utf-8"))
    assert saved["usi_dev_id"] == "DEV-0010"
    assert saved["portal_mapping"] == {"rp": {"id": "10"}, "oto": None, "to": None}


def test_create_developer_file_replaces_portal_mapping_instead_of_merging(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]
    # Case 1: existing file also carries matching oto agency_id + rp id — incoming oto replaces rp.
    _write_json(dev_dir / "merge-pm" / "usi_dev_DEV-0020_merge-pm.json", {
        "usi_dev_id": "DEV-0020",
        "developer_slug": "merge-pm",
        "name": "PM Dev",
        "portal_mapping": {"rp": {"id": "20"}, "oto": {"agency_id": "202"}, "to": None},
    })

    # SUSPECT: when developer_data already contains portal_mapping, existing_data["portal_mapping"]
    # is never merged in; incoming portal_mapping replaces it completely (dropping rp).
    out_same = repo.create_developer_file({
        "developer_slug": "merge-pm",
        "name": "PM Dev Updated",
        "portal_mapping": {"oto": {"agency_id": "202"}},
    })
    assert out_same == dev_dir / "merge-pm" / "usi_dev_oto_202.json"
    saved_same = json.loads(out_same.read_text(encoding="utf-8"))
    assert saved_same["usi_dev_id"] == "DEV-0020"
    assert saved_same["portal_mapping"] == {"oto": {"agency_id": "202"}}

    # Case 2: existing file has oto=None; scanning curr_pm.get("agency_id") raises AttributeError
    # (caught and logged), so existing_data is empty and a brand-new DEV-0001 is created.
    _write_json(dev_dir / "split-pm" / "usi_dev_DEV-0030_split-pm.json", {
        "usi_dev_id": "DEV-0030",
        "developer_slug": "split-pm",
        "name": "Split PM",
        "portal_mapping": {"rp": {"id": "30"}, "oto": None, "to": None},
    })
    out_new = repo.create_developer_file({
        "developer_slug": "split-pm",
        "name": "Split PM Oto",
        "portal_mapping": {"oto": {"agency_id": "303"}},
    })
    assert out_new == dev_dir / "split-pm" / "usi_dev_oto_303.json"
    assert json.loads(out_new.read_text(encoding="utf-8"))["usi_dev_id"] == "DEV-0001"


def test_create_developer_file_to_portal_lookup_checks_agency_id_not_id(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]
    old_file = _write_json(dev_dir / "to-dev" / "usi_dev_DEV-0050_to-dev.json", {
        "usi_dev_id": "DEV-0050",
        "developer_slug": "to-dev",
        "name": "TO Dev",
        "portal_mapping": {"rp": None, "oto": None, "to": {"id": "to-99"}},
    })

    # SUSPECT: for 'to', the matching loop reads .get("agency_id") instead of .get("id"),
    # while the filename builder uses .get("id") or .get("agency_id"), so it fails to match
    # the existing file and mints a new DEV-0001.
    out_path = repo.create_developer_file({
        "developer_slug": "to-dev",
        "name": "TO Dev Updated",
        "portal_mapping": {"to": {"id": "to-99"}},
    })

    assert out_path == dev_dir / "to-dev" / "usi_dev_to_to-99.json"
    assert old_file.exists()
    assert json.loads(out_path.read_text(encoding="utf-8"))["usi_dev_id"] == "DEV-0001"


def test_create_developer_file_upserts_existing_developer_index(repo_env):
    repo, data_dir, dev_dir = repo_env["repo"], repo_env["data_dir"], repo_env["dev_dir"]

    repo.create_developer_file({
        "developer_slug": "dev-one",
        "name": "Dev One",
        "portal_mapping": {"rp": {"id": "1"}},
    })
    assert developer_index.rebuild(data_dir, dev_dir) == 1

    repo.create_developer_file({
        "developer_slug": "dev-two",
        "name": "Dev Two",
        "portal_mapping": {"rp": {"id": "2"}},
    })

    entries = developer_index.load(dev_dir)
    assert entries is not None
    assert {e["usi_dev_id"]: e["name"] for e in entries} == {
        "DEV-0001": "Dev One",
        "DEV-0002": "Dev Two",
    }


# ---------------------------------------------------------------------------
# Anchor lookup, get_developer, get_developer_by_id, get_developer_resources
# ---------------------------------------------------------------------------


def test_find_anchor_by_id_disk_scan_index_lookup_and_unknown_none(repo_env):
    repo, data_dir, dev_dir = repo_env["repo"], repo_env["data_dir"], repo_env["dev_dir"]
    anchor = _write_json(dev_dir / "alpha-dev" / "usi_dev_rp_11.json", {
        "usi_dev_id": "DEV-0011",
        "developer_slug": "alpha-dev",
        "name": "Alpha",
    })

    assert repo._find_anchor_by_id("") is None
    assert repo._find_anchor_by_id(None) is None
    assert repo._find_anchor_by_id("DEV-9999") is None
    assert repo._find_anchor_by_id("DEV-0011") == anchor

    assert developer_index.rebuild(data_dir, dev_dir) == 1
    assert repo._find_anchor_by_id("DEV-0011") == anchor
    assert repo._find_anchor_by_id("DEV-9999") is None


def test_find_anchor_by_id_ignores_flat_legacy_files(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]
    # SUSPECT: _find_anchor_by_id() only globs */usi_dev_*.json; flat dev_dir/usi_dev_*.json
    # files (even with a valid usi_dev_id) return None.
    _write_json(dev_dir / "usi_dev_flat-dev.json", {
        "usi_dev_id": "DEV-FLAT",
        "developer_slug": "flat-dev",
        "name": "Flat Dev",
    })

    assert repo._find_anchor_by_id("DEV-FLAT") is None


def test_get_developer_rejects_non_dev_ids_and_returns_none_for_unknown(repo_env):
    repo = repo_env["repo"]
    repo.create_developer_file({
        "usi_dev_id": "DEV-0001",
        "developer_slug": "acme-dev",
        "name": "Acme",
        "portal_mapping": {"rp": {"id": "101"}},
    })

    assert repo.get_developer("") is None
    assert repo.get_developer(None) is None
    assert repo.get_developer("acme-dev") is None
    assert repo.get_developer("INV-0001") is None
    assert repo.get_developer("DEV-9999") is None


def test_get_developer_by_id_returns_none_for_unknown(repo_env):
    repo = repo_env["repo"]

    assert repo.get_developer_by_id("") is None
    assert repo.get_developer_by_id("DEV-9999") is None


def test_get_developer_by_id_attaches_stringified_resources_and_enriches(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]
    anchor = repo.create_developer_file({
        "usi_dev_id": "DEV-0001",
        "developer_slug": "acme-dev",
        "name": "Acme",
        "portal_mapping": {"rp": {"id": "101"}},
    })
    repo.append_dev_log("acme-dev", {"type": "init"})
    log_path = dev_dir / "acme-dev" / "dev_log_acme-dev.txt"

    result = repo.get_developer_by_id("DEV-0001")

    assert result is not None
    assert result["usi_dev_id"] == "DEV-0001"
    assert result["resources"] == {
        "base_dir": str(dev_dir / "acme-dev"),
        "files": {
            "anchor": str(anchor),
            "logs": [str(log_path)],
        },
    }
    assert result["merged_from"] == []
    assert result["suggestions"] == []
    assert result["investments_count"] == 0
    assert result["investments"] == []
    assert result["last_updated"] is None
    assert result["new_since_review"] == 0
    assert result["maintenance_overdue_score"] == 0
    assert result["unregistered_count"] == 0


def test_get_developer_index_hit_omits_resources_unlike_disk_fallback(repo_env):
    repo, data_dir, dev_dir = repo_env["repo"], repo_env["data_dir"], repo_env["dev_dir"]
    repo.create_developer_file({
        "usi_dev_id": "DEV-0001",
        "developer_slug": "acme-dev",
        "name": "Acme",
        "portal_mapping": {"rp": {"id": "101"}},
    })

    without_index = repo.get_developer("DEV-0001")
    assert without_index is not None
    assert "resources" in without_index

    assert developer_index.rebuild(data_dir, dev_dir) == 1
    with_index = repo.get_developer("DEV-0001")
    assert with_index is not None
    assert with_index["usi_dev_id"] == "DEV-0001"
    assert "resources" not in with_index


def test_get_developer_resources_returns_paths_for_anchor_master_and_logs(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]
    anchor = _write_json(dev_dir / "master-slug" / "usi_dev_rp_1.json", {
        "usi_dev_id": "DEV-M1",
        "developer_slug": "master-slug",
        "name": "Master Dev",
        "master_id": "DM-0001",
        "portal_mapping": {"rp": {"id": "1"}},
    })
    master = _write_json(dev_dir / "master-slug" / "dev_master_DM-0001.json", {
        "dev_master_id": "DM-0001",
        "master_usi_dev_id": "DEV-M1",
        "master_slug": "master-slug",
        "merged_from": [],
        "dismissed": [],
    })
    repo.append_dev_log("master-slug", {"type": "created"})
    log_file = dev_dir / "master-slug" / "dev_log_master-slug.txt"

    res = repo.get_developer_resources("DEV-M1")

    assert res == {
        "id": "DEV-M1",
        "type": "developer",
        "base_dir": dev_dir / "master-slug",
        "files": {
            "anchor": anchor,
            "master": master,
            "logs": [log_file],
        },
        "metadata": {
            "slug": "master-slug",
            "master_id": "DM-0001",
            "name": "Master Dev",
        },
    }


def test_get_developer_resources_returns_none_for_unknown_or_missing_slug(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]
    _write_json(dev_dir / "no-slug" / "usi_dev_rp_9.json", {
        "usi_dev_id": "DEV-NOSLUG",
        "name": "No Slug",
    })

    assert repo.get_developer_resources("DEV-MISSING") is None
    assert repo.get_developer_resources("DEV-NOSLUG") is None


# ---------------------------------------------------------------------------
# list_developers
# ---------------------------------------------------------------------------


def test_list_developers_disk_fallback_scans_three_locations_and_excludes_children(repo_env):
    repo, data_dir, dev_dir = repo_env["repo"], repo_env["data_dir"], repo_env["dev_dir"]

    # 1. Subdir master + child + Level 3 dev_master
    _write_json(dev_dir / "master-dev" / "usi_dev_rp_1.json", {
        "usi_dev_id": "DEV-M1",
        "developer_slug": "master-dev",
        "name": "Master Dev",
        "master_id": "DM-0001",
        "portal_mapping": {"rp": {"id": "1"}},
    })
    _write_json(dev_dir / "child-dev" / "usi_dev_oto_2.json", {
        "usi_dev_id": "DEV-C1",
        "developer_slug": "child-dev",
        "name": "Child Dev",
        "master_id": "DM-0001",
        "portal_mapping": {"oto": {"agency_id": "2"}},
    })
    _write_json(dev_dir / "master-dev" / "dev_master_DM-0001.json", {
        "dev_master_id": "DM-0001",
        "master_usi_dev_id": "DEV-M1",
        "master_slug": "master-dev",
        "merged_from": [{"usi_dev_id": "DEV-C1", "slug": "child-dev", "name": "Child Dev"}],
        "dismissed": [],
    })
    # 2. Legacy flat in dev_dir
    _write_json(dev_dir / "usi_dev_flat-dev.json", {
        "usi_dev_id": "DEV-FLAT",
        "developer_slug": "flat-dev",
        "name": "Flat Dev",
    })
    # 3. Legacy in data_dir (and a DEV-NNNN-prefixed file in data_dir that regex must skip)
    _write_json(data_dir / "legacy-dev" / "usi_dev_legacy-dev.json", {
        "usi_dev_id": "DEV-LEG",
        "developer_slug": "legacy-dev",
        "name": "Legacy Dev",
    })
    _write_json(data_dir / "skip-dev" / "usi_dev_DEV-9999_skip-dev.json", {
        "usi_dev_id": "DEV-SKIP",
        "developer_slug": "skip-dev",
        "name": "Skipped New Format In Data Dir",
    })

    devs = repo.list_developers()

    by_id = {d["usi_dev_id"]: d for d in devs}
    assert set(by_id.keys()) == {"DEV-M1", "DEV-FLAT", "DEV-LEG"}
    assert by_id["DEV-M1"]["is_master"] is True
    assert by_id["DEV-M1"]["merged_from"] == [
        {"usi_dev_id": "DEV-C1", "slug": "child-dev", "name": "Child Dev"}
    ]


def test_list_developers_deduplicates_by_usi_dev_id_preferring_dev_dir_subdir(repo_env):
    repo, data_dir, dev_dir = repo_env["repo"], repo_env["data_dir"], repo_env["dev_dir"]
    _write_json(dev_dir / "dup-sub" / "usi_dev_rp_1.json", {
        "usi_dev_id": "DEV-DUP",
        "developer_slug": "dup-sub",
        "name": "Subdir Winner",
    })
    _write_json(dev_dir / "usi_dev_dup-flat.json", {
        "usi_dev_id": "DEV-DUP",
        "developer_slug": "dup-flat",
        "name": "Flat Loser",
    })
    _write_json(data_dir / "dup-data" / "usi_dev_dup-data.json", {
        "usi_dev_id": "DEV-DUP",
        "developer_slug": "dup-data",
        "name": "Data Loser",
    })

    devs = repo.list_developers()

    assert [(d["usi_dev_id"], d["name"]) for d in devs] == [("DEV-DUP", "Subdir Winner")]


def test_list_developers_only_merged_includes_any_portal_mapped_developer(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]
    _write_json(dev_dir / "merged-only" / "usi_dev_rp_1.json", {
        "usi_dev_id": "DEV-M",
        "developer_slug": "merged-only",
        "name": "Has Master",
        "master_id": "DM-0001",
        "portal_mapping": {"rp": None, "oto": None, "to": None},
    })
    _write_json(dev_dir / "merged-only" / "dev_master_DM-0001.json", {
        "dev_master_id": "DM-0001",
        "master_usi_dev_id": "DEV-M",
        "master_slug": "merged-only",
        "merged_from": [],
        "dismissed": [],
    })
    _write_json(dev_dir / "mapped-unmerged" / "usi_dev_rp_2.json", {
        "usi_dev_id": "DEV-MAPPED",
        "developer_slug": "mapped-unmerged",
        "name": "Mapped Unmerged",
        "portal_mapping": {"rp": {"id": "2"}, "oto": None, "to": None},
    })
    _write_json(dev_dir / "unmapped" / "usi_dev_unknown_unknown.json", {
        "usi_dev_id": "DEV-UNMAPPED",
        "developer_slug": "unmapped",
        "name": "Unmapped",
        "portal_mapping": {"rp": None, "oto": None, "to": None},
    })

    # SUSPECT: only_merged=True keeps any developer that has a portal_mapping entry
    # even when master_id and merged_from are empty; only completely unmapped records are excluded.
    all_ids = {d["usi_dev_id"] for d in repo.list_developers(only_merged=False)}
    merged_ids = {d["usi_dev_id"] for d in repo.list_developers(only_merged=True)}

    assert all_ids == {"DEV-M", "DEV-MAPPED", "DEV-UNMAPPED"}
    assert merged_ids == {"DEV-M", "DEV-MAPPED"}


def test_list_developers_uses_index_when_present_and_excludes_children(repo_env):
    repo, data_dir, dev_dir = repo_env["repo"], repo_env["data_dir"], repo_env["dev_dir"]
    _write_json(dev_dir / "master-co" / "usi_dev_rp_10.json", {
        "usi_dev_id": "DEV-M1",
        "developer_slug": "master-co",
        "name": "Master Co",
        "master_id": "DM-0001",
        "portal_mapping": {"rp": {"id": "10"}},
    })
    _write_json(dev_dir / "child-co" / "usi_dev_oto_20.json", {
        "usi_dev_id": "DEV-C1",
        "developer_slug": "child-co",
        "name": "Child Co",
        "master_id": "DM-0001",
        "portal_mapping": {"oto": {"agency_id": "20"}},
    })
    _write_json(dev_dir / "master-co" / "dev_master_DM-0001.json", {
        "dev_master_id": "DM-0001",
        "master_usi_dev_id": "DEV-M1",
        "master_slug": "master-co",
        "merged_from": [{"usi_dev_id": "DEV-C1", "slug": "child-co", "name": "Child Co"}],
        "dismissed": [],
    })
    assert developer_index.rebuild(data_dir, dev_dir) == 2

    devs = repo.list_developers()

    assert [d["usi_dev_id"] for d in devs] == ["DEV-M1"]
    assert devs[0]["is_master"] is True
    assert devs[0]["portal_mapping"] == {"rp": {"id": "10"}, "oto": {"agency_id": "20"}}


def test_list_developers_returns_stable_results_across_repeated_calls(repo_env):
    repo, data_dir, dev_dir = repo_env["repo"], repo_env["data_dir"], repo_env["dev_dir"]
    _write_investment(
        data_dir,
        usi_inv_id="rp_101",
        dev_slug="stable-dev",
        inv_slug="inv-one",
        portal="rp",
        portal_id="101",
        usi_dev_id="DEV-0001",
        last_updated_ts=1700000000,
    )
    get_investment_index().rebuild()
    repo.create_developer_file({
        "usi_dev_id": "DEV-0001",
        "developer_slug": "stable-dev",
        "name": "Stable Dev",
        "portal_mapping": {"rp": {"id": "101"}},
    })

    first_disk = repo.list_developers()
    second_disk = repo.list_developers()
    assert first_disk == second_disk
    assert first_disk[0]["investments_count"] == 1
    assert first_disk[0]["last_updated"] == 1700000000

    assert developer_index.rebuild(data_dir, dev_dir) == 1
    first_idx = repo.list_developers()
    second_idx = repo.list_developers()
    assert first_idx == second_idx
    assert first_idx[0]["investments_count"] == 1


# ---------------------------------------------------------------------------
# Logging: append_dev_log, log_event, _append_event
# ---------------------------------------------------------------------------


def test_append_dev_log_creates_and_appends_jsonl_with_iso_timestamp(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]

    repo.append_dev_log("alpha-dev", {"type": "scan", "count": 3})
    repo.append_dev_log("alpha-dev", {"type": "update", "note": "Zażółć"})

    log_file = dev_dir / "alpha-dev" / "dev_log_alpha-dev.txt"
    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    e1, e2 = json.loads(lines[0]), json.loads(lines[1])
    datetime.fromisoformat(e1["at"])
    datetime.fromisoformat(e2["at"])
    assert e1["type"] == "scan" and e1["count"] == 3
    assert e2["type"] == "update" and e2["note"] == "Zażółć"


def test_log_event_appends_to_anchor_parent_log_and_returns_true(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]
    repo.create_developer_file({
        "usi_dev_id": "DEV-0001",
        "developer_slug": "alpha-dev",
        "name": "Alpha",
        "portal_mapping": {"rp": {"id": "10"}},
    })

    ok = repo.log_event("DEV-0001", {"type": "manual_check", "ok": True})

    assert ok is True
    log_file = dev_dir / "alpha-dev" / "dev_log_alpha-dev.txt"
    entries = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    assert len(entries) == 1
    assert entries[0]["type"] == "manual_check"
    assert entries[0]["ok"] is True


def test_log_event_returns_false_for_unknown_id(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]

    assert repo.log_event("DEV-MISSING", {"type": "noop"}) is False
    assert list(dev_dir.rglob("dev_log_*.txt")) == []


def test_append_event_shim_writes_when_slug_present_and_skips_when_missing(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]

    repo._append_event({"developer_slug": "shim-dev"}, {"type": "legacy"})
    repo._append_event({"name": "No Slug"}, {"type": "ignored"})

    log_file = dev_dir / "shim-dev" / "dev_log_shim-dev.txt"
    assert log_file.exists()
    entries = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    assert len(entries) == 1
    assert entries[0]["type"] == "legacy"
    assert len(list(dev_dir.rglob("dev_log_*.txt"))) == 1


# ---------------------------------------------------------------------------
# Raw saving & discovery snapshot
# ---------------------------------------------------------------------------


def test_save_raw_json_unwraps_raw_details_and_writes_raw_portal_id(repo_env):
    repo, data_dir = repo_env["repo"], repo_env["data_dir"]

    out_path = repo.save_raw_json(
        {
            "developer_slug": "dev-a",
            "investment_slug": "inv-1",
            "raw_details": {"title": "Inwestycja 1", "price": 500000},
        },
        portal_id="12345",
        portal_prefix="rp",
    )

    expected = data_dir / "dev-a" / "inv-1" / "raw_rp_12345.json"
    assert out_path == expected
    assert json.loads(expected.read_text(encoding="utf-8")) == {
        "title": "Inwestycja 1",
        "price": 500000,
    }
    assert (data_dir / "dev-a" / "inv-1" / "processing_log_inv-1.txt").exists()


def test_save_raw_json_saves_flat_payload_without_raw_details(repo_env):
    repo, data_dir = repo_env["repo"], repo_env["data_dir"]
    payload = {"developer_slug": "dev-b", "investment_slug": "inv-2", "id": "99"}

    out_path = repo.save_raw_json(payload, portal_id="99", portal_prefix="to")

    expected = data_dir / "dev-b" / "inv-2" / "raw_to_99.json"
    assert out_path == expected
    assert json.loads(expected.read_text(encoding="utf-8")) == payload


def test_save_dev_raw_json_writes_raw_portal_id_and_dev_log_in_dev_dir(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]

    out_path = repo.save_dev_raw_json(
        {
            "developer_slug": "dev-c",
            "raw_details": {"agency": "Dev C", "id": 777},
        },
        portal_prefix="oto",
        portal_id="abc777",
    )

    expected = dev_dir / "dev-c" / "raw_oto_abc777.json"
    assert out_path == expected
    assert json.loads(expected.read_text(encoding="utf-8")) == {"agency": "Dev C", "id": 777}

    dev_log = dev_dir / "dev-c" / "dev_log_oto_abc777.txt"
    assert dev_log.exists()
    entry = json.loads(dev_log.read_text(encoding="utf-8").splitlines()[0])
    assert entry["portal"] == "oto"
    assert entry["portal_id"] == "abc777"


def test_save_raw_and_save_dev_raw_raise_value_error_without_slugs(repo_env):
    repo = repo_env["repo"]

    with pytest.raises(ValueError):
        repo.save_raw_json({"raw_details": {"x": 1}}, portal_id="1", portal_prefix="rp")

    with pytest.raises(ValueError):
        repo.save_dev_raw_json({"raw_details": {"x": 1}}, portal_prefix="rp", portal_id="1")


def test_save_discovery_snapshot_falls_back_to_system_id_subdir(repo_env):
    repo, dev_dir = repo_env["repo"], repo_env["dev_dir"]
    repo.create_developer_file({
        "usi_dev_id": "DEV-0001",
        "developer_slug": "acme-dev",
        "name": "Acme",
        "portal_mapping": {"rp": {"id": "101"}},
    })

    # SUSPECT: get_developer_by_id() sets resources["base_dir"] rather than a top-level
    # "directory" key, so save_discovery_snapshot() falls back to dev_dir / system_id / discovery.json
    # (with dev_slug=system_id) instead of the developer's slug directory.
    out_known = repo.save_discovery_snapshot("DEV-0001", [{"portal": "rp", "id": "501"}])
    assert out_known == dev_dir / "DEV-0001" / "discovery.json"
    saved_known = json.loads(out_known.read_text(encoding="utf-8"))
    assert saved_known["system_id"] == "DEV-0001"
    assert saved_known["dev_slug"] == "DEV-0001"
    datetime.fromisoformat(saved_known["checked_at"])
    assert saved_known["items"] == [{"portal": "rp", "id": "501"}]

    out_unknown = repo.save_discovery_snapshot("DEV-UNKNOWN", [])
    assert out_unknown == dev_dir / "DEV-UNKNOWN" / "discovery.json"
    assert json.loads(out_unknown.read_text(encoding="utf-8"))["items"] == []


# ---------------------------------------------------------------------------
# Inventory helpers & _enrich_with_master
# ---------------------------------------------------------------------------


def test_inventory_helpers_index_real_investments_by_dev_and_portal_ids(repo_env):
    data_dir, dev_dir = repo_env["data_dir"], repo_env["dev_dir"]
    _write_investment(
        data_dir,
        usi_inv_id="rp_10",
        dev_slug="dev-a",
        inv_slug="inv-1",
        portal="rp",
        portal_id="10",
        usi_dev_id="DEV-0001",
        sources={"rp": {"id": "10", "developer_id": "rp_dev_1"}},
        last_updated_ts=1000,
    )
    _write_investment(
        data_dir,
        usi_inv_id="oto_20",
        dev_slug="dev-a",
        inv_slug="inv-2",
        portal="oto",
        portal_id="20",
        usi_dev_id="DEV-0001",
        sources={"oto": {"id": "20", "agency_id": "oto_ag_1", "agency_ids": ["oto_ag_1", "oto_ag_2"]}},
        last_updated_ts=2000,
    )
    _write_investment(
        data_dir,
        usi_inv_id="to_30",
        dev_slug="dev-b",
        inv_slug="inv-3",
        portal="to",
        portal_id="30",
        usi_dev_id="DEV-0002",
        sources={"to": {"id": "30", "vendor_id": "to_v_2"}},
        last_updated_ts=1500,
    )
    assert get_investment_index().rebuild() == 3
    repo = DeveloperRepository(data_dir, dev_dir)

    assert len(repo._inv_index_data) == 3
    assert {i["usi_inv_id"] for i in repo._inv_by_dev_id["DEV-0001"]} == {"rp_10", "oto_20"}
    assert [i["usi_inv_id"] for i in repo._inv_by_dev_id["DEV-0002"]] == ["to_30"]
    assert [i["usi_inv_id"] for i in repo._inv_by_portal_id["rp"]["rp_dev_1"]] == ["rp_10"]
    assert [i["usi_inv_id"] for i in repo._inv_by_portal_id["oto"]["oto_ag_2"]] == ["oto_20"]
    assert [i["usi_inv_id"] for i in repo._inv_by_portal_id["to"]["to_v_2"]] == ["to_30"]


def test_enrich_with_master_standalone_infers_portal_and_matches_portal_id(repo_env):
    data_dir, dev_dir = repo_env["data_dir"], repo_env["dev_dir"]
    _write_investment(
        data_dir,
        usi_inv_id="rp_10",
        dev_slug="alpha",
        inv_slug="inv-1",
        portal="rp",
        portal_id="10",
        usi_dev_id="DEV-0001",
        sources={"rp": {"id": "10"}},
        coords=[52.2, 21.0],
        last_updated_ts=100,
        source="rp",
    )
    _write_investment(
        data_dir,
        usi_inv_id="oto_20",
        dev_slug="alpha",
        inv_slug="inv-2",
        portal="oto",
        portal_id="20",
        usi_dev_id="DEV-OTHER",
        sources={"oto": {"id": "20", "agency_id": "ag_77"}},
        coords=[52.3, 21.1],
        last_updated_ts=300,
        source="oto",
    )
    assert get_investment_index().rebuild() == 2
    repo = DeveloperRepository(data_dir, dev_dir)

    enriched = repo._enrich_with_master({
        "usi_dev_id": "DEV-0001",
        "developer_slug": "alpha",
        "portal_mapping": {"oto": {"agency_id": "ag_77"}},
    })

    assert "is_master" not in enriched
    assert "is_child" not in enriched
    assert enriched["original_portal_mapping"] == {"oto": {"agency_id": "ag_77"}}
    assert enriched["portal_mapping"] == {"oto": {"agency_id": "ag_77"}, "rp": {"_inferred": True}}
    assert enriched["investments_count"] == 2
    assert enriched["last_updated"] == 300
    assert enriched["investments"] == [
        {"slug": "alpha/inv-1", "coordinates": [52.2, 21.0]},
        {"slug": "alpha/inv-2", "coordinates": [52.3, 21.1]},
    ]
    assert enriched["new_since_review"] == 0
    assert enriched["maintenance_overdue_score"] == 0
    assert enriched["unregistered_count"] == 0


def test_enrich_with_master_aggregates_merged_children_and_marks_roles(repo_env):
    data_dir, dev_dir = repo_env["data_dir"], repo_env["dev_dir"]
    master_payload = {
        "usi_dev_id": "DEV-M1",
        "developer_slug": "master-co",
        "name": "Master Co",
        "master_id": "DM-0001",
        "portal_mapping": {"rp": {"id": "100"}},
    }
    child_payload = {
        "usi_dev_id": "DEV-C1",
        "developer_slug": "child-co",
        "name": "Child Co",
        "master_id": "DM-0001",
        "portal_mapping": {"oto": {"agency_id": "200"}},
    }
    _write_json(dev_dir / "master-co" / "usi_dev_rp_100.json", master_payload)
    _write_json(dev_dir / "child-co" / "usi_dev_oto_200.json", child_payload)
    _write_json(dev_dir / "master-co" / "dev_master_DM-0001.json", {
        "dev_master_id": "DM-0001",
        "master_usi_dev_id": "DEV-M1",
        "master_slug": "master-co",
        "merged_from": [{"usi_dev_id": "DEV-C1", "slug": "child-co", "name": "Child Co"}],
        "suggestions": [{"usi_dev_id": "DEV-X", "score": 0.9}],
        "dismissed": [],
    })
    _write_investment(
        data_dir,
        usi_inv_id="rp_1",
        dev_slug="master-co",
        inv_slug="inv-m",
        portal="rp",
        portal_id="1",
        usi_dev_id="DEV-M1",
        last_updated_ts=100,
    )
    _write_investment(
        data_dir,
        usi_inv_id="oto_2",
        dev_slug="child-co",
        inv_slug="inv-c",
        portal="oto",
        portal_id="2",
        usi_dev_id="DEV-C1",
        last_updated_ts=250,
    )
    assert get_investment_index().rebuild() == 2
    repo = DeveloperRepository(data_dir, dev_dir)

    enriched_master = repo._enrich_with_master(dict(master_payload))
    assert enriched_master["is_master"] is True
    assert "is_child" not in enriched_master
    assert enriched_master["investments_count"] == 2
    assert enriched_master["last_updated"] == 250
    assert enriched_master["original_portal_mapping"] == {"rp": {"id": "100"}}
    # SUSPECT: _process_id(child) runs BEFORE the child's portal_mapping is aggregated and infers 'oto' from the
    # child's investment as a truthy {"_inferred": True} placeholder, so `not aggregated_pm.get("oto")` is False and
    # the child's real mapping ({"agency_id": "200"}) is never copied. Pinned as it is today.
    assert enriched_master["portal_mapping"] == {"rp": {"id": "100"}, "oto": {"_inferred": True}}
    assert enriched_master["suggestions"] == [{"usi_dev_id": "DEV-X", "score": 0.9}]

    enriched_child = repo._enrich_with_master(dict(child_payload))
    assert enriched_child["is_child"] is True
    assert "is_master" not in enriched_child
    assert enriched_child["merged_from"] == []
    assert enriched_child["suggestions"] == []
    assert enriched_child["investments_count"] == 1


# ---------------------------------------------------------------------------
# get_total_pending_count
# ---------------------------------------------------------------------------


def test_get_total_pending_count_returns_zero_without_developer_index(repo_env):
    repo, data_dir, dev_dir = repo_env["repo"], repo_env["data_dir"], repo_env["dev_dir"]
    _write_json(data_dir / "alpha" / "discovery.json", {
        "items": [{"portal": "rp", "id": "101"}],
    })
    identifiers = {"rp_ids": set(), "oto_ids": set(), "to_ids": set()}

    assert repo.get_total_pending_count(identifiers) == 0

    assert developer_index.rebuild(data_dir, dev_dir) == 0
    assert repo.get_total_pending_count(identifiers) == 0


def test_get_total_pending_count_sums_unregistered_and_skips_children_and_dup_slugs(repo_env):
    repo, data_dir, dev_dir = repo_env["repo"], repo_env["data_dir"], repo_env["dev_dir"]

    _write_json(dev_dir / "alpha" / "usi_dev_rp_1.json", {
        "usi_dev_id": "DEV-0001",
        "developer_slug": "alpha",
        "name": "Alpha",
        "master_id": "DM-0001",
        "portal_mapping": {"rp": {"id": "1"}},
    })
    _write_json(dev_dir / "gamma" / "usi_dev_oto_3.json", {
        "usi_dev_id": "DEV-0003",
        "developer_slug": "gamma",
        "name": "Gamma Child",
        "master_id": "DM-0001",
        "portal_mapping": {"oto": {"agency_id": "3"}},
    })
    _write_json(dev_dir / "alpha" / "dev_master_DM-0001.json", {
        "dev_master_id": "DM-0001",
        "master_usi_dev_id": "DEV-0001",
        "master_slug": "alpha",
        "merged_from": [{"usi_dev_id": "DEV-0003", "slug": "gamma", "name": "Gamma Child"}],
        "dismissed": [],
    })
    # Two independent records sharing developer_slug="beta" must only be counted once.
    _write_json(dev_dir / "beta" / "usi_dev_rp_2.json", {
        "usi_dev_id": "DEV-0002",
        "developer_slug": "beta",
        "name": "Beta RP",
        "portal_mapping": {"rp": {"id": "2"}},
    })
    _write_json(dev_dir / "beta" / "usi_dev_oto_2.json", {
        "usi_dev_id": "DEV-0004",
        "developer_slug": "beta",
        "name": "Beta OTO",
        "portal_mapping": {"oto": {"agency_id": "2"}},
    })
    assert developer_index.rebuild(data_dir, dev_dir) == 4

    _write_json(data_dir / "alpha" / "discovery.json", {
        "items": [
            {"portal": "rp", "id": "101"},   # registered
            {"portal": "rp", "id": "102"},   # pending
            {"portal": "oto", "id": "o202"}, # pending
        ],
    })
    _write_json(data_dir / "beta" / "discovery.json", {
        "items": [
            {"portal": "to", "id": "301"},   # registered
            {"portal": "to", "id": "302"},   # pending
        ],
    })
    _write_json(data_dir / "gamma" / "discovery.json", {
        "items": [
            {"portal": "rp", "id": "901"},
            {"portal": "rp", "id": "902"},
        ],
    })

    identifiers = {"rp_ids": {"101"}, "oto_ids": set(), "to_ids": {"301"}}
    assert repo.get_total_pending_count(identifiers) == 3
