import json
import logging
import re
import threading
from pathlib import Path
from datetime import datetime
from python_worker.slug_utils import slugify
from filelock import FileLock

_counter_lock = threading.Lock()
logger = logging.getLogger(__name__)

_global_identifiers_cache = None
_global_identifiers_cache_time = None

class DeveloperIndexer:
    _dev_id_cache = None

    def __init__(self, repo):
        self.repo = repo
        from python_worker import config as _config
        self.counters_path = Path(_config.COUNTERS_PATH)

    def rebuild_developer_index_entry(self, usi_dev_id: str) -> bool:
        """Rebuilds/upserts a single developer entry in the index."""
        dev = self.repo.get_developer(usi_dev_id)
        if not dev:
            return False
        from python_worker.developer_index import upsert
        return upsert(self.repo.data_dir, self.repo.dev_dir, dev.get("developer_slug"), usi_dev_id)

    def _get_next_counter(self, key: str) -> int:
        """Atomic counter increment — thread-safe (threading.Lock) and process-safe (flock)."""
        self.counters_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.counters_path.exists():
            self.counters_path.write_text('{"dev": 0, "inv": 0, "dm": 0}', encoding="utf-8")
        
        lock_path = self.counters_path.with_suffix(".lock")
        with _counter_lock:
            with FileLock(str(lock_path)):
                with open(self.counters_path, "r+", encoding="utf-8") as f:
                    try:
                        data = json.load(f)
                        data[key] = data.get(key, 0) + 1
                        f.seek(0)
                        json.dump(data, f, indent=2)
                        f.truncate()
                        return data[key]
                    except (json.JSONDecodeError, ValueError):
                        # Handle corrupted or empty file
                        data = {"dev": 0, "inv": 0, "dm": 0}
                        data[key] = 1
                        f.seek(0)
                        json.dump(data, f, indent=2)
                        f.truncate()
                        return 1

    def generate_usi_id(self, prefix: str) -> str:
        """Generates a new USI ID (e.g., DEV-0001, INV-0001, DM-0001, IM-0001)."""
        key = {"DEV": "dev", "INV": "inv", "DM": "dm", "IM": "im"}.get(prefix, "dev")
        num = self._get_next_counter(key)
        return f"{prefix}-{num:04d}"

    # -------------------------------------------------------------------------
    # File path helpers
    # -------------------------------------------------------------------------

    def invalidate_identifiers_cache(self):
        global _global_identifiers_cache, _global_identifiers_cache_time
        _global_identifiers_cache = None
        _global_identifiers_cache_time = None

    def get_existing_identifiers(self) -> dict:
        """
        Retrieves existing investment identifiers using the investment index.
        ARCHITECTURAL MANDATE: No disk scanning during standard data retrieval.
        """
        global _global_identifiers_cache, _global_identifiers_cache_time
        
        now = datetime.now()
        if _global_identifiers_cache is not None and _global_identifiers_cache_time is not None:
            if (now - _global_identifiers_cache_time).total_seconds() < 300:
                return _global_identifiers_cache

        rp_ids = set()
        oto_ids = set()
        oto_slugs = set()
        to_ids = set()

        logger.info(f"Loading identifiers from investment index...")
        
        from python_worker.investment_index import load as load_index
        all_invs = load_index(self.repo.data_dir) or []

        for inv in all_invs:
            sources = inv.get("sources", {})
            if not sources:
                continue

            rp_src = sources.get("rp", {})
            if rp_src and rp_src.get("id"):
                val = str(rp_src["id"])
                if val and val != "None":
                    rp_ids.add(val)

            oto_src = sources.get("oto", {})
            if oto_src:
                if oto_src.get("id"):
                    val = str(oto_src["id"])
                    if val and val != "None":
                        oto_ids.add(val)
                url = oto_src.get("url")
                if url:
                    from .url_parser import parse_url
                    parsed = parse_url(url)
                    if parsed.get("investment_slug"):
                        oto_slugs.add(parsed["investment_slug"])
                    if parsed.get("otodom_id"):
                        oto_ids.add(parsed["otodom_id"])
                    if parsed.get("agency_id"):
                        oto_ids.add(parsed["agency_id"])

            to_src = sources.get("to", {})
            if to_src:
                if to_src.get("id"):
                    val = str(to_src["id"])
                    if val and val != "None":
                        to_ids.add(val)
                elif to_src.get("url"):
                    from .url_parser import parse_url
                    parsed = parse_url(to_src["url"])
                    if parsed.get("to_id"):
                        to_ids.add(str(parsed["to_id"]))

        logger.info(f"Found {len(rp_ids)} RP IDs, {len(oto_ids)} Otodom IDs, and {len(to_ids)} TO IDs via index.")
        result = {
            "rp_ids": rp_ids,
            "oto_ids": oto_ids,
            "oto_slugs": oto_slugs,
            "to_ids": to_ids,
        }
        _global_identifiers_cache_time = now
        _global_identifiers_cache = result
        return result

    # -------------------------------------------------------------------------
    # Raw file saves
    # -------------------------------------------------------------------------

    def find_developer_by_id(self, portal: str, portal_id: str) -> dict | None:
        """Finds a developer by its portal-specific ID (e.g., rp id, oto agency_id).
        MANDAT ID-ONLY: Autorytatywne wyszukiwanie po identyfikatorach technicznych portali.
        """
        if not portal or not portal_id:
            return None

        clean_id = str(portal_id).strip()
        if portal == "oto":
            clean_id = re.sub(r"^ID", "", clean_id)

        # Inicjalizacja pamięci podręcznej w ramach procesu
        if DeveloperIndexer._dev_id_cache is None:
            cache = {}
            for dev in self.repo.list_developers(only_merged=False):
                pm = dev.get("portal_mapping", {})
                if not isinstance(pm, dict):
                    continue
                for p_key, p_data in pm.items():
                    if not isinstance(p_data, dict):
                        continue
                    existing_id = p_data.get("id") or p_data.get("agency_id")
                    if existing_id:
                        cache[(p_key, str(existing_id).strip())] = dev
                    for aid in p_data.get("agency_ids", []):
                        if aid:
                            cache[(p_key, str(aid).strip())] = dev
            DeveloperIndexer._dev_id_cache = cache

        return DeveloperIndexer._dev_id_cache.get((portal, clean_id))

    # -------------------------------------------------------------------------
    # Generic event log
    # -------------------------------------------------------------------------
