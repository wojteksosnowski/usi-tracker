import pytest
import sys
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

def pytest_configure(config):
    # Initial state: no non-live tests have failed
    config.failed_non_live = False

@pytest.hookimpl(tryfirst=True, hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Tracks if any non-live test fails."""
    outcome = yield
    rep = outcome.get_result()
    
    # We only care about the actual test call failure
    if rep.when == "call" and rep.failed:
        if "live" not in item.keywords:
            item.config.failed_non_live = True

def pytest_runtest_setup(item):
    """Skips live tests if a preceding non-live test failed."""
    if "live" in item.keywords and getattr(item.config, "failed_non_live", False):
        pytest.skip("Skipping live test because previous non-live tests failed")

def pytest_collection_modifyitems(items):
    """Ensures live tests are executed last."""
    live_items = []
    other_items = []
    for item in items:
        if "live" in item.keywords:
            live_items.append(item)
        else:
            other_items.append(item)
    items[:] = other_items + live_items


@pytest.fixture
def isolated_runtime(tmp_path, monkeypatch):
    """Real, empty Public/ tree in tmp_path with fresh process-wide singletons (config, index, gateway).

    monkeypatch restores the previous singletons afterwards, so nothing leaks into other tests
    and nothing touches the developer's real Public/.
    """
    public = tmp_path / "Public"
    data_dir = public / "USIdata"
    data_dir.mkdir(parents=True)

    import python_worker.config as config
    import python_worker.developer_indexer as dev_idx_mod
    import python_worker.developer_index as dev_index_file_mod
    import python_worker.investment_index as idx_mod

    monkeypatch.setattr(config, "USI_DATA_DIR", data_dir)
    monkeypatch.setattr(config, "DROPBOX_PATH", tmp_path)
    monkeypatch.setattr(config, "PUBLIC_USI_DIR", public / "USI")
    monkeypatch.setattr(config, "USI_DEV_DIR", public / "USIdev")
    monkeypatch.setattr(config, "COUNTERS_PATH", tmp_path / "usi_counters.json")   # never bump the real id counters
    for name in ("_cached_tech_manager", "_cached_config", "_cached_fetcher", "_cached_gateway", "_cached_repo"):
        monkeypatch.setattr(config, name, None)
    monkeypatch.setattr(idx_mod.InvestmentIndex, "_instance", None)
    monkeypatch.setattr(dev_idx_mod, "_global_identifiers_cache", None)
    monkeypatch.setattr(dev_index_file_mod, "_shared_snapshot", None)
    monkeypatch.setattr(dev_index_file_mod, "_shared_snapshot_key", None)
    monkeypatch.setattr(dev_idx_mod.DeveloperIndexer, "_dev_id_cache", None)   # class-level cache shared by instances
    return {"public": public, "data_dir": data_dir, "usi_dir": public / "USI"}
