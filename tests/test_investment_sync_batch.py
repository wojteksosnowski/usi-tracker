"""InvestmentSyncService.process_batch on the real pipeline; only the vendor I/O boundary is replaced
(see helpers_sync.py). Expected ids come from the raw records themselves."""
import json

from helpers_sync import VendorBoundary, make_items, make_records, make_service, usi_file


def _save_statuses(events):
    return [e["status"] for e in events if e["status"] in ("saved", "save_failed")]


def test_each_item_is_saved_before_the_next_one_is_fetched(isolated_runtime):
    recs = make_records(2)
    seen = {}

    def before(i):                       # called when the vendor is about to deliver item i
        seen[i] = usi_file(isolated_runtime, recs[0]).exists()

    svc = make_service(isolated_runtime, VendorBoundary(isolated_runtime["data_dir"], recs, on_before_item=before))
    events = []
    assert svc.process_batch("rp", make_items(recs), on_progress_callback=events.append) == 2

    assert seen == {0: False, 1: True}   # item 0 is on disk before item 1 is delivered
    for r in recs:
        saved = json.loads(usi_file(isolated_runtime, r).read_text(encoding="utf-8"))
        assert saved["usi_inv_id"] == f"rp_{r['id']}" and saved["name"] == r["name"]
    assert _save_statuses(events) == ["saved", "saved"]

    import python_worker.investment_index as inv_index
    for r in recs:                                        # every saved record is findable through the index
        entry = inv_index.get_entry_by_id(f"rp_{r['id']}")
        assert entry is not None and entry["name"] == r["name"]


def test_items_not_delivered_through_on_item_are_saved_from_the_returned_list(isolated_runtime):
    recs = make_records(2)
    svc = make_service(isolated_runtime, VendorBoundary(isolated_runtime["data_dir"], recs, deliver_via_on_item=False))
    assert svc.process_batch("rp", make_items(recs)) == 2
    assert all(usi_file(isolated_runtime, r).is_file() for r in recs)


def test_a_failing_item_does_not_stop_the_batch(isolated_runtime):
    recs = make_records(2)
    # Real filesystem fault: the first item's target file path is occupied by a directory.
    usi_file(isolated_runtime, recs[0]).mkdir(parents=True)
    svc = make_service(isolated_runtime, VendorBoundary(isolated_runtime["data_dir"], recs))
    events = []
    assert svc.process_batch("rp", make_items(recs), on_progress_callback=events.append) == 1

    assert _save_statuses(events) == ["save_failed", "saved"]
    saved = json.loads(usi_file(isolated_runtime, recs[1]).read_text(encoding="utf-8"))
    assert saved["usi_inv_id"] == f"rp_{recs[1]['id']}"


def test_empty_payload_is_skipped_without_error(isolated_runtime):
    recs = make_records(1)
    svc = make_service(isolated_runtime, VendorBoundary(isolated_runtime["data_dir"], recs))
    assert svc._finalize_batch_item("rp", {"error": "blocked"}) is None
    assert svc._finalize_batch_item("rp", None) is None
