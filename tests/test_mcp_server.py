"""Unit tests for python_worker.mcp_server."""

import json

import pytest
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


@pytest.fixture
def image_server():
    """A real local HTTP server serving one real JPEG: stands in for the vendor CDN (the only external boundary)."""
    import io
    import random
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from PIL import Image

    rnd = random.Random(7)
    img = Image.new("RGB", (96, 96))
    img.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(96 * 96)])
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    payload = buf.getvalue()
    assert len(payload) > 1024

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_repair_investment_images(isolated_runtime, image_server):
    tmp_path = isolated_runtime["public"].parent
    inv_dir = isolated_runtime["data_dir"] / "dev" / "inv"
    inv_dir.mkdir(parents=True)
    (inv_dir / "raw_rp_20756.json").write_text(json.dumps({"id": 20756}), encoding="utf-8")
    anchor = inv_dir / "usi_rp_20756.json"
    anchor.write_text(
        json.dumps({"usi_inv_id": "rp_20756", "image_urls": [f"{image_server}/1.jpg"], "image_paths": [], "images_count": 0}),
        encoding="utf-8",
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
    assert len(saved["image_paths"]) == 1 and saved["images_count"] == 1
    on_disk = isolated_runtime["public"] / saved["image_paths"][0].split("/Public/", 1)[-1]
    assert on_disk.is_file() and on_disk.stat().st_size > 1024
    assert on_disk.read_bytes()[:3] == b"\xff\xd8\xff"            # a real JPEG was downloaded
