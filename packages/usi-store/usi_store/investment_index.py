import json
import logging
import os
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

logger = logging.getLogger(__name__)

LAT_BOUND_THRESHOLD = 0.06
LON_BOUND_THRESHOLD = 0.1


class InvestmentIndexStore:
    """Storage/engine of the investment index (_index.json + in-RAM maps). Not a singleton.

    `scan` is an optional callable returning an iterable of entry dicts; rebuild() uses it to
    (re)populate the index. With scan=None a rebuild yields no entries.
    """

    def __init__(self, data_dir, scan: Optional[Callable[[], Iterable[dict]]] = None):
        self.data_dir = Path(data_dir)
        self.index_path = self.data_dir / "_index.json"
        self._scan = scan

        self._index = {}  # dict keyed by usi_inv_id
        self._slug_map = {}  # dict keyed by dev_slug/inv_slug
        self._portal_id_map = {}  # dict keyed by (portal, portal_id)

        self._index_lock = threading.Lock()
        self._rebuild_lock = threading.Lock()
        self._is_rebuilding = False
        self._defer_depth = 0
        self._dirty = False
        self._on_change_callbacks = []
        self._mtime = 0

        self.load_or_rebuild()

    def get_near_coordinates(
        self, 
        lat: float, 
        lon: float, 
        max_dist_km: float = 8.0, 
        limit: int = 24
    ) -> List[Dict[str, Any]]:
        """
        Wyszukuje inwestycje w pobliżu wskazanych współrzędnych geograficznych.
        Wykorzystuje dynamiczny Bounding Box i operacje w pamięci podręcznej RAM.
        """
        from usi_store.geo import distance_km
        import math

        all_invs = self.get_all()
        nearby = []

        # 1 stopień szerokości geograficznej to w przybliżeniu 111 km
        delta_lat = max_dist_km / 111.0
        
        # Długość stopnia długości geograficznej kurczy się wraz ze zbliżaniem do biegunów
        cos_lat = math.cos(math.radians(lat))
        if cos_lat > 0.01:
            delta_lon = max_dist_km / (111.0 * cos_lat)
        else:
            delta_lon = max_dist_km / 111.0

        for inv in all_invs:
            coords = inv.get("coords")
            if not coords or len(coords) < 2 or coords[0] is None or coords[1] is None:
                continue

            lat2, lon2 = coords[0], coords[1]

            # KROK 1: Błyskawiczne odrzucenie obiektów poza Bounding Boxem (O(1) na obiekt)
            if abs(lat2 - lat) > delta_lat or abs(lon2 - lon) > delta_lon:
                continue

            master_id = inv.get("master_id")
            
            # Jeśli to element grupy, podmień status i oceny na te z mastera (single source of truth)
            inv_status = inv.get("status")
            inv_ratings = inv.get("ratings", {})
            if master_id and str(master_id).startswith("IM-"):
                master_inv = self.get_by_id(master_id)
                if master_inv:
                    inv_status = master_inv.get("status", inv_status)
                    inv_ratings = master_inv.get("ratings", inv_ratings)

            dist = distance_km(lat, lon, lat2, lon2)
            if dist <= max_dist_km:
                inv_copy = inv.copy()
                inv_copy["distance"] = round(dist, 2)
                inv_copy["status"] = inv_status
                inv_copy["ratings"] = inv_ratings
                nearby.append(inv_copy)

        # Sortowanie według dystansu i nałożenie limitu
        nearby.sort(key=lambda x: x["distance"])
        return nearby[:limit]

    def get_nearby_investments(
        self, 
        inv_id: str, 
        coords: List[float], 
        limit: int = 12, 
        max_dist_km: float = 5.0,
        cached_index: Optional[List[Dict[str, Any]]] = None
    ) -> List[Dict[str, Any]]:
        """Calculates nearby investments using the global index with a bounding box optimization."""
        from usi_store.geo import distance_km
        
        if not coords or not coords[0]: 
            return []

        lat1, lon1 = coords
        all_invs = cached_index if cached_index is not None else self.get_all()
        nearby = []

        for other in all_invs:
            if other.get("usi_inv_id") == inv_id: 
                continue
            
            other_coords = other.get("coords")
            if not other_coords or not other_coords[0]: 
                continue

            lat2, lon2 = other_coords
            if abs(lat2 - lat1) > LAT_BOUND_THRESHOLD or abs(lon2 - lon1) > LON_BOUND_THRESHOLD: 
                continue

            dist = distance_km(lat1, lon1, lat2, lon2)
            if dist <= max_dist_km:
                nearby.append({
                    "usi_inv_id": other.get("usi_inv_id"),
                    "distance": round(dist, 2),
                    "name": other.get("name"),
                    "developer": other.get("developer"),
                    "slug": other.get("slug"),
                    "source": other.get("source"),
                    "ratings": other.get("ratings", {})
                })

        nearby.sort(key=lambda x: x["distance"])
        return nearby[:limit]

    def on_change(self, callback):
        """Register a callback to be called whenever the index is updated or rebuilt."""
        self._on_change_callbacks.append(callback)

    def _notify_change(self):
        """Triggers all registered change callbacks."""
        for cb in self._on_change_callbacks:
            try:
                cb()
            except Exception as e:
                logger.error(f"Error in investment_index change callback: {e}")

    def load_or_rebuild(self) -> None:
        """Loads index from JSON file. If file doesn't exist, builds it once."""
        if self.index_path.exists():
            self._load_from_disk()
        else:
            self.rebuild()

    def _load_from_disk(self):
        with self._index_lock:
            try:
                mtime = self.index_path.stat().st_mtime
                if self._mtime >= mtime:
                    return
                
                data = json.loads(self.index_path.read_text(encoding="utf-8"))
                entries = data.get("entries", [])
                
                new_index = {}
                new_slug_map = {}
                new_portal_id_map = {}
                for e in entries:
                    inv_id = e.get("usi_inv_id")
                    if inv_id:
                        new_index[inv_id] = e
                        dev_slug = e.get("developer_slug")
                        inv_slug = e.get("investment_slug")
                        if dev_slug and inv_slug:
                            new_slug_map[f"{dev_slug}/{inv_slug}"] = e
                        sources = e.get("sources", {})
                        if isinstance(sources, dict):
                            for p_key, p_data in sources.items():
                                if isinstance(p_data, dict):
                                    p_id = p_data.get("id")
                                    if p_id:
                                        new_portal_id_map[(p_key, str(p_id))] = e
                            
                self._index = new_index
                self._slug_map = new_slug_map
                self._portal_id_map = new_portal_id_map
                self._mtime = mtime
                logger.info(f"Loaded investment index: {len(self._index)} entries")
            except Exception as e:
                logger.warning(f"Could not read investment index: {e}")


    def rebuild(self) -> int:
        """
        Buduje indeks z wpisów zwróconych przez scan() i zapisuje go na dysk.
        """
        with self._rebuild_lock:
            if self._is_rebuilding:
                return 0
            self._is_rebuilding = True

        try:
            logger.info(f"Initial index build: Scanning {self.data_dir} via rglob...")
            start_t = datetime.now()

            entries = list(self._scan()) if self._scan is not None else []

            new_index = {e["usi_inv_id"]: e for e in entries if e.get("usi_inv_id")}
            new_slug_map = {
                f"{e['developer_slug']}/{e['investment_slug']}": e
                for e in entries
                if e.get("developer_slug") and e.get("investment_slug")
            }
            new_portal_id_map = {}
            for e in entries:
                sources = e.get("sources", {})
                if isinstance(sources, dict):
                    for p_key, p_data in sources.items():
                        if isinstance(p_data, dict):
                            p_id = p_data.get("id")
                            if p_id:
                                new_portal_id_map[(p_key, str(p_id))] = e

            with self._index_lock:
                self._index = new_index
                self._slug_map = new_slug_map
                self._portal_id_map = new_portal_id_map
                self._save_to_disk()

            duration = (datetime.now() - start_t).total_seconds()
            logger.info(f"Index rebuilt: {len(entries)} entries in {duration:.2f}s (masters: {sum(1 for e in entries if str(e.get('usi_inv_id','')).startswith('IM-'))})")
            self._notify_change()
            return len(entries)
        finally:
            self._is_rebuilding = False

    def add_or_update(self, usi_id: str, metadata: dict) -> None:
        """
        INCREMENTAL UPDATE O(1) in memory.
        Rekordy z master_id (members grup) są USUWANE z indeksu —
        indeks zawiera tylko samodzielne inwestycje i mastery (IM-XXXX).
        """
        self._load_from_disk()

        with self._index_lock:
            entry = metadata.copy()
            entry["usi_inv_id"] = usi_id
            if not entry.get("investment_slug"):
                entry["investment_slug"] = usi_id
            if not entry.get("folder_path"):
                if usi_id.startswith("IM-"):
                    entry["folder_path"] = "Public/USImaster"
                else:
                    dev_slug = entry.get("developer_slug") or "unknown"
                    inv_slug = entry.get("investment_slug") or usi_id
                    entry["folder_path"] = f"Public/USIdata/{dev_slug}/{inv_slug}"
            entry["updated_at"] = datetime.now().isoformat()
            self._index[usi_id] = entry
            ds = entry.get("developer_slug")
            is_ = entry.get("investment_slug")
            if ds and is_:
                self._slug_map[f"{ds}/{is_}"] = entry
            self._save_to_disk()

        self._notify_change()

    @contextmanager
    def deferred_saves(self):
        """Odracza zapisy _index.json do wyjścia z bloku (jeden zapis zamiast O(N) przy pętli upsertów)."""
        with self._index_lock:
            self._defer_depth += 1
        try:
            yield self
        finally:
            with self._index_lock:
                self._defer_depth -= 1
                flush = self._defer_depth == 0 and self._dirty
                if flush:
                    self._dirty = False
                    self._save_to_disk(force=True)

    def _save_to_disk(self, force: bool = False):
        """Atomic write to _index.json."""
        if self._defer_depth > 0 and not force:
            self._dirty = True
            return
        entries_list = list(self._index.values())
        data = {
            "built_at": datetime.now().isoformat(),
            "count": len(self._index),
            "entries": entries_list,
            # entries_map = szybki O(1) lookup używany przez db.load_investment()
            "entries_map": {e["usi_inv_id"]: e for e in entries_list if e.get("usi_inv_id")},
            "updated_at": datetime.now().isoformat()
        }
        tmp_path = self.index_path.with_suffix(".tmp")
        try:
            tmp_path.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding="utf-8")
            os.replace(tmp_path, self.index_path)
            self._mtime = self.index_path.stat().st_mtime
        except Exception as e:
            if tmp_path.exists(): tmp_path.unlink()
            logger.error(f"Failed to persist index to disk: {e}")

    def get_all(self) -> List[Dict]:
        """Zwraca wszystkie indeksowane inwestycje — mastery zamiast ich memberów."""
        self._load_from_disk()
        return [
            v for v in self._index.values() 
            if not (v.get("master_id") and not str(v.get("usi_inv_id", "")).startswith("IM-"))
        ]

    def get_members(self, master_id: str) -> List[Dict]:
        """Zwraca wszystkie rekordy cząstkowe, które należą do wskazanej grupy master_id."""
        self._load_from_disk()
        return [
            v for v in self._index.values()
            if v.get("master_id") == master_id and not str(v.get("usi_inv_id", "")).startswith("IM-")
        ]

    def get_by_id(self, inv_id: str) -> Optional[Dict]:
        self._load_from_disk()
        res = self._index.get(inv_id)
        if res:
            return res
        if inv_id and "_" in inv_id:
            parts = inv_id.split("_", 1)
            if len(parts) == 2 and parts[0] in ("rp", "oto", "to"):
                return self._portal_id_map.get((parts[0], parts[1]))
        return None

    def get_by_slug(self, dev_slug: str, inv_slug: str) -> Optional[Dict]:
        self._load_from_disk()
        return self._slug_map.get(f"{dev_slug}/{inv_slug}")
