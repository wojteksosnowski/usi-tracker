import pytest
import json
import os
from pathlib import Path
from usi_scrapers.api import list_investments, process_batch_ingest
from usi_scrapers.models import ScraperConfig
from usi_scrapers.fetcher import Fetcher

@pytest.fixture
def scraper_config(tmp_path):
    """Sets up a direct ScraperConfig matching the usi-scrapers internal test pattern."""
    # Try loading from .env files first
    from dotenv import load_dotenv
    load_dotenv() # root .env
    load_dotenv("python_worker/.env.local")
    
    api_key = os.getenv("SCRAPERAPI_KEY") or os.getenv("SCRAPERAPI_API_KEY")

    if not api_key:
        pytest.skip("SCRAPERAPI_KEY not found in environment or .env files")

    public_dir = tmp_path / "tmp_live_public"
    public_dir.mkdir()

    return ScraperConfig(
        public_dir=public_dir,
        scraperapi_key=api_key,
        otodom_discovery_urls=["https://www.otodom.pl/pl/wyniki/sprzedaz/inwestycja/cala-polska"],
        to_discovery_urls=["https://tabelaofert.pl/nowe-mieszkania"]
    )

@pytest.fixture
def scraper_fetcher(scraper_config):
    return Fetcher(scraper_config)

@pytest.mark.live
@pytest.mark.parametrize("portal", ["rp", "otodom", "tabelaofert"])
def test_live_scrapers_api_direct(scraper_config, scraper_fetcher, portal):
    """
    Direct library test: Validates discovery and ingestion via usi-scrapers API.
    Mirrors the internal 'live verification' script.
    """
    # 1. Discover fresh URL
    print(f"\n[LIVE] Discovering fresh {portal} URL via general discovery...")
    items = list_investments(scraper_config, scraper_fetcher, portal, identifier=None)
    
    assert items, f"FAILED: No investments found for {portal} via general discovery"
    
    fresh_url = items[0].get("url")
    assert fresh_url, f"FAILED: Discovery item missing URL: {items[0]}"
    print(f"[LIVE] Found fresh URL: {fresh_url}")

    # 2. Ingest via batch process (simulating real pipeline)
    print(f"[LIVE] Ingesting via process_batch_ingest...")
    results = process_batch_ingest(scraper_config, scraper_fetcher, portal, [fresh_url])
    
    assert results and results[0], f"FAILED: Ingestion produced no results for {portal}"
    
    # 3. Verify physical files on disk
    # The library saves raw_*.json in {public_dir}/USIdata/{dev_slug}/{inv_slug}/
    # Or for developers: {public_dir}/USIdev/{dev_slug}/
    
    portal_short = "oto" if portal == "otodom" else ("to" if portal == "tabelaofert" else "rp")
    
    raw_files = list(scraper_config.public_dir.rglob(f"raw_{portal_short}_*.json"))
    assert len(raw_files) >= 1, f"FAILED: No raw {portal} file found on disk in {scraper_config.public_dir}"
    
    latest_file = max(raw_files, key=lambda p: p.stat().st_mtime)
    print(f"[LIVE] Verifying structure of newest file: {latest_file.name}")
    
    data = json.loads(latest_file.read_text(encoding="utf-8"))
    assert data, f"FAILED: File {latest_file} is empty"
    
    # 4. Portal-specific structural verification
    if portal == "otodom":
        # Check for __NEXT_DATA__ equivalent structure if it's an HTML-scraped payload
        # or check the specific ad data if it was fetched via API.
        # Based on user script, we look for 'props.pageProps'
        if "props" in data:
            print(f"[LIVE] SUCCESS: {latest_file.name} contains 'props' structure.")
            assert "pageProps" in data["props"], f"FAILED: 'pageProps' missing from {latest_file.name}"
        else:
            # If it's pure API response (not __NEXT_DATA__), check for typical keys
            print(f"[LIVE] Checking for non-props keys: {list(data.keys())[:5]}")
            assert "name" in data or "id" in data or "id" in data.get("props", {}).get("pageProps", {}).get("ad", {}), \
                f"FAILED: {latest_file.name} lacks identifying keys"

    if portal == "tabelaofert":
        # Verify TO specifics (like klient-id or specific TO keys)
        # Note: Response might be a developer profile or investment details
        assert any(k in data for k in ["to_id", "klient-id", "klient_id", "name", "nazwa"]), f"FAILED: TabelaOfert structure unknown: {list(data.keys())}"
        print(f"[LIVE] SUCCESS: TabelaOfert raw file looks valid.")

    if portal == "rp":
        # Verify RP specifics
        assert "id" in data or "name" in data or "vendor_id" in data
        print(f"[LIVE] SUCCESS: RynekPierwotny raw file looks valid.")


def _strip_q(u):
    return u.split("?")[0].split(";")[0]


