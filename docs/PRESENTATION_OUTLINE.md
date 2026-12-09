# Grid-Saathi Hackathon Presentation Outline

## Slide 1 — Grid-Saathi

- **Smarter Neighbourhood Energy, Shared Fairly.**
- A software prototype for transparent neighbourhood shortage response.
- Presenters, team, and event details.
- Say clearly that this is a simulation.

## Slide 2 — Problem

- Evening supply shortages create a gap between demand and available resources.
- Operators need a clear view of available supply and residual shortage.
- If households are asked to reduce flexible demand, consent, safety, and fair rotation matter.
- Keep the problem framing illustrative; this prototype is not based on a live feeder.

## Slide 3 — Proposed Solution

- Grid-Saathi models an interval-based energy workflow.
- Batteries, current solar, and available grid are accounted for before demand response.
- If a gap remains, Grid-Saathi creates voluntary in-app participation requests; residents operate their own devices.
- SQLite keeps editable registry data and event history across restarts.

## Slide 4 — System Architecture

- Streamlit provides the seven-page operator dashboard.
- `energy_manager.py`, `smart_plug_manager.py`, and `fairness_engine.py` separate rules from display code.
- `database/db_manager.py` centralizes SQLite reads/writes.
- `modules/marketplace_engine.py` is an independent simulated matching flow.
- Use the architecture diagram in `docs/ARCHITECTURE.md` as a visual on this slide.

## Slide 5 — Energy Priority Engine

- Show **Battery → Solar → Grid → Smart Plug**.
- Explain kW as power, kWh as energy over an interval, and the common duration.
- Battery dispatch respects reserve, stored energy, output rating, and interval length.
- Smart Plug is demand reduction, never an energy source.
- A positive gap remains visibly unresolved.

## Slide 6 — Voluntary Demand Response and Fairness

- Household consent and appliance-level permission are required.
- Critical appliances are protected; water pumps need explicit safety approval and safe operating conditions.
- Fairness ranks fewer prior interruptions first, uses timestamp and household ID tie-breaks, and applies a monthly cap.
- Smart plug availability only describes the household's own equipment; Grid-Saathi does not issue control commands.
- Accept/decline/complete workflow; reported reductions are estimates, not verified meter savings.

## Slide 7 — Community Solar Marketplace

- Neighborhoods can enter declared surplus, offers, and requests.
- The matcher checks maximum/minimum price compatibility and matches partial quantities.
- Example: 150 kWh matched at ₹4/kWh gives an estimated ₹600 transaction value.
- Mark this clearly as a simulated record, not transferred electricity or a settled payment.

## Slide 8 — Dashboard and Demo

- Show Overview, Energy Management, Smart Plug Control, Fairness Monitoring, Historical Records, Marketplace, and System Information.
- Use a genuine screenshot from `docs/screenshots/` if one has been captured.
- The 30-evening map/comparison is synthetic and separate from persisted registry history.

## Slide 9 — Results, Tests, and Limits

- State the test result from the latest executed run. The documentation run on 2026-12-04 passed 59 unit/integration tests; rerun before presenting if code changed.
- Mention temporary databases used for persistence and marketplace tests.
- Current operation is a software simulation; no hardware, real outage data, actual household messaging, or electricity trading is connected.
- Do not present illustrative calculations as field results or impact measurements.

## Slide 10 — Future Scope and Conclusion

- Future work: real smart-plug adapter, IoT metering, live solar/battery telemetry, improved forecasts, authorized market integration, and mobile access.
- These are proposed next steps, not completed capabilities.
- Conclude with the product aim: make simulated demand response transparent, safety-aware, and fair.
