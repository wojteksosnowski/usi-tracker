import pytest
import json
from pathlib import Path
from python_worker import developer_index
from python_worker.developer_repository import DeveloperRepository

@pytest.fixture
def repo(tmp_path):
    data_dir = tmp_path / "USIdata"
    dev_dir = tmp_path / "USIdev"
    data_dir.mkdir()
    dev_dir.mkdir()
    return DeveloperRepository(data_dir, dev_dir)

def test_get_developer_by_id_direct(repo):
    """Verify that get_developer works when passed a DEV- ID directly."""
    usi_dev_id = "DEV-123"
    dev_slug = "test-dev"
    
    # Create the file in new format
    subdir = repo.dev_dir / dev_slug
    subdir.mkdir()
    dev_file = subdir / f"usi_dev_{usi_dev_id}_{dev_slug}.json"
    dev_data = {
        "usi_dev_id": usi_dev_id,
        "developer_slug": dev_slug,
        "name": "Test Developer"
    }
    dev_file.write_text(json.dumps(dev_data))
    
    assert developer_index.load(repo.dev_dir) in (None, [])          # no index yet: forces the disk lookup
    result = repo.get_developer(usi_dev_id)
    assert result is not None
    assert result["usi_dev_id"] == usi_dev_id
    assert result["developer_slug"] == dev_slug

def test_get_developer_rejects_slug(repo):
    """Verify that get_developer rejects slugs as identifiers."""
    dev_slug = "test-dev"
    result = repo.get_developer(dev_slug)
    assert result is None

def test_get_developer_by_id_via_index(repo):
    """Verify that get_developer finds the ID through the real on-disk index."""
    usi_dev_id = "DEV-456"
    dev_slug = "new-slug"
    subdir = repo.dev_dir / dev_slug
    subdir.mkdir()
    (subdir / f"usi_dev_{usi_dev_id}_{dev_slug}.json").write_text(
        json.dumps({"usi_dev_id": usi_dev_id, "developer_slug": dev_slug, "name": "Test Developer"}))
    other = repo.dev_dir / "other"
    other.mkdir()
    (other / "usi_dev_DEV-789_other.json").write_text(
        json.dumps({"usi_dev_id": "DEV-789", "developer_slug": "other", "name": "Other"}))

    developer_index.rebuild(repo.data_dir, repo.dev_dir)
    indexed = developer_index.load(repo.dev_dir)
    assert {e["usi_dev_id"] for e in indexed} == {"DEV-456", "DEV-789"}
    # Regression: an index in another directory must not be served from this one's cache.
    other_repo_dir = repo.dev_dir.parent / "USIdev_2"
    other_repo_dir.mkdir()
    assert developer_index.load(other_repo_dir) is None

    result = repo.get_developer(usi_dev_id)
    assert result is not None
    assert result["usi_dev_id"] == usi_dev_id
    assert result["name"] == "Test Developer"


def test_index_cache_is_not_shared_between_directories(tmp_path):
    """Two dev dirs with identical mtimes must each return their own entries."""
    import os
    dirs = []
    for name, dev_id in (("a", "DEV-1"), ("b", "DEV-2")):
        dev_dir = tmp_path / name
        (dev_dir / "x").mkdir(parents=True)
        (dev_dir / "x" / f"usi_dev_{dev_id}_x.json").write_text(
            json.dumps({"usi_dev_id": dev_id, "developer_slug": "x", "name": name}))
        developer_index.rebuild(tmp_path / f"data_{name}", dev_dir)
        dirs.append(dev_dir)
    stamp = os.stat(developer_index._index_path(dirs[0])).st_mtime_ns
    os.utime(developer_index._index_path(dirs[1]), ns=(stamp, stamp))      # force identical mtimes
    assert [e["usi_dev_id"] for e in developer_index.load(dirs[0])] == ["DEV-1"]
    assert [e["usi_dev_id"] for e in developer_index.load(dirs[1])] == ["DEV-2"]
