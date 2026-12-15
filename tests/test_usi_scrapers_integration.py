"""TechnicalDataManager against a real on-disk layout in tmp_path (no mocks)."""
import json
from pathlib import Path

import pytest
from usi_scrapers.manager import TechnicalDataManager
from usi_scrapers.models import ScraperConfig

from python_worker.config import USI_DATA_DIR, get_scraper_config


def test_tracker_config_points_the_library_at_the_tracker_public_dir():
    config = get_scraper_config()
    assert Path(config.public_dir) == Path(USI_DATA_DIR).parent
    assert TechnicalDataManager(config).resolver is not None


@pytest.fixture
def layout(tmp_path):
    public = tmp_path / "Public"
    for portal, pid, dev, inv in [("rp", "12345", "dev-a", "inv-a"), ("oto", "abc-789", "dev-b", "inv-b")]:
        d = public / "USIdata" / dev / inv
        d.mkdir(parents=True)
        (d / f"raw_{portal}_{pid}.json").write_text(json.dumps({"id": pid}), encoding="utf-8")
    return public, TechnicalDataManager(ScraperConfig(public_dir=public))


def test_investment_path_is_resolved_from_the_portal_id(layout):
    public, manager = layout
    assert manager.get_investment_path("rp", "12345") == public / "USIdata" / "dev-a" / "inv-a"
    assert manager.get_investment_path("oto", "abc-789") == public / "USIdata" / "dev-b" / "inv-b"


def test_image_path_mirrors_the_investment_path_under_usi(layout):
    public, manager = layout
    assert manager.get_image_path("oto", "abc-789") == public / "USI" / "dev-b" / "inv-b"


def test_unknown_id_resolves_to_none(layout):
    _, manager = layout
    assert manager.get_investment_path("rp", "99999") is None
    assert manager.get_investment_path("oto", "12345") is None      # right id, wrong portal
