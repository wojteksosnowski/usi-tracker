"""URL parsing lives in the vendored usi-scrapers library; this is a thin re-export."""
from usi_scrapers.utils.url_parser import parse_url

__all__ = ["parse_url"]
