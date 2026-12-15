"""Guards against dependency-list drift and against a stale local URL parser."""
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _names(specs):
    out = set()
    for spec in specs:
        spec = spec.split("#")[0].strip()
        if spec:
            out.add(re.split(r"[<>=!~ \[;]", spec, maxsplit=1)[0].lower().replace("_", "-"))
    return out


def test_requirements_are_declared_in_pyproject():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    declared = _names(project["dependencies"]) | _names(project["optional-dependencies"]["dev"])
    required = _names((ROOT / "python_worker" / "requirements.txt").read_text(encoding="utf-8").splitlines())
    assert required <= declared, f"in requirements.txt but not in pyproject.toml: {sorted(required - declared)}"


def test_pyproject_uses_standard_build_backend():
    build = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["build-system"]
    assert build["build-backend"] == "setuptools.build_meta"


def test_url_parser_parses_with_library_ids():
    from python_worker.url_parser import parse_url

    parsed = parse_url("https://www.otodom.pl/pl/oferta/3-pokoje-59-84-m-balkon-parkowe-zlotniki-ID4BHLS")
    assert parsed["type"] == "otodom"
    assert parsed["otodom_id"] == "4BHLS"  # only the library parser extracts this; the old local fallback did not
