"""Developer merge / ID-conflict behaviour against real files (DeveloperManager on tmp_path, no mocks)."""
import pytest

from python_worker import developer_index
from python_worker.developer_manager import DeveloperManager
from python_worker.services.developer_resolver import DeveloperResolver
from python_worker.services.investment_identity import InvestmentIdentityResolver


@pytest.fixture
def dm(isolated_runtime):
    dev_dir = isolated_runtime["public"] / "USIdev"
    dev_dir.mkdir(exist_ok=True)
    return DeveloperManager(isolated_runtime["data_dir"], dev_dir)


def _dev(dev_id, slug, **extra):
    return {"usi_dev_id": dev_id, "developer_slug": slug, "name": slug, "suggestions": [], **extra}


class TestDeveloperMergeManagerRobustness:

    def test_merge_makes_target_count_investments_of_both_and_refreshes_index(self, dm, isolated_runtime):
        """investments_count is derived from real investments: after a merge the target owns both developers'
        investments (2 + 1) and the index entries of BOTH developers are refreshed."""
        import json
        from pathlib import Path
        import python_worker.investment_index as inv_index

        real_counters = Path(__file__).resolve().parent.parent / "python_worker" / "data" / "usi_counters.json"
        counters_before = real_counters.read_bytes()

        data_dir, usi_dir = isolated_runtime["data_dir"], isolated_runtime["usi_dir"]
        for inv_id, vendor in (("5001", "111"), ("5002", "111"), ("6001", "222")):
            portal = "rp" if vendor == "111" else "oto"
            folder = data_dir / f"dev-{vendor}" / f"inv-{inv_id}"
            folder.mkdir(parents=True)
            (folder / f"raw_{portal}_{inv_id}.json").write_text(json.dumps({"id": inv_id}), encoding="utf-8")
            (folder / f"usi_{portal}_{inv_id}.json").write_text(json.dumps({
                "usi_inv_id": f"{portal}_{inv_id}", "name": f"Inv {inv_id}",
                "usi_dev_id": "DEV-TARGET" if vendor == "111" else "DEV-SOURCE",   # as set by the developer backfill
                "developer_slug": f"dev-{vendor}", "investment_slug": f"inv-{inv_id}",
                "sources": {portal: {"id": inv_id, "vendor_id" if portal == "rp" else "agency_id": vendor}},
            }), encoding="utf-8")
        inv_index.rebuild(data_dir, usi_dir)

        dm.create_developer_file(_dev("DEV-TARGET", "target-slug", portal_mapping={"rp": {"id": "111"}}))
        dm.create_developer_file(_dev("DEV-SOURCE", "source-slug", portal_mapping={"oto": {"agency_id": "222"}}))
        developer_index.rebuild(dm.repo.data_dir, dm.repo.dev_dir)
        assert DeveloperManager(data_dir, dm.repo.dev_dir).get_developer_by_id("DEV-TARGET")["investments_count"] == 2

        assert dm.merge_by_id("DEV-TARGET", "DEV-SOURCE") is True

        fresh = DeveloperManager(data_dir, dm.repo.dev_dir)               # new instance: no per-repo caches
        assert fresh.get_developer_by_id("DEV-TARGET")["investments_count"] == 3
        by_id = {e["usi_dev_id"]: e for e in developer_index.load(dm.repo.dev_dir)}
        assert set(by_id) == {"DEV-TARGET", "DEV-SOURCE"}
        assert fresh.get_developer_by_id("DEV-SOURCE").get("master_id")
        assert real_counters.read_bytes() == counters_before                # tests must not bump the real id counters

    @pytest.mark.parametrize("virtual_side", ["target", "source"])
    def test_should_block_merge_if_either_developer_is_marked_as_virtual(self, dm, virtual_side):
        """A virtual agency hub can never be merged: refused, and nothing changes on disk."""
        dm.create_developer_file(_dev("DEV-A", "dev-a", investments_count=1, is_virtual=virtual_side == "target"))
        dm.create_developer_file(_dev("DEV-B", "dev-b", investments_count=2, is_virtual=virtual_side == "source"))
        before = {i: dm.get_developer_by_id(i) for i in ("DEV-A", "DEV-B")}

        assert dm.merge_by_id("DEV-A", "DEV-B") is False

        for dev_id, snapshot in before.items():
            assert dm.get_developer_by_id(dev_id) == snapshot


class TestDeveloperResolverConflictRobustness:

    def test_backfill_should_merge_instead_of_stealing_mapping(self, dm, isolated_runtime):
        """Two different developers behind one investment (rp vendor 111 + oto agency 222) must be merged
        through the official merge path, never silently re-mapped."""
        dm.create_developer_file(_dev("DEV-TARGET", "target-dev", portal_mapping={"rp": {"id": "111"}}))
        dm.create_developer_file(_dev("DEV-CONFLICT", "conflict-dev", portal_mapping={"oto": {"agency_id": "222"}}))
        developer_index.rebuild(dm.repo.data_dir, dm.repo.dev_dir)

        identity = InvestmentIdentityResolver(isolated_runtime["data_dir"], isolated_runtime["usi_dir"])
        resolver = DeveloperResolver(developer_manager=dm, identity_resolver=identity)
        unified = {"sources": {"rp": {"vendor_id": "111"}, "oto": {"agency_id": "222"}}}

        resolver.backfill_developer_mapping(system_id="INV-999", new_unified=unified)

        conflict = dm.get_developer_by_id("DEV-CONFLICT")
        target = dm.get_developer_by_id("DEV-TARGET")
        assert conflict.get("master_id"), "conflicting developer was not merged (mapping silently stolen/ignored)"
        assert conflict["master_id"] == target.get("master_id")
        assert unified["usi_dev_id"] == "DEV-TARGET"
