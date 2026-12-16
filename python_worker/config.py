import sys
import os
import warnings
from pathlib import Path
from dotenv import load_dotenv

_BASE_DIR = Path(__file__).resolve().parent.parent  # usi-tracker/ root

# Load .env file from python_worker/ directory (explicit path — CWD-independent)
load_dotenv(Path(__file__).parent / ".env")

# ScraperAPI Settings
SCRAPERAPI_KEY = os.getenv("SCRAPERAPI_KEY")
SCRAPERAPI_LIMIT = 1000
USAGE_STATS_PATH = Path(__file__).parent / "data" / "usage.json"
# Global USI id counters (DEV-/INV-/DM-). Overridable so tests never touch the real counters.
COUNTERS_PATH = Path(os.getenv("USI_COUNTERS_PATH", str(Path(__file__).parent / "data" / "usi_counters.json")))

# usi-scrapers is vendored in packages/usi-scrapers and installed editable into the venv.
# Do NOT prepend ../usi-scrapers to sys.path: it shadows the vendored copy (stale image fixes).
# Root of the data tree containing Public/ (USIdata, USI, USIdev, USImaster).
# `file_path` values stored in _index.json are relative to it.
USI_ROOT = Path(os.getenv("USI_ROOT", str(_BASE_DIR)))

# Paths for Public/USIdata and Public/USI
# Can be overridden individually in .env
USI_DATA_DIR = Path(os.getenv("USI_DATA_DIR", str(USI_ROOT / "Public" / "USIdata")))
PUBLIC_USI_DIR = Path(os.getenv("PUBLIC_USI_DIR", str(USI_ROOT / "Public" / "USI")))
USI_DEV_DIR = Path(os.getenv("USI_DEV_DIR", str(USI_ROOT / "Public" / "USIdev")))
USI_DEV_RAW_DIR = USI_DEV_DIR / "raw"


# Masters (IM-*) group one investment across portals; they live next to USI/ and USIdata/ in Public/.
MASTER_FILE_PREFIX = "inv_master_"


def usi_master_dir() -> Path:
    """Public/USImaster/, derived at call time from PUBLIC_USI_DIR (Public/USI) so it follows overrides."""
    return Path(PUBLIC_USI_DIR).parent / "USImaster"

# Ensure directories exist
for d in [USI_DATA_DIR, PUBLIC_USI_DIR, USI_DEV_DIR, USI_DEV_RAW_DIR]:
    try:
        d.mkdir(parents=True, exist_ok=True)
    except Exception:
        # On some macOS setups, symlinked volumes might throw PermissionError on stat/mkdir
        # We silently skip to allow the rest of the app to function.
        pass

# CSV export from Coda.io
CSV_PATH = USI_ROOT / "reference-data" / "coda" / "USImaster.csv"

# HERE Maps API Key
# Optional at import time: services that need it (api.services.get_here_service) fail on first use.
HERE_API_KEY = os.getenv("HERE_API_KEY") or None

# Otodom discovery URLs
OTODOM_DISCOVERY_URLS = [
    "https://www.otodom.pl/pl/wyniki/sprzedaz/inwestycja/cala-polska?limit=72&investmentEstateType=FLATS&by=LATEST&direction=DESC&viewType=listing"
]

# RynekPierwotny discovery URLs
RP_DISCOVERY_URLS = [
    "https://rynekpierwotny.pl/api/v2/offers/offer/?s=offer-list&display_type=1&distance=5&for_sale=true&limited_presentation=false&page=1&page_size=100&show_on_listing=true&type=1"
]

# TabelaOfert discovery URLs
TABELA_OFERT_DISCOVERY_URLS = [
    "https://tabelaofert.pl/nowe-mieszkania"
]

# Delay settings for portals (seconds)
FETCH_DELAYS = {
    "otodom.pl": 5.0,
    "rynekpierwotny.pl": 3.0,
    "tabelaofert.pl": 4.0,   # Zwiększone z 1.0 - to tutaj parsował potężne JSONy/HTML
    "default": 2.0
}

# Other constants
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
VISIBLE_METADATA_FILE = Path(__file__).parent / "data" / "visible_metadata.json"
SEGMENTS_CONFIG_PATH = Path(__file__).parent / "schemas" / "segments.json"

# Cached library instances
_cached_config = None
_cached_tech_manager = None
_cached_fetcher = None

def get_scraper_config():
    """Returns a ScraperConfig object for use with the usi-scrapers library."""
    try:
        import usi_scrapers
        current_version = getattr(usi_scrapers, "__version__", "0.0.0")

        # Allow any 1.x.x or 0.9.x version
        if not (current_version.startswith("0.9.") or current_version.startswith("1.")):
            warnings.warn(
                f"USI Scrapers version mismatch! Expected: 1.x.x or 0.9.x, "
                f"Found: {current_version}. Please update the library.",
                stacklevel=2
            )
            
        from usi_scrapers.models import ScraperConfig
        return ScraperConfig(
            public_dir=USI_DATA_DIR.parent, # Public folder containing USIdata and USI
            scraperapi_key=SCRAPERAPI_KEY,
            fetch_delays=FETCH_DELAYS,
            rp_discovery_urls=RP_DISCOVERY_URLS,
            otodom_discovery_urls=OTODOM_DISCOVERY_URLS,
            to_discovery_urls=TABELA_OFERT_DISCOVERY_URLS
        )
    except ImportError:
        # Fallback if library not in path yet
        return None

def get_shared_config():
    global _cached_config
    if _cached_config is None:
        _cached_config = get_scraper_config()
    return _cached_config

def get_shared_tech_manager():
    global _cached_tech_manager
    config = get_shared_config()
    if _cached_tech_manager is None and config:
        from usi_scrapers.manager import TechnicalDataManager
        _cached_tech_manager = TechnicalDataManager(config)
    return _cached_tech_manager

def get_shared_fetcher():
    global _cached_fetcher
    config = get_shared_config()
    if _cached_fetcher is None and config:
        from usi_scrapers.fetcher import Fetcher
        _cached_fetcher = Fetcher(config)
    return _cached_fetcher

_cached_gateway = None

def get_shared_scraper_gateway():
    global _cached_gateway
    if _cached_gateway is None:
        from python_worker.services.scraper_gateway import ScraperGateway
        _cached_gateway = ScraperGateway(get_shared_config(), get_shared_fetcher())
    return _cached_gateway

_cached_repo = None

def get_shared_repository():
    global _cached_repo
    if _cached_repo is None:
        from python_worker.services.investment_identity import InvestmentIdentityResolver
        from python_worker.investment_repository import InvestmentRepository
        identity = InvestmentIdentityResolver(USI_DATA_DIR, Path(PUBLIC_USI_DIR).parent / "USI")
        _cached_repo = InvestmentRepository(identity, USI_DATA_DIR)
    return _cached_repo
