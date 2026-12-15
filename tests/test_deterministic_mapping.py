"""Resource mapping is resolved from IDs against a real on-disk layout (library TechnicalDataManager, no mocks)."""
import json

import pytest
from usi_scrapers.manager import TechnicalDataManager
from usi_scrapers.models import ScraperConfig

from python_worker.services.investment_identity import InvestmentIdentityResolver


@pytest.fixture
def public(tmp_path):
    root = tmp_path / "Public"
    (root / "USIdata").mkdir(parents=True)
    (root / "USI").mkdir()
    return root


@pytest.fixture
def resolver(public):
    return InvestmentIdentityResolver(
        public / "USIdata", public / "USI",
        tech_manager=TechnicalDataManager(ScraperConfig(public_dir=public)))


def test_map_resources_finds_directory_holding_the_portal_raw_file(resolver, public):
    inv_dir = public / "USIdata" / "dev-a" / "inv-a"
    inv_dir.mkdir(parents=True)
    (inv_dir / "raw_rp_999.json").write_text(json.dumps({"id": 999}), encoding="utf-8")
    other = public / "USIdata" / "dev-b" / "inv-b"          # decoy with a different id
    other.mkdir(parents=True)
    (other / "raw_rp_111.json").write_text(json.dumps({"id": 111}), encoding="utf-8")

    result = resolver._map_resources_from_entry(
        {"usi_inv_id": "usi-123", "portal": "rp", "portal_id": "999", "developer_slug": "WRONG", "investment_slug": "WRONG"}
    )

    assert result is not None
    assert result["base_dir"] == inv_dir            # located by ID, never by the (wrong) slugs
    assert result["metadata"]["portal"] == "rp"
    assert result["metadata"]["portal_id"] == "999"


def test_map_resources_infers_portal_and_id_from_usi_inv_id(resolver, public):
    inv_dir = public / "USIdata" / "d" / "i"
    inv_dir.mkdir(parents=True)
    (inv_dir / "raw_oto_4BHLS.json").write_text("{}", encoding="utf-8")
    result = resolver._map_resources_from_entry({"usi_inv_id": "oto_4BHLS"})
    assert result is not None and result["base_dir"] == inv_dir


def test_map_resources_fails_without_portal_id(resolver):
    entry = {"usi_inv_id": "usi-456", "developer_slug": "dev", "investment_slug": "inv", "sources": {}}
    assert resolver._map_resources_from_entry(entry) is None


def test_map_resources_fails_when_no_raw_file_exists_for_id(resolver, public):
    (public / "USIdata" / "dev" / "inv").mkdir(parents=True)
    (public / "USIdata" / "dev" / "inv" / "raw_oto_1.json").write_text("{}", encoding="utf-8")
    assert resolver._map_resources_from_entry(
        {"usi_inv_id": "usi-789", "portal": "oto", "portal_id": "non-existent"}) is None
