import json
import logging
from datetime import datetime
from pathlib import Path

import pytest

from python_worker import config
from python_worker.investment_index import get_investment_index
from python_worker.investment_repository import InvestmentRepository
from python_worker.services.investment_identity import InvestmentIdentityResolver


def _write_json(path: Path, payload: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _make_investment_payload(
    usi_inv_id: str = "rp_123",
    dev_slug: str = "dev-alpha",
    inv_slug: str = "inv-one",
    portal: str = "rp",
    portal_id: str = "123",
    name: str = "Osiedle Alpha",
    master_id: str | None = None,
) -> dict:
    payload = {
        "usi_inv_id": usi_inv_id,
        "usi_dev_id": "DEV-00001",
        "developer_slug": dev_slug,
        "investment_slug": inv_slug,
        "name": name,
        "portal": portal,
        "portal_id": portal_id,
        "sources": {portal: {"id": portal_id}},
    }
    if master_id is not None:
        payload["master_id"] = master_id
    return payload


def _make_repo(data_dir: Path) -> InvestmentRepository:
    return InvestmentRepository(InvestmentIdentityResolver(data_dir), data_dir)


def _create_investment(
    data_dir: Path,
    usi_inv_id: str = "rp_123",
    dev_slug: str = "dev-alpha",
    inv_slug: str = "inv-one",
    portal: str = "rp",
    portal_id: str = "123",
    name: str = "Osiedle Alpha",
    master_id: str | None = None,
) -> Path:
    inv_dir = data_dir / dev_slug / inv_slug
    payload = _make_investment_payload(
        usi_inv_id=usi_inv_id,
        dev_slug=dev_slug,
        inv_slug=inv_slug,
        portal=portal,
        portal_id=portal_id,
        name=name,
        master_id=master_id,
    )
    return _write_json(inv_dir / f"usi_{portal}_{portal_id}.json", payload)


def _create_master(
    master_id: str = "IM-0001",
    member_ids: list[str] | None = None,
    extra: dict | None = None,
) -> Path:
    payload: dict = {
        "usi_inv_id": master_id,
        "master_id": master_id,
        "usi_dev_id": "DEV-00001",
        "developer_slug": "USImaster",
        "investment_slug": master_id,
        "name": f"Master {master_id}",
    }
    if member_ids is not None:
        payload["members"] = [{"usi_inv_id": uid} for uid in member_ids]
    if extra:
        payload.update(extra)
    return _write_json(config.usi_master_dir() / f"inv_master_{master_id}.json", payload)


def test_get_investment_json_returns_existing_payload(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    _create_investment(data_dir, usi_inv_id="rp_123", name="Apartamenty Parkowe")
    repo = _make_repo(data_dir)

    result = repo.get_investment_json("rp_123")

    assert result == {
        "usi_inv_id": "rp_123",
        "usi_dev_id": "DEV-00001",
        "developer_slug": "dev-alpha",
        "investment_slug": "inv-one",
        "name": "Apartamenty Parkowe",
        "portal": "rp",
        "portal_id": "123",
        "sources": {"rp": {"id": "123"}},
    }


def test_get_investment_json_returns_master_payload(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    _create_master("IM-0001", member_ids=["rp_123"])
    repo = _make_repo(data_dir)

    result = repo.get_investment_json("IM-0001")

    assert result == {
        "usi_inv_id": "IM-0001",
        "master_id": "IM-0001",
        "usi_dev_id": "DEV-00001",
        "developer_slug": "USImaster",
        "investment_slug": "IM-0001",
        "name": "Master IM-0001",
        "members": [{"usi_inv_id": "rp_123"}],
    }


def test_get_investment_json_returns_none_for_unknown_id(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    repo = _make_repo(data_dir)

    assert repo.get_investment_json("rp_999999") is None


def test_get_investment_json_returns_none_when_anchor_missing_on_disk(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    anchor = _create_investment(data_dir, usi_inv_id="rp_123")
    get_investment_index().rebuild()
    anchor.unlink()
    repo = _make_repo(data_dir)

    assert repo.get_investment_json("rp_123") is None


@pytest.mark.parametrize("missing_key", ["usi_inv_id", "investment_slug", "developer_slug"])
def test_save_investment_json_rejects_missing_required_key(isolated_runtime, missing_key):
    data_dir = isolated_runtime["data_dir"]
    anchor = data_dir / "dev-alpha" / "inv-one" / "usi_rp_123.json"
    payload = _make_investment_payload()
    del payload[missing_key]
    repo = _make_repo(data_dir)

    with pytest.raises(ValueError, match=missing_key):
        repo.save_investment_json("rp_123", payload, anchor_path=anchor)

    assert not anchor.exists()


def test_save_investment_json_writes_atomically_readable_json(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    anchor = _create_investment(data_dir, usi_inv_id="rp_123", name="Stara Nazwa")
    repo = _make_repo(data_dir)
    updated = _make_investment_payload(usi_inv_id="rp_123", name="Nowa Nazwa ĄĘ")

    repo.save_investment_json("rp_123", updated)

    assert json.loads(anchor.read_text(encoding="utf-8")) == updated
    assert list(anchor.parent.glob(".tmp_*.json")) == []


def test_save_investment_json_explicit_anchor_path_overrides_resolver(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    original_anchor = _create_investment(data_dir, usi_inv_id="rp_123", name="Original")
    override_anchor = data_dir / "custom-dir" / "usi_custom.json"
    repo = _make_repo(data_dir)
    payload = _make_investment_payload(usi_inv_id="rp_123", name="Overridden")

    repo.save_investment_json("rp_123", payload, anchor_path=override_anchor)

    assert json.loads(override_anchor.read_text(encoding="utf-8")) == payload
    assert json.loads(original_anchor.read_text(encoding="utf-8"))["name"] == "Original"


def test_save_investment_json_raises_file_not_found_for_unresolved_id(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    repo = _make_repo(data_dir)
    payload = _make_investment_payload(usi_inv_id="rp_missing")

    with pytest.raises(FileNotFoundError):
        repo.save_investment_json("rp_missing", payload)


def test_get_ratings_reads_existing_meta_file(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    anchor = _create_investment(data_dir, usi_inv_id="rp_123")
    _write_json(anchor.parent / "meta_rp_123.json", {"score": 4.5, "reviewed": True})
    repo = _make_repo(data_dir)

    assert repo.get_ratings("rp_123") == {"score": 4.5, "reviewed": True}


@pytest.mark.parametrize("create_inv", [True, False])
def test_get_ratings_returns_empty_dict_when_meta_missing_or_id_unknown(isolated_runtime, create_inv):
    data_dir = isolated_runtime["data_dir"]
    if create_inv:
        _create_investment(data_dir, usi_inv_id="rp_123")
    repo = _make_repo(data_dir)

    assert repo.get_ratings("rp_123" if create_inv else "rp_unknown") == {}


def test_get_ratings_returns_empty_dict_for_corrupt_meta_json(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    anchor = _create_investment(data_dir, usi_inv_id="rp_123")
    (anchor.parent / "meta_rp_123.json").write_text("{corrupt", encoding="utf-8")
    repo = _make_repo(data_dir)

    assert repo.get_ratings("rp_123") == {}


def test_save_ratings_creates_meta_derived_from_usi_anchor(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    anchor = _create_investment(data_dir, usi_inv_id="rp_123")
    repo = _make_repo(data_dir)

    repo.save_ratings("rp_123", {"location": 5, "standard": 4})

    meta_path = anchor.parent / "meta_rp_123.json"
    assert meta_path.exists()
    assert json.loads(meta_path.read_text(encoding="utf-8")) == {"location": 5, "standard": 4}


def test_save_ratings_silently_skips_master_im_id(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    master_path = _create_master("IM-0001", member_ids=["rp_123"], extra={"ratings": {"location": 5}})
    repo = _make_repo(data_dir)

    result = repo.save_ratings("IM-0001", {"location": 1})

    assert result is None
    assert json.loads(master_path.read_text(encoding="utf-8"))["ratings"] == {"location": 5}
    assert list(master_path.parent.glob("meta_*.json")) == []


def test_save_ratings_logs_and_writes_nothing_for_unknown_id(isolated_runtime, caplog):
    data_dir = isolated_runtime["data_dir"]
    repo = _make_repo(data_dir)

    with caplog.at_level(logging.ERROR, logger="USIWorker.InvestmentRepo"):
        result = repo.save_ratings("rp_missing", {"location": 3})

    assert result is None
    assert "rp_missing" in caplog.text
    assert list(data_dir.rglob("meta_*.json")) == []


def test_get_poi_data_reads_reports_poi_json(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    anchor = _create_investment(data_dir, usi_inv_id="rp_123")
    poi_payload = {"schools": [{"name": "SP 1", "distance_m": 250}]}
    _write_json(anchor.parent / "reports_poi.json", poi_payload)
    repo = _make_repo(data_dir)

    assert repo.get_poi_data("rp_123") == {"schools": [{"name": "SP 1", "distance_m": 250}]}


def test_get_poi_data_returns_none_when_absent(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    _create_investment(data_dir, usi_inv_id="rp_123")
    repo = _make_repo(data_dir)

    assert repo.get_poi_data("rp_123") is None


def test_get_poi_data_returns_none_for_unknown_id(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    repo = _make_repo(data_dir)

    assert repo.get_poi_data("rp_missing") is None


def test_save_poi_data_writes_reports_poi_json(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    anchor = _create_investment(data_dir, usi_inv_id="rp_123")
    repo = _make_repo(data_dir)
    poi_payload = {"parks": ["Park Centralny"]}

    repo.save_poi_data("rp_123", poi_payload)

    poi_file = anchor.parent / "reports_poi.json"
    assert poi_file.exists()
    assert json.loads(poi_file.read_text(encoding="utf-8")) == {"parks": ["Park Centralny"]}


def test_save_poi_data_raises_file_not_found_for_unknown_id(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    repo = _make_repo(data_dir)

    with pytest.raises(FileNotFoundError):
        repo.save_poi_data("rp_missing", {"parks": []})


def test_mark_as_deleted_writes_paths_and_iso_updated_at(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    anchor = _create_investment(data_dir, usi_inv_id="rp_123")
    repo = _make_repo(data_dir)

    repo.mark_as_deleted("rp_123", ["img_1.jpg", "img_2.jpg"])

    raw = json.loads((anchor.parent / "deletion_list.json").read_text(encoding="utf-8"))
    assert raw["paths"] == ["img_1.jpg", "img_2.jpg"]
    assert isinstance(raw["updated_at"], str)
    datetime.fromisoformat(raw["updated_at"])


def test_mark_as_deleted_raises_file_not_found_for_unknown_id(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    repo = _make_repo(data_dir)

    with pytest.raises(FileNotFoundError):
        repo.mark_as_deleted("rp_missing", ["img_1.jpg"])


def test_get_deleted_items_reads_dict_format(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    anchor = _create_investment(data_dir, usi_inv_id="rp_123")
    _write_json(
        anchor.parent / "deletion_list.json",
        {"paths": ["a.jpg", "b.jpg"], "updated_at": "2026-01-01T12:00:00"},
    )
    repo = _make_repo(data_dir)

    assert repo.get_deleted_items("rp_123") == ["a.jpg", "b.jpg"]


def test_get_deleted_items_returns_empty_list_when_absent(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    _create_investment(data_dir, usi_inv_id="rp_123")
    repo = _make_repo(data_dir)

    assert repo.get_deleted_items("rp_123") == []


def test_get_deleted_items_returns_legacy_list_as_is(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    anchor = _create_investment(data_dir, usi_inv_id="rp_123")
    _write_json(anchor.parent / "deletion_list.json", ["legacy_1.jpg", "legacy_2.jpg"])
    repo = _make_repo(data_dir)

    assert repo.get_deleted_items("rp_123") == ["legacy_1.jpg", "legacy_2.jpg"]


def test_get_deleted_items_returns_empty_list_when_unreadable(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    anchor = _create_investment(data_dir, usi_inv_id="rp_123")
    (anchor.parent / "deletion_list.json").write_text("{broken json", encoding="utf-8")
    repo = _make_repo(data_dir)

    assert repo.get_deleted_items("rp_123") == []


def test_get_deleted_items_raises_unbound_local_error_for_unknown_id(isolated_runtime):
    # SUSPECT: get_deleted_items calls self._get_dir_from_system_id(system_id) before
    # assigning `deletion_file`, so FileNotFoundError jumps to the except handler and
    # logger.warning(..., deletion_file, exc) raises UnboundLocalError instead of returning [].
    data_dir = isolated_runtime["data_dir"]
    repo = _make_repo(data_dir)

    with pytest.raises(UnboundLocalError, match="deletion_file"):
        repo.get_deleted_items("rp_missing")


def test_get_all_system_ids_returns_empty_list_for_empty_runtime(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    repo = _make_repo(data_dir)

    assert repo.get_all_system_ids() == []


def test_get_all_system_ids_returns_standalone_and_master_ids_only(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    _create_investment(data_dir, usi_inv_id="rp_101", dev_slug="dev-a", inv_slug="inv-1", portal="rp", portal_id="101")
    _create_investment(data_dir, usi_inv_id="oto_202", dev_slug="dev-a", inv_slug="inv-2", portal="oto", portal_id="202")
    _create_investment(data_dir, usi_inv_id="rp_301", dev_slug="dev-b", inv_slug="inv-3a", portal="rp", portal_id="301", master_id="IM-0001")
    _create_investment(data_dir, usi_inv_id="oto_302", dev_slug="dev-b", inv_slug="inv-3b", portal="oto", portal_id="302", master_id="IM-0001")
    _create_master("IM-0001", member_ids=["rp_301", "oto_302"])
    get_investment_index().rebuild()
    repo = _make_repo(data_dir)

    ids = repo.get_all_system_ids()

    assert sorted(ids) == ["IM-0001", "oto_202", "rp_101"]


def test_get_master_data_enriches_members_from_index(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    _create_investment(
        data_dir,
        usi_inv_id="rp_301",
        dev_slug="dev-b",
        inv_slug="osiedle-zielone",
        portal="rp",
        portal_id="301",
        name="Osiedle Zielone",
        master_id="IM-0001",
    )
    _create_investment(
        data_dir,
        usi_inv_id="oto_302",
        dev_slug="dev-b",
        inv_slug="zielone-oto",
        portal="oto",
        portal_id="302",
        name="Zielone Otodom",
        master_id="IM-0001",
    )
    _create_master("IM-0001", member_ids=["rp_301", "oto_302"])
    get_investment_index().rebuild()
    repo = _make_repo(data_dir)

    members, first_member_id = repo.get_master_data("IM-0001", data_dir / "dev-b" / "osiedle-zielone")

    assert first_member_id == "rp_301"
    assert members == [
        {
            "usi_inv_id": "rp_301",
            "name": "Osiedle Zielone",
            "portal": "rp",
            "investment_slug": "osiedle-zielone",
        },
        {
            "usi_inv_id": "oto_302",
            "name": "Zielone Otodom",
            "portal": "oto",
            "investment_slug": "zielone-oto",
        },
    ]


def test_get_master_data_falls_back_when_member_missing_from_index(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    _create_master("IM-0002", member_ids=["rp_unindexed"])
    get_investment_index().rebuild()
    repo = _make_repo(data_dir)

    members, first_member_id = repo.get_master_data("IM-0002", data_dir)

    assert first_member_id == "rp_unindexed"
    assert members == [
        {
            "usi_inv_id": "rp_unindexed",
            "name": "rp_unindexed",
            "portal": None,
            "investment_slug": None,
        }
    ]


@pytest.mark.parametrize(
    ("master_id", "create_file", "member_ids"),
    [
        ("IM-9999", False, None),
        ("IM-0003", True, None),
        ("IM-0004", True, []),
    ],
)
def test_get_master_data_returns_empty_for_unknown_or_memberless_master(
    isolated_runtime, master_id, create_file, member_ids
):
    data_dir = isolated_runtime["data_dir"]
    if create_file:
        _create_master(master_id, member_ids=member_ids)
    repo = _make_repo(data_dir)

    assert repo.get_master_data(master_id, data_dir) == ([], None)
