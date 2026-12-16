import logging
from pathlib import Path
from usi_store.investment_repository import InvestmentRepositoryStore

logger = logging.getLogger("USIWorker.InvestmentRepo")


class InvestmentRepository(InvestmentRepositoryStore):
    """App-level repository: file-storage core lives in usi_store; this adds index/master-coupled methods."""

    def get_all_system_ids(self) -> list[str]:
        """Pobiera wszystkie identyfikatory inwestycji z indeksu."""
        from python_worker.investment_index import get_investment_index, load
        idx = get_investment_index()
        # Jeśli indeks w pamięci jest pusty, wymusza ładowanie
        entries = idx.get_all() if getattr(idx, "_index", None) else load(self.data_dir)
        return [entry.get("usi_inv_id") for entry in entries if entry.get("usi_inv_id")]

    def get_master_data(self, master_id: str, inv_dir: Path) -> tuple[list, str | None]:
        """
        Wczytuje plik master z USImaster/ i zwraca wzbogaconą listę members.
        Każdy member: {usi_inv_id, name, portal} — dane z gorącego indeksu RAM.
        """
        from python_worker.investment_merger import InvestmentMerger
        im = InvestmentMerger(self.data_dir)
        master_data, _ = im._load_master_file(master_id)

        if not master_data:
            return [], None

        raw_members = master_data.get("members", [])
        if not raw_members:
            return [], None

        # Wzbogacenie o name/portal z gorącego indeksu RAM (O(1) per member)
        from python_worker.investment_index import get_investment_index
        idx = get_investment_index()

        enriched = []
        for m in raw_members:
            uid = m.get("usi_inv_id")
            if not uid:
                continue
            entry = idx.get_by_id(uid) or {}
            enriched.append({
                "usi_inv_id": uid,
                "name": entry.get("name") or uid,
                "portal": entry.get("portal"),
                "investment_slug": entry.get("investment_slug"),
            })

        master_usi_inv_id = enriched[0]["usi_inv_id"] if enriched else None
        return enriched, master_usi_inv_id

