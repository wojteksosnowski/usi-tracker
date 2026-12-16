import json
import logging
import threading
from pathlib import Path
from typing import Optional, List, Dict, Any

from usi_store.investment_index import InvestmentIndexStore, LAT_BOUND_THRESHOLD, LON_BOUND_THRESHOLD  # noqa: F401

logger = logging.getLogger(__name__)

def _resolve_usi_dev_id_for_raw(raw: dict, base_path: Path, dev_id_map: dict = None, file_name: str = None) -> Optional[str]:
    """Owning developer of an investment record; see services.developer_id_resolution for the rule."""
    from python_worker.services.developer_id_resolution import resolve_usi_dev_id

    sources = raw.get("sources")
    if not sources:
        return None

    def find_developer(portal, pid):
        # Fallback for single updates (no prebuilt map): look the developer up on disk.
        try:
            from python_worker.developer_manager import DeveloperManager
            from python_worker.config import USI_DATA_DIR
            return DeveloperManager(Path(USI_DATA_DIR), base_path / "Public" / "USIdev").find_developer_by_id(portal, pid)
        except Exception as e:
            logger.debug(f"Failed fallback developer resolution: {e}")
            return None

    return resolve_usi_dev_id(sources, find_developer, dev_id_map, raw.get("usi_inv_id"), file_name)

def _build_index_entry(raw: dict, file_path: Path, base_path: Path, dev_id_map: dict = None) -> Optional[dict]:
    """
    Buduje wpis indeksu bezpośrednio z raw JSON pliku inwestycji.
    Zero agregacji w locie — tylko przepisanie gotowych pól.
    file_path jest zapisywany jako ścieżka względna od base_path (USI_ROOT).
    """
    usi_inv_id = raw.get("usi_inv_id") or raw.get("usi_id") or raw.get("master_id")
    if not usi_inv_id:
        return None

    usi_dev_id = raw.get("usi_dev_id")
    if not usi_dev_id:
        usi_dev_id = _resolve_usi_dev_id_for_raw(raw, base_path, dev_id_map, Path(file_path).name)
        if usi_dev_id:
            raw["usi_dev_id"] = usi_dev_id
            from usi_store.io import write_json_atomically
            write_json_atomically(file_path, raw)

    loc = raw.get("location", {})
    coords_from_loc = loc.get("coords") or (
        [loc["latitude"], loc["longitude"]]
        if loc.get("latitude") and loc.get("longitude") else None
    )

    try:
        rel_path = str(file_path.relative_to(base_path))
    except ValueError:
        rel_path = str(file_path)

    specs = raw.get("specifications", {})
    financials = raw.get("financials", {})
    amenities_raw = raw.get("amenities", {})
    amenity_labels = (
        amenities_raw.get("labels", []) if isinstance(amenities_raw, dict)
        else amenities_raw if isinstance(amenities_raw, list)
        else []
    )

    # Wylicz source/source_links z sources dict
    sources = raw.get("sources", {})
    source_links = []
    source = raw.get("source", "")
    source_url = raw.get("source_url", "")
    for portal_key, pdata in sources.items():
        if not isinstance(pdata, dict):
            continue
        if not source:
            source = portal_key.upper()
        url = pdata.get("url", "")
        if url:
            source_links.append({"source": portal_key.upper(), "url": url})
            if not source_url:
                source_url = url

    return {
        "usi_inv_id": usi_inv_id,
        "file_path": rel_path,
        "slug": raw.get("slug", f"{raw.get('developer_slug', '')}/{raw.get('investment_slug', '')}"),
        "developer_slug": raw.get("developer_slug"),
        "investment_slug": raw.get("investment_slug"),
        "name": raw.get("name"),
        "developer": raw.get("developer"),
        "address": raw.get("address") or loc.get("address"),
        "city": raw.get("city") or loc.get("city"),
        "district": raw.get("district") or loc.get("district"),
        "coords": raw.get("coords") or coords_from_loc,
        "source": source,
        "source_url": source_url,
        "source_links": source_links,
        "sources": sources,
        "status": raw.get("status", "Brak"),
        "segment": specs.get("segment") or raw.get("segment"),
        "delivery": specs.get("delivery_date") or raw.get("delivery"),
        "units": specs.get("units_count") or raw.get("units", 0),
        "ceiling_height_min": specs.get("ceiling_height_min"),
        "ceiling_height_max": specs.get("ceiling_height_max"),
        "specifications": specs,
        "price_avg": financials.get("price_avg") or raw.get("price_avg", 0),
        "price_min": financials.get("price_min"),
        "price_max": financials.get("price_max"),
        "price_m2_min": financials.get("price_m2_min"),
        "price_m2_max": financials.get("price_m2_max"),
        "rent_price_min": financials.get("rent_price_min"),
        "rent_price_max": financials.get("rent_price_max"),
        "photos": raw.get("photos", []),
        "images_count": len(raw.get("photos", []) or raw.get("image_paths", [])),
        "amenities": amenity_labels,
        "amenities_score": raw.get("amenities_score", 0),
        "usi_dev_id": usi_dev_id,
        "portal": raw.get("portal"),
        "portal_id": raw.get("portal_id"),
        "master_id": raw.get("master_id"),
        "members": raw.get("members", []),
        "ratings": raw.get("ratings", {}),
        "reviewed": raw.get("reviewed", False),
        "website": raw.get("website"),
        "last_updated_ts": raw.get("last_updated_ts"),
    }


