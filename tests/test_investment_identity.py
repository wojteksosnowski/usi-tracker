"""Characterization tests pinning current behaviour of InvestmentIdentityResolver."""
import json
from pathlib import Path

import pytest
from usi_scrapers.manager import TechnicalDataManager

from python_worker import config
from python_worker.investment_index import get_entry_by_id, get_investment_index
from python_worker.services.investment_identity import InvestmentIdentityResolver


class _TinyTechManager:
    """Minimal real tech-manager dependency returning tmp_path directories."""

    def __init__(self, inv_dir: Path | None, img_dir: Path | None):
        self._inv_dir = inv_dir
        self._img_dir = img_dir
        self.calls: list[tuple[str, str, str]] = []

    def get_investment_path(self, portal: str, item_id: str) -> Path | None:
        self.calls.append(("investment", portal, item_id))
        return self._inv_dir

    def get_image_path(self, portal: str, item_id: str) -> Path | None:
        self.calls.append(("image", portal, item_id))
        return self._img_dir


def _write_json(path: Path, payload: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _write_investment(
    data_dir: Path,
    *,
    usi_inv_id: str = "rp_101",
    dev_slug: str = "dev-a",
    inv_slug: str = "inv-one",
    portal: str = "rp",
    portal_id: str = "101",
    master_id: str | None = None,
    filename: str | None = None,
) -> Path:
    inv_dir = data_dir / dev_slug / inv_slug
    payload: dict = {
        "usi_inv_id": usi_inv_id,
        "usi_dev_id": "DEV-00001",
        "developer_slug": dev_slug,
        "investment_slug": inv_slug,
        "name": f"Investment {usi_inv_id}",
        "portal": portal,
        "portal_id": portal_id,
        "sources": {portal: {"id": portal_id}},
    }
    if master_id is not None:
        payload["master_id"] = master_id
    target = inv_dir / (filename or f"usi_{portal}_{portal_id}.json")
    return _write_json(target, payload)


def _write_master(master_id: str = "IM-0001", member_ids: list[str] | None = None) -> Path:
    payload: dict = {
        "usi_inv_id": master_id,
        "master_id": master_id,
        "usi_dev_id": "DEV-00001",
        "developer_slug": "USImaster",
        "investment_slug": master_id,
        "name": f"Master {master_id}",
        "members": [{"usi_inv_id": uid} for uid in (member_ids or [])],
    }
    return _write_json(config.usi_master_dir() / f"inv_master_{master_id}.json", payload)


def _make_resolver(runtime: dict, tech_manager=None) -> InvestmentIdentityResolver:
    return InvestmentIdentityResolver(
        runtime["data_dir"],
        runtime["usi_dir"],
        tech_manager=tech_manager,
    )


# ---------------------------------------------------------------------------
# Master (IM-*) resolution
# ---------------------------------------------------------------------------


def test_get_investment_resources_master_existing(isolated_runtime):
    master_path = _write_master("IM-0001", member_ids=["rp_101"])
    resolver = _make_resolver(isolated_runtime)

    result = resolver.get_investment_resources("IM-0001")

    assert result == {
        "id": "IM-0001",
        "type": "master",
        "base_dir": isolated_runtime["public"] / "USImaster",
        "files": {"anchor": master_path, "meta": None, "logs": []},
        "images_dir": None,
        "metadata": {
            "portal": None,
            "portal_id": None,
            "developer_slug": "USImaster",
            "investment_slug": "IM-0001",
            "slug": "USImaster/IM-0001",
        },
    }


def test_get_investment_resources_master_missing_returns_none(isolated_runtime):
    resolver = _make_resolver(isolated_runtime)

    assert resolver.get_investment_resources("IM-9999") is None


def test_get_investment_resources_master_ignores_meta_and_logs(isolated_runtime):
    # SUSPECT: IM-* branch short-circuits before checking meta or deletion_list.json,
    # so files.meta is always None and files.logs is always [] even if present in USImaster/.
    master_path = _write_master("IM-0002")
    _write_json(master_path.parent / "ratings_IM-0002.json", {"score": 5})
    _write_json(master_path.parent / "deletion_list.json", {"paths": ["a.jpg"]})
    resolver = _make_resolver(isolated_runtime)

    result = resolver.get_investment_resources("IM-0002")

    assert result is not None
    assert result["files"] == {"anchor": master_path, "meta": None, "logs": []}


# ---------------------------------------------------------------------------
# Indexed investment resolution
# ---------------------------------------------------------------------------


def test_get_investment_resources_indexed_with_meta_and_logs(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    anchor = _write_investment(
        data_dir, usi_inv_id="rp_101", dev_slug="dev-a", inv_slug="inv-one", portal="rp", portal_id="101"
    )
    meta = _write_json(anchor.parent / "meta_rp_101.json", {"score": 4.2})
    log_file = _write_json(anchor.parent / "deletion_list.json", {"paths": ["x.jpg"]})
    resolver = _make_resolver(isolated_runtime)
    assert resolver.build_index() == 1

    result = resolver.get_investment_resources("rp_101")

    assert result == {
        "id": "rp_101",
        "type": "investment",
        "base_dir": data_dir / "dev-a" / "inv-one",
        "files": {
            "anchor": anchor,
            "meta": meta,
            "logs": [log_file],
        },
        "images_dir": isolated_runtime["usi_dir"] / "dev-a" / "inv-one",
        "metadata": {
            "portal": "rp",
            "portal_id": "101",
            "developer_slug": "dev-a",
            "investment_slug": "inv-one",
            "slug": "dev-a/inv-one",
        },
    }


def test_get_investment_resources_indexed_meta_precedes_legacy_ratings(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    anchor = _write_investment(data_dir, usi_inv_id="rp_102", portal="rp", portal_id="102")
    meta = _write_json(anchor.parent / "meta_rp_102.json", {"source": "new"})
    _write_json(anchor.parent / "ratings_rp_102.json", {"source": "legacy"})
    resolver = _make_resolver(isolated_runtime)
    resolver.build_index()

    result = resolver.get_investment_resources("rp_102")

    assert result is not None
    assert result["files"]["meta"] == meta


def test_get_investment_resources_indexed_legacy_ratings_fallback(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    anchor = _write_investment(data_dir, usi_inv_id="rp_103", portal="rp", portal_id="103")
    legacy_meta = _write_json(anchor.parent / "ratings_rp_103.json", {"score": 3.0})
    resolver = _make_resolver(isolated_runtime)
    resolver.build_index()

    result = resolver.get_investment_resources("rp_103")

    assert result is not None
    assert result["files"]["meta"] == legacy_meta


def test_get_investment_resources_indexed_without_meta_or_logs(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    _write_investment(data_dir, usi_inv_id="oto_204", portal="oto", portal_id="204")
    resolver = _make_resolver(isolated_runtime)
    resolver.build_index()

    result = resolver.get_investment_resources("oto_204")

    assert result is not None
    assert result["files"]["meta"] is None
    assert result["files"]["logs"] == []


def test_images_dir_replaces_usidata_substring_and_ignores_public_usi_dir(isolated_runtime):
    # SUSPECT: images_dir uses str(candidate_dir).replace("USIdata", "USI"), ignoring
    # self.public_usi_dir and replacing any occurrence of "USIdata" in the path.
    data_dir = isolated_runtime["data_dir"]
    _write_investment(
        data_dir, usi_inv_id="rp_105", dev_slug="USIdata-dev", inv_slug="inv-1", portal="rp", portal_id="105"
    )
    custom_usi = isolated_runtime["public"] / "CustomUSI"
    resolver = InvestmentIdentityResolver(data_dir, public_usi_dir=custom_usi)
    resolver.build_index()

    result = resolver.get_investment_resources("rp_105")

    assert result is not None
    assert result["images_dir"] == isolated_runtime["public"] / "USI" / "USI-dev" / "inv-1"


# ---------------------------------------------------------------------------
# Disk fallback (index empty)
# ---------------------------------------------------------------------------


def test_disk_fallback_resolves_unindexed_investment_and_metadata(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    resolver = _make_resolver(isolated_runtime)
    assert resolver.build_index() == 0  # initialize empty _index.json so fallback runs

    anchor = _write_investment(
        data_dir, usi_inv_id="oto_301", dev_slug="dev-b", inv_slug="inv-two", portal="oto", portal_id="301"
    )
    assert get_entry_by_id("oto_301") is None

    result = resolver.get_investment_resources("oto_301")

    assert result == {
        "id": "oto_301",
        "type": "investment",
        "base_dir": data_dir / "dev-b" / "inv-two",
        "files": {"anchor": anchor, "meta": None, "logs": []},
        "images_dir": isolated_runtime["usi_dir"] / "dev-b" / "inv-two",
        "metadata": {
            "portal": "oto",
            "portal_id": "301",
            "developer_slug": "dev-b",
            "investment_slug": "inv-two",
            "slug": "dev-b/inv-two",
        },
    }


def test_disk_fallback_prefers_candidate_with_master_id(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    resolver = _make_resolver(isolated_runtime)
    assert resolver.build_index() == 0

    _write_investment(
        data_dir,
        usi_inv_id="rp_401",
        dev_slug="dev-a",
        inv_slug="inv-plain",
        portal="rp",
        portal_id="401",
        master_id=None,
    )
    grouped_anchor = _write_investment(
        data_dir,
        usi_inv_id="rp_401",
        dev_slug="dev-z",
        inv_slug="inv-grouped",
        portal="rp",
        portal_id="401",
        master_id="IM-0010",
    )

    result = resolver.get_investment_resources("rp_401")

    assert result is not None
    assert result["base_dir"] == grouped_anchor.parent
    assert result["metadata"]["developer_slug"] == "dev-z"
    assert result["metadata"]["investment_slug"] == "inv-grouped"


def test_disk_fallback_skips_unreadable_json(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    resolver = _make_resolver(isolated_runtime)
    assert resolver.build_index() == 0

    bad_file = data_dir / "dev-a" / "corrupt" / "usi_rp_bad.json"
    bad_file.parent.mkdir(parents=True, exist_ok=True)
    bad_file.write_text("{broken json", encoding="utf-8")

    good_anchor = _write_investment(
        data_dir, usi_inv_id="rp_501", dev_slug="dev-b", inv_slug="inv-good", portal="rp", portal_id="501"
    )

    result = resolver.get_investment_resources("rp_501")

    assert result is not None
    assert result["files"]["anchor"] == good_anchor


def test_disk_fallback_accepts_usi_id_key(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    resolver = _make_resolver(isolated_runtime)
    assert resolver.build_index() == 0

    anchor = _write_json(
        data_dir / "dev-c" / "inv-legacy" / "usi_to_601.json",
        {
            "usi_id": "to_601",
            "developer_slug": "dev-c",
            "investment_slug": "inv-legacy",
            "portal": "to",
            "portal_id": "601",
            "sources": {"to": {"id": "601"}},
        },
    )

    result = resolver.get_investment_resources("to_601")

    assert result is not None
    assert result["id"] == "to_601"
    assert result["files"]["anchor"] == anchor
    assert result["metadata"] == {
        "portal": "to",
        "portal_id": "601",
        "developer_slug": "dev-c",
        "investment_slug": "inv-legacy",
        "slug": "dev-c/inv-legacy",
    }


def test_disk_fallback_skips_usi_dev_files(isolated_runtime):
    # SUSPECT: disk fallback checks `"usi_dev_" in usi_file.name` (substring match),
    # rather than checking a filename prefix.
    data_dir = isolated_runtime["data_dir"]
    resolver = _make_resolver(isolated_runtime)
    assert resolver.build_index() == 0

    _write_investment(
        data_dir,
        usi_inv_id="rp_701",
        dev_slug="dev-a",
        inv_slug="inv-dev",
        portal="rp",
        portal_id="701",
        filename="usi_dev_rp_701.json",
    )

    assert resolver.get_investment_resources("rp_701") is None


def test_get_investment_resources_unknown_id_returns_none(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    _write_investment(data_dir, usi_inv_id="rp_101", portal="rp", portal_id="101")
    resolver = _make_resolver(isolated_runtime)
    resolver.build_index()

    assert resolver.get_investment_resources("rp_unknown_999") is None


# ---------------------------------------------------------------------------
# Anchor fallback
# ---------------------------------------------------------------------------


def test_anchor_falls_back_to_first_sorted_usi_json(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    inv_dir = data_dir / "dev-a" / "inv-anchor"
    _write_json(inv_dir / "usi_beta.json", {"usi_inv_id": "rp_801"})
    alpha = _write_json(inv_dir / "usi_alpha.json", {"usi_inv_id": "rp_801"})
    get_investment_index().add_or_update(
        "rp_801",
        {
            "developer_slug": "dev-a",
            "investment_slug": "inv-anchor",
            "portal": "rp",
            "portal_id": "801",
            "file_path": "Public/USIdata/dev-a/inv-anchor/usi_rp_801.json",
        },
    )
    resolver = _make_resolver(isolated_runtime)

    result = resolver.get_investment_resources("rp_801")

    assert result is not None
    assert result["files"]["anchor"] == alpha


def test_anchor_is_none_when_directory_has_no_usi_json(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    inv_dir = data_dir / "dev-a" / "inv-empty"
    _write_json(inv_dir / "other.json", {"note": "not an anchor"})
    get_investment_index().add_or_update(
        "rp_802",
        {
            "developer_slug": "dev-a",
            "investment_slug": "inv-empty",
            "portal": "rp",
            "portal_id": "802",
            "file_path": "Public/USIdata/dev-a/inv-empty/usi_rp_802.json",
        },
    )
    resolver = _make_resolver(isolated_runtime)

    result = resolver.get_investment_resources("rp_802")

    assert result is not None
    assert result["base_dir"] == inv_dir
    assert result["files"]["anchor"] is None


def test_anchor_fallback_does_not_exclude_usi_dev_file(isolated_runtime):
    # SUSPECT: _map_resources_from_entry globs "usi_*.json" without filtering out "usi_dev_",
    # unlike disk fallback, so "usi_dev_extra.json" sorts before "usi_real.json" and wins.
    data_dir = isolated_runtime["data_dir"]
    inv_dir = data_dir / "dev-a" / "inv-dev-anchor"
    dev_file = _write_json(inv_dir / "usi_dev_extra.json", {"usi_dev_id": "DEV-1"})
    _write_json(inv_dir / "usi_real.json", {"usi_inv_id": "rp_803"})
    get_investment_index().add_or_update(
        "rp_803",
        {
            "developer_slug": "dev-a",
            "investment_slug": "inv-dev-anchor",
            "portal": "rp",
            "portal_id": "803",
            "file_path": "Public/USIdata/dev-a/inv-dev-anchor/usi_rp_803.json",
        },
    )
    resolver = _make_resolver(isolated_runtime)

    result = resolver.get_investment_resources("rp_803")

    assert result is not None
    assert result["files"]["anchor"] == dev_file


# ---------------------------------------------------------------------------
# Portal / portal_id derivation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sources", "expected_portal", "expected_pid"),
    [
        ({"to": {"id": "33"}, "oto": {"id": "22"}, "rp": {"id": "11"}}, "rp", "11"),
        ({"to": {"id": "33"}, "oto": {"id": "22"}}, "oto", "22"),
        ({"to": {"id": "33"}}, "to", "33"),
    ],
)
def test_portal_and_id_derived_from_sources_priority(
    isolated_runtime, sources, expected_portal, expected_pid
):
    data_dir = isolated_runtime["data_dir"]
    inv_dir = data_dir / "dev-s" / "inv-s"
    inv_dir.mkdir(parents=True)
    get_investment_index().add_or_update(
        "custom-901",
        {
            "developer_slug": "dev-s",
            "investment_slug": "inv-s",
            "sources": sources,
            "folder_path": "Public/USIdata/dev-s/inv-s",
        },
    )
    resolver = _make_resolver(isolated_runtime)

    result = resolver.get_investment_resources("custom-901")

    assert result is not None
    assert result["metadata"]["portal"] == expected_portal
    assert result["metadata"]["portal_id"] == expected_pid


def test_partial_portal_overwritten_by_sources_priority(isolated_runtime):
    # SUSPECT: When portal is set ("oto") but portal_id is None, `if not portal or not portal_id:`
    # iterates ("rp", "oto", "to") in fixed order and overwrites portal with "rp".
    data_dir = isolated_runtime["data_dir"]
    inv_dir = data_dir / "dev-s" / "inv-partial"
    inv_dir.mkdir(parents=True)
    get_investment_index().add_or_update(
        "custom-902",
        {
            "developer_slug": "dev-s",
            "investment_slug": "inv-partial",
            "portal": "oto",
            "portal_id": None,
            "sources": {"rp": {"id": "11"}, "oto": {"id": "22"}},
            "folder_path": "Public/USIdata/dev-s/inv-partial",
        },
    )
    resolver = _make_resolver(isolated_runtime)

    result = resolver.get_investment_resources("custom-902")

    assert result is not None
    assert result["metadata"]["portal"] == "rp"
    assert result["metadata"]["portal_id"] == "11"


@pytest.mark.parametrize(
    ("inv_id", "expected_portal", "expected_pid"),
    [
        ("rp_123", "rp", "123"),
        ("oto_4BHLS", "oto", "4BHLS"),
        ("to_77_extra", "to", "77_extra"),
    ],
)
def test_portal_and_id_derived_from_id_prefix(isolated_runtime, inv_id, expected_portal, expected_pid):
    data_dir = isolated_runtime["data_dir"]
    inv_dir = data_dir / "dev-id" / "inv-id"
    inv_dir.mkdir(parents=True)
    get_investment_index().add_or_update(
        inv_id,
        {
            "developer_slug": "dev-id",
            "investment_slug": "inv-id",
            "sources": {},
            "folder_path": "Public/USIdata/dev-id/inv-id",
        },
    )
    resolver = _make_resolver(isolated_runtime)

    result = resolver.get_investment_resources(inv_id)

    assert result is not None
    assert result["metadata"]["portal"] == expected_portal
    assert result["metadata"]["portal_id"] == expected_pid


def test_unknown_id_prefix_leaves_portal_none(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    inv_dir = data_dir / "dev-x" / "inv-x"
    inv_dir.mkdir(parents=True)
    get_investment_index().add_or_update(
        "xx_999",
        {
            "developer_slug": "dev-x",
            "investment_slug": "inv-x",
            "sources": {},
            "folder_path": "Public/USIdata/dev-x/inv-x",
        },
    )
    resolver = _make_resolver(isolated_runtime)

    result = resolver.get_investment_resources("xx_999")

    assert result is not None
    assert result["base_dir"] == inv_dir
    assert result["metadata"]["portal"] is None
    assert result["metadata"]["portal_id"] is None


# ---------------------------------------------------------------------------
# Entry path variants: file_path (rel/abs), folder_path (rel/abs), tech_manager
# ---------------------------------------------------------------------------


def test_entry_with_relative_file_path(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    inv_dir = data_dir / "dev-rel" / "inv-rel"
    inv_dir.mkdir(parents=True)
    get_investment_index().add_or_update(
        "rp_1001",
        {
            "developer_slug": "dev-rel",
            "investment_slug": "inv-rel",
            "portal": "rp",
            "portal_id": "1001",
            "file_path": "Public/USIdata/dev-rel/inv-rel/usi_rp_1001.json",
        },
    )
    resolver = _make_resolver(isolated_runtime)

    result = resolver.get_investment_resources("rp_1001")

    assert result is not None
    assert result["base_dir"] == inv_dir
    assert result["images_dir"] == isolated_runtime["usi_dir"] / "dev-rel" / "inv-rel"


def test_entry_with_absolute_file_path(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    inv_dir = data_dir / "dev-abs" / "inv-abs"
    inv_dir.mkdir(parents=True)
    get_investment_index().add_or_update(
        "rp_1002",
        {
            "developer_slug": "dev-abs",
            "investment_slug": "inv-abs",
            "portal": "rp",
            "portal_id": "1002",
            "file_path": str(inv_dir / "usi_rp_1002.json"),
        },
    )
    resolver = _make_resolver(isolated_runtime)

    result = resolver.get_investment_resources("rp_1002")

    assert result is not None
    assert result["base_dir"] == inv_dir
    assert result["images_dir"] == isolated_runtime["usi_dir"] / "dev-abs" / "inv-abs"


@pytest.mark.parametrize("use_absolute", [False, True])
def test_entry_with_folder_path_relative_and_absolute(isolated_runtime, use_absolute):
    data_dir = isolated_runtime["data_dir"]
    inv_dir = data_dir / "dev-fld" / "inv-fld"
    inv_dir.mkdir(parents=True)
    folder_val = str(inv_dir) if use_absolute else "Public/USIdata/dev-fld/inv-fld"
    get_investment_index().add_or_update(
        "oto_1003",
        {
            "developer_slug": "dev-fld",
            "investment_slug": "inv-fld",
            "portal": "oto",
            "portal_id": "1003",
            "folder_path": folder_val,
        },
    )
    resolver = _make_resolver(isolated_runtime)

    result = resolver.get_investment_resources("oto_1003")

    assert result is not None
    assert result["base_dir"] == inv_dir
    assert result["images_dir"] == isolated_runtime["usi_dir"] / "dev-fld" / "inv-fld"


def test_missing_file_path_dir_skips_folder_path_and_uses_tech_manager(isolated_runtime, tmp_path):
    # SUSPECT: folder_path sits inside `else:` of `if file_path:`, so a non-existent file_path
    # parent skips a valid folder_path and falls straight through to tech_manager.
    data_dir = isolated_runtime["data_dir"]
    valid_folder = data_dir / "dev-real" / "inv-real"
    valid_folder.mkdir(parents=True)
    tm_inv_dir = tmp_path / "tm_inv"
    tm_img_dir = tmp_path / "tm_img"
    tm_inv_dir.mkdir()
    tiny_tm = _TinyTechManager(tm_inv_dir, tm_img_dir)

    get_investment_index().add_or_update(
        "rp_1004",
        {
            "developer_slug": "dev-real",
            "investment_slug": "inv-real",
            "portal": "rp",
            "portal_id": "1004",
            "file_path": "Public/USIdata/missing/dir/usi_rp_1004.json",
            "folder_path": "Public/USIdata/dev-real/inv-real",
        },
    )
    resolver = _make_resolver(isolated_runtime, tech_manager=tiny_tm)

    result = resolver.get_investment_resources("rp_1004")

    assert result is not None
    assert result["base_dir"] == tm_inv_dir
    assert result["images_dir"] == tm_img_dir
    assert tiny_tm.calls == [("investment", "rp", "1004"), ("image", "rp", "1004")]


def test_entry_without_paths_falls_back_to_tech_manager(isolated_runtime, tmp_path):
    tm_inv_dir = tmp_path / "tm_only" / "inv"
    tm_img_dir = tmp_path / "tm_only" / "img"
    anchor = _write_json(tm_inv_dir / "usi_rp_1005.json", {"usi_inv_id": "rp_1005"})
    meta = _write_json(tm_inv_dir / "meta_rp_1005.json", {"score": 5})
    tiny_tm = _TinyTechManager(tm_inv_dir, tm_img_dir)
    resolver = _make_resolver(isolated_runtime, tech_manager=tiny_tm)

    result = resolver._map_resources_from_entry(
        {"usi_inv_id": "rp_1005", "developer_slug": "dev-tm", "investment_slug": "inv-tm"}
    )

    assert result is not None
    assert result["base_dir"] == tm_inv_dir
    assert result["images_dir"] == tm_img_dir
    assert result["files"]["anchor"] == anchor
    assert result["files"]["meta"] == meta
    assert tiny_tm.calls == [("investment", "rp", "1005"), ("image", "rp", "1005")]


def test_entry_without_paths_returns_none_when_tech_manager_returns_none(isolated_runtime):
    tiny_tm = _TinyTechManager(None, None)
    resolver = _make_resolver(isolated_runtime, tech_manager=tiny_tm)

    result = resolver._map_resources_from_entry({"usi_inv_id": "rp_1006"})

    assert result is None
    assert tiny_tm.calls == [("investment", "rp", "1006"), ("image", "rp", "1006")]


# ---------------------------------------------------------------------------
# Entry without usi_inv_id
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "entry",
    [
        {},
        {"usi_inv_id": None, "portal": "rp", "portal_id": "1"},
        {"usi_inv_id": "", "portal": "rp", "portal_id": "1"},
    ],
)
def test_map_resources_without_usi_inv_id_returns_none(isolated_runtime, entry):
    resolver = _make_resolver(isolated_runtime)

    assert resolver._map_resources_from_entry(entry) is None


# ---------------------------------------------------------------------------
# build_index, generate_deterministic_id, lazy tech_manager, slug formatting
# ---------------------------------------------------------------------------


def test_build_index_returns_int_and_populates_index(isolated_runtime):
    data_dir = isolated_runtime["data_dir"]
    _write_investment(data_dir, usi_inv_id="rp_1", dev_slug="dev-1", inv_slug="inv-1", portal="rp", portal_id="1")
    _write_investment(data_dir, usi_inv_id="oto_2", dev_slug="dev-2", inv_slug="inv-2", portal="oto", portal_id="2")
    _write_master("IM-0001", member_ids=["rp_1"])
    resolver = _make_resolver(isolated_runtime)

    count = resolver.build_index()

    assert type(count) is int
    assert count == 3
    assert get_entry_by_id("rp_1")["file_path"] == "Public/USIdata/dev-1/inv-1/usi_rp_1.json"
    assert get_entry_by_id("oto_2")["file_path"] == "Public/USIdata/dev-2/inv-2/usi_oto_2.json"
    assert get_entry_by_id("IM-0001")["usi_inv_id"] == "IM-0001"


def test_build_index_ignores_resolver_paths_and_uses_global_config(isolated_runtime, tmp_path):
    # SUSPECT: build_index passes (self.data_dir, self.public_usi_dir) to investment_index.rebuild,
    # which ignores both arguments and scans config.USI_DATA_DIR via the global singleton.
    other_data = tmp_path / "OtherPublic" / "USIdata"
    _write_investment(other_data, usi_inv_id="rp_99", dev_slug="d", inv_slug="i", portal="rp", portal_id="99")
    resolver = InvestmentIdentityResolver(other_data, tmp_path / "OtherPublic" / "USI")

    count = resolver.build_index()

    assert count == 0
    assert get_entry_by_id("rp_99") is None


@pytest.mark.parametrize(
    ("portal", "item_id", "expected"),
    [
        ("rp", "12345", "rp_12345"),
        ("oto", "4BHLS", "oto_4BHLS"),
        ("to", "abc-1", "to_abc-1"),
    ],
)
def test_generate_deterministic_id(isolated_runtime, portal, item_id, expected):
    resolver = _make_resolver(isolated_runtime)

    assert resolver.generate_deterministic_id(portal, item_id) == expected


def test_tech_manager_property_is_lazy_and_cached(isolated_runtime):
    resolver = _make_resolver(isolated_runtime)
    assert resolver._tech_manager is None

    tm1 = resolver.tech_manager
    tm2 = resolver.tech_manager

    assert isinstance(tm1, TechnicalDataManager)
    assert tm1.config.public_dir == isolated_runtime["public"]
    assert tm1 is tm2


def test_tech_manager_property_returns_injected_instance(isolated_runtime):
    tiny_tm = _TinyTechManager(None, None)
    resolver = _make_resolver(isolated_runtime, tech_manager=tiny_tm)

    assert resolver.tech_manager is tiny_tm


def test_metadata_slug_formats_missing_slugs_as_none_string(isolated_runtime, tmp_path):
    # SUSPECT: metadata["slug"] formats f"{developer_slug}/{investment_slug}" without
    # guarding None values, resulting in "None/None".
    tm_inv_dir = tmp_path / "tm_none_slug"
    tm_inv_dir.mkdir()
    tiny_tm = _TinyTechManager(tm_inv_dir, tmp_path / "tm_none_img")
    resolver = _make_resolver(isolated_runtime, tech_manager=tiny_tm)

    result = resolver._map_resources_from_entry({"usi_inv_id": "rp_50"})

    assert result is not None
    assert result["metadata"]["developer_slug"] is None
    assert result["metadata"]["investment_slug"] is None
    assert result["metadata"]["slug"] == "None/None"
