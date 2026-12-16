# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Primal rules

1. Delegate implementation to sub-agents. Do small reads, greps, test/build runs and git yourself.
2. For implementation use the `worker` agent (`.claude/agents/worker.md`, Sonnet). Use Haiku (`model: haiku`) for I/O, code search and git.
3. A `worker` may spawn its own sub-agents only for large, self-contained parts of its task — never for small tasks.

## Kontekst

- Szukanie: Graphify / `grep -n`, potem `Read` z zakresem; bez `cat` całych plików.
- `git diff --stat` przed diffem, diff tylko wskazanych plików; z testów i logów CI tylko błędy i podsumowanie.
- Diagnoza na > 3 pliki lub szeroki przegląd (to nie „small read”): agent `Explore` (`model: haiku`), raport ≤ 30 linii.
- Jeden temat na sesję; po commicie `/clear`.

## Commands

Always use the project venv (`./venv/bin/python`).

- Run UI: `./start-ui.sh` (or `./venv/bin/python -m python_worker.main ui`)
- CLI entry point: `python -m python_worker.main {discover,update-inv,update-dev,download-raw,rebuild-from-raw,rebuild-index,rebuild-masters,repair-missing-images,...}` (see `--help`)
- Rebuild investment list index (`Public/USIdata/_index.json`): `./venv/bin/python -m python_worker.main rebuild-index` — needed after batch repairs that skip the index
- Tests (default run excludes `live`): `./venv/bin/python -m pytest` ; single test: `./venv/bin/python -m pytest tests/test_x.py::test_name`
- Live E2E (hits vendors, needs `SCRAPERAPI_KEY`, takes ~7–10 min): `./venv/bin/python -m pytest -m live tests/test_e2e_live.py -k images`
- Lint CSS: `./lint-styles.sh`; Python lint config is ruff (line-length 120)
- Update the scrapers library: `scripts/update_scrapers.sh` (only sanctioned way; it reinstalls `packages/usi-scrapers` editable and verifies the import path)
- Runtime diagnostics: use the `usi-tracker-diagnostics` MCP tools (`inspect_investment`, `check_missing_images`, `get_index_stats`, `tail_logs`) instead of ad-hoc scripts. Architecture queries: Graphify MCP, `repository_id: wojteksosnowski/usi-tracker`.

Config comes from `python_worker/.env` (`SCRAPERAPI_KEY`, `HERE_API_KEY` — import fails without it, `USI_ROOT` = data root containing `Public/`). `logs/` must exist.

## Architecture

Tracker is a thin orchestrator over the `usi-scrapers` library, which does all vendor I/O (rp = RynekPierwotny, oto = Otodom, to = TabelaOfert). The library is **vendored in `packages/usi-scrapers`** and installed editable into the venv. Never put `../usi-scrapers` on `sys.path` — an old external copy once shadowed it and silently disabled image fixes. `tests/test_scrapers_library_path.py` guards this.

Data flow ("pobieranie"): UI job (`api/blueprints/investments.py`) → `InvestmentSyncService.process_batch` (`services/investment_sync.py`) → `ScraperGateway` (`services/scraper_gateway.py`) → library `process_batch_ingest` saves `raw_<portal>_<id>.json`; per item `_finalize_batch_item` runs `transform_to_unified` (mapping in `packages/usi-scrapers/usi_scrapers/schemas/portal_data_mapping.json` + `transformers.py`) → `adapters/merger.py` `Merger.merge` → `ImageSyncService` downloads images into `Public/USI/` → `usi_<portal>_<id>.json` saved → index updated.

Data store (file based, under `Public/`): `USIdata/<dev>/<inv>/` holds `raw_*.json` + canonical `usi_*.json`; `USI/` holds images; `USIdev/` developer profiles; masters (`IM-*`) group the same investment across portals. Paths are resolved from IDs via the identity/resource resolvers (`services/investment_identity.py`, `TechnicalDataManager`), never from slugs (ID-only rule).

Image URLs flow: raw → `image_urls` (ordered, cover first) → `image_paths` (`/Public/USI/...`) → `photos` (`/api/image/...`, resolved in `services/image_resolver.py`). A record with `image_urls` but empty `image_paths` means the download step failed. Raw shapes drift over time per vendor (e.g. RP gallery items are `{image}`, `{image_url}` or both); compare a fresh raw against old ones when a vendor changes. Vendors may serve one image in several resolutions under one filename (TO `scale_N`) — the largest is kept.

## Project rules (from `.agents/AGENTS.md` and GEMINI.md)

- Tests: no mocks/`patch` of internal logic, no tautological tests; use real data/`tmp_path` or `@pytest.mark.live`. A live test must not pass on the first lucky item — verify every fetched offer against an oracle computed independently from raw.
- When one record is reported broken, scan the whole DB for the same problem.
- Don't declare a goal complete until the real record, files on disk and tests confirm it; report blockers instead.
- Scripts that loop over records must print progress.
- UI: actions/toggles/filters/back go in the global `ActionBar`, view titles in `NavbarTitle` (`getTitle()` in `app.jsx`); views don't render their own `<h1>` or duplicate controls.
- Flask: `use_reloader=False`; lazy-init heavy services (no module-level instantiation in blueprints); UI server must not start crawlers; `/api/image/` responses need `Cache-Control: public, max-age=604800, immutable`.
- Keep conservative fetch delays (≥2s) for portal scrapers; wrap filesystem scans in error handling (symlink cycles, dangling links).
