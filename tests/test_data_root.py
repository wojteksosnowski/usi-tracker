"""USI_ROOT: the data-root setting and the stored (root-relative) index paths."""
import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def test_usi_root_env_drives_all_data_dirs(tmp_path):
    env = {k: v for k, v in os.environ.items()
           if k not in ("USI_ROOT", "DROPBOX_PATH", "USI_DATA_DIR", "PUBLIC_USI_DIR", "USI_DEV_DIR")}
    env["USI_ROOT"] = str(tmp_path)
    code = ("from python_worker import config as c;"
            "print(c.USI_DATA_DIR);print(c.USI_DEV_DIR);print(c.usi_master_dir());print(c.CSV_PATH)")
    out = subprocess.run([sys.executable, "-c", code], cwd=REPO, env=env, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    lines = out.stdout.strip().splitlines()[-4:]
    assert lines == [str(tmp_path / "Public" / "USIdata"), str(tmp_path / "Public" / "USIdev"),
                     str(tmp_path / "Public" / "USImaster"),
                     str(tmp_path / "reference-data" / "coda" / "USImaster.csv")]


def test_index_file_paths_are_relative_to_root(isolated_runtime, tmp_path):
    from python_worker import investment_index as idx

    inv_dir = isolated_runtime["data_dir"] / "dev" / "inv"
    inv_dir.mkdir(parents=True)
    master_dir = tmp_path / "Public" / "USImaster"
    master_dir.mkdir(parents=True)
    base = {"usi_dev_id": "DEV-0001", "developer_name": "Dev", "name": "Inv", "location": {}}
    (inv_dir / "usi_rp_9001.json").write_text(json.dumps(
        {**base, "usi_inv_id": "INV-0001", "portal": "rp", "portal_id": "9001"}), encoding="utf-8")
    (master_dir / "inv_master_IM-0001.json").write_text(json.dumps(
        {**base, "master_id": "IM-0001", "usi_inv_id": "IM-0001"}), encoding="utf-8")

    assert idx.rebuild() >= 2
    index = idx.get_investment_index()
    inv = index.get_by_id("INV-0001")
    master = index.get_by_id("IM-0001")
    assert inv["file_path"] == "Public/USIdata/dev/inv/usi_rp_9001.json"
    assert master["file_path"] == "Public/USImaster/inv_master_IM-0001.json"
    assert not os.path.isabs(inv.get("folder_path", ""))

    assert idx.upsert(isolated_runtime["data_dir"], None, inv_id="INV-0001") is not False
    assert idx.upsert(isolated_runtime["data_dir"], None, inv_id="IM-0001") is not False
    assert index.get_by_id("INV-0001")["file_path"] == "Public/USIdata/dev/inv/usi_rp_9001.json"
    assert index.get_by_id("IM-0001")["file_path"] == "Public/USImaster/inv_master_IM-0001.json"
