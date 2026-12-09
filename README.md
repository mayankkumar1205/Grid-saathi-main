# Grid-Saathi

**Smarter Neighbourhood Energy, Shared Fairly.**

Grid-Saathi is a Python and Streamlit prototype for exploring how a neighbourhood can respond to a temporary electricity shortage. It accounts for battery energy, current solar generation, and grid supply in that order. If a gap remains, it creates voluntary in-app requests for eligible households; residents decide whether to participate and operate their own appliances. A separate fairness view compares participation rules over a synthetic 30-evening profile. The Community Solar Marketplace independently simulates matching neighbourhood offers and requests.

> **Demo software only.** Household, feeder, battery, and device data are illustrative. Grid-Saathi has no direct control of household smart plugs or appliances and sends no SMS, WhatsApp, email, or push notifications. Marketplace matches do not transfer electricity or money.

## The problem and proposed solution

During an evening shortage, an operator needs to understand the size of the gap, account for available resources, and share any demand-response burden transparently. Grid-Saathi provides a reproducible dashboard to explore that process. Its objectives are to keep power and energy units consistent, require household consent and appliance permission, protect critical loads, rotate participation using stored history, and report an unresolved gap honestly.

## Features implemented

| Feature | What the current code does |
| --- | --- |
| Energy Priority Engine | Calculates an interval in the software policy order **Battery → Solar → Grid → voluntary demand response**. Battery dispatch respects available energy, reserve, output limit, and duration. |
| Notification-first demand response | Creates persistent in-app requests for consented households with approved flexible appliances. Households with their own smart plugs may use them independently; other residents can act manually. Accept, decline, timeout, withdrawal, and completion are tracked. |
| Appliance safety and consent | Stores household consent, appliance permissions, critical status, availability, and water-pump safety conditions. Critical, unsafe, unavailable, or unapproved loads are excluded from requests. |
| Fairness Engine | Prioritizes households with fewer completed participations and fewer prior request exposures; uses last participation and household ID for deterministic ties. A configurable monthly cap (default 2) applies to completed participation. Declines do not count toward the cap. |
| SQLite history | Persists households, appliances, energy runs, voluntary requests/responses, legacy simulated events, fairness records, and marketplace records in `database/gridsaathi.db`. Tests use temporary databases. |
| Interactive dashboard | Seven sidebar pages: Overview, Energy Management, Smart Plug Control, Fairness Monitoring, Historical Records, Community Solar Marketplace, and System Information. |
| Community Solar Marketplace | Registers neighborhoods, accepts surplus offers and energy requests, matches price-compatible quantities, and records an estimated value. It is kept out of the feeder calculation. |
| Optional Gemini helpers | `message_writer.py` can generate or rephrase copy when `GEMINI_API_KEY` is available, with local English, Hindi, and Kannada message templates and fallback explanations/briefings. Natural-language what-if requires Gemini and validates its JSON through Pydantic. No household messages are sent. |

The persistent 100-household demo registry seeds 60 households with their own smart plugs and 40 without, only when the database is empty. Existing household records are preserved. The separate synthetic 1,000-home evening profile is an illustration and is not actual outreach or device state.

## Technology

