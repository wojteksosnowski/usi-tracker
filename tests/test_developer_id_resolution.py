"""One rule for 'which developer owns this investment': only developer ids from `sources` count."""
import pytest

from python_worker.developer_manager import DeveloperManager


@pytest.fixture
def dm(isolated_runtime):
    dev_dir = isolated_runtime["public"] / "USIdev"
    dev_dir.mkdir(exist_ok=True)
    manager = DeveloperManager(isolated_runtime["data_dir"], dev_dir)
    manager.create_developer_file({"usi_dev_id": "DEV-RP", "developer_slug": "rp-dev", "name": "RP dev",
                                   "portal_mapping": {"rp": {"id": "3797"}}})
    manager.create_developer_file({"usi_dev_id": "DEV-OTO", "developer_slug": "oto-dev", "name": "OTO dev",
                                   "portal_mapping": {"oto": {"agency_id": "4455"}}})
    return manager


def test_investment_own_id_is_never_mistaken_for_a_developer_id(dm, isolated_runtime):
    """sources.rp.id is the OFFER id. An offer numbered like some developer must not be attributed to it."""
    from python_worker.investment_index import _resolve_usi_dev_id_for_raw

    raw = {"usi_inv_id": "rp_3797", "sources": {"rp": {"id": "3797"}}}      # no vendor_id at all
    assert _resolve_usi_dev_id_for_raw(raw, isolated_runtime["public"].parent) is None


def test_vendor_ids_resolve_for_index_and_loader_alike(dm, isolated_runtime):
    from python_worker.investment_index import _resolve_usi_dev_id_for_raw
    from python_worker.services.investment_loader import InvestmentLoaderService

    by_vendor = {"sources": {"rp": {"id": "1", "vendor_id": 3797}}}
    by_agency = {"sources": {"oto": {"id": "9", "agency_id": "ID4455"}}}       # Otodom prefixes ids with "ID"
    base = isolated_runtime["public"].parent
    assert _resolve_usi_dev_id_for_raw(by_vendor, base) == "DEV-RP"
    assert _resolve_usi_dev_id_for_raw(by_agency, base) == "DEV-OTO"

    loader = InvestmentLoaderService(data_dir=isolated_runtime["data_dir"], public_usi_dir=isolated_runtime["usi_dir"])
    loader._dev_manager = dm
    assert loader._resolve_usi_dev_id(by_vendor) == "DEV-RP"
    assert loader._resolve_usi_dev_id(by_agency) == "DEV-OTO"
    assert loader._resolve_usi_dev_id({"usi_dev_id": "DEV-X", **by_vendor}) == "DEV-X"   # explicit id wins


def test_fast_map_takes_precedence_and_unknown_ids_resolve_to_none(dm, isolated_runtime):
    from python_worker.investment_index import _resolve_usi_dev_id_for_raw
    base = isolated_runtime["public"].parent
    raw = {"sources": {"rp": {"vendor_id": "3797"}}}
    assert _resolve_usi_dev_id_for_raw(raw, base, {("rp", "3797"): "DEV-FROM-MAP"}) == "DEV-FROM-MAP"
    assert _resolve_usi_dev_id_for_raw({"sources": {"rp": {"vendor_id": "999999"}}}, base) is None
    assert _resolve_usi_dev_id_for_raw({"sources": {}}, base) is None
