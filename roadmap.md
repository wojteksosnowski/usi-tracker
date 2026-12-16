# Roadmap — pozostałe prace po audycie (fazy 0–4)

Stan na 2026-12-16. Fazy 0–4 audytu są zrobione (konsolidacja `usi-scrapers`, higiena repo, zależności,
obsługa błędów, testy). Poniżej to, co zostało. Szczegóły historyczne: `git log` (commity `chore:`, `fix(api):`, `test+fix:`).

## Do zrobienia ręcznie (właściciel repo)
- [ ] `python_worker/.env`: usunąć nieużywane już linie `DROPBOX_PATH=…` (kod czyta teraz `USI_ROOT`, domyślnie korzeń repo — ta sama
      wartość), `DROPBOX_ACCESS_TOKEN=…` (nigdzie nieużywany) i komentarze o Dropboxie. Plik zawiera klucze, więc go nie edytowałem.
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
- [x] **Dane: osierocone `usi_dev_id` — naprawione za zgodą 455 z 878** (kopie + manifesty w `../usi-tracker-archive/`:
      `usidata-orphan-dev-fix-*` 18, `usidata-dangling-dev-fix-2026…005714` 447, `usidata-dangling-dev-fix-sibling-*` 8;
      zmieniane tylko pole `usi_dev_id`, jeden zapis `_index.json` po kopii). Pozostaje **423 rekordów** z id wskazującym
      nieistniejącego dewelopera, bez jednoznacznego dowodu (plan/lista: `../usi-tracker-archive/usidata-dangling-dev-plan/`):
      - 302 dewelopera o id portalu z raw nie ma w `USIdev` → trzeba go zarejestrować (nowe rekordy w `USIdev`), nie przepinać
      - 78 portalu TO (raw ma id, brak dewelopera), 23 bez raw, 13 raw bez id dewelopera, 7 slug się nie zgadza
- [ ] **Dane: 1920 rekordów w `USIdata` w ogóle nie ma `usi_dev_id`** (z 9498). Nie badane; `_build_index_entry` próbuje je
      uzupełnić z `sources`, ale większość ma tylko id oferty. Rozważyć uzupełnienie z `raw_*.json` jak wyżej (ID-only).
- [ ] **Dane: 4 pliki legacy `master_IM-*.json`** w `USIdata/` (stary format po usuniętym `InvestmentGroupService`);
      aplikacja ich nie czyta (prawdziwe mastery: `USImaster/inv_master_*.json`, 829). Sprawdzić, czy wskazują grupy
      nieobecne w `USImaster/`, i zdecydować: przenieść do nowego formatu albo usunąć.
