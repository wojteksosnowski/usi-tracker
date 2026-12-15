"""Database-wide integrity test verifying image presence across all investment records."""

import json
from pathlib import Path
import pytest


def test_all_database_records_have_images():
    """Verify every investment in Public/USIdata/_index.json has images_count > 0."""
    index_path = Path("Public/USIdata/_index.json")
    if not index_path.exists():
        pytest.skip("Public/USIdata/_index.json not present")

    raw = json.loads(index_path.read_text(encoding="utf-8"))
    entries = raw.get("entries", raw) if isinstance(raw, dict) else raw

    missing = [
        f"{e.get('usi_inv_id') or e.get('id')} ({e.get('name', '?')})"
        for e in entries
        if e.get("images_count", 0) == 0
    ]
    assert not missing, (
        f"{len(missing)}/{len(entries)} investments have images_count == 0. "
        f"Sample: {missing[:10]}"
    )
