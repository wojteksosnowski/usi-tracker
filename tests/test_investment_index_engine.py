"""Pinning tests for python_worker.investment_index (InvestmentIndex and module functions).

Operates exclusively on real JSON files under the isolated_runtime tmp tree and real
InvestmentIndex instances.
"""

import json
import math
import os
from pathlib import Path

import pytest

from python_worker import config
from python_worker.investment_index import (
    InvestmentIndex,
    get_investment_index,
    load,
    rebuild,
    upsert,
)


def _write_json(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _make_inv_payload(
    usi_inv_id: str,
    dev_slug: str,
    inv_slug: str,
    portal: str,
    portal_id: str,
    *,
    name: str = "Test Investment",
    developer: str = "Test Developer",
    usi_dev_id: str = "DEV-00001",
    coords: list[float] | None = None,
    status: str = "Wstępna",
    master_id: str | None = None,
    price_min: int | None = None,
    units_count: int = 10,
) -> dict:
    payload = {
        "usi_inv_id": usi_inv_id,
        "usi_dev_id": usi_dev_id,
        "developer_slug": dev_slug,
        "investment_slug": inv_slug,
        "name": name,
        "developer": developer,
        "portal": portal,
        "portal_id": portal_id,
        "sources": {
            portal: {
                "id": portal_id,
                "url": f"https://example.test/{portal}/{portal_id}",
            }
        },
        "location": {
            "city": "Warszawa",
            "district": "Śródmieście",
            "address": "ul. Testowa 1",
            "coords": coords,
        },
        "specifications": {
            "segment": "popularny",
            "units_count": units_count,
        },
        "financials": {
            "price_min": price_min,
        },
        "status": status,
    }
    if master_id is not None:
        payload["master_id"] = master_id
    return payload


def _write_investment(
    data_dir: Path,
    usi_inv_id: str,
    dev_slug: str,
    inv_slug: str,
    portal: str,
    portal_id: str,
    **kwargs,
) -> Path:
    path = data_dir / dev_slug / inv_slug / f"usi_{portal}_{portal_id}.json"
    payload = _make_inv_payload(usi_inv_id, dev_slug, inv_slug, portal, portal_id, **kwargs)
    return _write_json(path, payload)


def _write_master(
    master_id: str,
    member_ids: list[str],
    *,
    name: str = "Merged Investment",
    developer: str = "Alpha Dev",
    dev_slug: str = "dev-alpha",
    inv_slug: str = "merged-inv",
    usi_dev_id: str = "DEV-00001",
    coords: list[float] | None = None,
    status: str = "Pełna",
    include_usi_inv_id: bool = True,
) -> Path:
    path = config.usi_master_dir() / f"inv_master_{master_id}.json"
    payload = {
        "master_id": master_id,
        "usi_dev_id": usi_dev_id,
        "developer_slug": dev_slug,
        "investment_slug": inv_slug,
        "name": name,
        "developer": developer,
        "members": [{"usi_inv_id": mid} for mid in member_ids],
        "location": {"city": "Warszawa", "coords": coords},
        "status": status,
    }
    if include_usi_inv_id:
        payload["usi_inv_id"] = master_id
    return _write_json(path, payload)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Independent spherical great-circle distance in km (mean Earth radius 6371.0 km)."""
    radius_km = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    h = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2.0) ** 2
    return 2.0 * radius_km * math.asin(math.sqrt(h))


def test_add_or_update_stores_entry_and_persists_index_json(isolated_runtime):
    idx = get_investment_index()
    assert isinstance(idx, InvestmentIndex)
    assert get_investment_index() is idx

    idx.add_or_update(
        "INV-00001",
        {
            "developer_slug": "dev-alpha",
            "investment_slug": "osiedle-slonce",
            "name": "Osiedle Słońce",
            "developer": "Alpha Dev",
            "city": "Warszawa",
            "status": "Wstępna",
        },
    )

    stored = idx.get_by_id("INV-00001")
    assert stored is not None
    assert stored["usi_inv_id"] == "INV-00001"
    assert stored["name"] == "Osiedle Słońce"
    assert stored["folder_path"] == "Public/USIdata/dev-alpha/osiedle-slonce"

    index_file = isolated_runtime["data_dir"] / "_index.json"
    assert index_file.is_file()
    persisted = json.loads(index_file.read_text(encoding="utf-8"))
    assert "entries" in persisted
    assert "entries_map" in persisted
    assert persisted["count"] == 1
    assert len(persisted["entries"]) == 1
    assert persisted["entries"][0]["usi_inv_id"] == "INV-00001"
    assert persisted["entries"][0]["name"] == "Osiedle Słońce"
    assert persisted["entries_map"]["INV-00001"]["city"] == "Warszawa"
    assert persisted["entries_map"]["INV-00001"]["status"] == "Wstępna"

    # Updating the same ID replaces the entry in place without creating duplicates.
    idx.add_or_update(
        "INV-00001",
        {
            "developer_slug": "dev-alpha",
            "investment_slug": "osiedle-slonce",
            "name": "Osiedle Słońce II",
            "developer": "Alpha Dev",
            "city": "Warszawa",
            "status": "Pełna",
        },
    )
    persisted_updated = json.loads(index_file.read_text(encoding="utf-8"))
    assert persisted_updated["count"] == 1
    assert len(persisted_updated["entries"]) == 1
    assert persisted_updated["entries_map"]["INV-00001"]["name"] == "Osiedle Słońce II"
    assert persisted_updated["entries_map"]["INV-00001"]["status"] == "Pełna"


# SUSPECT: InvestmentIndex.add_or_update() updates _index and _slug_map but never updates
# _portal_id_map (and remove() never evicts entries from _portal_id_map). Portal-form IDs
# like 'rp_123' therefore only resolve after rebuild() or a fresh _load_from_disk(), not
# immediately after an in-process add_or_update().
def test_get_by_id_direct_and_portal_form_ids(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    _write_investment(data_dir, "INV-00010", "dev-alpha", "rp-tower", "rp", "123", name="RP Tower")
    _write_investment(data_dir, "INV-00011", "dev-beta", "oto-park", "oto", "456", name="OTO Park")
    _write_investment(data_dir, "INV-00012", "dev-gamma", "to-plaza", "to", "789", name="TO Plaza")

    idx = get_investment_index()

    assert idx.get_by_id("INV-00010")["name"] == "RP Tower"
    assert idx.get_by_id("INV-00011")["name"] == "OTO Park"
    assert idx.get_by_id("INV-00012")["name"] == "TO Plaza"

    rp_hit = idx.get_by_id("rp_123")
    assert rp_hit is not None
    assert rp_hit["usi_inv_id"] == "INV-00010"
    assert rp_hit["name"] == "RP Tower"

    oto_hit = idx.get_by_id("oto_456")
    assert oto_hit is not None
    assert oto_hit["usi_inv_id"] == "INV-00011"

    to_hit = idx.get_by_id("to_789")
    assert to_hit is not None
    assert to_hit["usi_inv_id"] == "INV-00012"

    assert idx.get_by_id("INV-99999") is None
    assert idx.get_by_id("rp_999") is None
    assert idx.get_by_id("other_123") is None


def test_get_by_slug_returns_matching_entry_or_none(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    _write_investment(
        data_dir,
        "INV-00020",
        "dev-alpha",
        "apartamenty-wisla",
        "rp",
        "201",
        name="Apartamenty Wisła",
    )
    _write_investment(
        data_dir,
        "INV-00021",
        "dev-beta",
        "zielone-tarasy",
        "oto",
        "202",
        name="Zielone Tarasy",
    )

    idx = get_investment_index()

    hit_a = idx.get_by_slug("dev-alpha", "apartamenty-wisla")
    assert hit_a is not None
    assert hit_a["usi_inv_id"] == "INV-00020"
    assert hit_a["name"] == "Apartamenty Wisła"

    hit_b = idx.get_by_slug("dev-beta", "zielone-tarasy")
    assert hit_b is not None
    assert hit_b["usi_inv_id"] == "INV-00021"

    assert idx.get_by_slug("dev-alpha", "nonexistent") is None
    assert idx.get_by_slug("other-dev", "apartamenty-wisla") is None

    idx.add_or_update(
        "INV-00022",
        {
            "developer_slug": "dev-gamma",
            "investment_slug": "nowy-dom",
            "name": "Nowy Dom",
        },
    )
    hit_c = idx.get_by_slug("dev-gamma", "nowy-dom")
    assert hit_c is not None
    assert hit_c["usi_inv_id"] == "INV-00022"


# SUSPECT: add_or_update()'s docstring states that records with master_id are removed from the
# index, whereas the actual implementation stores them in _index and relies on get_all() to
# filter them out (and get_members() depends on them staying in _index). Also, rebuild() builds
# a master_member_ids set from inv_master_*.json members but never uses it; hiding relies
# exclusively on each member record carrying its own master_id field.
def test_members_with_master_id_hidden_from_get_all_and_returned_by_get_members(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    _write_investment(
        data_dir, "INV-00031", "dev-alpha", "shared-inv", "rp", "301", name="Shared RP", master_id="IM-0001"
    )
    _write_investment(
        data_dir, "INV-00032", "dev-alpha", "shared-inv", "oto", "302", name="Shared OTO", master_id="IM-0001"
    )
    _write_investment(
        data_dir, "INV-00033", "dev-beta", "other-shared", "rp", "303", name="Other Shared", master_id="IM-0002"
    )
    _write_investment(data_dir, "INV-00034", "dev-gamma", "solo-inv", "rp", "304", name="Solo")
    _write_master("IM-0001", ["INV-00031", "INV-00032"], name="Master One")
    _write_master("IM-0002", ["INV-00033"], name="Master Two")

    idx = get_investment_index()

    all_ids = {e["usi_inv_id"] for e in idx.get_all()}
    assert "INV-00031" not in all_ids
    assert "INV-00032" not in all_ids
    assert "INV-00033" not in all_ids
    assert "INV-00034" in all_ids
    assert {e["usi_inv_id"] for e in load()} == all_ids

    members_group_1 = idx.get_members("IM-0001")
    assert {m["usi_inv_id"] for m in members_group_1} == {"INV-00031", "INV-00032"}
    assert all(not m["usi_inv_id"].startswith("IM-") for m in members_group_1)

    members_group_2 = idx.get_members("IM-0002")
    assert {m["usi_inv_id"] for m in members_group_2} == {"INV-00033"}

    assert idx.get_members("IM-9999") == []

    # Members remain directly queryable by ID even though hidden from get_all().
    assert idx.get_by_id("INV-00031")["master_id"] == "IM-0001"
    assert idx.get_by_id("INV-00032")["master_id"] == "IM-0001"


def test_im_masters_appear_in_get_all(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    _write_investment(data_dir, "INV-00040", "dev-alpha", "solo", "rp", "401", name="Standalone")
    _write_investment(
        data_dir, "INV-00041", "dev-alpha", "grouped", "rp", "402", name="Grouped Member", master_id="IM-0042"
    )
    _write_master("IM-0042", ["INV-00041"], name="Master Forty-Two")
    _write_master(
        "IM-0043",
        [],
        name="Master Derived From MasterId",
        dev_slug="dev-beta",
        inv_slug="master-43",
        include_usi_inv_id=False,
    )

    idx = get_investment_index()

    visible_by_id = {e["usi_inv_id"]: e for e in idx.get_all()}
    assert set(visible_by_id.keys()) == {"IM-0042", "IM-0043", "INV-00040"}
    assert visible_by_id["IM-0042"]["name"] == "Master Forty-Two"
    assert visible_by_id["IM-0042"]["members"] == [{"usi_inv_id": "INV-00041"}]
    assert visible_by_id["IM-0043"]["name"] == "Master Derived From MasterId"
    assert {e["usi_inv_id"] for e in load()} == {"IM-0042", "IM-0043", "INV-00040"}


def test_deferred_saves_writes_index_once_at_exit(isolated_runtime):
    idx = get_investment_index()
    index_path = isolated_runtime["data_dir"] / "_index.json"
    assert index_path.is_file()

    # Backdate on-disk mtime while idx._mtime stays newer, so _load_from_disk() inside
    # add_or_update() does not reload and a real flush on exit visibly advances mtime.
    initial_stat = index_path.stat()
    past_mtime = initial_stat.st_mtime - 10.0
    os.utime(index_path, (past_mtime, past_mtime))
    baseline_mtime_ns = index_path.stat().st_mtime_ns

    with idx.deferred_saves():
        idx.add_or_update("INV-00101", {"developer_slug": "dev-a", "investment_slug": "inv-1", "name": "One"})
        assert index_path.stat().st_mtime_ns == baseline_mtime_ns
        assert json.loads(index_path.read_text(encoding="utf-8"))["count"] == 0

        idx.add_or_update("INV-00102", {"developer_slug": "dev-a", "investment_slug": "inv-2", "name": "Two"})
        assert index_path.stat().st_mtime_ns == baseline_mtime_ns
        assert json.loads(index_path.read_text(encoding="utf-8"))["count"] == 0

        # Nested deferred_saves must not flush until the outermost block exits.
        with idx.deferred_saves():
            idx.add_or_update("INV-00103", {"developer_slug": "dev-b", "investment_slug": "inv-3", "name": "Three"})
        assert index_path.stat().st_mtime_ns == baseline_mtime_ns
        assert json.loads(index_path.read_text(encoding="utf-8"))["count"] == 0

    after_stat = index_path.stat()
    assert after_stat.st_mtime_ns > baseline_mtime_ns
    persisted = json.loads(index_path.read_text(encoding="utf-8"))
    assert persisted["count"] == 3
    assert {e["usi_inv_id"] for e in persisted["entries"]} == {"INV-00101", "INV-00102", "INV-00103"}
    assert set(persisted["entries_map"].keys()) == {"INV-00101", "INV-00102", "INV-00103"}

    # Clean exit with no writes inside deferred_saves must not rewrite the file.
    os.utime(index_path, (past_mtime, past_mtime))
    noop_baseline_ns = index_path.stat().st_mtime_ns
    with idx.deferred_saves():
        pass
    assert index_path.stat().st_mtime_ns == noop_baseline_ns


def test_reloads_when_index_json_mtime_changes_from_another_instance(isolated_runtime):
    idx1 = get_investment_index()
    idx1.add_or_update(
        "INV-00201",
        {
            "developer_slug": "dev-alpha",
            "investment_slug": "first-inv",
            "name": "First Investment",
            "sources": {"rp": {"id": "501"}},
        },
    )
    assert idx1.get_by_id("INV-00201")["name"] == "First Investment"
    assert idx1.get_by_id("INV-00202") is None

    # Construct a second independent InvestmentIndex pointing to the same tmp directory
    # (simulating another process writing _index.json) without resetting idx1's RAM state.
    idx2 = object.__new__(InvestmentIndex)
    idx2._initialized = False
    idx2.__init__(
        data_dir=isolated_runtime["data_dir"],
        public_usi_dir=isolated_runtime["usi_dir"],
    )
    assert idx2 is not idx1
    assert idx2.get_by_id("INV-00201")["name"] == "First Investment"

    idx2.add_or_update(
        "INV-00202",
        {
            "developer_slug": "dev-beta",
            "investment_slug": "second-inv",
            "name": "Second Investment",
            "sources": {"rp": {"id": "502"}},
        },
    )
    idx2.add_or_update(
        "INV-00201",
        {
            "developer_slug": "dev-alpha",
            "investment_slug": "first-inv",
            "name": "First Investment Updated",
            "sources": {"rp": {"id": "501"}},
        },
    )

    # Guarantee strictly newer mtime regardless of filesystem timestamp resolution.
    index_path = isolated_runtime["data_dir"] / "_index.json"
    st = index_path.stat()
    os.utime(index_path, (st.st_atime, st.st_mtime + 2.0))

    reloaded_two = idx1.get_by_id("INV-00202")
    assert reloaded_two is not None
    assert reloaded_two["name"] == "Second Investment"
    assert idx1.get_by_id("INV-00201")["name"] == "First Investment Updated"
    assert idx1.get_by_slug("dev-beta", "second-inv")["usi_inv_id"] == "INV-00202"
    assert idx1.get_by_id("rp_502")["usi_inv_id"] == "INV-00202"
    assert {e["usi_inv_id"] for e in idx1.get_all()} == {"INV-00201", "INV-00202"}


# SUSPECT: Module-level rebuild(data_dir=None, public_usi_dir=None), load(data_dir=None),
# and get_index(data_dir=None) accept path arguments but silently ignore them, always
# delegating to the global singleton configured from config.USI_DATA_DIR / PUBLIC_USI_DIR.
def test_rebuild_scans_tree_and_stores_relative_file_paths(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]

    _write_investment(data_dir, "INV-00001", "dev-alpha", "inv-one", "rp", "101", name="Alpha RP One")
    _write_investment(
        data_dir, "INV-00002", "dev-alpha", "inv-pair", "rp", "102", name="Alpha Pair RP", master_id="IM-0001"
    )
    _write_investment(
        data_dir, "INV-00003", "dev-alpha", "inv-pair", "oto", "202", name="Alpha Pair OTO", master_id="IM-0001"
    )
    _write_investment(data_dir, "INV-00004", "dev-beta", "inv-two", "oto", "203", name="Beta OTO Two")
    _write_investment(data_dir, "INV-00005", "dev-gamma", "inv-three", "rp", "104", name="Gamma RP Three")
    _write_master("IM-0001", ["INV-00002", "INV-00003"], name="Alpha Merged")

    # Developer JSON inside USIdata must be skipped by rebuild().
    _write_json(
        data_dir / "dev-alpha" / "usi_dev_DEV-00001_dev-alpha.json",
        {"usi_dev_id": "DEV-00001", "developer_slug": "dev-alpha", "name": "Alpha Dev"},
    )

    rebuilt_count = rebuild()
    assert rebuilt_count == 6

    idx = get_investment_index()
    assert idx.get_by_id("DEV-00001") is None

    expected_paths = {
        "INV-00001": "Public/USIdata/dev-alpha/inv-one/usi_rp_101.json",
        "INV-00002": "Public/USIdata/dev-alpha/inv-pair/usi_rp_102.json",
        "INV-00003": "Public/USIdata/dev-alpha/inv-pair/usi_oto_202.json",
        "INV-00004": "Public/USIdata/dev-beta/inv-two/usi_oto_203.json",
        "INV-00005": "Public/USIdata/dev-gamma/inv-three/usi_rp_104.json",
        "IM-0001": "Public/USImaster/inv_master_IM-0001.json",
    }
    for inv_id, expected_rel in expected_paths.items():
        entry = idx.get_by_id(inv_id)
        assert entry is not None, f"Missing {inv_id} after rebuild()"
        assert entry["file_path"] == expected_rel
        assert not Path(entry["file_path"]).is_absolute()
        assert (config.USI_ROOT / entry["file_path"]).is_file()

    persisted = json.loads((data_dir / "_index.json").read_text(encoding="utf-8"))
    assert persisted["count"] == 6
    for inv_id, expected_rel in expected_paths.items():
        assert persisted["entries_map"][inv_id]["file_path"] == expected_rel

    assert {e["usi_inv_id"] for e in load()} == {"IM-0001", "INV-00001", "INV-00004", "INV-00005"}
    assert {m["usi_inv_id"] for m in idx.get_members("IM-0001")} == {"INV-00002", "INV-00003"}


# SUSPECT: upsert()'s fallback for an unindexed investment looks for
# `usi_{portal}_{inv_id}.json` instead of canonical `usi_{portal}_{portal_id}.json`, so
# upserting a brand-new INV-* file fails unless it is already indexed. Also upsert() calls
# add_or_update(inv_id, entry) with the caller's inv_id rather than entry["usi_inv_id"],
# which can create a duplicate entry keyed by a portal-form id like 'rp_301'.
def test_upsert_refreshes_single_entry_from_changed_file_content(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    usi_dir = isolated_runtime["usi_dir"]

    file_a = _write_investment(
        data_dir,
        "INV-00301",
        "dev-alpha",
        "inv-a",
        "rp",
        "301",
        name="Original Name",
        status="Brak",
        price_min=450000,
        units_count=20,
    )
    _write_investment(
        data_dir,
        "INV-00302",
        "dev-beta",
        "inv-b",
        "oto",
        "302",
        name="Untouched",
        status="Wstępna",
        price_min=600000,
        units_count=35,
    )

    assert rebuild() == 2
    idx = get_investment_index()
    assert idx.get_by_id("INV-00301")["name"] == "Original Name"
    assert idx.get_by_id("INV-00301")["price_min"] == 450000
    assert idx.get_by_id("INV-00301")["units"] == 20

    updated_raw = json.loads(file_a.read_text(encoding="utf-8"))
    updated_raw["name"] = "Refreshed Name"
    updated_raw["status"] = "Pełna"
    updated_raw["financials"]["price_min"] = 515000
    updated_raw["specifications"]["units_count"] = 48
    file_a.write_text(json.dumps(updated_raw, ensure_ascii=False), encoding="utf-8")

    assert upsert(data_dir, usi_dir, inv_id="INV-00301") is True

    refreshed = idx.get_by_id("INV-00301")
    assert refreshed["name"] == "Refreshed Name"
    assert refreshed["status"] == "Pełna"
    assert refreshed["price_min"] == 515000
    assert refreshed["units"] == 48
    assert refreshed["file_path"] == "Public/USIdata/dev-alpha/inv-a/usi_rp_301.json"

    untouched = idx.get_by_id("INV-00302")
    assert untouched["name"] == "Untouched"
    assert untouched["price_min"] == 600000
    assert untouched["units"] == 35

    persisted = json.loads((data_dir / "_index.json").read_text(encoding="utf-8"))
    assert persisted["entries_map"]["INV-00301"]["name"] == "Refreshed Name"
    assert persisted["entries_map"]["INV-00301"]["price_min"] == 515000
    assert persisted["entries_map"]["INV-00302"]["name"] == "Untouched"

    assert upsert(data_dir, usi_dir, inv_id="INV-99999") is False


def test_get_near_coordinates_orders_by_distance_and_filters_radius(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    origin_lat, origin_lon = 52.2297, 21.0122  # Warsaw center

    # Written in scrambled distance order to ensure sorting is genuinely exercised.
    coords_by_id = {
        "INV-FAR-IN": [52.2857, 21.0122],  # ~6.23 km north
        "INV-OUT": [52.3500, 21.0122],     # ~13.38 km north (outside 8 km radius)
        "INV-NOCOORDS": None,              # missing coordinates
        "INV-MID": [52.2297, 21.0562],     # ~3.00 km east
        "INV-NEAR": [52.2387, 21.0122],    # ~1.00 km north
    }
    for n, (inv_id, coords) in enumerate(coords_by_id.items(), start=1):
        _write_investment(
            data_dir,
            inv_id,
            "dev-geo",
            f"site-{n}",
            "rp",
            str(800 + n),
            name=f"Site {inv_id}",
            coords=coords,
        )

    idx = get_investment_index()

    exp_near = round(_haversine_km(origin_lat, origin_lon, *coords_by_id["INV-NEAR"]), 2)
    exp_mid = round(_haversine_km(origin_lat, origin_lon, *coords_by_id["INV-MID"]), 2)
    exp_far_in = round(_haversine_km(origin_lat, origin_lon, *coords_by_id["INV-FAR-IN"]), 2)
    assert 0.5 < exp_near < exp_mid < exp_far_in < 8.0
    assert _haversine_km(origin_lat, origin_lon, *coords_by_id["INV-OUT"]) > 8.0

    results = idx.get_near_coordinates(origin_lat, origin_lon, max_dist_km=8.0, limit=24)
    assert [r["usi_inv_id"] for r in results] == ["INV-NEAR", "INV-MID", "INV-FAR-IN"]
    assert [r["distance"] for r in results] == [exp_near, exp_mid, exp_far_in]

    limited = idx.get_near_coordinates(origin_lat, origin_lon, max_dist_km=8.0, limit=2)
    assert [r["usi_inv_id"] for r in limited] == ["INV-NEAR", "INV-MID"]

    tight = idx.get_near_coordinates(origin_lat, origin_lon, max_dist_km=4.0, limit=24)
    assert [r["usi_inv_id"] for r in tight] == ["INV-NEAR", "INV-MID"]


# SUSPECT: load_or_rebuild() only calls rebuild() when _index.json does not exist; if the
# file exists but is empty or corrupted JSON, _load_from_disk() logs a warning and leaves
# _index empty (and _mtime=0) without triggering an automatic rebuild.
@pytest.mark.parametrize("bad_content", ["{not valid json", ""], ids=["corrupted", "empty"])
def test_corrupted_or_empty_index_json_does_not_crash_and_recovers_via_rebuild(
    isolated_runtime, bad_content
):
    data_dir = isolated_runtime["data_dir"]
    _write_investment(
        data_dir,
        "INV-00401",
        "dev-alpha",
        "recovery-inv",
        "rp",
        "401",
        name="Recovered Investment",
    )
    index_path = data_dir / "_index.json"
    index_path.write_text(bad_content, encoding="utf-8")

    # Initial load and reads must not crash on corrupted or empty _index.json.
    idx = get_investment_index()
    assert isinstance(idx.get_all(), list)
    idx.get_by_id("INV-00401")

    # Explicit rebuild() recovers the index from the on-disk usi_*.json tree and overwrites _index.json.
    rebuilt_count = rebuild()
    assert rebuilt_count == 1

    recovered = idx.get_by_id("INV-00401")
    assert recovered is not None
    assert recovered["name"] == "Recovered Investment"
    assert recovered["file_path"] == "Public/USIdata/dev-alpha/recovery-inv/usi_rp_401.json"
    assert [e["usi_inv_id"] for e in load()] == ["INV-00401"]

    persisted = json.loads(index_path.read_text(encoding="utf-8"))
    assert persisted["count"] == 1
    assert persisted["entries_map"]["INV-00401"]["name"] == "Recovered Investment"
