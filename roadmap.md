# Roadmap — pozostałe prace po audycie (fazy 0–4)

Stan na 2026-12-16. Fazy 0–4 audytu są zrobione (konsolidacja `usi-scrapers`, higiena repo, zależności,
obsługa błędów, testy). Poniżej to, co zostało. Szczegóły historyczne: `git log` (commity `chore:`, `fix(api):`, `test+fix:`).

## Do zrobienia ręcznie (właściciel repo)
- [ ] Skasować repo GitHub `wojteksosnowski/usi-scrapers` (wymaga `gh auth refresh -h github.com -s delete_repo`).
- [ ] Po upewnieniu się, że niepotrzebne: usunąć `../usi-scrapers-final.bundle` (pełna historia starego repo,
      w tym 2 commity, których nie było na GitHubie) oraz `../usi-tracker-archive/` (przeniesione skrypty jednorazowe).
- [ ] Zdecydować o `.github/` (workflowy Gemini: dispatch/review/triage/invoke). Są ignorowane w `.gitignore`;
      odblokować tylko jeśli mają działać na sekretach repo.
- [ ] Zdecydować o `forgetable/` (śledzony katalog: audyty, testy smoke, zrzuty HTML, hacki `sys.path`;
      `.gitignore` ma literówkę `forgettable/`). Prawdopodobnie do usunięcia.
- [ ] Własne, niezacommitowane zmiany: `.agents/AGENTS.md`, `.claude/settings.local.json`,
      `python_worker/api/blueprints/investments.py` (refaktor handlerów merge/unmerge), `portal_matcher.py`, `stage_detector.py`.
      `stage_detector.py` wygląda na martwy kod (brak importów) — do potwierdzenia.

## Testy (faza 4 — niedokończone)
- [ ] `packages/usi-scrapers/tests`: mocki logiki wewnętrznej (`test_api.py` ~80 trafień, `test_health_check.py`,
      `test_fetcher.py`, `test_scraper_otodom.py`, `test_scraper_rp.py`, `test_manager_image_aggregation.py`).
- [ ] `tests/test_here_service.py`: `requests-mock` z odpowiedzią zawierającą dokładnie asertowane współrzędne
      (tautologia). Zamienić na zapisaną prawdziwą odpowiedź HERE i oczekiwania liczone niezależnie.
- [ ] `tests/test_index_deferred_saves.py` (szpieg na prawdziwą metodę), `tests/test_investment_cache_rigor.py`,
      `tests/test_api_deep_validation.py`: pozostałe `monkeypatch.setattr` na kodzie wewnętrznym.
- [ ] `tests/test_jobs_live_state.py`: `_get_sync` podmieniane fabryką zwracającą prawdziwy serwis — rozważyć wstrzykiwanie przez `api/services.py`.
- [ ] Fixtury nazwane `test_*` (`tests/test_api_deep_validation.py::test_env`, `packages/usi-scrapers/tests/test_fetcher.py`) — zmienić nazwy.
- [ ] Skipy: `packages/usi-scrapers/tests/test_import_usimaster.py` (m.in. stały skip „flaky”), `tests/test_filesystem_sabotage.py`,
      `tests/test_database_images_integrity.py` — sprawdzić, czy da się je włączyć.
- [ ] `ScraperGateway.process_batch` / `discover_investments` bez testu offline na prawdziwej bibliotece
      (obecnie tylko live i atrapa granicy w `tests/helpers_sync.py`).
- [ ] Testy end-to-end endpointów `/poi/...` (błąd ImportError z `poi.py` naprawiony, jest tylko test fabryki).

## Błędy i ryzyka znalezione, niezałatwione
- [ ] `DeveloperRepository._inv_index_data` / `_inv_by_portal_id` cache'owane na zawsze w instancji (`hasattr` bez
      unieważniania) — liczniki inwestycji deweloperów mogą być nieaktualne po zmianach w indeksie.
- [ ] Cache'e na poziomie klasy/modułu (`DeveloperIndexer._dev_id_cache`, `_global_identifiers_cache`,
      `InvestmentIndex._instance`) nie są kluczowane katalogiem — ryzyko przy wielu katalogach danych.
- [ ] `write_json_atomically(strict=True)` włączone tylko w repozytoriach inwestycji i deweloperów; pozostałe wywołania
      (`portal_matcher.py`, `mcp_server.py`, `stage_detector.py`, `investment_index.py:79`) nadal ignorują błąd zapisu.
- [ ] `python_worker/mcp_server.py` i dwa `except Exception: pass` w `investment_merger.py` (ścieżki zdjęć) nadal połykają błędy bez logu.
- [ ] `url_parser.py` używa teraz parsera biblioteki (wcześniej zawsze lokalny fallback przez błędny import `LIB_PATH`).
      Zachowanie dla `developer_indexer` i `portal_matcher` sprawdzone tylko testami jednostkowymi — przejść `-m live` / rebuild na realnych danych.
- [ ] `config.py`: `load_dotenv` i tworzenie katalogów nadal przy imporcie; docelowo obiekt `Settings` tworzony w punkcie wejścia.

