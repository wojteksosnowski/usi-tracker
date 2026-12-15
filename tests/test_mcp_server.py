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
