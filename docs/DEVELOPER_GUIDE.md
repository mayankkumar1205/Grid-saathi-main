# Grid-Saathi Developer Guide

This guide is for students and contributors who want to understand or extend the current Streamlit prototype without duplicating its rules.

## Project structure

```text
Grid-saathi/
├── app.py                         # Streamlit dashboard and page actions
├── energy_manager.py              # Unit-independent energy allocation rules
├── smart_plug_manager.py          # Household/appliance registry and validation
├── fairness_engine.py             # Participation and outreach fairness ranking
├── sim_stub.py                    # Independent seeded evening/map/comparison profile
├── message_writer.py              # Optional Gemini wording and local templates/cache
├── what_if.py                     # Gemini JSON request + Pydantic validation
├── weather.py                     # Optional Open-Meteo helper; not wired into current controls
├── modules/
│   ├── notification_manager.py    # In-app voluntary demand-response workflow
│   └── marketplace_engine.py      # Marketplace matching transaction
├── database/
│   ├── db_manager.py              # SQLite schema and repository operations
│   └── gridsaathi.db              # Created at runtime; ignored by Git
├── tests/                         # unittest test suite; uses temporary DBs
├── docs/                          # Project, user, developer, and demo documentation
├── requirements.txt
└── README.md
```

## Main interfaces

### Energy calculator

`energy_manager.run_energy_management(demand_kw, battery_stations, solar_generation_kw, grid_supply_kw, duration_hours, households=None, monthly_limit=2)` is the pure energy calculation entry point. It validates finite non-negative numeric values, uses a positive common duration, calculates battery dispatch subject to reserve and max output, then solar, then grid, and returns a structured dictionary with kW and kWh values. The dashboard runs the notification/fairness workflow after calculating the shortage so it can use persistent participation history. It does not issue appliance commands.

### Smart Plug manager

`smart_plug_manager.py` exposes the household/appliance demo registry and CRUD validation helpers. Its older deterministic command simulator remains for compatibility tests only; the current dashboard workflow does not call it. Use `modules/notification_manager.py` for current eligibility and outreach. A household smart plug is optional for eligibility: residents with one may operate it themselves, while other households can act manually. Both modes require consent and safe, explicitly permitted appliances.

### Fairness engine

`fairness_engine.notification_fairness_report()` and `rank_households_for_notifications()` use SQLite participation rows to apply the cap to completed voluntary activity and rotate prior request exposure. A decline does not count as completed participation or use a monthly allowance. Tie-breaking is deterministic.

`notification_manager.create_requests_for_shortage()` creates an in-app request per eligible household/event. Accept/decline, expiry, withdrawal and completion are persisted. Completion records a resident-reported estimate; `database.db_manager.record_verified_reduction()` accepts meter evidence with its source and then updates the energy record. Without meter evidence, verified savings remain zero.

### SQLite repository

`database/db_manager.py` owns the schema and provides functions such as `initialize_database`, `add_household`, `add_appliance`, `fetch_households`, `fetch_appliances`, `save_completed_simulation`, history fetch/summary methods, and marketplace create/fetch/cancel methods. Use its parameterized repository functions rather than assembling SQL in the dashboard. Most public methods accept `db_path=` so tests can use an isolated temporary file.

The current dashboard stores the energy calculation and then creates consent-checked demand-response requests; unique event/household pairs prevent duplicate outreach. Legacy `save_completed_simulation()` remains for older simulation tests but is not used by this dashboard flow. `marketplace_write_transaction()` serializes marketplace writes; `modules/marketplace_engine.run_marketplace_matching()` creates simulated matches inside that transaction.

## Database model

The schema is defined by `SCHEMA` in `database/db_manager.py`. It contains:

- `households` → one-to-many `appliances`.
- `energy_records` → optional linked `smart_plug_events`.
- `households` and `appliances` → `smart_plug_events`.
- `households` → `fairness_history`; a household can appear only once per event.
- `marketplace_neighborhoods` → `marketplace_energy_offers` and `marketplace_energy_requests`.
- Offer/request pairs → `marketplace_transactions`; each pair is unique and transaction status is constrained to `simulated`.

Tests create temporary SQLite files and must not delete or seed the normal `database/gridsaathi.db`.

## Add a module safely

1. Identify whether the new behavior belongs in the UI, a business-rule module, or the database repository. Keep the dashboard thin: it should gather inputs and display the module's result.
2. Define a small public function with validated inputs and a predictable result shape. Keep Streamlit imports out of reusable calculation modules.
3. If data must persist, add repository/schema behavior in `database/db_manager.py`, use parameters for SQL values, and add foreign-key/uniqueness rules when appropriate. Do not create another database file.
4. Add tests under `tests/`. Use `tempfile.TemporaryDirectory` or a temporary file and pass it as `db_path` for database tests.
5. Add a dashboard entry only after the underlying behavior has tests. Do not display simulated operations as real hardware actions.
6. Update README and the relevant guide when observable behavior changes.

## Tests and local validation

The suite uses the Python standard-library `unittest` framework:

```powershell
python -m unittest discover -s tests -v
```

Important groups are `test_energy_manager.py`, `test_smart_plug_manager.py`, `test_fairness_engine.py`, `test_notification_manager.py`, `test_db_manager.py`, `test_marketplace_engine.py`, and `test_end_to_end.py`. The 2026-12-04 notification-first validation run passed 67 tests; rerun after code changes instead of relying on that result.

To validate the page layout in Streamlit's test framework, create an `AppTest` for `app.py` and switch the `dashboard_page` radio through each page. If testing actions that write data, run the app from a disposable project copy or otherwise ensure the app process itself points to a temporary database. Monkeypatching a database module in a separate Streamlit script context may not redirect its default path.

## Debugging common problems

| Symptom | Check |
| --- | --- |
| `ModuleNotFoundError` | Activate `.venv`, then run `python -m pip install -r requirements.txt`. The validated what-if module requires Pydantic v2 (`pydantic>=2.7`). |
| Port is already in use | Start another port, e.g. `python -m streamlit run app.py --server.port 8502`, then open the URL printed by Streamlit. |
| Gemini what-if reports a missing key | Set `GEMINI_API_KEY` in the same terminal before starting Streamlit. Restart the server after changing environment variables. |
| Gemini copy falls back to a template | Check key validity, model setting, outbound network access, and the terminal for request errors. Local fallback behavior is expected if Gemini is unavailable. |
| Database cannot be opened | Check that the project directory is writable and another process is not holding the file. Back up the database before moving it; startup should not reset it. |
| No historical rows | Run **Run Grid-Saathi** once. A page refresh alone does not fabricate historical events. |

## Credentials and generated files

Never commit API keys or `.env` files. Use terminal environment variables. `database/gridsaathi.db`, Python cache files, virtual environments, logs, and `data/message_cache.json` are local artifacts and should remain ignored by Git. Review `git status` before sharing the repository.