- [ ] `investment_merger.py`: lokalne `_atomic_write` / `_read_json` dublują `write_json_atomically` i istniejące czytniki.
- [x] `investment_index.py` liczy ścieżkę mastera przez `config.usi_master_dir()`; korzeń danych to `config.USI_ROOT` (izolowany w testach).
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
- [x] `packages/usi-geo` (klient HERE, klucz i `base_url`/`timeout` wstrzykiwane; 20 testów + 1 live) — zrobione.
- [ ] `usi-store` (indeks/repozytorium, katalog główny wstrzykiwany):
      - [x] plaster 1: `usi_store.io.write_json_atomically` i `usi_store.geo.distance_km` (bez zależności od `python_worker`, 12 testów).
      - [ ] `python_worker/utils.py` to tymczasowy re-export; usunąć, gdy `portal_matcher.py:251` i `stage_detector.py:107`
            (Twoje niezacommitowane pliki) zaimportują `usi_store.io`.
      - [x] plaster 2: silnik pliku indeksu deweloperów w `usi_store.developer_index` (wstrzykiwane `enrich` i `get_developer`,
            `dev_dir` jako parametr); `python_worker/developer_index.py` to cienki adapter o tych samych nazwach. Czysty ruch kodu,
            podejrzane zachowania bez zmian (patrz niżej). Zweryfikowano: te same sumy kontrolne prawdziwych indeksów przed/po.
      - [x] plaster 3: silnik indeksu inwestycji w `usi_store.investment_index.InvestmentIndexStore` (stan, trwałość, wyszukiwania,
            wstrzykiwane `scan`); w `python_worker/investment_index.py` zostają singleton `InvestmentIndex(InvestmentIndexStore)`,
            `_build_index_entry`, skan katalogów i `upsert`/`remove`. Czysty ruch kodu; zachowanie na prawdziwym indeksie identyczne
            (9 pozycji porównanych). Testy pinujące: `tests/test_investment_index_engine.py` (12) + `packages/usi-store/tests/test_investment_index.py` (14).
      - [x] plaster 4a: rdzeń `InvestmentRepository` w `usi_store.investment_repository.InvestmentRepositoryStore` (duck-typed resolver);
            w aplikacji zostają `get_all_system_ids` i `get_master_data`. Czysty ruch, ciała metod identyczne.
    - [x] plaster 4b: warstwa plików `DeveloperRepository` w `usi_store.developer_repository.DeveloperRepositoryStore` (ścieżki, logi,
            dev masters, `create_developer_file`, wyszukiwanie po id); w aplikacji zostają `generate_usi_id`, `save_raw_json`/
            `save_dev_raw_json` (`usi_scrapers`), `save_discovery_snapshot`/`get_total_pending_count` (`DeveloperManager`),
            `list_developers`, `_enrich_with_master` i helpery `_inv_*` (indeks inwestycji). Jedyny nowy szew: `_upsert_index`.
- [ ] **Podejrzane zachowania `InvestmentIdentityResolver` (testy: `tests/test_investment_identity.py`, 43; nie zmieniane):**
      - gałąź `IM-*` kończy się przed sprawdzeniem `meta` i `deletion_list.json` (zawsze `meta=None`, `logs=[]`).
      - `images_dir` to ścieżka z podmienionym każdym wystąpieniem `"USIdata"` na `"USI"`, ignorując `public_usi_dir`.
      - fallback z dysku wyklucza `usi_dev_` w nazwie, a globowanie kotwicy w `_map_resources_from_entry` już nie.
      - częściowo znany `portal` bez `portal_id` jest nadpisywany przez `sources` (kolejność `rp`, `oto`, `to`).
      - nieistniejący `file_path` pomija `folder_path` (gałąź `else`) i od razu schodzi do `tech_manager`.
      - `build_index()` ignoruje `data_dir`/`public_usi_dir` (globalny singleton indeksu).
      - `metadata["slug"]` dla brakujących slugów daje `"None/None"`.
      - luka testu: wyłączenie sortowania „kandydat z `master_id` najpierw" nie wywraca żadnego testu (kolejność `rglob` bywa przypadkowo poprawna).
- [ ] **Podejrzane zachowania `DeveloperRepository` (testy: `tests/test_developer_repository.py`, 44; nie zmieniane):**
      - `_dev_file_path(slug)` i `create_developer_file()` szukają `usi_dev_*_{slug}.json`, a plik powstaje jako `usi_dev_{portal}_{portal_id}.json`;
        kolejne wywołania bez `usi_dev_id` alokują nowe id. Brak `portal_mapping` zapisuje `usi_dev_unknown_unknown.json`.
      - `create_developer_file()` zastępuje `portal_mapping` zamiast scalać portale; dla portalu `to` lookup używa `agency_id`, a nazwa pliku `id`.
      - `save_discovery_snapshot()` sprawdza `dev.get("directory")`, którego `get_developer_by_id()` nigdy nie ustawia (fallback `dev_dir/<id>/discovery.json`);
        `_find_anchor_by_id()` ignoruje płaskie `dev_dir/usi_dev_*.json`.
      - `list_developers(only_merged=True)` zawiera niescalonych deweloperów, jeśli mają jakikolwiek wpis w `portal_mapping`.
      - `_enrich_with_master`: placeholder `{"_inferred": True}` wnioskowany z inwestycji dziecka jest truthy, więc prawdziwy
        `portal_mapping` dziecka nigdy nie jest kopiowany do mastera.
