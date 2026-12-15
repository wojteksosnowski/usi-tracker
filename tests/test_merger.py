"""Merger.merge / _detect_changes with hand-written inputs and independently derived expectations."""
from python_worker.adapters.merger import Merger


def _unified(name, **kw):
    d = {"name": name, "investment_slug": "inv", "developer_slug": "dev",
         "location": {}, "specifications": {}, "financials": {}}
    d.update(kw)
    return d


def test_rp_overrides_oto_overrides_to_and_none_never_overrides():
    to = _unified("T", location={"city": "TO-city", "street": "TO-street"}, financials={"price_min": 1})
    oto = _unified("O", location={"city": "OTO-city", "street": None}, financials={"price_min": 2})
    rp = _unified("R", location={"city": "RP-city"}, financials={"price_min": None})
    r = Merger.merge(rp_data=rp, oto_data=oto, to_data=to)
    assert r["location"]["city"] == "RP-city"          # RP wins
    assert r["location"]["street"] == "TO-street"      # OTO's None does not erase TO's value
    assert r["financials"]["price_min"] == 2           # RP None ignored, OTO beats TO


def test_image_urls_keep_cover_first_and_dedupe_across_portals():
    rp = _unified("R", image_urls=["c1", "c2"], main_image_url="c1")
    oto = _unified("O", image_urls=["c2", "o3"], gallery=["o3", "o4"])
    r = Merger.merge(rp_data=rp, oto_data=oto)
    assert r["image_urls"] == ["c1", "c2", "o3", "o4"]


def test_amenities_deduped_case_insensitively_digits_dropped_lowercase_preferred():
    rp = _unified("R", amenities={"labels": ["Winda", "winda", "12", "Balkon"], "raw_codes": ["a"]})
    oto = _unified("O", amenities=["BALKON", "garaż"])
    r = Merger.merge(rp_data=rp, oto_data=oto)
    labels = r["amenities"]["labels"]
    assert sorted(x.lower() for x in labels) == ["balkon", "garaż", "winda"]   # one entry per concept, "12" dropped
    assert "winda" in labels and "Winda" not in labels                          # lowercase variant preferred
    assert r["amenities"]["raw_codes"] == ["a"]


def test_existing_record_restores_tracker_metadata_and_local_images():
    existing = {
        "master_id": "IM-0001", "usi_inv_id": "INV-1", "reviewed": True, "suggestions": ["s"],
        "image_paths": ["/Public/USI/dev/inv/a.jpg"], "images_count": 1,
        "sources": {"to": {"id": "77", "url": "u"}},
        "location": {"city": "Old", "street": "Old street"},
        "audit": {"created_at": "2026-01-01T00:00:00", "history": [{"event": "Created"}]},
    }
    rp = _unified("R", location={"city": "New"}, sources={"rp": {"vendor_id": 5, "url": "https://rp/5"}})
    r = Merger.merge(rp_data=rp, existing_data=existing)
    assert (r["master_id"], r["usi_inv_id"], r["reviewed"]) == ("IM-0001", "INV-1", True)
    assert r["image_paths"] == ["/Public/USI/dev/inv/a.jpg"] and r["images_count"] == 1
    assert r["sources"] == {"rp": {"id": "5", "url": "https://rp/5"}, "to": {"id": "77", "url": "u"}}
    assert r["location"] == {"city": "New", "street": "Old street"}   # new wins, missing field restored
    assert r["audit"]["created_at"] == "2026-01-01T00:00:00"


def test_meta_segment_overrides_portal_segment_and_status_comes_from_ratings():
    rp = _unified("R", specifications={"segment": "ekonomiczny"})
    r = Merger.merge(rp_data=rp, meta_ratings={"Segment": "premium", "status": "Wstępna"})
    assert r["specifications"]["segment"] == "premium"
    assert r["status"] == "Wstępna"


def test_audit_created_for_new_record_and_changes_recorded_for_updates():
    first = Merger.merge(rp_data=_unified("R", financials={"price_min": 100}))
    assert [h["event"] for h in first["audit"]["history"]] == ["Created"]

    unchanged = Merger.merge(rp_data=_unified("R", financials={"price_min": 100}), existing_data=first)
    assert len(unchanged["audit"]["history"]) == 1          # nothing changed, no event -> no new entry

    changed = Merger.merge(rp_data=_unified("R", financials={"price_min": 120}), existing_data=first)
    assert len(changed["audit"]["history"]) == 2
    entry = changed["audit"]["history"][-1]
    assert entry["event"] == "Data Update"
    assert entry["changes"] == [{"field": "financials.price_min", "old": 100, "new": 120}]


def test_detect_changes_ignores_new_none_and_reports_nested_fields():
    old = {"financials": {"price_min": 1, "price_max": 5}, "status": "A", "images_count": 3}
    new = {"financials": {"price_min": 2, "price_max": None}, "status": "A", "images_count": 4}
    assert Merger._detect_changes(old, new) == [
        {"field": "financials.price_min", "old": 1, "new": 2},
        {"field": "images_count", "old": 3, "new": 4},
    ]


def test_merge_returns_empty_dict_without_any_input():
    assert Merger.merge() == {}
