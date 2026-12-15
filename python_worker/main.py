import argparse
import sys
import os
import logging
import json
import re
import time
from pathlib import Path
from datetime import datetime
from logging.handlers import QueueHandler, QueueListener
import queue
import atexit

from .config import USI_DATA_DIR, USI_DEV_DIR, PUBLIC_USI_DIR, get_shared_config
from .adapters.merger import Merger
from usi_scrapers.fetcher import Fetcher
from usi_scrapers import api as scraper_api
from .logger_utils import log_to_processing_log
from .developer_manager import DeveloperManager
from .services.investment_service import InvestmentService

# Natychmiastowy zapis logów (krytyczne za pipem w start-ui.sh) włącza _setup_logging(), wołane z main().


class _Unbuffered:
    """Wymusza flush() po każdym write() na stdout/stderr."""
    __slots__ = ("_stream",)

    def __init__(self, stream):
        self._stream = stream

    def write(self, data):
        self._stream.write(data)
        self._stream.flush()

    def writelines(self, lines):
        self._stream.writelines(lines)
        self._stream.flush()

    def __getattr__(self, attr):
        return getattr(self._stream, attr)


import time
import subprocess

def _get_git_commit():
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=Path(__file__).parent.parent, stderr=subprocess.DEVNULL).decode("utf-8").strip()
    except Exception:
        return "unknown"


_logging_ready = False


def _setup_logging():
    """Configure unbuffered stdio and queued file logging. Idempotent; called by main(), never at import."""
    global _logging_ready
    if _logging_ready:
        return
    _logging_ready = True
    os.environ["PYTHONUNBUFFERED"] = "1"
    sys.stdout = _Unbuffered(sys.stdout)
    sys.stderr = _Unbuffered(sys.stderr)

    _git_commit = _get_git_commit()
    _session_id = int(time.time())

    # Set up logging for the whole application
    _LOG_DIR = Path(__file__).parent.parent / "logs"
    _LOG_DIR.mkdir(exist_ok=True)
    _LOG_FILE = _LOG_DIR / f"worker_{_session_id}.log"
    _formatter = logging.Formatter(f'%(asctime)s - [commit:{_git_commit}] - %(name)s - %(levelname)s - %(message)s')

    _root = logging.getLogger()
    _root.setLevel(logging.INFO)

    # Czysty, standardowy FileHandler z buforowaniem (wątek tła zajmie się flushowaniem)
    _file_handler = logging.FileHandler(_LOG_FILE, encoding="utf-8")
    _file_handler.setFormatter(_formatter)

    _stream_handler = logging.StreamHandler()
    _stream_handler.setFormatter(_formatter)

    # Implementacja asynchronicznej kolejki logów
    _log_queue = queue.Queue(-1)
    _queue_handler = QueueHandler(_log_queue)
    _root.addHandler(_queue_handler)

    # Listener przetwarza logi w osobnym wątku, nie blokując głównej pętli CPU
    _listener = QueueListener(_log_queue, _stream_handler, _file_handler, respect_handler_level=True)
    _listener.start()

    # Rejestracja zatrzymania listenere przy wyjściu z aplikacji
    atexit.register(_listener.stop)


logger = logging.getLogger("USIWorker")


# Global config and fetcher for library operations
lib_config = None
lib_fetcher = None

def get_lib_fetcher():
    global lib_config, lib_fetcher
    if lib_fetcher is None:
        lib_config = get_shared_config()
        if lib_config:
            lib_fetcher = Fetcher(lib_config)
    return lib_fetcher

def update_developer_profile(dev_slug: str):
    """
    Fetches and saves raw developer profile JSONs from all configured portals.
    """
    from .services.developer_service import DeveloperService
    svc = DeveloperService(USI_DATA_DIR, USI_DEV_DIR)
    svc.update_developer_profile(dev_slug)
