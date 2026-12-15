"""Unit tests for python_worker.mcp_server."""

import json
from pathlib import Path

from python_worker.mcp_server import handle_request


def test_initialize_and_tools_list():
    init_resp = handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init_resp["result"]["serverInfo"]["name"] == "usi-tracker-diagnostics"

    list_resp = handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    names = [t["name"] for t in list_resp["result"]["tools"]]
    assert "get_index_stats" in names
    assert "inspect_investment" in names
    assert "tail_logs" in names


def test_get_index_stats_and_tail_logs(tmp_path: Path):
    (tmp_path / "Public" / "USIdata").mkdir(parents=True)
    (tmp_path / "Public" / "USIdev").mkdir(parents=True)
    (tmp_path / "Public" / "USIdata" / "_index.json").write_text(json.dumps([{"id": "1"}]), encoding="utf-8")
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "worker.log").write_text("INFO ok\nERROR boom\n", encoding="utf-8")

    stats_resp = handle_request(
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_index_stats", "arguments": {}}},
        base_dir=tmp_path,
    )
    stats = json.loads(stats_resp["result"]["content"][0]["text"])
    assert stats["investment_index"]["count"] == 1
    assert stats["developer_index"]["exists"] is False

    logs_resp = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "tail_logs", "arguments": {"log_name": "worker.log", "level": "ERROR"}},
        },
        base_dir=tmp_path,
    )
    logs = json.loads(logs_resp["result"]["content"][0]["text"])
    assert logs["lines"] == ["ERROR boom"]


def test_inspect_investment(tmp_path: Path):
    inv_dir = tmp_path / "Public" / "USIdata" / "dev" / "inv"
    inv_dir.mkdir(parents=True)
    (inv_dir / "usi_rp_20808.json").write_text(
        json.dumps({"usi_inv_id": "rp_20808", "name": "Fifna Kamienica", "images_count": 5}),
        encoding="utf-8",
    )
    (inv_dir / "raw_rp_20808.json").write_text("{}", encoding="utf-8")

    resp = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "inspect_investment", "arguments": {"system_id": "rp_20808"}},
        },
        base_dir=tmp_path,
    )
    data = json.loads(resp["result"]["content"][0]["text"])
    assert data["name"] == "Fifna Kamienica"
    assert data["images_count"] == 5
    assert data["raw_files"] == ["raw_rp_20808.json"]


def test_repair_investment_images(tmp_path: Path, monkeypatch):
    inv_dir = tmp_path / "Public" / "USIdata" / "dev" / "inv"
    inv_dir.mkdir(parents=True)
    anchor = inv_dir / "usi_rp_20756.json"
    anchor.write_text(
        json.dumps({"usi_inv_id": "rp_20756", "image_urls": ["https://example.com/1.jpg"], "image_paths": [], "images_count": 0}),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "python_worker.services.investment_identity.InvestmentIdentityResolver.get_investment_resources",
        lambda self, sid: {
            "id": sid,
            "base_dir": inv_dir,
            "images_dir": tmp_path / "Public" / "USI" / "dev" / "inv",
            "files": {"anchor": anchor},
            "metadata": {"portal": "rp", "portal_id": "20756", "developer_slug": "dev", "investment_slug": "inv"},
        },
    )
    def fake_save_images(self, urls, portal, pid, target_dir=None):
        img_dir = target_dir or (tmp_path / "Public" / "USI" / "dev" / "inv")
        img_dir.mkdir(parents=True, exist_ok=True)
        (img_dir / "1.jpg").write_bytes(b"fake-jpeg-data")
        return ["1.jpg"]

    monkeypatch.setattr(
        "python_worker.services.scraper_gateway.ScraperGateway.save_images",
        fake_save_images,
    )

    resp = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "repair_investment_images", "arguments": {"system_id": "rp_20756"}},
        },
        base_dir=tmp_path,
    )
    data = json.loads(resp["result"]["content"][0]["text"])
    assert data["status"] == "repaired"
    assert data["images_count"] == 1
    saved = json.loads(anchor.read_text(encoding="utf-8"))
    assert saved["image_paths"] == ["/Public/USI/dev/inv/1.jpg"]
