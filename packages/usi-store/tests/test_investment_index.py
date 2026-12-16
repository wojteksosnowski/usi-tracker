import json
import math
import threading

from usi_store.investment_index import InvestmentIndexStore


def _entry(inv_id, **kw):
    e = {"usi_inv_id": inv_id}
    e.update(kw)
    return e


def _haversine(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(a))


ENTRIES = [
    _entry("IN-1", developer_slug="d", investment_slug="a", sources={"rp": {"id": 77}, "oto": {"id": "X9"}}),
    _entry("IN-2", developer_slug="d", investment_slug="b", master_id="IM-1"),
    _entry("IM-1", developer_slug="m", investment_slug="master", ratings={"x": 1}),
]


def _store(tmp_path, entries=ENTRIES):
    return InvestmentIndexStore(tmp_path, scan=lambda: [dict(e) for e in entries])


def test_rebuild_persists_format(tmp_path):
    s = _store(tmp_path)
    assert s.rebuild() == 3
    data = json.loads((tmp_path / "_index.json").read_text(encoding="utf-8"))
    assert data["count"] == 3
    assert [e["usi_inv_id"] for e in data["entries"]] == ["IN-1", "IN-2", "IM-1"]
    assert set(data["entries_map"]) == {"IN-1", "IN-2", "IM-1"}
    assert "built_at" in data and "updated_at" in data


def test_scan_none_gives_zero_entries(tmp_path):
    s = InvestmentIndexStore(tmp_path)
    assert s.rebuild() == 0
    assert s.get_all() == []
    assert json.loads((tmp_path / "_index.json").read_text(encoding="utf-8"))["count"] == 0


def test_get_by_id_portal_form_and_slug_after_rebuild(tmp_path):
    s = _store(tmp_path)
    assert s.get_by_id("IN-1")["investment_slug"] == "a"
    assert s.get_by_id("rp_77")["usi_inv_id"] == "IN-1"
    assert s.get_by_id("oto_X9")["usi_inv_id"] == "IN-1"
    assert s.get_by_id("to_77") is None
    assert s.get_by_id("zz_77") is None
    assert s.get_by_id("nope") is None
    assert s.get_by_slug("d", "b")["usi_inv_id"] == "IN-2"
    assert s.get_by_slug("d", "zzz") is None


def test_members_hidden_from_get_all_and_listed_by_get_members(tmp_path):
    s = _store(tmp_path)
    assert sorted(e["usi_inv_id"] for e in s.get_all()) == ["IM-1", "IN-1"]
    assert [e["usi_inv_id"] for e in s.get_members("IM-1")] == ["IN-2"]
    assert s.get_members("IM-404") == []


def test_add_or_update_fills_defaults_and_persists(tmp_path):
    s = _store(tmp_path, [])
    s.rebuild()
    s.add_or_update("IN-5", {"developer_slug": "dev"})
    e = s.get_by_id("IN-5")
    assert e["investment_slug"] == "IN-5"
    assert e["folder_path"] == "Public/USIdata/dev/IN-5"
    assert s.get_by_slug("dev", "IN-5") is e
    s.add_or_update("IM-9", {})
    assert s.get_by_id("IM-9")["folder_path"] == "Public/USImaster"
    saved = json.loads((tmp_path / "_index.json").read_text(encoding="utf-8"))
    assert saved["count"] == 2
    assert "IN-5" in saved["entries_map"]


def test_change_callbacks_fire_and_errors_are_swallowed(tmp_path):
    s = _store(tmp_path, [])
    calls = []
    s.on_change(lambda: 1 / 0)
    s.on_change(lambda: calls.append(1))
    s.rebuild()
    s.add_or_update("IN-1", {})
    assert calls == [1, 1]


def test_deferred_saves_single_write(tmp_path):
    s = _store(tmp_path, [])
    s.rebuild()
    path = tmp_path / "_index.json"
    with s.deferred_saves():
        with s.deferred_saves():
            for i in range(4):
                s.add_or_update(f"IN-{i}", {})
        assert "IN-0" not in path.read_text(encoding="utf-8")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["count"] == 4


