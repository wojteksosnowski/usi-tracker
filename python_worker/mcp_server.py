"""Zero-dependency stdio MCP (Model Context Protocol) server for usi-tracker monitoring and diagnostics."""

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent


def _json_response(req_id: Any, result: Any) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _json_error(req_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _tool_result(data: Any, is_error: bool = False) -> Dict[str, Any]:
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2)
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def get_index_stats(base_dir: Path = ROOT_DIR) -> Dict[str, Any]:
    """Return statistics for investment and developer indexes."""
    inv_index_path = base_dir / "Public" / "USIdata" / "_index.json"
    dev_index_path = base_dir / "Public" / "USIdev" / "_dev_index.json"

    stats: Dict[str, Any] = {}
    for name, path in [("investment_index", inv_index_path), ("developer_index", dev_index_path)]:
        if not path.exists():
            stats[name] = {"exists": False, "path": str(path)}
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            count = len(data) if isinstance(data, (list, dict)) else 0
            mtime = datetime.fromtimestamp(path.stat().st_mtime).isoformat()
            stats[name] = {"exists": True, "count": count, "updated_at": mtime, "path": str(path)}
        except Exception as e:
            stats[name] = {"exists": True, "error": str(e), "path": str(path)}
    return stats


def check_missing_images(limit: int = 20, base_dir: Path = ROOT_DIR) -> Dict[str, Any]:
    """Find investments with 0 images in usi_*.json whose raw_*.json contains image URLs."""
    data_dir = base_dir / "Public" / "USIdata"
    if not data_dir.exists():
        return {"error": f"Directory not found: {data_dir}"}

    no_img = 0
    affected: List[Dict[str, str]] = []
    for dirpath, _, filenames in os.walk(data_dir, followlinks=True):
        for fn in filenames:
            if not (fn.startswith("usi_") and fn.endswith(".json")):
                continue
            p = os.path.join(dirpath, fn)
            try:
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
            except Exception:
                continue
            if d.get("images_count", 0) == 0 and not d.get("image_paths"):
                no_img += 1
                for rfn in filenames:
                    if rfn.startswith("raw_") and rfn.endswith(".json"):
                        try:
                            with open(os.path.join(dirpath, rfn), encoding="utf-8") as rf:
                                rd = json.load(rf)
                            if (
                                (rd.get("_raw_gallery") or {}).get("gallery")
                                or rd.get("gallery")
                                or rd.get("images")
                                or rd.get("photos")
                            ):
                                if len(affected) < limit:
                                    affected.append({
                                        "usi_inv_id": d.get("usi_inv_id") or fn[4:-5],
                                        "path": os.path.relpath(dirpath, data_dir),
                                    })
                                break
                        except Exception:
                            pass
    return {"total_no_images": no_img, "affected_with_raw_images_sample": affected}


def inspect_investment(system_id: str, base_dir: Path = ROOT_DIR) -> Dict[str, Any]:
    """Inspect a single investment by system_id (e.g. rp_20808)."""
    data_dir = base_dir / "Public" / "USIdata"
    target_name = f"usi_{system_id}.json"
    for dirpath, _, filenames in os.walk(data_dir, followlinks=True):
        if target_name in filenames:
            p = Path(dirpath) / target_name
            d = json.loads(p.read_text(encoding="utf-8"))
            raw_files = [fn for fn in filenames if fn.startswith("raw_") and fn.endswith(".json")]
            return {
                "usi_inv_id": d.get("usi_inv_id"),
                "name": d.get("name"),
                "developer": d.get("developer"),
                "usi_dev_id": d.get("usi_dev_id"),
                "images_count": d.get("images_count", 0),
                "image_urls_count": len(d.get("image_urls") or []),
                "image_paths_count": len(d.get("image_paths") or []),
                "raw_files": raw_files,
                "audit_history_tail": (d.get("audit") or {}).get("history", [])[-5:],
                "dir": str(dirpath),
            }
    return {"error": f"Investment {system_id} not found"}