- [ ] **Podejrzane zachowania `InvestmentRepository` (testy: `tests/test_investment_repository.py`, 36; nie zmieniane):**
      - `get_deleted_items` dla nieznanego id: `_get_dir_from_system_id` rzuca `FileNotFoundError` przed przypisaniem `deletion_file`,
        a `except Exception` loguje `deletion_file` -> `UnboundLocalError` zamiast zwrotu `[]` (prawdziwy błąd).
      - `get_ratings("IM-...")` zawsze `{}`, nawet gdy master ma oceny inline (resolver zwraca `meta=None`).
      - `get_master_data(master_id, inv_dir)`: argument `inv_dir` nieużywany; `InvestmentMerger._load_master_file` tworzy katalog
        `USImaster/` jako efekt uboczny wyszukiwania nieznanego mastera.
- [ ] **Podejrzane zachowania `developer_index` (testy: `tests/test_developer_index_engine.py`, 27; nie zmieniane):**
      - `rebuild()` i `remove()` nie unieważniają cache `load()` (w przeciwieństwie do `upsert()`); poprawność zależy od zmiany `mtime`.
      - cache `load_master_index()` kluczowany samym `mtime`, bez ścieżki (kolizja dla dwóch katalogów deweloperów z tym samym `mtime`).
      - `upsert()` woła callbacki `on_change` trzymając `_index_lock` (inne funkcje po zwolnieniu) — ryzyko zakleszczenia.
      - `upsert()`/`remove()`/`upsert_master()` łapią tylko błąd `json.loads`; poprawny JSON niebędący obiektem (`[]`) kończy się `AttributeError`.
      - `upsert()` używa `get_developer_by_id()`, które skanuje tylko `dev_dir/*/usi_dev_*.json`: deweloperzy w płaskim katalogu lub
        legacy `data_dir` są indeksowani przez `rebuild()`, ale nie da się ich `upsert`-ować.
- [ ] **Podejrzane zachowania `InvestmentIndex` (wykryte przez testy charakteryzujące, nie zmieniane):**
      - `add_or_update()` nie aktualizuje `_portal_id_map`, a `remove()` go nie czyści: id typu `rp_123` rozwiązuje się dopiero po `rebuild()`/przeładowaniu.
      - docstring `add_or_update` mówi, że rekordy z `master_id` są usuwane z indeksu; kod je zostawia i filtruje w `get_all()`;
        `rebuild()` buduje nieużywany zbiór `master_member_ids`.
      - moduł `rebuild(data_dir, public_usi_dir)`, `load(data_dir)`, `get_index(data_dir)` ignorują argumenty ścieżek (zawsze singleton).
      - fallback w `upsert()` dla nieznanego id szuka `usi_{portal}_{inv_id}.json` zamiast `usi_{portal}_{portal_id}.json` i przekazuje
        id wywołującego do `add_or_update` (ryzyko zdublowanych wpisów dla id w formie portalowej).
      - `load_or_rebuild()` przebudowuje tylko, gdy `_index.json` nie istnieje; pusty lub uszkodzony plik zostawia indeks pusty bez auto-rebuildu.
- [ ] `usi-merge` (merger + tożsamość; najpierw uczynić publiczne nazwy prywatne, patrz faza 5) — po `usi-store`.
- [ ] Docelowo `apps/tracker/`, jeden `pyproject.toml` / workspace, jedna lista zależności (obecnie `pyproject.toml` +
      `python_worker/requirements.txt` pilnowane testem `tests/test_dependency_consistency.py`).
- [ ] `portal_matcher` zostaje w aplikacji. `ui/` jako statyczne zasoby, bez budowania.
