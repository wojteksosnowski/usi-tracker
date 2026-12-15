"""Shared helpers: a real InvestmentSyncService whose only replaced part is the vendor I/O boundary.

Raw records are the real RynekPierwotny investment shipped in packages/usi-scrapers/reference
(image fields removed so nothing is downloaded). Expected ids come from the records themselves.
"""
import copy
import json
from pathlib import Path

from python_worker.services.investment_identity import InvestmentIdentityResolver
from python_worker.services.investment_sync import InvestmentSyncService
from python_worker.services.scraper_gateway import ScraperGateway

RAW_RP = Path(__file__).resolve().parent.parent / "packages" / "usi-scrapers" / "reference" / "usimaster" / \
    "raw_rp_apartamenty-marina-rogowo-gryficki-rogowo.json"


def make_records(n):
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
    """Replaces only vendor I/O: like the library it saves each raw record, registers it and reports progress."""

    def __init__(self, data_dir, records, deliver_via_on_item=True, on_before_item=None):
        super().__init__()
        self.data_dir, self.records = data_dir, records
        self.deliver_via_on_item, self.on_before_item = deliver_via_on_item, on_before_item

    def process_batch(self, portal, targets, on_progress=None, on_item=None, on_start=None):
        from python_worker.config import get_shared_tech_manager
        results, total = [], len(self.records)
        for i, rec in enumerate(self.records):
            if on_progress:
                on_progress({"status": "started", "current_index": i + 1, "total": total,
                             "progress_percent": int(100 * i / total), "investment": {"url": targets[i]},
                             "message": f"Pobieram: {targets[i]}"})
            inv_dir = self.data_dir / "unknown" / f"inv-{rec['id']}"
            inv_dir.mkdir(parents=True, exist_ok=True)
            (inv_dir / f"raw_rp_{rec['id']}.json").write_text(json.dumps(rec), encoding="utf-8")
            # the library registers every raw it saves in its resolver
            get_shared_tech_manager().resolver.update_investment_index(
                "rp", str(rec["id"]), "unknown", f"inv-{rec['id']}")
            if on_progress:
                on_progress({"status": "success", "current_index": i + 1, "total": total,
                             "progress_percent": int(100 * (i + 1) / total), "investment": {"url": targets[i]},
                             "message": "Pobrano pomyślnie."})
            if self.on_before_item:
                self.on_before_item(i)
            if self.deliver_via_on_item and on_item:
                on_item(i, targets[i], rec)
            results.append(rec)
        return results


def make_service(env, boundary):
    identity = InvestmentIdentityResolver(env["data_dir"], env["usi_dir"])
    return InvestmentSyncService(identity, env["data_dir"], env["usi_dir"], scraper_gateway=boundary)


def make_items(records):
    return [{"id": str(r["id"]), "url": f"https://rynekpierwotny.pl/oferty/x/inv-{r['id']}/", "name": r["name"]}
            for r in records]


def usi_file(env, rec):
    return env["data_dir"] / "unknown" / f"inv-{rec['id']}" / f"usi_rp_{rec['id']}.json"
