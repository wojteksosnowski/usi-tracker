"""Thin adapter over usi_store.developer_index (the file-IO engine); wires in DeveloperManager lazily."""
from pathlib import Path

from usi_store import developer_index as _engine
from usi_store.developer_index import (  # noqa: F401
    RAMDeveloperIndex,
    _index_lock,
    _index_path,
    _notify_change,
    _write_atomic,
    index_path,
    load,
    load_master_index,
    on_change,
    rebuild_master_index,
    remove,
    upsert_master,
)


def rebuild(data_dir: Path, dev_dir: Path) -> int:
    """Scans all developer files, enriches them with master data, and saves the index."""
    from python_worker.developer_manager import DeveloperManager
    dm = DeveloperManager(data_dir, dev_dir)
    identifiers = dm.indexer.get_existing_identifiers()
    return _engine.rebuild(data_dir, dev_dir, enrich=lambda data: dm.repo._enrich_with_master(data, identifiers))


def upsert(data_dir: Path, dev_dir: Path, dev_slug: str, usi_dev_id: str) -> bool:
    """Recomputes and updates the index entry for a single developer (False if no index yet)."""
    if not _engine.index_path(dev_dir).exists():
        return False
    from python_worker.developer_manager import DeveloperManager
    dm = DeveloperManager(data_dir, dev_dir)
    return _engine.upsert(data_dir, dev_dir, dev_slug, usi_dev_id, get_developer=dm.get_developer_by_id)


def get_shared_developer_index(dev_dir: Path | None = None) -> RAMDeveloperIndex:
    if dev_dir is None:
        from python_worker.config import USI_DEV_DIR as dev_dir
    return _engine.get_shared_developer_index(dev_dir)
