from pathlib import Path


def test_runtime_uses_vendored_usi_scrapers():
    import python_worker.config  # noqa: F401  (must not shadow the library)
    import usi_scrapers

    vendored = Path(__file__).resolve().parent.parent / "packages" / "usi-scrapers"
    assert Path(usi_scrapers.__file__).resolve().is_relative_to(vendored.resolve()), usi_scrapers.__file__