def _oracle_image_urls(portal, raw):
    """Independent (no production code) count of image URLs present in the raw payload."""
    raw = raw.get("raw_details", raw) if isinstance(raw, dict) else raw
    out = set()
    if portal == "rp":
        if isinstance(raw.get("main_image_url"), str):
            out.add(_strip_q(raw["main_image_url"]))
        for g in (raw.get("_raw_gallery") or {}).get("gallery") or []:
            u = g.get("image_url") if isinstance(g, dict) else None
            if not u and isinstance(g, dict) and isinstance(g.get("image"), dict):
                u = g["image"].get("g_img_1500") or next((v for v in g["image"].values() if isinstance(v, str)), None)
            if u:
                out.add(_strip_q(u))
    elif portal == "oto":
        imgs = (((raw.get("props") or {}).get("pageProps") or {}).get("ad") or {}).get("images") \
            or (raw.get("ad") or {}).get("images") or raw.get("images") or []
        for im in imgs:
            u = im.get("large") or im.get("medium") or im.get("small") or im.get("url") if isinstance(im, dict) else im
            if u:
                out.add(_strip_q(u))
    else:
        for u in raw.get("_raw_gallery_urls") or []:
            out.add(_strip_q(u))
    return out


def _unique_by_filename(urls):
    """Same image offered in several CDN resolutions shares a filename -> one file on disk."""
    return {u.rsplit("/", 1)[-1] for u in urls}


def _is_image_file(p):
    head = p.read_bytes()[:12]
    return head[:3] == b"\xff\xd8\xff" or head[:8] == b"\x89PNG\r\n\x1a\n" or (head[:4] == b"RIFF" and head[8:12] == b"WEBP")


@pytest.mark.live
@pytest.mark.parametrize("portal", ["rp", "oto", "to"])
def test_live_e2e_pipeline_downloads_images(tmp_path, portal):
    """Real E2E (no mocks): fresh offers from the vendor -> InvestmentSyncService.process_batch ->
    usi_*.json + images on disk + loader photos. EVERY fetched offer that has images in its raw must pass."""
    from python_worker.services.investment_sync import InvestmentSyncService
    from python_worker.services.investment_identity import InvestmentIdentityResolver
    from python_worker.services.investment_loader import load_investment
    from python_worker.developer_manager import DeveloperManager
    from python_worker.investment_repository import InvestmentRepository

    data_dir = tmp_path / "Public" / "USIdata"
    usi_dir = tmp_path / "Public" / "USI"
    dev_dir = tmp_path / "Public" / "USIdev"
    for d in (data_dir, usi_dir, dev_dir):
        d.mkdir(parents=True)

    identity = InvestmentIdentityResolver(data_dir, usi_dir)
    dm = DeveloperManager(data_dir, dev_dir)
    repo = InvestmentRepository(identity, data_dir)
    sync = InvestmentSyncService(identity, data_dir, usi_dir, dm, repo)
    sync.gateway._config.public_dir = tmp_path / "Public"

    items = sync.gateway.discover_investments(portal, limit=3)
    assert items, f"FAILED: no {portal} investments discovered"

    checked, failures = 0, []
    for item in items:
        before = {p for p in data_dir.rglob("usi_*.json")}
        saved = sync.process_batch(portal, [item])
        if saved != 1:
            failures.append(f"{item}: process_batch saved {saved}, expected 1")
            continue
        new_usi = [p for p in data_dir.rglob("usi_*.json") if p not in before]
        if len(new_usi) != 1:
            failures.append(f"{item}: expected 1 new usi_*.json, got {len(new_usi)}")
            continue
        usi_file = new_usi[0]
        usi = json.loads(usi_file.read_text(encoding="utf-8"))
        raws = list(usi_file.parent.glob(f"raw_{portal}_*.json"))
        raws = [r for r in raws if "_20" not in r.stem.split(portal + "_", 1)[-1]] or raws
        if not raws:
            failures.append(f"{usi_file.name}: no raw file next to usi file")
            continue
        expected = _oracle_image_urls(portal, json.loads(raws[0].read_text(encoding="utf-8")))
        if not expected:
            continue  # offer legitimately has no images: not evidence either way
        checked += 1
        name = usi_file.name
        got = {_strip_q(u) for u in usi.get("image_urls") or []}
        if not expected <= got:
            failures.append(f"{name}: image_urls missing {len(expected - got)}/{len(expected)} raw images")
        paths = usi.get("image_paths") or []
        if not paths:
            failures.append(f"{name}: image_paths empty (raw has {len(expected)} images)")
            continue
        if usi.get("images_count") != len(paths):
            failures.append(f"{name}: images_count {usi.get('images_count')} != len(image_paths) {len(paths)}")
        files = [usi_dir / p.split("/Public/USI/", 1)[-1] for p in paths]
        bad = [f.name for f in files if not f.is_file() or f.stat().st_size < 1024 or not _is_image_file(f)]
        if bad:
            failures.append(f"{name}: invalid/missing image files on disk: {bad[:3]}")
        need = len(_unique_by_filename(expected))
        if len({f.name for f in files}) < need:
            failures.append(f"{name}: only {len({f.name for f in files})} files for {need} distinct raw images")
        loaded = load_investment(usi_file=usi_file, data_dir=data_dir, public_usi_dir=usi_dir, fast_index=False)
        photos = (loaded or {}).get("photos") or []
        if not photos:
            failures.append(f"{name}: load_investment returned no photos for UI")
        else:
            missing = [u for u in photos if not (usi_dir / u.split("/api/image/", 1)[-1]).is_file()]
            if missing:
                failures.append(f"{name}: UI photo URLs without file on disk: {missing[:3]}")

    assert checked >= 1, f"FAILED: none of {len(items)} discovered {portal} offers had images in raw; cannot verify. {failures}"
    assert not failures, f"FAILED {portal}: " + " | ".join(failures)
