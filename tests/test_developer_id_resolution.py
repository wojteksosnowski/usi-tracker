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


def test_shared_developer_index_follows_index_file_and_directory(isolated_runtime, dm):
    """The RAM snapshot must reload when the index file changes (and not serve another dev_dir's entries)."""
    import os
    from python_worker import developer_index, config

    developer_index.rebuild(isolated_runtime["data_dir"], config.USI_DEV_DIR)
    first = developer_index.get_shared_developer_index()
    assert first.get_developer("DEV-RP")["developer_slug"] == "rp-dev"
    assert developer_index.get_shared_developer_index() is first               # unchanged file -> same snapshot

    dm.create_developer_file({"usi_dev_id": "DEV-NEW", "developer_slug": "new-dev", "name": "New",
                              "portal_mapping": {"rp": {"id": "5"}}})
    developer_index.rebuild(isolated_runtime["data_dir"], config.USI_DEV_DIR)
    idx_path = developer_index._index_path(config.USI_DEV_DIR)
    os.utime(idx_path, (idx_path.stat().st_atime, idx_path.stat().st_mtime + 5))   # defeat coarse mtime clocks

    second = developer_index.get_shared_developer_index()
    assert second is not first
    assert {d["usi_dev_id"] for d in second.list_developers()} >= {"DEV-RP", "DEV-OTO", "DEV-NEW"}


def test_master_resolves_from_the_configured_public_tree(isolated_runtime):
    """IM-* ids resolve to Public/USImaster of the configured tree (never the real Dropbox data)."""
    import json
    from python_worker import config
    from python_worker.services.investment_identity import InvestmentIdentityResolver

    master_dir = config.usi_master_dir()
    assert isolated_runtime["public"] in master_dir.parents                     # inside tmp_path, not real data
    master_dir.mkdir(parents=True, exist_ok=True)
    (master_dir / f"{config.MASTER_FILE_PREFIX}IM-0042.json").write_text(json.dumps({"master_id": "IM-0042"}), encoding="utf-8")

    resolver = InvestmentIdentityResolver(isolated_runtime["data_dir"], isolated_runtime["usi_dir"])
    res = resolver.get_investment_resources("IM-0042")
    assert res["type"] == "master" and res["files"]["anchor"] == master_dir / "inv_master_IM-0042.json"
    assert resolver.get_investment_resources("IM-9999") is None


def test_legacy_records_whose_source_id_is_the_vendor_id_still_resolve(dm, isolated_runtime):
    """Older records keep the vendor id in sources.rp.id (real example: usi_rp_19290 has id 1065 = its developer).
    That id differs from the record's own offer id, so it may be used; an id equal to the own offer id may not."""
    from python_worker.investment_index import _resolve_usi_dev_id_for_raw
    from python_worker.services.investment_loader import InvestmentLoaderService

    base = isolated_runtime["public"].parent
    legacy = {"usi_inv_id": "rp_19290", "sources": {"rp": {"id": "3797"}}}       # 3797 = DEV-RP's vendor id, offer is 19290
    own = {"usi_inv_id": "rp_3797", "sources": {"rp": {"id": "3797"}}}           # offer happens to be numbered 3797
    assert _resolve_usi_dev_id_for_raw(legacy, base) == "DEV-RP"
    assert _resolve_usi_dev_id_for_raw(own, base) is None

    loader = InvestmentLoaderService(data_dir=isolated_runtime["data_dir"], public_usi_dir=isolated_runtime["usi_dir"])
    loader._dev_manager = dm
    assert loader._resolve_usi_dev_id(legacy) == "DEV-RP"
    assert loader._resolve_usi_dev_id(own) is None
    assert loader._resolve_usi_dev_id({"sources": {"rp": {"id": "3797"}}}) is None   # unknown own id -> never guess


def test_own_offer_is_taken_from_the_file_name_as_in_real_records(dm, isolated_runtime):
    """Real records have usi_inv_id 'INV-29665' (no portal id in it); the offer id is in usi_<portal>_<id>.json."""
    from python_worker.investment_index import _resolve_usi_dev_id_for_raw
    from python_worker.services.developer_id_resolution import own_offer_id

    assert own_offer_id("INV-29665", "usi_rp_19290.json") == ("rp", "19290")
    assert own_offer_id("INV-29665", "usi_oto_4BnHj.json") == ("oto", "4BnHj")
    assert own_offer_id("rp_19290") == ("rp", "19290") and own_offer_id("INV-29665") is None

    base = isolated_runtime["public"].parent
    legacy = {"usi_inv_id": "INV-1", "sources": {"rp": {"id": "3797"}}}      # offer 19290 carries the vendor id 3797
    assert _resolve_usi_dev_id_for_raw(legacy, base, file_name="usi_rp_19290.json") == "DEV-RP"
    assert _resolve_usi_dev_id_for_raw(legacy, base, file_name="usi_rp_3797.json") is None   # id equals own offer
    assert _resolve_usi_dev_id_for_raw(legacy, base) is None                                   # own offer unknown
