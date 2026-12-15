"""Single rule for resolving the owning developer (usi_dev_id) of an investment from its `sources`.

ID-ONLY: developer-level identifiers count (vendor_id / agency_id / developer_id). `sources.<portal>.id` is
normally the id of the OFFER itself and then must never be read as a developer id (it can collide with a real
one: on the real database that misattributed 103 of 9498 investments). Only legacy records, where `id` holds the
vendor id, are different; there `id` differs from the record's own offer id and is accepted as a fallback.
"""
import re
from typing import Callable, Dict, Iterator, Optional, Tuple

DEVELOPER_ID_KEYS = ("vendor_id", "agency_id", "developer_id")


def clean_portal_id(portal: str, pid) -> str:
    """Normalises a portal id the way developer lookups expect it (Otodom ids may carry an 'ID' prefix)."""
    cid = str(pid).strip() if pid is not None else ""
    return re.sub(r"^ID", "", cid) if portal == "oto" else cid


def own_offer_id(usi_inv_id: Optional[str] = None, file_name: Optional[str] = None) -> Optional[Tuple[str, str]]:
    """(portal, id) of the record's own offer, e.g. ('rp', '19290'), or None when it cannot be told.

    Stored records are named usi_<portal>_<id>.json while their usi_inv_id is an INV-xxxxx number, so the file
    name is the reliable source; a usi_inv_id of the form '<portal>_<id>' is accepted too.
    """
    m = re.match(r"^usi_([a-z]+)_(.+)\.json$", str(file_name or "")) or re.match(r"^(rp|oto|to)_(.+)$", str(usi_inv_id or ""))
    return (m.group(1), clean_portal_id(m.group(1), m.group(2))) if m else None


def developer_portal_ids(sources: Optional[dict], own_offer: Optional[Tuple[str, str]] = None) -> Iterator[Tuple[str, str]]:
    """Yields (portal, cleaned developer id) for every developer-level id present in `sources`.

    `own_offer` ((portal, id) of the record itself, see own_offer_id) enables the legacy fallback to
    `sources.<portal>.id`; without it the plain `id` is never treated as a developer id.
    """
    for portal, pdata in (sources or {}).items():
        if not isinstance(pdata, dict):
            continue
        for key in DEVELOPER_ID_KEYS:
            pid = pdata.get(key)
            if pid:
                yield portal, clean_portal_id(portal, pid)
                break
        else:
            pid = pdata.get("id")
            if pid and own_offer and (portal, clean_portal_id(portal, pid)) != own_offer:
                yield portal, clean_portal_id(portal, pid)


def resolve_usi_dev_id(
    sources: Optional[dict],
    find_developer: Callable[[str, str], Optional[dict]],
    dev_id_map: Optional[Dict[Tuple[str, str], str]] = None,
    usi_inv_id: Optional[str] = None,
    file_name: Optional[str] = None,
) -> Optional[str]:
    """Returns the usi_dev_id owning these sources, or None.

    dev_id_map: optional {(portal, cleaned id): usi_dev_id} prebuilt for bulk work (index rebuild), checked first.
    usi_inv_id / file_name: identify the record's own offer ('rp_19290' / 'usi_rp_19290.json'); they enable the
    legacy `sources.<portal>.id` fallback.
    find_developer(portal, id): fallback lookup returning a developer record (e.g. DeveloperManager.find_developer_by_id).
    """
    ids = list(developer_portal_ids(sources, own_offer_id(usi_inv_id, file_name)))
    if dev_id_map:
        for key in ids:
            if key in dev_id_map:
                return dev_id_map[key]
    for portal, pid in ids:
        record = find_developer(portal, pid)
        if record and record.get("usi_dev_id"):
            return record["usi_dev_id"]
    return None
