"""ID-only rule: an investment is never attached to a developer by its textual name."""
import json
from pathlib import Path

RAW_RP = Path(__file__).resolve().parent.parent / "packages" / "usi-scrapers" / "reference" / "usimaster" / \
    "raw_rp_apartamenty-marina-rogowo-gryficki-rogowo.json"


def test_registration_goes_to_unknown_folder_when_id_matching_is_absent(isolated_runtime, monkeypatch):
    data_dir = isolated_runtime["data_dir"]

    from python_worker.services.scraper_gateway import ScraperGateway
    from python_worker.services.investment_service import InvestmentService

    raw = json.loads(RAW_RP.read_text(encoding="utf-8"))
    for key in ("main_image", "gallery", "_raw_gallery", "image_urls"):   # keep the pipeline offline: no downloads
        raw.pop(key, None)
    raw_id = str(raw["id"])                                  # oracle comes from the raw file itself
    url = f"https://rynekpierwotny.pl/oferty/widmo-dev/apartamenty-widmo-{raw_id}/"

    # Only the vendor boundary is replaced. Like the real library it saves the raw record where the
    # library resolves an unmapped developer (unknown/) and returns the raw payload.
    inv_dir = data_dir / "unknown" / f"inv-{raw_id}"

    def vendor_ingest(self, portal, u):
        inv_dir.mkdir(parents=True, exist_ok=True)
        (inv_dir / f"raw_rp_{raw_id}.json").write_text(json.dumps(raw), encoding="utf-8")
        return {"id": raw["id"], "url": url, "raw_details": raw}

    monkeypatch.setattr(ScraperGateway, "ingest_investment_by_url", vendor_ingest)

    service = InvestmentService(data_dir=data_dir)
    result = service.register_investment(portal="rp", payload={
        "id": raw_id, "name": raw["name"], "url": url,
        "developer_name": "Istniejący Tekstowo Deweloper S.A.",   # a name exists, but no portal-ID mapping
        "vendor_id": 88888,
    })

    assert result["ok"] is True, f"Rejestracja zwróciła błąd: {result.get('error')}"
    assert result["usi_inv_id"] == f"rp_{raw_id}"
    assert result["slug"].startswith("unknown/"), (
        "ZŁAMANIE ARCHITEKTURY: inwestycja przypisana do dewelopera po nazwie tekstowej, a nie po ID portalowym")
    saved = json.loads((inv_dir / f"usi_rp_{raw_id}.json").read_text(encoding="utf-8"))
    assert saved["usi_inv_id"] == f"rp_{raw_id}"
    assert saved["name"] == raw["name"]
    dev_by_name = [d.name for d in data_dir.iterdir() if d.is_dir() and "tekstowo" in d.name]
    assert dev_by_name == [], f"folder utworzony po nazwie dewelopera: {dev_by_name}"
