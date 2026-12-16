# Project-Scoped Rules for USI Tracker

- **Progress Reporting in Console**: Whenever creating or modifying scripts that operate on lists of files/records (e.g. bulk processors, index builders, backfills), always include a clear progress reporting mechanism to the console/stdout (e.g., using `tqdm`, custom logs every N steps, or percentage progress indicators).

- **Updating Scrapers Dependency**: The default and mandatory method to update the `usi-scrapers` library in this project is to run the helper script `scripts/update_scrapers.sh`. Never manually run raw pip installs or pull updates without this script.


- **UI Controls Placement**: Buttons that perform actions or change view presentation (grid/list toggles, filters, back, refresh) go in the global `ActionBar`; view titles go in `NavbarTitle` (`getTitle()` in `app.jsx`). Views must not render their own `<h1>`, back buttons, or controls duplicating ActionBar. Share state through the DataBus. See `GEMINI.md` (Shell Layout Pattern).

- **MCP Diagnostics & Architecture (`usi-tracker-diagnostics` & `graphify`)**:
  - Use the local `usi-tracker-diagnostics` MCP server (`./venv/bin/python -m python_worker.mcp_server`) for runtime diagnostics (`get_index_stats`, `check_missing_images`, `inspect_investment`, `tail_logs`, `check_scrapers_health`) instead of writing ad-hoc inspection scripts.
  - Use the `graphify` MCP server (`repository_id: "wojteksosnowski/usi-tracker"`) for architectural queries, dependency/coupling analysis (`graphify_patterns`, `graphify_rank_files`, `query_graph`) before large refactors.

- **Zakaz mocków i tautologii w testach**: W nowych i modyfikowanych testach bezwzględnie zakazuje się używania `MagicMock`/`patch` do zaślepiania logiki wewnętrznej oraz pisania testów tautologicznych. Testy muszą operować na realnych strukturach danych (`tmp_path`, prawdziwe pliki JSON) lub na żywych wywołaniach (`@pytest.mark.live`).

- **Globalna weryfikacja przy błędzie jednostkowym**: Gdy zgłoszony zostanie błąd dotyczący jednego rekordu (np. brak zdjęć, błędne mapowanie, brakujące pole), należy **zawsze** przeskanować pozostałe rekordy w bazie danych pod kątem występowania tego samego problemu.

- **Zakaz przedwczesnego `GOAL_COMPLETE`**: Nigdy nie oznaczaj zadania `/goal` jako ukończonego (`<!-- GOAL_COMPLETE -->`), dopóki docelowy rekord i testy E2E nie potwierdzą faktycznego spełnienia celu (np. fizyczne pliki na dysku, `images_count > 0` w JSON i odpowiedź HTTP 200). Jeśli problem nadal występuje, zgłoś blokadę wprost zamiast oznaczać cel jako ukończony.
