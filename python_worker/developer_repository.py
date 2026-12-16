import json
import logging
import re
import threading
from pathlib import Path
from python_worker.slug_utils import slugify
from usi_scrapers import api as scraper_api
from usi_store.developer_repository import DeveloperRepositoryStore

_counter_lock = threading.Lock()
logger = logging.getLogger(__name__)

class DeveloperRepository(DeveloperRepositoryStore):

    def __init__(self, data_dir: Path, dev_dir: Path = None):
        from python_worker import config as _config
        from python_worker.config import get_shared_tech_manager
        super().__init__(data_dir, dev_dir, counters_path=Path(_config.COUNTERS_PATH),
                         tech_manager=get_shared_tech_manager())

    def generate_usi_id(self, prefix: str) -> str:
        from python_worker.developer_indexer import DeveloperIndexer
        return DeveloperIndexer(self).generate_usi_id(prefix)

    def _upsert_index(self, dev_slug: str, usi_dev_id: str):
        from . import developer_index
        return developer_index.upsert(self.data_dir, self.dev_dir, dev_slug, usi_dev_id)

    # -------------------------------------------------------------------------
    # Identifiers scan (investment files)
    # -------------------------------------------------------------------------

    def save_raw_json(self, data: dict, portal_id: str, portal_prefix: str) -> Path:
        """Delegates raw investment JSON saving to the library manager."""
        if not self.tech_manager:
            raise RuntimeError("Strict immutability rule: raw files MUST be managed via TechnicalDataManager. Library not configured.")
        return scraper_api.save_raw(self.tech_manager.config, data, portal_prefix, portal_id=portal_id)

    def save_discovery_snapshot(self, system_id: str, items: list[dict]):
        """Saves discovery results to a JSON file in the developer's directory."""
        from python_worker.developer_manager import DeveloperManager
        dm = DeveloperManager(self.data_dir, self.dev_dir)
        dev = dm.get_developer_by_id(system_id)
        if dev and dev.get("directory"):
             dev_dir = dev["directory"]
             dev_slug = dev.get("developer_slug", system_id)
        else:
             # Fallback
             dev_slug = system_id
             dev_dir = self.dev_dir / dev_slug

        dev_dir.mkdir(parents=True, exist_ok=True)
        discovery_file = dev_dir / "discovery.json"

        data = {
            "system_id": system_id,
            "dev_slug": dev_slug,
            "checked_at": __import__("datetime").datetime.now().isoformat(),
            "items": items
        }
        with open(discovery_file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return discovery_file
    def save_dev_raw_json(self, data: dict, portal_prefix: str, portal_id: str) -> Path:
        """Delegates raw developer JSON saving to the library manager."""
        if not self.tech_manager:
            raise RuntimeError("Strict immutability rule: raw files MUST be managed via TechnicalDataManager. Library not configured.")
        return scraper_api.save_raw_developer(self.tech_manager.config, data, portal_prefix, portal_id=portal_id)

    def list_developers(self, only_merged: bool = False, identifiers: dict = None) -> list:
        """Returns top-level developer records; merged-source children excluded."""
        from . import developer_index
        indexed = developer_index.load(self.dev_dir)
        
        developers = []
        seen_ids: set[str] = set()

        def _should_include(dev: dict, child_ids_set: set[str] = None) -> bool:
            dev_id = dev.get("usi_dev_id", "")
            if dev_id in seen_ids:
                return False
            seen_ids.add(dev_id)

            # Determine if this dev is a child.
            # If using index, we rely on is_child set by _enrich_with_master,
            # or parent_id, or if we have child_ids_set from dev_master scanning.
            is_child = dev.get("parent_id") or dev.get("is_child", False)
            if not is_child and child_ids_set is not None:
                is_child = dev_id in child_ids_set

            if is_child:
                return False

            if only_merged:
                has_master = bool(dev.get("master_id") or dev.get("merged_from"))
                pm = dev.get("portal_mapping", {})
                has_mapping = any(pm.get(p) for p in ("rp", "oto", "to"))
                if not (has_master or has_mapping):
                    return False

            return True

        if indexed is not None:
            # Fast path: filter from in-memory index
            for dev in indexed:
                if _should_include(dev):
                    developers.append(dev)
            return developers

        # Fallback: disk scan
        # Build child IDs from all dev_master files — children are listed in merged_from[]
        child_ids: set[str] = set()
        for master_file in self.dev_dir.glob("*/dev_master_*.json"):
            try:
                master = json.loads(master_file.read_text(encoding="utf-8"))
                for m in master.get("merged_from", []):
                    if cid := m.get("usi_dev_id"):
                        child_ids.add(cid)
            except Exception as exc:
                logger.warning("Unreadable developer master file %s: %s", master_file, exc)

        def _add(dev: dict) -> None:
            dev = self._enrich_with_master(dev, identifiers)
            if _should_include(dev, child_ids):
                developers.append(dev)

        for json_file in self.dev_dir.glob("*/usi_dev_*.json"):
            try:
                with open(json_file, "r", encoding="utf-8") as f:
                    _add(json.load(f))
            except Exception as e:
                logger.warning(f"Error reading {json_file}: {e}")

        # Legacy flat files not yet migrated
        for json_file in self.dev_dir.glob("usi_dev_*.json"):
            try:
                with open(json_file, "r", encoding="utf-8") as f:
                    _add(json.load(f))
            except Exception as e:
                logger.warning(f"Error reading {json_file}: {e}")

        # Legacy format inside USIdata/
        for json_file in self.data_dir.glob("*/usi_dev_*.json"):
            if re.match(r"usi_dev_[A-Z]+-\d+_", json_file.name):
                continue
            try:
                with open(json_file, "r", encoding="utf-8") as f:
                    _add(json.load(f))
            except Exception as e:
                logger.warning(f"Error reading {json_file}: {e}")

        return developers

    def get_total_pending_count(self, identifiers: dict) -> int:
        """Returns sum of unregistered investments for all active developers."""
        from .services.discovery_service import DiscoveryService
        from . import developer_index
        
        # Pobieramy deweloperów z indeksu - to jest błyskawiczne (RAM)
        indexed = developer_index.load(self.dev_dir)
        if not indexed:
            return 0

        try:
            from python_worker.developer_manager import DeveloperManager
            dm = DeveloperManager(self.data_dir)
        except Exception:
            return 0

        total = 0
        seen_slugs = set()
        
        for dev in indexed:
            # Omijamy dzieci (merged_from)
            if dev.get("parent_id") or dev.get("is_child"):
                continue
                
            slug = dev.get("developer_slug")
            if not slug or slug in seen_slugs:
                continue
            seen_slugs.add(slug)
            
            # KRYTYCZNA OPTYMALIZACJA: Przekazujemy ścieżkę do DeveloperManager,
            # zamiast pozwalać mu wywoływać get_developer_by_id tysiące razy.
            # Próbujemy znaleźć katalog dewelopera (powinien być w USIdata/slug)
            dev_dir = self.data_dir / slug
            if dev_dir.is_dir():
                total += dm.get_unregistered_count_from_dir(dev_dir, identifiers)
                
        return total

    def _enrich_with_master(self, dev: dict, identifiers: dict = None) -> dict:
        """Add merged_from from Level 3, aggregate portal mappings, count investments & set mtime."""
        master_id = dev.get("master_id")
        if master_id:
            master = self._read_dev_master(master_id)
            if master and dev.get("usi_dev_id") == master.get("master_usi_dev_id"):
                dev["merged_from"] = master.get("merged_from", [])
                dev["suggestions"] = master.get("suggestions", [])
                dev["is_master"] = True
            else:
                dev.setdefault("merged_from", [])
                dev.setdefault("suggestions", [])
                dev["is_child"] = True
        else:
            dev.setdefault("merged_from", [])
            dev.setdefault("suggestions", [])

        # Process investment stats and aggregated portal_mapping
        base_id = dev.get("usi_dev_id")
        base_slug = dev.get("developer_slug", "")
        base_pm = dev.get("portal_mapping") or {}
        dev["original_portal_mapping"] = base_pm.copy()
        aggregated_pm = base_pm.copy()
        
        all_mtimes = []
        total_count = 0
        existing_inv_ids = set()
        investment_summary = []

        def _process_id(did: str):
            nonlocal total_count
            invs = self._inv_by_dev_id.get(did, [])
            for i in invs:
                ci_id = i.get("usi_inv_id")
                if ci_id and ci_id not in existing_inv_ids:
                    total_count += 1
                    existing_inv_ids.add(ci_id)
                elif not ci_id:
                    total_count += 1
                
                # Investment summary for index-based similarity matching
                investment_summary.append({
                    "slug": i.get("slug"),
                    "coordinates": i.get("coordinates") or i.get("coords")
                })

                # Dynamically infer portal from investment
                src = (i.get("source") or i.get("portal") or "").lower()
                if src in ("rp", "oto", "to"):
                    if not aggregated_pm.get(src):
                        aggregated_pm[src] = {"_inferred": True}
                
                ts = i.get("last_updated_ts")
                if ts:
                    all_mtimes.append(ts)

        if base_id:
            _process_id(base_id)

        # MANDAT ID-ONLY (Uzupełnienie): O(1) Lookup zamiast pętli O(I)
        # Służy to poprawieniu statystyk w widoku listy dla deweloperów z niepełnym backfillem ID.
        for portal in ("rp", "oto", "to"):
            pm_p = aggregated_pm.get(portal)
            if not pm_p: continue
            
            p_ids = []
            if portal == "rp" and pm_p.get("id"): p_ids.append(str(pm_p["id"]))
            elif portal == "oto":
                p_ids.extend([str(a) for a in (pm_p.get("agency_ids") or [pm_p.get("agency_id", "")]) if a])
                if pm_p.get("id"): p_ids.append(str(pm_p["id"]))
            elif portal == "to":
                val = pm_p.get("id") or pm_p.get("slug") or pm_p.get("agency_id")
                if val: p_ids.append(str(val))
                
            for p_id in p_ids:
                for i in self._inv_by_portal_id.get(portal, {}).get(p_id, []):
                    ci_id = i.get("usi_inv_id")
                    if ci_id and ci_id in existing_inv_ids: continue
                    # Add it
                    total_count += 1
                    if ci_id: existing_inv_ids.add(ci_id)
                    investment_summary.append({
                        "slug": i.get("slug"),
                        "coordinates": i.get("coordinates") or i.get("coords")
                    })
                    ts = i.get("last_updated_ts")
                    if ts: all_mtimes.append(ts)

        # Process merged members
        for member in dev.get("merged_from", []):
            mid = member.get("usi_dev_id")
            if mid:
                _process_id(mid)
                # Aggregate portal mappings from children
                child_record = self.get_developer_by_id(mid)
                if child_record:
                    child_pm = child_record.get("portal_mapping") or {}
                    for p in ("rp", "oto", "to"):
                        if not aggregated_pm.get(p) and child_pm.get(p):
                            aggregated_pm[p] = child_pm[p]
        
        dev["portal_mapping"] = aggregated_pm
        dev["investments_count"] = total_count
        dev["investments"] = investment_summary
        dev["last_updated"] = max(all_mtimes) if all_mtimes else None
        
        # 3. Crawler & Discovery stats
        dev["new_since_review"] = dev.get("new_since_review", 0)
        
        # 4. Maintenance Score (Przeniesione do DeveloperService)
        dev["maintenance_overdue_score"] = 0
        dev["unregistered_count"] = 0

        return dev

    @property
    def _inv_by_portal_id(self):
        if not hasattr(self, "_cached_inv_by_portal_id"):
            self._cached_inv_by_portal_id = {"rp": {}, "oto": {}, "to": {}}
            for inv in self._inv_index_data:
                src = inv.get("sources") or {}
                for p in ("rp", "oto", "to"):
                    if p not in src: continue
                    p_info = src[p]
                    # Map multiple possible ID keys to the same portal bucket
                    keys = ["id", "vendor_id", "agency_id", "developer_id"]
                    for k in keys:
                        val = p_info.get(k)
                        if val:
                            self._cached_inv_by_portal_id[p].setdefault(str(val), []).append(inv)
                    
                    # Handle agency_ids list for Otodom
                    if p == "oto" and "agency_ids" in p_info:
                        for aid in p_info["agency_ids"]:
                            if aid:
                                self._cached_inv_by_portal_id[p].setdefault(str(aid), []).append(inv)
        return self._cached_inv_by_portal_id



    @property
    def _inv_index_data(self):
        if not hasattr(self, "_cached_inv_index"):
            from python_worker.investment_index import load as load_inv_index
            self._cached_inv_index = load_inv_index(self.data_dir) or []
        return self._cached_inv_index

    @property
    def _inv_by_dev_id(self):
        """Groups all investments by their usi_dev_id (ID-only rule)."""
        if not hasattr(self, "_cached_inv_by_id"):
            self._cached_inv_by_id = {}
            for inv in self._inv_index_data:
                did = inv.get("usi_dev_id")
                if did:
                    self._cached_inv_by_id.setdefault(did, []).append(inv)
        return self._cached_inv_by_id