def backfill_usi_ids():
    """
    Scans all developers and investments, assigning missing usi_dev_id and usi_inv_id.
    Strictly follows the ID-only rule, utilizing official repositories and resolvers.
    """
    from python_worker.developer_manager import DeveloperManager
    from python_worker.config import get_shared_repository
    
    dm = DeveloperManager(USI_DATA_DIR, USI_DEV_DIR)
    repo = get_shared_repository()
    
    logger.info("Backfilling developer IDs...")
    dev_count = 0
    id_map = {
        "rp": {},  # vendor_id -> usi_dev_id
        "oto": {}, # agency_id -> usi_dev_id
        "to": {}   # developer_id -> usi_dev_id
    }
    
    devs = dm.list_developers()
    for dev in devs:
        dev_id = dev.get("usi_dev_id")
        updated = False
        if not dev_id:
            dev_id = dm.generate_usi_id("DEV")
            dev["usi_dev_id"] = dev_id
            updated = True
        
        pm = dev.get("portal_mapping", {})
        
        rp_p = pm.get("rp") or {}
        if rp_p.get("id"): id_map["rp"][str(rp_p["id"])] = dev_id
        
        oto_p = pm.get("oto") or {}
        agency_ids = oto_p.get("agency_ids") or ([oto_p.get("agency_id")] if oto_p.get("agency_id") else [])
        for aid in agency_ids:
            if aid: id_map["oto"][str(aid)] = dev_id
            
        to_p = pm.get("to") or {}
        if to_p.get("id"): id_map["to"][str(to_p["id"])] = dev_id

        if updated:
            dm.repo.create_developer_file(dev)
            dev_count += 1
            
    logger.info(f"Updated {dev_count} developer records with new USI IDs.")

    logger.info("Backfilling investment IDs...")
    inv_count = 0
    
    all_inv_ids = repo.get_all_system_ids()
    for inv_id in all_inv_ids:
        try:
            data = repo.get_investment_json(inv_id)
            if not data: continue
            
            updated = False
            sources = data.get("sources", {})
            matched_dev_id = None
            
            if "rp" in sources:
                vendor_id = sources["rp"].get("vendor_id")
                if vendor_id and str(vendor_id) in id_map["rp"]:
                    matched_dev_id = id_map["rp"][str(vendor_id)]
            
            if not matched_dev_id and "oto" in sources:
                agency_id = sources["oto"].get("agency_id")
                if agency_id and str(agency_id) in id_map["oto"]:
                    matched_dev_id = id_map["oto"][str(agency_id)]
                    
            if not matched_dev_id and "to" in sources:
                dev_to_id = sources["to"].get("developer_id")
                if dev_to_id and str(dev_to_id) in id_map["to"]:
                    matched_dev_id = id_map["to"][str(dev_to_id)]
            
            if matched_dev_id and data.get("usi_dev_id") != matched_dev_id:
                data["usi_dev_id"] = matched_dev_id
                updated = True
            
            if "usi_inv_id" not in data:
                data["usi_inv_id"] = dm.generate_usi_id("INV")
                updated = True
            
            if updated:
                repo.save_investment_json(inv_id, data)
                inv_count += 1
        except Exception as e:
            logger.error(f"Error backfilling investment {inv_id}: {e}")
            
    logger.info(f"Updated {inv_count} investment records with new USI IDs.")

def _resolve_system_id_from_slugs(dev_slug: str, inv_slug: str) -> str | None:
    """Pobiera ID inwestycji z gorącego indeksu RAM bez dotykania dysku w pętli."""
    from python_worker.investment_index import get_investment_index
    try:
        # get_investment_index() zwraca instancję managera indeksu
        all_entries = get_investment_index().get_all()
        for entry in all_entries:
            if entry.get("developer_slug") == dev_slug and entry.get("investment_slug") == inv_slug:
                return entry.get("usi_inv_id")
    except Exception as e:
        logger.error(f"Błąd podczas odczytu indeksu pamięci dla {dev_slug}/{inv_slug}: {e}")
    return None

_ARCHIVED_RAW_RE = re.compile(r"_\d{8}_\d{6}\.json$")