def tail_logs(log_name: str = "worker.log", lines: int = 50, level: Optional[str] = None, base_dir: Path = ROOT_DIR) -> Dict[str, Any]:
    """Read the last N lines of a log file in logs/."""
    allowed = {"worker.log", "ui_errors.log"}
    if log_name not in allowed:
        return {"error": f"Invalid log_name. Allowed: {sorted(allowed)}"}
    log_path = base_dir / "logs" / log_name
    if not log_path.exists():
        return {"error": f"Log file not found: {log_path}"}
    all_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    if level:
        all_lines = [ln for ln in all_lines if level.upper() in ln]
    return {"log_name": log_name, "lines": all_lines[-lines:]}


def check_scrapers_health() -> Dict[str, Any]:
    """Check usi-scrapers availability and version."""
    try:
        import usi_scrapers
        return {
            "available": True,
            "version": getattr(usi_scrapers, "__version__", "unknown"),
            "location": str(Path(usi_scrapers.__file__).resolve()),
        }
    except Exception as e:
        return {"available": False, "error": str(e)}


TOOLS = [
    {
        "name": "get_index_stats",
        "description": "Get statistics for USI investment and developer indexes.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "check_missing_images",
        "description": "Audit investments with 0 images in usi_*.json whose raw_*.json contains image URLs.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "default": 20}},
        },
    },
    {
        "name": "inspect_investment",
        "description": "Inspect a single investment by system_id (e.g. rp_20808).",
        "inputSchema": {
            "type": "object",
            "properties": {"system_id": {"type": "string"}},
            "required": ["system_id"],
        },
    },
    {
        "name": "tail_logs",
        "description": "Read last N lines from logs/worker.log or logs/ui_errors.log.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "log_name": {"type": "string", "enum": ["worker.log", "ui_errors.log"], "default": "worker.log"},
                "lines": {"type": "integer", "default": 50},
                "level": {"type": "string"},
            },
        },
    },
    {
        "name": "check_scrapers_health",
        "description": "Check usi-scrapers library availability and version.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def handle_request(req: Dict[str, Any], base_dir: Path = ROOT_DIR) -> Optional[Dict[str, Any]]:
    """Handle a single JSON-RPC 2.0 MCP request."""
    method = req.get("method")
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "initialize":
        return _json_response(req_id, {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "usi-tracker-diagnostics", "version": "1.0.0"},
        })
    if method == "notifications/initialized":
        return None
    if method == "tools/list":
        return _json_response(req_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            if name == "get_index_stats":
                return _json_response(req_id, _tool_result(get_index_stats(base_dir=base_dir)))
            if name == "check_missing_images":
                return _json_response(req_id, _tool_result(check_missing_images(limit=args.get("limit", 20), base_dir=base_dir)))
            if name == "inspect_investment":
                return _json_response(req_id, _tool_result(inspect_investment(args["system_id"], base_dir=base_dir)))
            if name == "tail_logs":
                return _json_response(req_id, _tool_result(tail_logs(
                    log_name=args.get("log_name", "worker.log"),
                    lines=args.get("lines", 50),
                    level=args.get("level"),
                    base_dir=base_dir,
                )))
            if name == "check_scrapers_health":
                return _json_response(req_id, _tool_result(check_scrapers_health()))
            return _json_error(req_id, -32601, f"Unknown tool: {name}")
        except Exception as e:
            return _json_response(req_id, _tool_result(str(e), is_error=True))
    return _json_error(req_id, -32601, f"Method not found: {method}")


def main() -> None:
    """Run stdio JSON-RPC 2.0 loop."""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as e:
            sys.stdout.write(json.dumps(_json_error(None, -32700, f"Parse error: {e}")) + "\n")
            sys.stdout.flush()
            continue
        resp = handle_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
