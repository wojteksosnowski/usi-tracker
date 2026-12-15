"""InvestmentSyncService.process_batch on the real pipeline; only the vendor I/O boundary is replaced.

Raw records are the real RynekPierwotny investment shipped in packages/usi-scrapers/reference
(image fields removed so nothing is downloaded). Expected ids come from the records themselves.
"""
import copy
import json
from pathlib import Path

import pytest

from python_worker.services.investment_identity import InvestmentIdentityResolver
from python_worker.services.investment_sync import InvestmentSyncService
from python_worker.services.scraper_gateway import ScraperGateway

RAW_RP = Path(__file__).resolve().parent.parent / "packages" / "usi-scrapers" / "reference" / "usimaster" / \
    "raw_rp_apartamenty-marina-rogowo-gryficki-rogowo.json"


def _records(n):
    base = json.loads(RAW_RP.read_text(encoding="utf-8"))
    for key in ("main_image", "gallery", "_raw_gallery", "image_urls"):
        base.pop(key, None)
    out = []
    for i in range(n):
        rec = copy.deepcopy(base)
        rec["id"] = 700000 + i
        rec["name"] = f"Inwestycja testowa {i}"
        out.append(rec)
    return out


class VendorBoundary(ScraperGateway):
    """Replaces only vendor I/O: like the library it saves each raw record, then reports it."""

    def __init__(self, data_dir, records, deliver_via_on_item=True, on_before_item=None):
        super().__init__()
        self.data_dir, self.records = data_dir, records
        self.deliver_via_on_item, self.on_before_item = deliver_via_on_item, on_before_item

    def process_batch(self, portal, targets, on_progress=None, on_item=None, on_start=None):
        results = []
        for i, rec in enumerate(self.records):
            inv_dir = self.data_dir / "unknown" / f"inv-{rec['id']}"
            inv_dir.mkdir(parents=True, exist_ok=True)
            (inv_dir / f"raw_rp_{rec['id']}.json").write_text(json.dumps(rec), encoding="utf-8")
            from python_worker.config import get_shared_tech_manager   # the library registers every raw it saves
            get_shared_tech_manager().resolver.update_investment_index("rp", str(rec["id"]), "unknown", f"inv-{rec['id']}")
            if self.on_before_item:
                self.on_before_item(i)
            if self.deliver_via_on_item and on_item:
                on_item(i, targets[i], rec)
            results.append(rec)
        return results


def _service(env, boundary):
    identity = InvestmentIdentityResolver(env["data_dir"], env["usi_dir"])
    return InvestmentSyncService(identity, env["data_dir"], env["usi_dir"], scraper_gateway=boundary)


def _items(records):
    return [{"id": str(r["id"]), "url": f"https://rynekpierwotny.pl/oferty/x/inv-{r['id']}/", "name": r["name"]}
            for r in records]


def _usi_file(env, rec):
    return env["data_dir"] / "unknown" / f"inv-{rec['id']}" / f"usi_rp_{rec['id']}.json"


def test_each_item_is_saved_before_the_next_one_is_fetched(isolated_runtime):
    recs = _records(2)
    seen = {}

    def before(i):                       # called when the vendor is about to deliver item i
        seen[i] = _usi_file(isolated_runtime, recs[0]).exists()

    svc = _service(isolated_runtime, VendorBoundary(isolated_runtime["data_dir"], recs, on_before_item=before))
    events = []
    assert svc.process_batch("rp", _items(recs), on_progress_callback=events.append) == 2

    assert seen == {0: False, 1: True}   # item 0 is on disk before item 1 is delivered
    for r in recs:
        saved = json.loads(_usi_file(isolated_runtime, r).read_text(encoding="utf-8"))
        assert saved["usi_inv_id"] == f"rp_{r['id']}" and saved["name"] == r["name"]
    assert [e["status"] for e in events] == ["saved", "saved"]

    import python_worker.investment_index as inv_index
    for r in recs:                                        # every saved record is findable through the index
        entry = inv_index.get_entry_by_id(f"rp_{r['id']}")
        assert entry is not None and entry["name"] == r["name"]


def test_items_not_delivered_through_on_item_are_saved_from_the_returned_list(isolated_runtime):
    recs = _records(2)
    svc = _service(isolated_runtime, VendorBoundary(isolated_runtime["data_dir"], recs, deliver_via_on_item=False))
    assert svc.process_batch("rp", _items(recs)) == 2
    assert all(_usi_file(isolated_runtime, r).is_file() for r in recs)


def test_a_failing_item_does_not_stop_the_batch(isolated_runtime):
    recs = _records(2)
    # Real filesystem fault: the first item's target file path is occupied by a directory.
    _usi_file(isolated_runtime, recs[0]).mkdir(parents=True)
    svc = _service(isolated_runtime, VendorBoundary(isolated_runtime["data_dir"], recs))
    events = []
    assert svc.process_batch("rp", _items(recs), on_progress_callback=events.append) == 1

    assert [e["status"] for e in events] == ["save_failed", "saved"]
    saved = json.loads(_usi_file(isolated_runtime, recs[1]).read_text(encoding="utf-8"))
    assert saved["usi_inv_id"] == f"rp_{recs[1]['id']}"


def test_empty_payload_is_skipped_without_error(isolated_runtime):
    recs = _records(1)
    svc = _service(isolated_runtime, VendorBoundary(isolated_runtime["data_dir"], recs))
    assert svc._finalize_batch_item("rp", {"error": "blocked"}) is None
    assert svc._finalize_batch_item("rp", None) is None
