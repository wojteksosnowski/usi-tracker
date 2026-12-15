import os
import re
import json
import random  # PEP 8: Import przeniesiony na górę pliku
import pytest
from pathlib import Path
from usi_scrapers.scraper_otodom import scrape_otodom
from usi_scrapers.models import ScraperConfig
from usi_scrapers.fetcher import Fetcher
from usi_scrapers.mapping import transform_to_unified

@pytest.fixture
def config(tmp_path):
    # Ensure USIdev directory exists for proactive fetch
    (tmp_path / "USIdev").mkdir(parents=True, exist_ok=True)
    return ScraperConfig(
        public_dir=tmp_path,
        scraperapi_key=os.getenv("SCRAPERAPI_API_KEY") or os.getenv("SCRAPERAPI_KEY"),
        otodom_discovery_urls=["https://www.otodom.pl/pl/wyniki/sprzedaz/inwestycja/cala-polska"],
    )

@pytest.fixture
def fetcher(config):
    return Fetcher(config)

@pytest.mark.live
def test_oto_live_id_extraction(config, fetcher):
    """
    Live: for freshly discovered Otodom investments the mapping engine must extract the same hash ID
    that the offer URL carries (`...-ID<hash>`), plus a numeric id. Offers expire (HTTP 410), so the
    URLs come from discovery, never from a hard-coded listing.
    """
    from usi_scrapers.api import list_investments

    if not config.scraperapi_key:
        pytest.skip("SCRAPERAPI_API_KEY / SCRAPERAPI_KEY not set")

    items = list_investments(config, fetcher, "otodom", identifier=None)
    offers = [(i["url"], m.group(1)) for i in items[:5]
              if i.get("url") and (m := re.search(r"-ID([A-Za-z0-9]+)/?$", i["url"]))]
    assert offers, f"discovery returned no offer URLs carrying an -ID<hash>: {items[:3]}"

    problems = []
    for url, expected_id in offers[:3]:
        result = scrape_otodom(url, fetcher)
        if "error" in result:
            problems.append(f"{url}: fetch failed: {result['error']}")
            continue
        unified = transform_to_unified("oto", result.get("raw_details", result), "investment")
        if unified.get("id") != expected_id:
            problems.append(f"{url}: expected id {expected_id!r}, got {unified.get('id')!r}")
        if unified.get("numeric_id") is None:
            problems.append(f"{url}: numeric_id is None")
    assert not problems, " | ".join(problems)


def test_mapping_with_local_raw_files():
    """
    Weryfikacja baseline na lokalnych plikach testowych.
    """
    mapping_dir = Path("usi_scrapers/schemas/porta_data_mapping_tests")
    if not mapping_dir.exists():
        pytest.skip("Mapping tests directory not found")
        
    oto_files = list(mapping_dir.glob("raw_oto_*.json"))
    
    success_count = 0
    total_count = 0
    
    for oto_file in oto_files:
        with open(oto_file, "r") as f:
            raw_data = json.load(f)
        
        # Interesują nas tylko inwestycje (nie deweloperzy)
        # normalize_to_legacy_props wyciągnie pageProps jeśli trzeba
        props = raw_data.get("props", {}).get("pageProps", raw_data)
        if "ad" not in props and "raw_details" not in raw_data and "searchAds" not in props:
            continue
            
        total_count += 1
        unified = transform_to_unified("oto", raw_data, "investment")
        
        id_val = unified.get("id")
        num_id = unified.get("numeric_id")
        
        print(f"File: {oto_file.name:40} -> ID: {str(id_val):10}, NumID: {str(num_id):10}")
        if id_val or num_id:
            success_count += 1
            
    assert success_count > 0, "No IDs extracted from any local OTO raw file"
    print(f"\nMapping success rate: {success_count}/{total_count}")