- Python 3.10+
- Streamlit
- SQLite (`sqlite3` from Python's standard library)
- Pandas
- Altair and Plotly
- PyDeck
- Pydantic (validated what-if settings)

NumPy is not a direct dependency in the current `requirements.txt`.

## Architecture

```mermaid
flowchart LR
    User[Operator] --> UI[Streamlit dashboard: app.py]
    UI --> EM[energy_manager.py]
    EM -->|shortage remains| FE[fairness_engine.py]
    FE --> NM[notification_manager.py]
    NM -->|in-app request; residents choose| UI
    UI --> DB[database/db_manager.py]
    EM --> UI
    FE --> UI
    NM --> DB
    DB <--> SQLite[(database/gridsaathi.db)]
    UI --> SIM[sim_stub.py synthetic evening profile]
    SIM --> MW[message_writer.py templates / optional Gemini]
    UI --> WI[what_if.py optional Gemini + Pydantic validation]
    UI --> ME[modules/marketplace_engine.py]
    ME <--> DB
```

The dashboard owns page layout and user input. Reusable rules live in Python modules. SQLite access is centralized in `database/db_manager.py`. The marketplace engine writes only marketplace records; it never adds matched energy to the simulated feeder supply.

See [System Architecture](docs/ARCHITECTURE.md), [User Guide](docs/USER_GUIDE.md), and [Developer Guide](docs/DEVELOPER_GUIDE.md) for detail.

## Energy workflow

1. **Battery:** dispatch no more than the remaining demand, the station output limit, or `(available energy − reserve) / duration`.
2. **Solar:** account for current generation over the same selected interval.
3. **Grid:** account for the entered available grid supply over that interval.
4. **Voluntary demand response:** only if a positive shortage remains, fairly request participating households with approved flexible appliances to consider reducing demand. Smart plugs reduce demand; they do not generate energy, and Grid-Saathi does not control them.

For power in kW and duration in hours, energy in kWh is `power × duration`. The dashboard runs the existing energy calculator, then uses consent, appliance safety, and fairness rules to create in-app requests. Accepted requests are not energy savings. Resident-reported completed actions create an estimate; only source-backed meter evidence counts as verified reduction. Without a meter integration, verified reduction remains zero and the energy gap stays open.

The sequence is Grid-Saathi's software allocation policy. It is not a claim about physical power flow through an actual inverter or electrical network.

## Community Solar Marketplace

Neighborhoods can declare a surplus cap, submit an energy offer with a minimum price, and submit a request with a maximum price. Matching considers the lowest priced eligible offer first, matches the smaller remaining quantity, and records `matched kWh × offer price` as an estimated transaction value. The resulting row is explicitly marked `simulated`.

This feature does not deliver electricity, settle payments, or change the Energy Management page's supply balance. Real trading requires appropriate authorization, grid and metering arrangements, and settlement rules.

## Install and run

Clone the repository and enter its folder:

```powershell
git clone https://github.com/Piyush0004KD/Grid-saathi.git
cd Grid-saathi
```

Create and activate a virtual environment on Windows PowerShell, then install the dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If PowerShell blocks local script activation, use a process-scoped policy for this terminal only:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Start Streamlit from the project root:

```powershell
python -m streamlit run app.py
```

Open the **Local URL** printed by Streamlit, normally `http://localhost:8501`. The app initializes the SQLite schema on startup and seeds the illustrative 100-household registry (60 with household smart plugs, 40 without) only when the database contains no households. Normal startup does not erase saved records.

### Optional Gemini configuration

The dashboard runs without Gemini. Message generation, explanations, and the operator briefing use local fallbacks. Natural-language what-if requires a Gemini key. Set credentials only in the terminal environment; do not paste a key into Python files, README, screenshots, or Git:

```powershell
$env:GEMINI_API_KEY = "your-key"
# Optional model override:
$env:GEMINI_MODEL = "gemini-2.5-flash"
python -m streamlit run app.py
```

The environment variable applies to that PowerShell session. Restart Streamlit after changing it. Generated messages are cached in `data/message_cache.json`; that local cache is excluded from Git.

## Quick usage

1. Open **Energy Management**, enter demand, battery energy, solar, grid supply, and duration, then click **Run Grid-Saathi**. This saves the energy event and creates fair voluntary in-app requests if a shortage remains.
2. Open **Smart Plug Control** to review the DEMO MODE notice, generated request cards, and fairness rank. Use **Accept** or **Decline** to record a household response. Accepted households can mark their own action completed; this records an estimate, not verified savings. After a decline, withdrawal, or timeout, the next fair requests are created on the next dashboard rerun when eligible homes remain.
3. Open **Fairness Monitoring** for persistent participation history and the separate synthetic example profile. Synthetic map/chart selections are not real household requests.
4. Open **Historical Records** to filter energy runs and request/response outcomes. Legacy simulated command records are retained in a clearly labeled section and excluded from verified savings and new fairness counts.
5. Open **Community Solar Marketplace** to register neighborhoods, submit an offer and request, then click **Run marketplace matching**.

Detailed steps and a timed demo are in [User Guide](docs/USER_GUIDE.md) and [Hackathon Demo](docs/HACKATHON_DEMO.md).

## Tests

The project uses Python's `unittest` framework. Run the full suite from the project root:

```powershell
python -m unittest discover -s tests -v
```

Validation on 2026-12-04: **67 tests passed**. The Streamlit AppTest smoke check rendered all seven dashboard pages without exceptions. The tests use temporary SQLite files; these results do not replace live notification-provider, authentication, meter, or hardware integration tests.

## Screenshots

No browser automation or screenshot capture tool was available in this environment, so this repository does not include fabricated dashboard images. Use the manual capture checklist in [Hackathon Demo](docs/HACKATHON_DEMO.md) to capture genuine screenshots from a running app and save them under `docs/screenshots/`.

## Limitations and future scope

Current limitations:

- All households, stations, feeder conditions, device outcomes, and synthetic fairness-profile results are simulated. Actual results depend on the quality of supplied inputs.
- In-app requests are a dashboard prototype only; no household authentication or external SMS/WhatsApp/email/push provider is integrated.
- Grid-Saathi does not control household devices. No smart-plug API or IoT meter verification integration is configured, so reported reductions remain estimates.
- The marketplace performs simulated quantity/price matching only; it does not transmit energy, make payments, or establish legal trading eligibility.
- The map and 30-evening fairness comparison use a generated profile separate from the persistent household registry and event history.
- The Open-Meteo helper exists in `weather.py`; it is not part of the current seven-page simulation controls.
- Gemini wording is optional and remote. What-if requires a valid Gemini API key and network access; fallback text does not require a key.
- The current unit suite does not replace a full manual browser, security, utility, or hardware integration test.

Future ideas, not implemented features: real smart-plug adapters, IoT energy monitoring, live solar/battery feeds, weather-based solar forecasting in the main workflow, improved demand forecasting, integrations with authorized electricity-market arrangements, and a mobile application.

## Repository layout

```text
Grid-saathi/
├── app.py
├── energy_manager.py
├── smart_plug_manager.py
├── fairness_engine.py
├── sim_stub.py
├── message_writer.py
├── what_if.py
├── weather.py
├── modules/
│   ├── notification_manager.py
│   └── marketplace_engine.py
├── database/
│   └── db_manager.py
├── tests/
├── docs/
├── requirements.txt
└── README.md
```

The local SQLite file is intentionally ignored by Git. Do not commit a database containing personal or local test data.

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [User Guide](docs/USER_GUIDE.md)
- [Developer Guide](docs/DEVELOPER_GUIDE.md)
- [Hackathon Demo Guide](docs/HACKATHON_DEMO.md)
- [Presentation Outline](docs/PRESENTATION_OUTLINE.md)