class InvestmentIndex(InvestmentIndexStore):
    _instance = None
    _lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(InvestmentIndex, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance


    def __init__(self, data_dir: Path | str = None, public_usi_dir: Path | str = None):
        # _constructing: re-entrant call while this singleton is still being built (rebuild ->
        # DeveloperManager -> get_investment_index()). Return the half-built instance instead of recursing.
        if self._initialized or getattr(self, "_constructing", False):
            return
        self._constructing = True

        from python_worker.config import USI_DATA_DIR, PUBLIC_USI_DIR
        self.public_usi_dir = Path(public_usi_dir or PUBLIC_USI_DIR)

        try:
            super().__init__(Path(data_dir or USI_DATA_DIR), scan=self._scan_tree)
        finally:
            self._constructing = False
        self._initialized = True

    def _scan_tree(self) -> list:
        """Skanuje USImaster/ i USIdata/ i zwraca wpisy indeksu (czyta JSON bezpośrednio z dysku)."""
        from python_worker import config
        root = config.USI_ROOT
        master_dir = config.usi_master_dir()

        # Prebuild developer lookup map for fast O(1) resolution during indexing
        dev_id_map = {}
        try:
            import re
            from python_worker import developer_index as dev_idx
            dev_dir = config.USI_DEV_DIR
            devs = dev_idx.load(dev_dir)
            if devs is None:
                from python_worker.developer_manager import DeveloperManager
                devs = DeveloperManager(self.data_dir, dev_dir).list_developers(only_merged=False)
            for dev in devs:
                dev_id = dev.get("usi_dev_id")
                if not dev_id:
                    continue
                pm = dev.get("portal_mapping", {})
                for portal, p_data in pm.items():
                    if not p_data:
                        continue
                    
                    def clean_id(portal, pid):
                        if not pid:
                            return ""
                        cid = str(pid).strip()
                        if portal == "oto":
                            cid = re.sub(r"^ID", "", cid)
                        return cid

                    p_id = p_data.get("id") or p_data.get("agency_id")
                    if p_id:
                        dev_id_map[(portal, clean_id(portal, p_id))] = dev_id
                    for aid in p_data.get("agency_ids", []):
                        if aid:
                            dev_id_map[(portal, clean_id(portal, aid))] = dev_id
        except Exception as e:
            logger.error(f"Błąd budowania mapy deweloperów do indeksu: {e}", exc_info=True)

        entries = []
        master_member_ids: set = set()

        # 1. Mastery z USImaster/
        if master_dir.exists():
            for mf in master_dir.glob("inv_master_*.json"):
                try:
                    raw = json.loads(mf.read_text(encoding="utf-8"))
                    master_id = raw.get("master_id") or raw.get("usi_inv_id")
                    if not master_id or not master_id.startswith("IM-"):
                        continue
                    for m in raw.get("members", []):
                        uid = m.get("usi_inv_id") if isinstance(m, dict) else None
                        if uid:
                            master_member_ids.add(uid)
                    entry = _build_index_entry(raw, mf, root, dev_id_map)
                    if entry:
                        entries.append(entry)
                except Exception as e:
                    logger.error(f"Błąd indeksowania mastera {mf}: {e}")

        # 2. USIdata/
        for usi_file in self.data_dir.rglob("usi_*.json"):
            if "usi_dev_" in usi_file.name:
                continue
            try:
                raw = json.loads(usi_file.read_text(encoding="utf-8"))
                usi_inv_id = raw.get("usi_inv_id") or raw.get("usi_id")
                if not usi_inv_id:
                    continue
                entry = _build_index_entry(raw, usi_file, root, dev_id_map)
                if entry:
                    entries.append(entry)
            except Exception as e:
                logger.error(f"Błąd indeksowania {usi_file}: {e}", exc_info=True)
        return entries

    def invalidate_cache(self):
        """Resets the singleton instance and internal state. Used for testing isolation."""
        with self._lock:
            InvestmentIndex._instance = None
        self._initialized = False
        self._index = {}
        self._slug_map = {}
        self._portal_id_map = {}
        self._mtime = 0

# --- Global Singleton and Compatibility Layer ---

def get_investment_index() -> InvestmentIndex:
    return InvestmentIndex()

def invalidate_cache():
    get_investment_index().invalidate_cache()

def get_index(data_dir=None) -> List[Dict]:
    return get_investment_index().get_all()

def load(data_dir=None) -> List[Dict]:
    return get_index(data_dir)

def get_entry_by_id(inv_id: str) -> Optional[Dict]:
    return get_investment_index().get_by_id(inv_id)

def get_entry_by_slug(dev_slug: str, inv_slug: str) -> Optional[Dict]:
    return get_investment_index().get_by_slug(dev_slug, inv_slug)

def add_to_index(data_dir, usi_inv_id, dev_slug, inv_name, portal, portal_id):
    metadata = {
        "developer_slug": dev_slug,
        "name": inv_name,
        "portal": portal,
        "portal_id": portal_id
    }
    get_investment_index().add_or_update(usi_inv_id, metadata)
    return True

def rebuild(data_dir=None, public_usi_dir=None) -> int:
    return get_investment_index().rebuild()

def on_change(callback):
    get_investment_index().on_change(callback)

def upsert(data_dir, public_usi_dir, dev_slug=None, inv_slug=None, portal=None, inv_id=None):
    """
    Rejestruje lub aktualizuje pojedynczy rekord w indeksie RAM + dysk.
    Czyta JSON bezpośrednio z dysku.
    """
    from python_worker import config
    root = config.USI_ROOT
    idx = get_investment_index()

    # Szukaj pliku po ID w istniejącym indeksie
    existing = idx.get_by_id(inv_id)
    
    if inv_id and inv_id.startswith("IM-"):
        file_path = config.usi_master_dir() / f"inv_master_{inv_id}.json"
    elif existing and existing.get("file_path"):
        file_path = root / existing["file_path"]
    elif existing and existing.get("folder_path"):
        folder = root / existing["folder_path"]
        candidates = list(folder.glob("usi_*.json"))
        if candidates:
            file_path = sorted(candidates)[0]
        else:
            logger.error(f"Upsert failed: brak plików usi_*.json w folderze {folder} dla {inv_id}")
            return False
    elif dev_slug and inv_slug and portal and inv_id:
        file_path = Path(data_dir) / dev_slug / inv_slug / f"usi_{portal}_{inv_id}.json"
    else:
        logger.error(f"Upsert failed: brak danych do lokalizacji pliku dla {inv_id}")
        return False

    if not file_path.exists():
        logger.error(f"Upsert failed: plik nie istnieje: {file_path}")
        return False

    try:
        raw = json.loads(file_path.read_text(encoding="utf-8"))
        entry = _build_index_entry(raw, file_path, root)
        if entry:
            idx.add_or_update(inv_id, entry)
            return True
    except Exception as e:
        logger.error(f"Upsert I/O error dla {inv_id}: {e}")
    return False

def remove(data_dir, inv_id):
    idx = get_investment_index()
    with idx._index_lock:
        if inv_id in idx._index:
            entry = idx._index.pop(inv_id)
            ds = entry.get("developer_slug")
            is_ = entry.get("investment_slug")
            if ds and is_:
                idx._slug_map.pop(f"{ds}/{is_}", None)
            idx._save_to_disk()
            idx._notify_change()
            return True
    return False

def get_nearby_investments(inv_id, coords, limit=12, max_dist_km=5.0, cached_index=None):
    return get_investment_index().get_nearby_investments(inv_id, coords, limit, max_dist_km, cached_index)
