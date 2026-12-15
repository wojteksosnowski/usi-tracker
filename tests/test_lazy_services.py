"""Importing the API must not instantiate services nor require HERE_API_KEY."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run(code: str, **env):
    full_env = {**os.environ, **env}
    return subprocess.run([sys.executable, "-I", "-c", code], cwd=ROOT, env=full_env,
                          capture_output=True, text=True, timeout=120)


def test_import_without_here_key_creates_no_services_and_fails_only_on_use():
    code = (
        "import python_worker.ui_server\n"
        "from python_worker.api import services\n"
        "assert services._instances == {}, services._instances\n"
        "try:\n"
        "    services.get_here_service()\n"
        "except RuntimeError as e:\n"
        "    assert 'HERE_API_KEY' in str(e)\n"
        "else:\n"
        "    raise SystemExit('expected RuntimeError for missing HERE_API_KEY')\n"
    )
    r = _run(code, HERE_API_KEY="")
    assert r.returncode == 0, r.stderr[-800:]


def test_poi_blueprint_resolves_investment_service():
    # Regression: poi.py imported a non-existent `investment_service` from the investments blueprint.
    from python_worker.api.blueprints import poi
    from python_worker.services.investment_service import InvestmentService

    assert isinstance(poi._get_investment_service(), InvestmentService)


def test_importing_main_has_no_side_effects():
    code = (
        "import sys, logging\n"
        "out, err, handlers = sys.stdout, sys.stderr, list(logging.getLogger().handlers)\n"
        "import python_worker.main\n"
        "assert sys.stdout is out and sys.stderr is err, 'stdio replaced at import'\n"
        "assert list(logging.getLogger().handlers) == handlers, 'logging configured at import'\n"
    )
    r = _run(code)
    assert r.returncode == 0, r.stderr[-800:]
