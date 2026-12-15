"""The version in log lines, in the package and in pyproject.toml must be the same single number."""
import tomllib
from pathlib import Path

import usi_scrapers
from usi_scrapers.logger import get_logger


def test_logger_package_and_pyproject_versions_agree():
    pyproject = tomllib.loads((Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8"))
    declared = pyproject["project"]["version"]
    assert usi_scrapers.__version__ == declared
    assert get_logger("x").extra["version"] == declared
