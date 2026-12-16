# TEMPORARY re-export: portal_matcher.py and stage_detector.py (off-limits during slice 1) still import from here.
# Delete this file once they import `usi_store.io` directly.
from usi_store.io import write_json_atomically  # noqa: F401
