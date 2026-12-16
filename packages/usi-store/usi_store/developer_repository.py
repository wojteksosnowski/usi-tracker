import json
import logging
from pathlib import Path
from datetime import datetime
from usi_store.io import write_json_atomically

logger = logging.getLogger(__name__)


class DeveloperRepositoryStore:
    """File-layout / persistence core of the developer repository (no app coupling).

    Hooks the app subclass must provide: `generate_usi_id(prefix)` and `_enrich_with_master(dev, identifiers=None)`.
    `_upsert_index` defaults to the engine index upsert; the app overrides it with its enriched variant.
    """

    def __init__(self, data_dir: Path, dev_dir: Path = None, counters_path: Path = None, tech_manager=None):
        self.data_dir = Path(data_dir) if isinstance(data_dir, str) else data_dir
        self.dev_dir = Path(dev_dir) if dev_dir else (self.data_dir.parent / "USIdev")
        self.dev_raw_dir = self.dev_dir / "raw"
        try:
            self.dev_dir.mkdir(parents=True, exist_ok=True)
            self.dev_raw_dir.mkdir(parents=True, exist_ok=True)
        except (PermissionError, OSError) as e:
            logger.warning(f"Note: Could not verify/create directories {self.dev_dir} or {self.dev_raw_dir} due to OS permissions. Proceeding anyway. Error: {e}")
        self.counters_path = Path(counters_path) if counters_path is not None else None
        self.tech_manager = tech_manager

    def generate_usi_id(self, prefix: str) -> str:
        raise NotImplementedError("generate_usi_id is provided by the app subclass")

    def _enrich_with_master(self, dev: dict, identifiers: dict = None) -> dict:
        raise NotImplementedError("_enrich_with_master is provided by the app subclass")

    def _upsert_index(self, dev_slug: str, usi_dev_id: str):
        from usi_store import developer_index
        return developer_index.upsert(self.data_dir, self.dev_dir, dev_slug, usi_dev_id,
                                      get_developer=self.get_developer_by_id)

    def _dev_file_path(self, dev_slug: str, usi_dev_id: str = None) -> Path | None:
        """New-format path: USIdev/{slug}/usi_dev_{usi_dev_id}_{slug}.json
        Returns None if no existing file found via glob (when usi_dev_id not given)."""
        subdir = self.dev_dir / dev_slug
        if usi_dev_id:
            return subdir / f"usi_dev_{usi_dev_id}_{dev_slug}.json"
        if subdir.exists():
            candidates = sorted(subdir.glob(f"usi_dev_*_{dev_slug}.json"))
            if candidates:
                return candidates[0]
        return None

    def _dev_file_path_old_canonical(self, dev_slug: str) -> Path:
        """Pre-ID canonical path: USIdev/{slug}/usi_dev_{slug}.json"""
        return self.dev_dir / dev_slug / f"usi_dev_{dev_slug}.json"

    def _dev_file_path_legacy(self, dev_slug: str) -> Path:
        """Flat legacy path: USIdev/usi_dev_{dev_slug}.json"""
        return self.dev_dir / f"usi_dev_{dev_slug}.json"

    def _dev_master_path(self, master_id: str, master_slug: str) -> Path:
        return self.dev_dir / master_slug / f"dev_master_{master_id}.json"

    # -------------------------------------------------------------------------
    # Level 3 (dev_master) helpers
    # -------------------------------------------------------------------------

    def _read_dev_master(self, master_id: str) -> dict | None:
        from usi_store import developer_index
        master_idx = developer_index.load_master_index(self.dev_dir)
        
        target_path = None
        if master_idx and master_id in master_idx:
            folder = master_idx[master_id].get("path")
            if folder:
                target_path = self._dev_master_path(master_id, folder)
                
        if not target_path or not target_path.exists():
            # Fallback global glob
            for p in self.dev_dir.glob(f"*/dev_master_{master_id}.json"):
                target_path = p
                break
                
        if not target_path or not target_path.exists():
            return None
            
        try:
            return json.loads(target_path.read_text(encoding="utf-8"))
        except Exception as e:
            logger.warning(f"Could not read dev_master {target_path}: {e}")
            return None

    def _save_dev_master(self, master: dict, master_slug: str) -> None:
        path = self._dev_master_path(master["dev_master_id"], master_slug)
        write_json_atomically(path, master, strict=True)
        
        from usi_store import developer_index
        developer_index.upsert_master(self.dev_dir, master, master_slug)

    def _get_or_create_dev_master(self, master_slug: str, master_dev: dict) -> dict:
        """Reads existing dev_master or creates a new one; sets master_id on master_dev in-place."""
        master_id = master_dev.get("master_id")
        if master_id:
            existing = self._read_dev_master(master_id)
            if existing:
                return existing
        dm_id = self.generate_usi_id("DM")
        master = {
            "dev_master_id": dm_id,
            "master_usi_dev_id": master_dev.get("usi_dev_id"),
            "master_slug": master_slug,
            "merged_from": [],
            "dismissed": [],
        }
        master_dev["master_id"] = dm_id
        return master

    # -------------------------------------------------------------------------
    # Log helpers
    # -------------------------------------------------------------------------

    def append_dev_log(self, dev_slug: str, event: dict) -> None:
        """Appends one JSONL event to dev_log_{slug}.txt."""
        log_path = self.dev_dir / dev_slug / f"dev_log_{dev_slug}.txt"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"at": datetime.now().isoformat(), **event}
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def _append_event(self, dev: dict, event: dict):
        """Deprecated shim — logs to dev_log_*.txt instead of dev['events']."""
        dev_slug = dev.get("developer_slug")
        if dev_slug:
            self.append_dev_log(dev_slug, event)

    # -------------------------------------------------------------------------
    # Core CRUD — Level 2 files
    # -------------------------------------------------------------------------

    def create_developer_file(self, developer_data: dict) -> Path:
        """
        Creates or updates usi_dev_{usi_dev_id}_{slug}.json in USIdev/{slug}/.
        Strips events[] and merged_from[] — those belong in Level 3 / log files.
        Auto-removes the pre-ID old-format file if present.
        """
        dev_slug = developer_data.get("developer_slug")
        if not dev_slug:
            raise ValueError("developer_slug is required")

        subdir = self.dev_dir / dev_slug
        subdir.mkdir(parents=True, exist_ok=True)

        # Load existing data for audit/id preservation.
        # MANDATE: Search strictly by original portal ID.
        existing_data = {}
        incoming_pm = developer_data.get("portal_mapping") or {}
        
        # Identification key: take first non-empty portal and its technical ID
        incoming_portal = next((p for p in ("rp", "oto", "to") if incoming_pm.get(p)), None)

        if incoming_portal:
            target_id = (incoming_pm[incoming_portal].get("id") 
                         if incoming_portal == "rp" 
                         else incoming_pm[incoming_portal].get("agency_id"))
            
            # Scan directory for a file containing the EXACT same original portal ID
            for f in sorted(subdir.glob(f"usi_dev_*_{dev_slug}.json")):
                try:
                    d = json.loads(f.read_text(encoding="utf-8"))
                    curr_pm = d.get("portal_mapping", {}).get(incoming_portal, {})
                    curr_id = curr_pm.get("id") if incoming_portal == "rp" else curr_pm.get("agency_id")
                    
                    if str(curr_id) == str(target_id) and target_id:
                        existing_data = d
                        break
                except Exception as e:
                    logger.warning(f"Error verifying portal ID in {f}: {e}")
        else:
            # Fallback for records without portal mapping (e.g. manual merges)
            for candidate in [
                self._dev_file_path(dev_slug),
                self._dev_file_path_old_canonical(dev_slug),
                self._dev_file_path_legacy(dev_slug),
            ]:
                if candidate and candidate.exists():
                    try:
                        existing_data = json.loads(candidate.read_text(encoding="utf-8"))
                        break
                    except Exception as e:
                        logger.warning(f"Could not read existing dev file {candidate}: {e}")

        # Ensure portal_mapping exists
        if "portal_mapping" not in developer_data:
            developer_data["portal_mapping"] = existing_data.get("portal_mapping", {
                "rp": None, "oto": None, "to": None
            })

        # Preserve audit timestamps
        developer_data["audit"] = existing_data.get("audit", {
            "created_at": datetime.now().isoformat()
        })
        developer_data["audit"]["updated_at"] = datetime.now().isoformat()

        # Ensure usi_dev_id
        if not developer_data.get("usi_dev_id"):
            if existing_data.get("usi_dev_id"):
                developer_data["usi_dev_id"] = existing_data["usi_dev_id"]
            else:
                developer_data["usi_dev_id"] = self.generate_usi_id("DEV")

        # Ensure master_id is preserved
        if "master_id" not in developer_data and existing_data.get("master_id"):
            developer_data["master_id"] = existing_data["master_id"]

        # --- MIGRACJA: Spłaszczanie danych z 'crawler' (Level 2) ---
        # Przenosimy dane z zagnieżdżonego słownika do korzenia rekordu.
        crawler = developer_data.get("crawler") or existing_data.get("crawler")
        if isinstance(crawler, dict):
            if "last_maintenance" in crawler and "last_maintenance" not in developer_data:
                developer_data["last_maintenance"] = crawler["last_maintenance"]
            if "new_since_review" in crawler and "new_since_review" not in developer_data:
                developer_data["new_since_review"] = crawler["new_since_review"]
            if "maintenance_success" in crawler and "maintenance_success" not in developer_data:
                developer_data["maintenance_success"] = crawler["maintenance_success"]
        
        # Usuwamy sekcję crawler — jest już niekompatybilna z nowym modelem pasywnym
        developer_data.pop("crawler", None)

        # Strip Level 3 fields — they live in dev_master_*.json
        # NOTE: parent_id (hierarchy) is preserved in Level 2 as per schema.
        developer_data.pop("events", None)
        developer_data.pop("merged_from", None)
        developer_data.pop("is_master", None)
        developer_data.pop("is_child", None)
        developer_data.pop("original_portal_mapping", None)
        developer_data.pop("investments_count", None)
        developer_data.pop("resources", None)
        developer_data.pop("suggestions", None)

        usi_dev_id = developer_data["usi_dev_id"]
        
        # New naming convention: usi_dev_{portal}_{portal_id}.json
        portal = incoming_portal or "unknown"
        portal_id = "unknown"
        if incoming_portal:
            p_data = incoming_pm[incoming_portal]
            portal_id = p_data.get("id") or p_data.get("agency_id") or "unknown"
        
        file_path = subdir / f"usi_dev_{portal}_{portal_id}.json"
        write_json_atomically(file_path, developer_data, strict=True)

        # Clean up any files with the same USI ID but different portal/portal_id in the same directory
        # (Since we just saved the authoritative record for this portal)
        for old_id_file in subdir.glob(f"usi_dev_{usi_dev_id}_*.json"):
            try:
                old_id_file.unlink()
                logger.info(f"Removed old-format file with ID: {old_id_file}")
            except Exception: pass

        logger.info(f"Saved developer file: {file_path}")
        
        # Update index
        from usi_store import developer_index
        self._upsert_index(dev_slug, usi_dev_id)

        return file_path

    def _find_anchor_by_id(self, usi_dev_id: str) -> Path | None:
        """Locates the developer anchor file by USI-DEV-ID.
        With the new naming convention (usi_dev_{portal}_{portal_id}.json),
        this requires an index lookup or a scan since ID is no longer in the filename.
        """
        if not usi_dev_id:
            return None

        # 1. Try RAM index first (Fastest)
        try:
            from usi_store import developer_index
            idx = developer_index.load(self.dev_dir)
            if idx:
                entry = next((e for e in idx if e.get("usi_dev_id") == usi_dev_id), None)
                if entry and entry.get("developer_slug"):
                    subdir = self.dev_dir / entry["developer_slug"]
                    if subdir.exists():
                        for f in subdir.glob("usi_dev_*.json"):
                            try:
                                d = json.loads(f.read_text(encoding="utf-8"))
                                if d.get("usi_dev_id") == usi_dev_id:
                                    return f
                            except Exception: continue
        except Exception: pass

        # 2. Fallback: Full Scan (Slow path - O(N))
        # This is the last resort if index is missing or stale.
        for f in self.dev_dir.glob("*/usi_dev_*.json"):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                if d.get("usi_dev_id") == usi_dev_id:
                    return f
            except Exception: continue

        return None

    def get_developer(self, usi_dev_id: str, identifiers: dict = None) -> dict | None:
        """Loads developer data. Returns merged view: Level 2 + merged_from from Level 3.
        MANDATE: ID-ONLY. Only accepts USI IDs (DEV-...)."""
        if not usi_dev_id or not str(usi_dev_id).startswith("DEV-"):
            return None
            
        # Try O(1) index lookup first
        from usi_store import developer_index
        index = developer_index.load(self.dev_dir)
        if index:
            entry = next((e for e in index if e.get("usi_dev_id") == usi_dev_id), None)
            if entry:
                return self._enrich_with_master(entry, identifiers)

        # Fallback to direct disk lookup by ID
        return self.get_developer_by_id(usi_dev_id)

    def get_developer_by_id(self, usi_dev_id: str) -> dict | None:
        """Find developer by usi_dev_id. Fast path uses ID embedded in new filename."""
        anchor = self._find_anchor_by_id(usi_dev_id)
        if not anchor:
            return None
            
        try:
            dev = json.loads(anchor.read_text(encoding="utf-8"))
            resources = self.get_developer_resources(usi_dev_id)
            if resources:
                files_dict = {}
                for k, v in resources.get("files", {}).items():
                    if v is None: continue
                    if isinstance(v, list):
                        files_dict[k] = [str(p) for p in v]
                    else:
                        files_dict[k] = str(v)
                dev["resources"] = {
                    "base_dir": str(resources["base_dir"]),
                    "files": files_dict
                }
            return self._enrich_with_master(dev)
        except Exception as exc:
            logger.warning("Failed to enrich developer %s with master data: %s", dev.get("usi_dev_id"), exc)
            return None

    def get_developer_resources(self, usi_dev_id: str) -> dict | None:
        """
        Universal ID-to-File mapping for developers.
        Returns a map of all physical files associated with a USI Developer ID.
        
        ARCHITECTURAL MANDATE: ID-ONLY PRIORITY.
        This method is the authoritative way to locate developer resources (Level 2 & 3).
        Always resolve physical paths via this resolver using USI-DEV-ID.
        """
        from usi_store import developer_index
        index = developer_index.load(self.dev_dir)
        
        entry = None
        if index:
            entry = next((e for e in index if e.get("usi_dev_id") == usi_dev_id), None)
        
        if not entry:
            # Fallback direct lookup
            anchor = self._find_anchor_by_id(usi_dev_id)
            if not anchor:
                return None
            try:
                entry = json.loads(anchor.read_text(encoding="utf-8"))
            except Exception as exc:
                logger.warning("Unreadable developer anchor %s: %s", anchor, exc)
                return None

        dev_slug = entry.get("developer_slug")
        if not dev_slug:
            return None

        subdir = self.dev_dir / dev_slug
        
        # Determine anchor file precisely
        anchor_file = subdir / f"usi_dev_{usi_dev_id}_{dev_slug}.json"
        if not anchor_file.exists():
            # Search for any file with this ID in this folder
            matches = list(subdir.glob(f"usi_dev_{usi_dev_id}_*.json"))
            if matches:
                anchor_file = matches[0]
            else:
                anchor_file = self._find_anchor_by_id(usi_dev_id)

        # Determine master file
        master_file = None
        master_id = entry.get("master_id")
        if master_id:
            master_file = self._dev_master_path(master_id, dev_slug)
            if not master_file.exists():
                # Fallback glob
                for p in self.dev_dir.glob(f"*/dev_master_{master_id}.json"):
                    master_file = p
                    break

        # Log file
        log_file = subdir / f"dev_log_{dev_slug}.txt"

        return {
            "id": usi_dev_id,
            "type": "developer",
            "base_dir": subdir,
            "files": {
                "anchor": anchor_file if anchor_file and anchor_file.exists() else None,
                "master": master_file if master_file and master_file.exists() else None,
                "logs": [log_file] if log_file.exists() else []
            },
            "metadata": {
                "slug": dev_slug,
                "master_id": master_id,
                "name": entry.get("name")
            }
        }

    # -------------------------------------------------------------------------
    # Merge / Unmerge
    # -------------------------------------------------------------------------

    def log_event(self, usi_dev_id: str, event: dict) -> bool:
        """Append a generic event to the developer's log file."""
        anchor = self._find_anchor_by_id(usi_dev_id)
        if not anchor:
            return False
        
        # Get slug from anchor parent directory
        dev_slug = anchor.parent.name
        self.append_dev_log(dev_slug, event)
        return True
