import pytest
from usi_scrapers.api import ingest_investment_by_url
from usi_scrapers.mapping import transform_to_unified
from usi_scrapers.models import ScraperConfig
from usi_scrapers.fetcher import Fetcher

@pytest.fixture
def live_config(tmp_path):
    return ScraperConfig(public_dir=str(tmp_path))

@pytest.fixture
def live_fetcher(live_config):
    return Fetcher(live_config)

@pytest.mark.live
def test_live_amenities_rp(live_config, live_fetcher):
    # Znany bogaty URL w RP
    url = "https://rynekpierwotny.pl/oferty/spravia/aalto-gdansk-wrzeszcz-17388/"
    
    raw_data = ingest_investment_by_url(live_config, live_fetcher, "rp", url)
    assert "error" not in raw_data, "Błąd pobierania live z RP"
    
    payload = raw_data.get("raw_details", raw_data)
    unified = transform_to_unified("rp", payload)
    
    amenities = unified.get("amenities") or []
    assert isinstance(amenities, list)
    assert len(amenities) > 0, "Brak udogodnień po transformacji z RP"
    # Oczekiwane na podstawie historycznych danych z USIMaster (teraz surowe identyfikatory numeryczne jako stringi)
    assert all(isinstance(a, str) and a for a in amenities)
    assert any(a.isdigit() for a in amenities)

@pytest.mark.live
def test_live_amenities_oto(live_config, live_fetcher):
    # Znany bogaty URL w Otodom
    url = "https://www.otodom.pl/pl/oferta/29-l-ID4AEY6"
    
    raw_data = ingest_investment_by_url(live_config, live_fetcher, "oto", url)
    assert "error" not in raw_data, "Błąd pobierania live z OTO"
    
    payload = raw_data.get("raw_details", raw_data)
    unified = transform_to_unified("oto", payload)
    
    amenities = unified.get("amenities") or []
    assert isinstance(amenities, list)
    # This listing has amenities (a saved raw of it transforms to a non-empty list), so empty means a regression.
    assert len(amenities) > 0, "Brak udogodnień po transformacji z OTO"
    assert all(isinstance(a, str) and a for a in amenities)
