# Grid-Saathi System Architecture

## Scope

Grid-Saathi is a single-process Streamlit application. Its Python modules separate dashboard rendering, energy rules, household/device eligibility, fairness ranking, database access, synthetic evening analysis, and marketplace matching. The current app is a simulation; it has no hardware-control service.

## High-level components and data flow

```mermaid
flowchart TD
    Operator --> Dashboard[app.py: Streamlit pages and forms]
    Dashboard --> Energy[energy_manager.py: interval resource calculation]
    Energy -->|shortage after battery, solar, grid| Eligibility[notification_manager.py: consent and safe flexible loads]
    Eligibility --> Fairness[fairness_engine.py: rank eligible households]
    Fairness --> Requests[voluntary in-app requests]
    Requests --> Dashboard
    Dashboard --> Repository[database/db_manager.py: SQLite repository]
    Energy --> Repository
    Requests --> Repository
    Fairness --> Repository
    Repository <--> DB[(database/gridsaathi.db)]
    Dashboard --> Profile[sim_stub.py: independent synthetic evening profile]
    Profile --> Language[message_writer.py: templates / optional Gemini]
    Dashboard --> WhatIf[what_if.py: Gemini JSON / Pydantic bounds]
    Dashboard --> Market[modules/marketplace_engine.py]
    Market <--> Repository
```

`app.py` starts the SQLite schema, loads persistent household/appliance/event records into Streamlit session state, renders a selected page, and calls the business modules. The `energy_manager.py` calculation is independent of Streamlit. The live notification flow saves the energy record first, then stores each consent-checked request and its participation row transactionally. Legacy `save_completed_simulation()` remains for older simulated workflow tests and is not called by the dashboard's notification-first path. Marketplace writes use a separate transaction path and never feed the energy calculator.

## Module responsibilities

| File | Responsibility |
| --- | --- |
| `app.py` | Seven-page dashboard, input validation at widgets/forms, UI actions, calls to backend modules, and database-backed summaries/charts. |
| `energy_manager.py` | Unit-checked interval energy calculation, battery reserve and power limits, solar/grid allocation, and final shortage result. |
| `smart_plug_manager.py` | Demo registry records, household/appliance validation, and legacy simulated state helpers. The notification workflow does not call its command scheduler. |
| `modules/notification_manager.py` | Builds in-app request cards, validates household eligibility, records responses/completion, and separates estimated from meter-verified reductions. |
| `fairness_engine.py` | Completed-participation history, calendar-month limits, request-exposure rotation, and deterministic household ranking. |
| `database/db_manager.py` | Schema creation/migration helpers, parameterized SQLite reads/writes, transaction management, validation, and persistence APIs. |
| `sim_stub.py` | Deterministic seeded evening profile, simulated stations/homes, fairness-versus-random comparison, maps and event/message contexts. This is separate from the live registry workflow. |
| `message_writer.py` | Optional Gemini message/explanation/briefing wording, English/Hindi/Kannada local message templates, fallback text, and local generated-text cache. |
| `what_if.py` | Gemini prompt-to-JSON request and Pydantic validation of the supported settings and station IDs. |
| `weather.py` | Open-Meteo helper with a fallback. It is present but not currently wired into the dashboard controls. |
| `modules/marketplace_engine.py` | Lowest-price-first, partial-quantity marketplace matching within a SQLite write transaction. |

## Energy priority workflow

```mermaid
flowchart LR
    D[Demand kW and interval h] --> B[Battery: reserve-aware dispatch]
    B --> S[Current solar generation]
    S --> G[Available grid supply]
    G --> Q{Shortage remains?}
    Q -->|No| Done[Sufficient for this simulated interval]
    Q -->|Yes| E[Filter consenting households and safe, permitted appliances]
    E --> F[Rank by participation fairness and monthly cap]
    F --> C[Create voluntary in-app requests]
    C --> R[Record responses and resident-reported estimates]
    R --> V[Only meter evidence reduces verified gap]
```

All power contributions are in kW and energy contributions in kWh. For a shared interval, `energy_kwh = power_kw × duration_hours`. Each battery station's dispatchable energy is `max(0, available_kwh − reserve_kwh)`. Its output limit is the lesser of configured maximum kW and dispatchable kWh divided by interval hours. The calculator dispatches no more than remaining demand.

The dashboard performs the energy calculation first. When the shortage is positive, it obtains eligible flexible appliances, ranks consenting households across both plug/no-plug categories, and creates in-app voluntary requests. The household responds and performs any action. Completion records a resident-reported estimate; only source-backed meter evidence can reduce the verified shortage. Declines and missed deadlines do not count as completed participation.

The ordering describes a software policy for allocating the interval. It does not assert that physical electrons flow through actual hardware in this order.

## Fairness workflow

