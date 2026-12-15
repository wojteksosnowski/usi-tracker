import pytest
import sys
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

def pytest_configure(config):
    # Initial state: no non-live tests have failed
    config.failed_non_live = False


# --- Guard: tests must never write into the real data tree (Public/USIdata is not ours to touch) -------------
_REAL_DATA_DIR = None
_SESSION_START = 0.0


def pytest_sessionstart(session):
    import time
    global _REAL_DATA_DIR, _SESSION_START
    from python_worker import config as app_config
    _REAL_DATA_DIR, _SESSION_START = Path(app_config.USI_DATA_DIR), time.time()


def _changed_real_files():
    out = []
    for root, _dirs, files in os.walk(_REAL_DATA_DIR):
        for name in files:
            if name == ".DS_Store":
                continue
            p = os.path.join(root, name)
            try:
                if os.stat(p).st_mtime >= _SESSION_START:
                    out.append(p)
            except OSError:
                pass
    return out


@pytest.fixture(autouse=True)
def _never_default_to_real_data(tmp_path, monkeypatch):
    """Call-time users of python_worker.config (logger_utils, ...) must not fall back to the real data tree.

    Points the data dirs at directories that do not exist; tests that need data use isolated_runtime (which
    overrides these) or pass explicit tmp_path directories to the objects under test.
    """
    from python_worker import config as app_config
    blocked = tmp_path / "_no_real_data"
    for name, sub in (("USI_DATA_DIR", "USIdata"), ("PUBLIC_USI_DIR", "USI"), ("USI_DEV_DIR", "USIdev")):
        monkeypatch.setattr(app_config, name, blocked / sub, raising=False)
    monkeypatch.setattr(app_config, "COUNTERS_PATH", blocked / "usi_counters.json", raising=False)


def pytest_sessionfinish(session, exitstatus):
    if os.getenv("USI_ALLOW_REAL_DATA_CHANGES") == "1" or _REAL_DATA_DIR is None or not _REAL_DATA_DIR.is_dir():
        return
    changed = _changed_real_files()
    if changed:
        print(f"\n!! TESTS TOUCHED REAL DATA under {_REAL_DATA_DIR} ({len(changed)} files), e.g.:", *changed[:8], sep="\n   ")
        print("   (set USI_ALLOW_REAL_DATA_CHANGES=1 only if the UI/crawler was running during this session)")
        session.exitstatus = 1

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