def _raw_age_hours(inv_dir: Path) -> float | None:
    """Wiek (w godzinach) najnowszego aktualnego pliku raw_*.json inwestycji; None gdy brak plików raw.
    Zapis identycznych danych odświeża mtime, więc mtime = moment ostatniego pobrania."""
    mtimes = [
        f.stat().st_mtime for f in inv_dir.glob("raw_*.json")
        if not _ARCHIVED_RAW_RE.search(f.name)
    ]
    if not mtimes:
        return None
    return (time.time() - max(mtimes)) / 3600.0


def update_investment(dev_slug, inv_slug, use_local_raw=False):
    from python_worker.services.investment_service import InvestmentService
    import logging
    service = InvestmentService()
    
    # Check if dev_slug is already a system_id
    if dev_slug.startswith("INV-"):
        return service.update_investment(dev_slug, use_local_raw=use_local_raw)
        
    system_id = _resolve_system_id_from_slugs(dev_slug, inv_slug)
    if not system_id:
        logging.getLogger(__name__).error(f"Nie znaleziono USI ID dla {dev_slug}/{inv_slug} w indeksie.")
        return False
        
    return service.update_investment(system_id, use_local_raw=use_local_raw)

def main():
    _setup_logging()
    parser = argparse.ArgumentParser(description="USI Tracker CLI")
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # Command: ui
    parser_ui = subparsers.add_parser("ui", help="Start the local web interface")

    # Command: update-dev
    parser_update_dev = subparsers.add_parser("update-dev", help="Update all investments for a specific developer")
    parser_update_dev.add_argument("dev_slug", help="Developer slug (e.g., dom-development-sa)")
    parser_update_dev.add_argument(
        "--max-age-hours", type=float, default=None,
        help="Pomiń inwestycje pobrane w ciągu ostatnich N godzin (domyślnie: odśwież wszystkie)",
    )

    # Command: update-inv
    parser_update_inv = subparsers.add_parser("update-inv", help="Update a specific investment")
    parser_update_inv.add_argument("inv_path", help="Investment path (e.g., dev_slug/inv_slug)")
    parser_update_inv.add_argument("--use-local-raw", action="store_true", help="Use local raw JSON if available")


    # Command: discover
    parser_discover = subparsers.add_parser("discover", help="Discover new investments for a developer")
    parser_discover.add_argument("dev_slug", help="Developer slug")
    parser_discover.add_argument("--download", action="store_true", help="Download raw JSONs for new investments")

    # Command: download-raw
    parser_dl = subparsers.add_parser("download-raw", help="Download raw JSON for an investment")
    parser_dl.add_argument("inv_path", help="Investment path (dev_slug/inv_slug)")
    parser_dl.add_argument("--portal", choices=["rp", "oto", "to"], help="Force specific portal")

    # Command: rebuild-from-raw
    parser_rebuild = subparsers.add_parser("rebuild-from-raw", help="Rebuild investment from local raw files")
    parser_rebuild.add_argument("inv_path", help="Investment path (e.g., dev_slug/inv_slug)")
    parser_rebuild.add_argument("--use-local-raw", action="store_true", help="Use local raw JSON if available")

    # Command: backfill-ids
    parser_backfill = subparsers.add_parser("backfill-ids", help="Generate and assign missing USI IDs for all records")

    # Command: backfill-portals
    parser_bp = subparsers.add_parser("backfill-portals", help="Fill portal_mapping.rp/oto from Konkurenci.csv for existing dev files")
    parser_bp.add_argument("--csv", default="reference-data/coda/Konkurenci.csv", help="Path to Konkurenci.csv")
    parser_bp.add_argument("--dry-run", action="store_true", help="Show what would be updated without writing")

    # Command: init-devs
    parser_init_devs = subparsers.add_parser("init-devs", help="Initialize developers from Konkurenci.csv")
    parser_init_devs.add_argument("--csv", help="Path to Konkurenci.csv", default="reference-data/coda/Konkurenci.csv")
    parser_init_devs.add_argument("--dry-run", action="store_true", help="Dry run without writing files")

    # Command: rebuild-devs
    parser_rebuild_devs = subparsers.add_parser("rebuild-devs", help="Build usi_dev_*.json from raw files for all USIdev directories")
    parser_rebuild_devs.add_argument("--force", action="store_true", help="Rebuild even if usi_dev_*.json already exists")
    parser_rebuild_devs.add_argument("--dry-run", action="store_true", help="Show what would be built without writing")

    # Command: rebuild-all
    parser_rebuild_all = subparsers.add_parser("rebuild-all", help="Build usi_*.json from local raw files for every investment in USIdata")
    parser_rebuild_all.add_argument("--force", action="store_true", help="Rebuild even if usi_*.json already exists")



    # Command: rebuild-index
    subparsers.add_parser("rebuild-index", help="Rebuild the investment list index (_index.json in USIdata)")

    # Command: rebuild-masters
    subparsers.add_parser("rebuild-masters", help="Rebuild all inv_master_*.json files with aggregated data from members")

    # Command: rebuild-dev-index
    subparsers.add_parser("rebuild-dev-index", help="Rebuild the developer list index (_dev_index.json in USIdev)")

    # Command: repair-missing-images
    subparsers.add_parser("repair-missing-images", help="Rebuild investments with 0 images whose raw_*.json contains image URLs")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    if args.command in ["daemon-wedrowiec", "daemon-doktor"]:
        print("[CRITICAL] Commands related to Wędrowiec and Doktor daemons are deprecated and removed.")
        sys.exit(1)

    if args.command == "ui":
        logger.info("Starting UI server...")
        from .ui_server import run as run_ui
        run_ui()
        
    elif args.command == "update-dev":
        logger.info(f"Starting update for developer: {args.dev_slug}")
        
        # 1. Update developer profile (raw JSONs)
        update_developer_profile(args.dev_slug)
        
        dev_dir = USI_DATA_DIR / args.dev_slug
        if not dev_dir.exists():
            logger.error(f"Developer directory not found: {dev_dir}")
            sys.exit(1)
        
        # 2. Iterate over all investment folders
        updated_count = 0
        from .investment_index import get_investment_index
        with get_investment_index().deferred_saves():
            for inv_dir in dev_dir.iterdir():
                if inv_dir.is_dir() and not inv_dir.name.startswith("."):
                    inv_slug = inv_dir.name
                    if args.max_age_hours is not None:
                        age = _raw_age_hours(inv_dir)
                        if age is not None and age < args.max_age_hours:
                            logger.info(f"Pomijam {inv_slug}: pobrano {age:.1f}h temu (< {args.max_age_hours}h)")
                            continue
                    if update_investment(args.dev_slug, inv_slug):
                        updated_count += 1
        
        logger.info(f"Finished update for developer {args.dev_slug}. Updated {updated_count} investments.")
        from .config import get_shared_fetcher
        _fetcher = get_shared_fetcher()
        if _fetcher and _fetcher.stats:
            logger.info(f"Statystyki żądań per domena: {json.dumps(_fetcher.stats, ensure_ascii=False)}")
        
    elif args.command == "update-inv":
        logger.info(f"Starting update for investment: {args.inv_path}")
        try:
            dev_slug, inv_slug = args.inv_path.split("/")
        except ValueError:
            logger.error("Investment path must be in format dev_slug/inv_slug")
            sys.exit(1)
        
        try:
            use_local_raw = getattr(args, "use_local_raw", False)
            if update_investment(dev_slug, inv_slug, use_local_raw=use_local_raw):
                logger.info(f"Successfully updated {args.inv_path}")
            else:
                logger.error(f"Failed to update {args.inv_path}")
        except Exception as e:
            logger.exception(f"Exception during update of {args.inv_path}")
            sys.exit(1)

    elif args.command == "download-raw":
        logger.info(f"Downloading raw JSON for: {args.inv_path}")
        try:
            dev_slug, inv_slug = args.inv_path.split("/")
        except ValueError:
            logger.error("Format ścieżki musi to: dev_slug/inv_slug")
            sys.exit(1)
            
        # Resolve ID from slugs via index
        system_id = _resolve_system_id_from_slugs(dev_slug, inv_slug)
        
        if not system_id:
            logger.error(f"Nie znaleziono USI ID dla {args.inv_path} w indeksie.")
            sys.exit(1)
            
        svc = InvestmentService()
        resources = svc.get_investment_resources(system_id)
        if not resources or not resources["files"].get("anchor"):
            logger.error(f"Investment info not found for ID: {system_id}")
            sys.exit(1)
            
        with open(resources["files"]["anchor"], "r") as f:
            data = json.load(f)
            sources = data.get("sources", {})
            
        success = False
        portals_to_try = ["rp", "oto", "to"] if not args.portal else [args.portal]
        for p in portals_to_try:
            if p in sources:
                identifier = sources[p].get("id") or sources[p].get("url")
                if identifier:
                    if InvestmentService().download_raw_json(p, identifier, dev_slug, inv_slug):
                        success = True
        
        if success:
            logger.info("Raw download finished.")
        else:
            logger.error("No valid sources found for download.")

    elif args.command == "rebuild-from-raw":
        logger.info(f"Rebuilding {args.inv_path} from local raw files...")
        try:
            dev_slug, inv_slug = args.inv_path.split("/")
        except ValueError:
            logger.error("Investment path must be in format dev_slug/inv_slug")
            sys.exit(1)
            
        if update_investment(dev_slug, inv_slug, use_local_raw=True):
            logger.info(f"Successfully rebuilt {args.inv_path}")
        else:
            logger.error(f"Failed to rebuild {args.inv_path}. Ensure raw_*.json files exist.")

    elif args.command == "discover":
        logger.info(f"Discovering new investments for developer: {args.dev_slug}")
        from python_worker.services.discovery_service import DiscoveryService
        service = DiscoveryService()
        try:
            service.discover_for_developer(args.dev_slug, download=args.download)
        except Exception as e:
            logger.error(f"Discovery failed: {e}")
            sys.exit(1)
        logger.info("Discovery finished.")

    elif args.command == "backfill-ids":
        backfill_usi_ids()

    elif args.command == "backfill-portals":
        from .init_developers import backfill_from_konkurenci
        updated, skipped = backfill_from_konkurenci(
            konkurenci_path=Path(args.csv),
            dry_run=args.dry_run,
        )
        logger.info("backfill-portals done: %d updated, %d skipped", updated, skipped)

    elif args.command == "init-devs":
        logger.info(f"Initializing developers from: {args.csv}")
        from .init_developers import init_developers_from_konkurenci
        created, skipped = init_developers_from_konkurenci(
            konkurenci_path=Path(args.csv),
            dry_run=args.dry_run
        )
        logger.info(f"Developer initialization finished: {created} created, {skipped} skipped.")

    elif args.command == "rebuild-devs":
        logger.info("Rebuilding usi_dev_*.json from raw files...")
        from .init_developers import rebuild_devs_from_raws
        built = rebuild_devs_from_raws(USI_DEV_DIR, USI_DATA_DIR)
        logger.info(f"rebuild-devs finished: {built} built.")

    elif args.command == "rebuild-all":
        logger.info("Rebuilding usi_*.json from local raw files for all investments...")
        from .services.scraper_gateway import ScraperGateway
        from .investment_index import InvestmentIndex

        svc = InvestmentService()
        gateway = ScraperGateway()
        idx = InvestmentIndex(USI_DATA_DIR)
        
        all_investments = idx.get_all()
        built = failed = skipped = 0
        
        for entry in all_investments:
            system_id = entry.get("usi_inv_id")
            portal = entry.get("portal")
            portal_id = entry.get("portal_id")
            
            if not system_id or not portal or not portal_id:
                skipped += 1
                continue
                
            has_raw = gateway.has_local_raw(portal, str(portal_id))
            if not has_raw:
                skipped += 1
                continue

            # In force mode, we rebuild anyway. If not force, we would check if usi exists.
            # We can check if anchor file exists using identity.
            if not args.force:
                res = svc.identity.get_investment_resources(system_id)
                if res and res["files"].get("anchor"):
                    skipped += 1
                    continue

            try:
                ok = svc.update_investment(system_id, use_local_raw=True, skip_images=True, skip_index=True, skip_log=True)
                if ok:
                    built += 1
                else:
                    failed += 1
            except Exception as e:
                logger.error(f"Failed {system_id}: {e}")
                failed += 1
                
            if built % 500 == 0 and built > 0:
                logger.info(f"Progress: {built} built, {failed} failed, {skipped} skipped...")
        logger.info(f"rebuild-all finished: {built} built, {failed} failed, {skipped} skipped.")




    elif args.command == "rebuild-masters":
        from .investment_merger import rebuild_all_masters
        count = rebuild_all_masters()
        print(f"Rebuilt {count} master files.")

    elif args.command == "rebuild-index":
        from .investment_index import rebuild as rebuild_index
        from .developer_index import rebuild as rebuild_dev_index, rebuild_master_index
        
        dev_dir = USI_DATA_DIR.parent / "USIdev"
        dev_index_file = dev_dir / "_dev_index.json"
        
        if not dev_index_file.exists():
            logger.info("Developer index missing. Rebuilding developer index first to ensure O(1) performance...")
            rebuild_master_index(dev_dir)
            rebuild_dev_index(USI_DATA_DIR, dev_dir)

        logger.info("Rebuilding investment index...")
        count = rebuild_index(USI_DATA_DIR, Path(PUBLIC_USI_DIR))
        logger.info(f"Done. {count} investments indexed.")

    elif args.command == "repair-missing-images":
        import json as _json
        import os as _os
        from .services.investment_service import InvestmentService

        affected = []
        for dirpath, _, filenames in _os.walk(USI_DATA_DIR, followlinks=True):
            for fn in filenames:
                if not (fn.startswith("usi_") and fn.endswith(".json")):
                    continue
                p = _os.path.join(dirpath, fn)
                try:
                    with open(p, encoding="utf-8") as f:
                        d = _json.load(f)
                except Exception as exc:
                    logger.warning("Skipping unreadable %s: %s", p, exc)
                    continue
                if d.get("images_count", 0) == 0 and not d.get("image_paths"):
                    for rfn in filenames:
                        if rfn.startswith("raw_") and rfn.endswith(".json"):
                            try:
                                with open(_os.path.join(dirpath, rfn), encoding="utf-8") as rf:
                                    rd = _json.load(rf)
                                if (rd.get("_raw_gallery") or {}).get("gallery") or rd.get("gallery") or rd.get("images") or rd.get("photos"):
                                    affected.append(d.get("usi_inv_id") or fn[4:-5])
                                    break
                            except Exception as exc:
                                logger.warning("Unreadable raw file %s: %s", rfn, exc)
        total = len(affected)
        logger.info(f"Found {total} investments with missing images.")
        if total:
            svc = InvestmentService()
            ok = 0
            for idx, system_id in enumerate(affected, 1):
                logger.info(f"[{idx}/{total} ({idx/total*100:.1f}%)] Rebuilding {system_id}...")
                try:
                    if svc.update_investment(system_id, use_local_raw=True, skip_images=False, skip_index=True, skip_log=True):
                        ok += 1
                except Exception as e:
                    logger.error(f"Failed {system_id}: {e}")
            logger.info(f"Repair complete: {ok}/{total} rebuilt.")

    elif args.command == "rebuild-dev-index":
        from .developer_index import rebuild as rebuild_dev_index, rebuild_master_index
        logger.info("Rebuilding developer index...")
        
        dev_dir = USI_DATA_DIR.parent / "USIdev"
        rebuild_master_index(dev_dir)
        count = rebuild_dev_index(USI_DATA_DIR, dev_dir)
        
        logger.info(f"Rebuilt index with {count} entries.")

if __name__ == "__main__":
    main()