def test_second_instance_reloads_by_mtime(tmp_path):
    a = _store(tmp_path, [])
    b = InvestmentIndexStore(tmp_path)  # loads existing file, no rebuild
    assert b.get_all() == []
    a.add_or_update("IN-1", {"developer_slug": "d", "investment_slug": "s"})
    assert b.get_by_id("IN-1")["developer_slug"] == "d"
    assert b.get_by_slug("d", "s")["usi_inv_id"] == "IN-1"


def test_non_reentrant_rebuild_returns_zero(tmp_path):
    holder = {}
    inner = []

    def scan():
        if "s" in holder:
            inner.append(holder["s"].rebuild())
        return [_entry("IN-1")]

    holder_store = InvestmentIndexStore(tmp_path, scan=scan)
    holder["s"] = holder_store
    assert holder_store.rebuild() == 1
    assert inner == [0]


def test_corrupted_file_keeps_empty_state(tmp_path):
    (tmp_path / "_index.json").write_text("{not json", encoding="utf-8")
    s = InvestmentIndexStore(tmp_path)
    assert s.get_all() == []
    assert s.get_by_id("IN-1") is None


def test_get_near_coordinates_distances_and_order(tmp_path):
    pts = {
        "IN-A": (52.2300, 21.0100),
        "IN-B": (52.2500, 21.0300),
        "IN-C": (52.3000, 21.1000),
        "IN-FAR": (50.0647, 19.9450),
    }
    entries = [_entry(k, coords=list(v)) for k, v in pts.items()] + [_entry("IN-NOC")]
    s = _store(tmp_path, entries)
    got = s.get_near_coordinates(52.2297, 21.0122, max_dist_km=8.0)
    ids = [g["usi_inv_id"] for g in got]
    expected = sorted(
        (k for k, v in pts.items() if _haversine(52.2297, 21.0122, *v) <= 8.0),
        key=lambda k: _haversine(52.2297, 21.0122, *pts[k]),
    )
    assert ids == expected == ["IN-A", "IN-B"]  # IN-C is ~9.9 km away
    for g in got:
        assert g["distance"] == round(_haversine(52.2297, 21.0122, *pts[g["usi_inv_id"]]), 2)
    assert [g["usi_inv_id"] for g in s.get_near_coordinates(52.2297, 21.0122, limit=1)] == ["IN-A"]


def test_get_near_coordinates_uses_master_status_and_ratings(tmp_path):
    entries = [
        _entry("IM-1", coords=[52.0, 21.0], status="Master", ratings={"r": 5}),
        _entry("IN-1", coords=[52.001, 21.001], master_id="IM-1", status="Old", ratings={}),
    ]
    s = _store(tmp_path, entries)
    # members are hidden from get_all, so only the master is returned, with its own values
    got = s.get_near_coordinates(52.0, 21.0)
    assert [(g["usi_inv_id"], g["status"], g["ratings"]) for g in got] == [("IM-1", "Master", {"r": 5})]


def test_get_nearby_investments_excludes_self_and_orders(tmp_path):
    entries = [
        _entry("IN-1", coords=[52.0, 21.0], name="one"),
        _entry("IN-2", coords=[52.01, 21.01], name="two"),
        _entry("IN-3", coords=[52.02, 21.02], name="three"),
        _entry("IN-4", coords=[53.0, 21.0], name="far"),
    ]
    s = _store(tmp_path, entries)
    got = s.get_nearby_investments("IN-1", [52.0, 21.0])
    assert [g["usi_inv_id"] for g in got] == ["IN-2", "IN-3"]
    assert got[0]["distance"] == round(_haversine(52.0, 21.0, 52.01, 21.01), 2)
    assert s.get_nearby_investments("IN-1", []) == []


def test_state_attributes_exist_after_construction(tmp_path):
    s = InvestmentIndexStore(tmp_path)
    assert s.index_path == tmp_path / "_index.json"
    assert isinstance(s._index_lock, type(threading.Lock()))
    assert s._defer_depth == 0 and s._dirty is False