## Duplikaty i architektura (faza 5 — zrobiona w większości)
Zrobione: jedna reguła `usi_dev_id` (`services/developer_id_resolution.py`), indeks deweloperów w jednym module
(`developer_index`, w tym `get_shared_developer_index`), ścieżka i prefiks mastera w `config`, usunięte martwe
`MatchingService`, `_inv_matches_dev`, `find_by_portal_id`, legacy `InvestmentGroupService` + `POST /investments/group-records`.
- [ ] **Dane: osierocone `usi_dev_id` (wymaga Twojej zgody na zapis w `USIdata`).** Niezależny skan plików `USIdev`:
      878 rekordów (572 różne id) ma `usi_dev_id`, którego nie ma w żadnym pliku dewelopera. Zrobione (za zgodą): 18 plików
      z hashowym id Otodom (kopia: `../usi-tracker-archive/usidata-orphan-dev-fix-*`, manifest w środku). Ich starsze
      rodzeństwo (numeryczne id Otodom, ten sam `usi_inv_id`) nadal wskazuje osierocone id i to je czyta indeks.
      Suchy przebieg dla całej reszty (id dewelopera z `developer_id` w `raw_*.json` obok rekordu, wyszukanie po ID):
      - **447** do naprawy, id z raw wskazuje istniejącego dewelopera i slug się zgadza: `../usi-tracker-archive/usidata-dangling-dev-plan/plan-447-apply.json`
      - **386** deweloper o tym id portalu nie istnieje w `USIdev` (trzeba go zarejestrować, nie przepiąć)
      - **7** id z raw wskazuje dewelopera o innym slugu (ocena ręczna), **13** raw bez id dewelopera, **25** brak raw
      - lista niezastosowanych (431): `.../hold-431-not-applied.json`
      Zastosowanie planu = zmiana jednego pola `usi_dev_id` w 447 plikach + jeden zapis `_index.json` (po kopii zapasowej obu).
- [ ] **Dane: 4 pliki legacy `master_IM-*.json`** w `USIdata/` (stary format po usuniętym `InvestmentGroupService`);
      aplikacja ich nie czyta (prawdziwe mastery: `USImaster/inv_master_*.json`, 829). Sprawdzić, czy wskazują grupy
      nieobecne w `USImaster/`, i zdecydować: przenieść do nowego formatu albo usunąć.
- [ ] `investment_merger.py`: lokalne `_atomic_write` / `_read_json` dublują `write_json_atomically` i istniejące czytniki.
- [ ] `investment_index.py` liczy ścieżkę mastera od `DROPBOX_PATH` (2 miejsca), reszta kodu od `PUBLIC_USI_DIR`
      (`config.usi_master_dir()`); w testach `DROPBOX_PATH` nie jest izolowany. Wymaga spójnej bazy ścieżek względnych w `file_path`.
- [ ] `DeveloperManager` to w ~70% cienkie delegatory do repozytorium/indexera/mergera (`developer_manager.py`) — rozważyć
      wstrzykiwanie zależności zamiast fasady.
- [ ] `developer_merge_manager` i `investment_merger` (scalanie deweloperów vs inwestycji) to różne domeny, nie duplikaty;
      wspólne tylko wzorce zapisu i logów. Nie scalać.

## Testy a prawdziwe dane
- [x] Strażnik w `tests/conftest.py`: sesja kończy się błędem, jeśli jakikolwiek plik w prawdziwym `USIdata` zmieni się podczas
      testów (wyłączenie: `USI_ALLOW_REAL_DATA_CHANGES=1`, gdy w tle działa UI/crawler). Konfiguracja katalogów jest domyślnie
      przekierowana poza prawdziwe dane.
- [ ] W `USIdata/test-dev/` leżą od 3 czerwca 2026 logi z wcześniejszych przebiegów testów (`dev_log.txt`,
      `test-inv/processing_log_test-inv.txt`); bez rekordów i bez wpisu w indeksie. Nie usuwane. Do skasowania po Twojej decyzji.
- [ ] `DeveloperRepository` loguje `Failed to enrich developer DEV-… maximum recursion depth exceeded` dla kilku deweloperów
      (m.in. DEV-41970, DEV-26904, DEV-42908) — pętla w wzbogacaniu danymi mastera; do zbadania.

## Skrypty i narzędzia
- [ ] `scripts/audit_*.py`, `check_external_images.py`, `verify_local_images.py`, `verify_missing_status.py`:
      narzędzia tylko do odczytu, częściowo zastąpione narzędziami MCP `usi-tracker-diagnostics` — zdecydować, co zostaje.
- [ ] `scripts/build_amenity_catalog.py` nie ma `--help` (uruchomienie z `--help` wykonuje skrypt).

## Pakowanie / monorepo (faza 6, opcjonalna)
- [ ] `packages/usi-geo` (klient HERE, klucz wstrzykiwany) → `usi-store` (indeks/repozytorium, root wstrzykiwany) → `usi-merge`.
- [ ] Docelowo `apps/tracker/`, jeden `pyproject.toml` / workspace, jedna lista zależności (obecnie `pyproject.toml` +
      `python_worker/requirements.txt` pilnowane testem `tests/test_dependency_consistency.py`).
- [ ] `portal_matcher` zostaje w aplikacji. `ui/` jako statyczne zasoby, bez budowania.
