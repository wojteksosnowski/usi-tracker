"""Rebuild every index entry with images_count == 0 from local raw (images re-downloaded). Progress to stdout."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from python_worker.services.investment_service import InvestmentService

idx = json.loads(Path("Public/USIdata/_index.json").read_text(encoding="utf-8"))
ids = [e.get("usi_inv_id") or e.get("id") for e in idx.get("entries", idx) if e.get("images_count", 0) == 0]
ids = [i for i in ids if i and not i.startswith("IM-")]
svc, ok, fail = InvestmentService(), 0, []
for n, i in enumerate(ids, 1):
    print(f"[{n}/{len(ids)} ({n*100/len(ids):.0f}%)] {i}", flush=True)
    try:
        if svc.update_investment(i, use_local_raw=True, skip_images=False, skip_index=True, skip_log=True):
            ok += 1
        else:
            fail.append(i)
    except Exception as e:
        fail.append(f"{i}: {e}")
print(f"Done. ok={ok} failed={len(fail)}", flush=True)
print(*fail, sep="\n")
