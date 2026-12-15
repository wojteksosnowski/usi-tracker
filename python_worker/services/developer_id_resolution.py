"""Single rule for resolving the owning developer (usi_dev_id) of an investment from its `sources`.

ID-ONLY: only developer-level identifiers count (vendor_id / agency_id / developer_id). `sources.<portal>.id`
is the id of the OFFER itself and must never be treated as a developer id (it can collide with a real one).
"""
import re
from typing import Callable, Dict, Iterator, Optional, Tuple

DEVELOPER_ID_KEYS = ("vendor_id", "agency_id", "developer_id")


def clean_portal_id(portal: str, pid) -> str:
    """Normalises a portal id the way developer lookups expect it (Otodom ids may carry an 'ID' prefix)."""
    cid = str(pid).strip() if pid is not None else ""
    return re.sub(r"^ID", "", cid) if portal == "oto" else cid


def developer_portal_ids(sources: Optional[dict]) -> Iterator[Tuple[str, str]]:
    """Yields (portal, cleaned developer id) for every developer-level id present in `sources`."""
    for portal, pdata in (sources or {}).items():
        if not isinstance(pdata, dict):
            continue
        for key in DEVELOPER_ID_KEYS:
            pid = pdata.get(key)
            if pid:
                yield portal, clean_portal_id(portal, pid)
                break


def resolve_usi_dev_id(
    sources: Optional[dict],
    find_developer: Callable[[str, str], Optional[dict]],
    dev_id_map: Optional[Dict[Tuple[str, str], str]] = None,
) -> Optional[str]:
    """Returns the usi_dev_id owning these sources, or None.

    dev_id_map: optional {(portal, cleaned id): usi_dev_id} prebuilt for bulk work (index rebuild), checked first.
    find_developer(portal, id): fallback lookup returning a developer record (e.g. DeveloperManager.find_developer_by_id).
    """
    ids = list(developer_portal_ids(sources))
    if dev_id_map:
        for key in ids:
            if key in dev_id_map:
                return dev_id_map[key]
    for portal, pid in ids:
        record = find_developer(portal, pid)
        if record and record.get("usi_dev_id"):
            return record["usi_dev_id"]
    return None
