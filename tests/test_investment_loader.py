import json

from python_worker.services.investment_loader import load_investment


def test_load_investment_fails_without_id_or_file(isolated_runtime):
    assert load_investment() is None


def test_load_investment_fails_on_legacy_id(isolated_runtime):
    assert load_investment(system_id="legacy_123", data_dir=isolated_runtime["data_dir"],
                           public_usi_dir=isolated_runtime["usi_dir"]) is None


def test_load_investment_resolves_system_id_to_the_record_on_disk(isolated_runtime):
    data_dir, usi_dir = isolated_runtime["data_dir"], isolated_runtime["usi_dir"]
    inv_dir = data_dir / "dev" / "inv"
    inv_dir.mkdir(parents=True)
    (inv_dir / "raw_rp_123.json").write_text(json.dumps({"id": 123, "name": "Raw name"}), encoding="utf-8")
    (inv_dir / "usi_rp_123.json").write_text(
        json.dumps({"name": "Test Inv", "usi_inv_id": "rp_123", "developer_slug": "dev", "investment_slug": "inv"}),
        encoding="utf-8")
    decoy = data_dir / "dev" / "other"                       # a different investment must not be returned
    decoy.mkdir()
    (decoy / "raw_rp_999.json").write_text(json.dumps({"id": 999}), encoding="utf-8")
    (decoy / "usi_rp_999.json").write_text(json.dumps({"name": "Decoy", "usi_inv_id": "rp_999"}), encoding="utf-8")

    result = load_investment(system_id="rp_123", data_dir=data_dir, public_usi_dir=usi_dir)

    assert result is not None
    assert result["name"] == "Test Inv"
    assert result["usi_inv_id"] == "rp_123"


def test_load_investment_returns_none_for_unknown_id(isolated_runtime):
    assert load_investment(system_id="rp_424242", data_dir=isolated_runtime["data_dir"],
                           public_usi_dir=isolated_runtime["usi_dir"]) is None
