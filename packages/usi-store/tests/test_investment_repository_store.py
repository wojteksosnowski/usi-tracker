import json
import pytest
from usi_store.investment_repository import InvestmentRepositoryStore


class DictResolver:
    """Real DI resolver: maps ids to resource dicts."""

    def __init__(self, resources):
        self.resources = resources

    def get_investment_resources(self, system_id):
        return self.resources.get(system_id)


def _make(tmp_path, meta=True, sid="USI-1"):
    d = tmp_path / "dev" / "inv"
    d.mkdir(parents=True)
    anchor = d / "usi_rp_1.json"
    metaf = d / "meta_rp_1.json" if meta else None
    repo = InvestmentRepositoryStore(
        DictResolver({sid: {"files": {"anchor": anchor, "meta": metaf}}}), tmp_path)
    return repo, d, anchor


VALID = {"usi_inv_id": "USI-1", "investment_slug": "s", "developer_slug": "d", "name": "Złota"}


def test_json_roundtrip(tmp_path):
    repo, d, anchor = _make(tmp_path)
    assert repo.get_investment_json("USI-1") is None  # file absent
    repo.save_investment_json("USI-1", VALID)
    assert json.loads(anchor.read_text(encoding="utf-8")) == VALID
    assert repo.get_investment_json("USI-1") == VALID


def test_get_json_unknown_id_is_none(tmp_path):
    repo, _, _ = _make(tmp_path)
    assert repo.get_investment_json("NOPE") is None


@pytest.mark.parametrize("missing", ["usi_inv_id", "investment_slug", "developer_slug"])
def test_save_validation_writes_nothing(tmp_path, missing):
    repo, d, _ = _make(tmp_path)
    data = {k: v for k, v in VALID.items() if k != missing}
    with pytest.raises(ValueError, match=missing):
        repo.save_investment_json("USI-1", data)
    assert list(d.iterdir()) == []


def test_anchor_path_override(tmp_path):
    repo, d, anchor = _make(tmp_path)
    other = tmp_path / "other.json"
    repo.save_investment_json("UNRESOLVED", VALID, anchor_path=other)
    assert json.loads(other.read_text(encoding="utf-8")) == VALID
    assert not anchor.exists()


def test_save_unresolved_raises(tmp_path):
    repo, _, _ = _make(tmp_path)
    with pytest.raises(FileNotFoundError):
        repo.save_investment_json("NOPE", VALID)


def test_ratings_read_save_with_meta(tmp_path):
    repo, d, _ = _make(tmp_path)
    assert repo.get_ratings("USI-1") == {}
    repo.save_ratings("USI-1", {"score": 5})
    assert json.loads((d / "meta_rp_1.json").read_text(encoding="utf-8")) == {"score": 5}
    assert repo.get_ratings("USI-1") == {"score": 5}


def test_ratings_meta_name_derived_from_anchor(tmp_path):
    repo, d, _ = _make(tmp_path, meta=False)
    repo.save_ratings("USI-1", {"score": 3})
    assert json.loads((d / "meta_rp_1.json").read_text(encoding="utf-8")) == {"score": 3}


def test_ratings_master_skipped_and_unknown_id(tmp_path):
    repo, d, _ = _make(tmp_path)
    repo.save_ratings("IM-7", {"x": 1})
    repo.save_ratings("NOPE", {"x": 1})
    assert list(d.iterdir()) == []
    assert repo.get_ratings("NOPE") == {}


def test_poi_roundtrip(tmp_path):
    repo, d, _ = _make(tmp_path)
    assert repo.get_poi_data("USI-1") is None
    assert repo.get_poi_data("NOPE") is None
    repo.save_poi_data("USI-1", {"poi": ["a"]})
    assert json.loads((d / "reports_poi.json").read_text(encoding="utf-8")) == {"poi": ["a"]}
    assert repo.get_poi_data("USI-1") == {"poi": ["a"]}


def test_deletion_roundtrip_and_legacy_list(tmp_path):
    repo, d, _ = _make(tmp_path)
    assert repo.get_deleted_items("USI-1") == []
    repo.mark_as_deleted("USI-1", ["a", "b"])
    saved = json.loads((d / "deletion_list.json").read_text(encoding="utf-8"))
    assert saved["paths"] == ["a", "b"] and "updated_at" in saved
    assert repo.get_deleted_items("USI-1") == ["a", "b"]
    (d / "deletion_list.json").write_text(json.dumps(["x", "y"]), encoding="utf-8")
    assert repo.get_deleted_items("USI-1") == ["x", "y"]


def test_deleted_items_unknown_id_suspect_unbound_local(tmp_path):
    # SUSPECT (pinned, do not fix here): the except handler references
    # `deletion_file`, which is unbound when the id cannot be resolved.
    repo, _, _ = _make(tmp_path)
    with pytest.raises(UnboundLocalError):
        repo.get_deleted_items("NOPE")
