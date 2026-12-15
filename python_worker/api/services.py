"""Lazily created, process-wide services shared by the API blueprints.

Nothing is instantiated at import time. Tests inject real instances built on
temporary directories with :func:`override` and clean up with :func:`reset`.
"""
import threading
from pathlib import Path

_lock = threading.RLock()
_instances: dict[str, object] = {}


def _build(name: str):
    from python_worker.config import HERE_API_KEY, PUBLIC_USI_DIR, USI_DATA_DIR, USI_DEV_DIR

    if name == "developer_manager":
        from python_worker.developer_manager import DeveloperManager
        return DeveloperManager(USI_DATA_DIR, USI_DEV_DIR)
    if name == "developer_service":
        from python_worker.services.developer_service import DeveloperService
        return DeveloperService(Path(USI_DATA_DIR), Path(USI_DEV_DIR))
    if name == "investment_service":
        from python_worker.services.investment_service import InvestmentService
        return InvestmentService(Path(USI_DATA_DIR), Path(PUBLIC_USI_DIR))
    if name == "here_maps_service":
        from python_worker.services.here_maps_service import HereMapsService
        if not HERE_API_KEY:
            raise RuntimeError("Brak zmiennej środowiskowej HERE_API_KEY (wymagana przez usługi HERE)")
        return HereMapsService(HERE_API_KEY)
    raise KeyError(name)


def _get(name: str):
    with _lock:
        if name not in _instances:
            _instances[name] = _build(name)
        return _instances[name]


def get_developer_manager():
    return _get("developer_manager")


def get_developer_service():
    return _get("developer_service")


def get_investment_service():
    return _get("investment_service")


def get_here_service():
    return _get("here_maps_service")


def override(name: str, instance: object) -> None:
    """Replace a service with a ready instance (tests, alternative data dirs)."""
    with _lock:
        _instances[name] = instance


def reset() -> None:
    with _lock:
        _instances.clear()