def test_mapping_with_random_local_db_files():
    """
    Losuje deterministycznie do 100 plików raw_{portal}_*.json z lokalnej bazy danych 
    i weryfikuje poprawność ekstrakcji ID.
    """
    db_dir = Path("Public/USIdata")
    if not db_dir.exists():
        pytest.skip("Katalog bazy danych 'Public/USIdata' nie istnieje. Test pominięty.")
        
    portals = ["rp", "oto", "to"]
    overall_success = True
    
    for portal in portals:
        raw_files = list(db_dir.rglob(f"raw_{portal}_*.json"))
        
        valid_files = [
            f for f in raw_files 
            if "mock" not in f.name.lower() and "test" not in f.name.lower()
        ]
        
        if not valid_files:
            print(f"\nBrak prawidłowych plików raw_{portal}_*.json w 'Public/USIdata'. Skipowanie portalu.")
            continue
            
        # Zapewnienie determinizmu: stałe sortowanie i dedykowany generator z seedem
        valid_files.sort(key=lambda x: x.name)
        sample_size = min(100, len(valid_files))
        sampled_files = random.Random(42).sample(valid_files, sample_size)
        
        success_count = 0
        total_count = 0
        failed_files = []
        
        print(f"\nTesting {sample_size} random '{portal}' records from local DB...")
        
        for raw_file in sampled_files:
            try:
                with open(raw_file, "r", encoding="utf-8") as f:
                    raw_data = json.load(f)
            except Exception as e:
                print(f"Error reading {raw_file.name}: {e}")
                continue
                
            if portal == "oto":
                props = raw_data.get("props", {}).get("pageProps", raw_data)
                if "ad" not in props and "raw_details" not in raw_data and "searchAds" not in props:
                    continue
            elif portal == "rp":
                if "name" not in raw_data and "id" not in raw_data:
                    continue
            elif portal == "to":
                if "name" not in raw_data and "url" not in raw_data:
                    continue
            
            total_count += 1
            unified = transform_to_unified(portal, raw_data, "investment")
            
            id_val = unified.get("id")
            num_id = unified.get("numeric_id")
            
            if id_val or num_id:
                success_count += 1
            else:
                failed_files.append(raw_file.name)
        
        if total_count > 0:
            print(f"Random DB sample success rate for '{portal}': {success_count}/{total_count}")
            if failed_files:
                print(f"Failed extractions ({len(failed_files)}):", ", ".join(failed_files[:10]) + ("..." if len(failed_files) > 10 else ""))
            
            if success_count != total_count:
                overall_success = False
                
    assert overall_success, "Wystąpiły błędy ekstrakcji ID w próbkach danych historycznych."

def test_oto_free_from_extraction():
    """
    Test weryfikujący poprawność ekstrakcji kluczy free_from jako listy dat
    z pliku testowego raw_oto_kijowska-vita.json.
    """
    test_file = Path("usi_scrapers/schemas/porta_data_mapping_tests/raw_oto_kijowska-vita.json")
    if not test_file.exists():
        pytest.skip(f"Test file {test_file} not found")
        
    with open(test_file, "r", encoding="utf-8") as f:
        raw_data = json.load(f)
        
    unified = transform_to_unified("oto", raw_data, "investment")
    
    # Sprawdzamy czy free_from i specifications.free_from zostały wyekstrahowane jako lista
    free_from = unified.get("free_from")
    spec_free_from = unified.get("specifications", {}).get("free_from")
    
    assert isinstance(free_from, list), f"Expected list for free_from, got {type(free_from)}"
    assert isinstance(spec_free_from, list), f"Expected list for specifications.free_from, got {type(spec_free_from)}"
    
    # W pliku raw_oto_kijowska-vita.json mamy free_from = "2027-11-30" w kilku mieszkaniach
    assert len(free_from) > 0, "Expected at least one free_from value"
    assert "2027-11-30" in free_from, f"Expected '2027-11-30' in free_from, got {free_from}"
    assert "2027-11-30" in spec_free_from, f"Expected '2027-11-30' in spec_free_from, got {spec_free_from}"

if __name__ == "__main__":
    # Pozwala na szybkie uruchomienie skryptu bezpośrednio
    pytest.main([__file__, "-s"])
