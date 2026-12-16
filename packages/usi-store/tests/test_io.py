import json
import pytest
from usi_store.io import write_json_atomically


def _tmps(d):
    return [p.name for p in d.iterdir() if ".tmp" in p.name]


def test_roundtrip_non_ascii_raw_bytes(tmp_path):
    f = tmp_path / "a.json"
    assert write_json_atomically(f, {"ulica": "Złota"}) is True
    raw = f.read_bytes()
    assert "Złota".encode("utf-8") in raw
    assert b"\\u0142" not in raw
    assert json.loads(raw.decode("utf-8")) == {"ulica": "Złota"}


def test_creates_parent_dirs(tmp_path):
    f = tmp_path / "x" / "y" / "z.json"
    assert write_json_atomically(f, {"k": 1}) is True
    assert json.loads(f.read_text("utf-8")) == {"k": 1}


def test_overwrites_existing(tmp_path):
    f = tmp_path / "a.json"
    f.write_text('{"old": true}')
    assert write_json_atomically(f, {"new": 2}, indent=0)
    assert json.loads(f.read_text()) == {"new": 2}
    assert _tmps(tmp_path) == []


def test_target_is_directory_non_strict_false_strict_raises(tmp_path):
    target = tmp_path / "dir.json"
    target.mkdir()
    assert write_json_atomically(target, {"a": 1}) is False
    with pytest.raises(OSError):
        write_json_atomically(target, {"a": 1}, strict=True)
    assert _tmps(tmp_path) == []


def test_serialization_failure_keeps_old_content_and_no_tmp(tmp_path):
    f = tmp_path / "a.json"
    f.write_text('{"keep": "me"}')
    assert write_json_atomically(f, {"bad": object()}) is False
    with pytest.raises(TypeError):
        write_json_atomically(f, {"bad": object()}, strict=True)
    assert json.loads(f.read_text()) == {"keep": "me"}
    assert _tmps(tmp_path) == []