1. `notification_manager.get_eligible_appliances()` excludes records that fail registration, active consent, explicit appliance permission, non-critical protection, current availability, manual override, or applicable safety/operating checks. A household-owned plug is not required for eligibility.
2. `notification_fairness_report()` derives completed lifetime/monthly counts from notification history and reports exclusion/eligibility reasons.
3. `rank_households_for_notifications()` excludes households at the completed-participation cap (default two), then rotates by completed participation, prior request exposure, last completed timestamp, and household ID. Declining does not count toward the cap.
4. `notification_manager.create_requests_for_shortage()` stores at most one request per household/event and reserves only pending/accepted request targets or completed source-verified kWh.
5. Request status and participation rows are updated together through the SQLite repository. Legacy simulated pause history stays available but does not count as notification participation.

Fairness for the editable registry is driven by SQLite history. The map, “Why was this home asked?” explanation, and 30-evening chart on Fairness Monitoring are a separate seeded simulation profile; they are not calculated from the editable registry's actual event table.

## Marketplace matching workflow

```mermaid
flowchart TD
    N[Register seller/buyer neighborhoods] --> O[Create capped surplus offers]
    N --> R[Create energy requests with max price]
    O --> Sort[Sort active offers by minimum price, time, ID]
    R --> Sort
    Sort --> Check{Offer price <= request maximum?}
    Check -->|No| Next[Try another eligible request]
    Check -->|Yes| Match[Match min(offer remaining, request remaining)]
    Match --> Value[Estimated value = matched kWh x offer price]
    Value --> Save[Atomically update remaining amounts and record simulated transaction]
```

Cancelled or completed records are excluded. Neighborhood-declared surplus caps prevent active and previously matched offer quantities from exceeding declared surplus. A unique offer/request pair prevents duplicate matches. The transaction row is status `simulated` and does not imply physical delivery, payment, or regulatory authorization.

## SQLite schema and relationships

`database/db_manager.py` owns the `CREATE TABLE IF NOT EXISTS` schema. The default database path is `database/gridsaathi.db`; tests pass their own temporary paths.

```mermaid
erDiagram
    HOUSEHOLDS ||--o{ APPLIANCES : owns
    HOUSEHOLDS ||--o{ SMART_PLUG_EVENTS : participates
    APPLIANCES ||--o{ SMART_PLUG_EVENTS : command_for
    ENERGY_RECORDS ||--o{ SMART_PLUG_EVENTS : contains
    HOUSEHOLDS ||--o{ FAIRNESS_HISTORY : rotation_history
    ENERGY_RECORDS ||--o{ DEMAND_RESPONSE_REQUESTS : requests
    HOUSEHOLDS ||--o{ DEMAND_RESPONSE_REQUESTS : receives
    HOUSEHOLDS ||--o{ PARTICIPATION_HISTORY : participation
    MARKETPLACE_NEIGHBORHOODS ||--o{ MARKETPLACE_ENERGY_OFFERS : offers
    MARKETPLACE_NEIGHBORHOODS ||--o{ MARKETPLACE_ENERGY_REQUESTS : requests
    MARKETPLACE_ENERGY_OFFERS ||--o{ MARKETPLACE_TRANSACTIONS : matched_offer
    MARKETPLACE_ENERGY_REQUESTS ||--o{ MARKETPLACE_TRANSACTIONS : matched_request
```

| Table | Stored information |
| --- | --- |
| `households` | Household label, registration, consent, household plug availability, created time. |
| `appliances` | Household FK, rated power, permission, critical/safety/availability/override flags, device status. |
| `energy_records` | Unique event ID, timestamp, demand/duration, resource energy, estimated and confirmed demand reduction, residual shortage. |
| `smart_plug_events` | Legacy simulated command/device state records, retained for audit and not treated as meter-verified savings. |
| `demand_response_requests` | Household request, mode, deadline, response/completion statuses, requested target, estimate and source-verified reduction. |
| `participation_history` | Persistent request and participation states used by the notification fairness workflow; legacy simulated rows are marked and excluded. |
| `fairness_history` | Household/event pair, timestamp, selected appliance IDs, interruption counts and reason. |
| `marketplace_neighborhoods` | Neighborhood ID/name and declared surplus cap. |
| `marketplace_energy_offers` | Offered and remaining energy, minimum price, status, neighborhood FK. |
| `marketplace_energy_requests` | Requested and remaining energy, maximum price, status, neighborhood FK. |
| `marketplace_transactions` | Offer/request pair, matched quantity, agreed simulated price, estimated value and status. |

Primary keys, foreign keys, check constraints, unique event/pair constraints, and parameterized SQL are used where defined. The app does not normally reset the database. The local database is Git-ignored.

## Session state versus persistent data

Streamlit session state holds temporary widget values and the current displayed result. SQLite holds household/appliance records and completed history across app restarts. `sim_stub.py` uses deterministic synthetic generation and cached Streamlit results for its separate profile. Gemini-generated copy may be cached locally at `data/message_cache.json`; API credentials are read from environment variables and must not be committed.
