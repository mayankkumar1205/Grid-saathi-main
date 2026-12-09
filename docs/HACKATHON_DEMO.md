# Grid-Saathi Hackathon Demo

## 5–7 minute walkthrough

### Before the judges arrive

- Start the app and open **Overview**. Keep the project root terminal available in case Streamlit needs restarting.
- Use a fresh demo copy/database if you need a predictable participation history. Do not delete a database containing records you want to keep.
- The demo household/appliance registry is seeded only when the database has no households (60 homes have their own plugs, 40 do not). The synthetic map and 30-evening fairness profile use a fixed seed and do not depend on registry history.
- Do not enter API keys on screen. The core energy and marketplace demonstrations do not need Gemini.

## Timed script

| Time | Show and say |
| --- | --- |
| 0:00–0:40 | **Overview.** “A neighbourhood shortage is not just a supply problem. An operator also needs a transparent way to decide when flexible demand response is necessary and how to share it fairly.” Point out that values are simulated. |
| 0:40–1:15 | **Problem and policy.** Show **System Information** briefly. Explain the software policy: Battery → Solar → Grid → voluntary household request. Residents decide and use their own devices; Grid-Saathi cannot control them. |
| 1:15–2:25 | **Energy Management.** In the sidebar set demand to **120 kW**, solar to **75 kW**, grid to **25 kW**, keep the default available battery energy, and set duration to **1.5 hours**. Click **Run Grid-Saathi**. A shortage creates in-app request cards for eligible households. Read the remaining shortage: requests and estimates do not count as verified energy reduction. |
| 2:25–3:20 | **Demand Response Management** (shown under **Smart Plug Control**). Show the notice that nothing is sent externally or controlled. Explain the 60/40 smart-plug/manual household categories, consent and appliance filters. Accept one request, then mark the resident's action completed and enter the actual duration. Point out that this is an estimate and the verified amount remains zero without meter evidence. Decline another request and explain it is voluntary. |
| 3:20–4:10 | **Fairness Monitoring.** Show the database-backed participation table and explain completed counts, request exposure rotation, and the monthly cap. Lower on the page, show a clearly marked synthetic cohort illustration; it is not actual outreach or device state. |
| 4:10–4:45 | **Historical Records.** Show the saved energy run, request outcomes, estimated reductions, and verified reductions separately. Explain that legacy simulated command records are retained but excluded from current verified totals. |
| 4:45–5:55 | **Marketplace.** Register seller `NORTH` with declared surplus **200 kWh** and buyer `SOUTH` with declared surplus **0 kWh**. Offer **200 kWh** at minimum **₹4/kWh**. Request **150 kWh** with maximum **₹5/kWh**. Click **Run marketplace matching**. The expected simulated match is 150 kWh, 50 kWh offer remaining, 0 kWh request remaining, and estimated value **₹600**. Explain that the match is separate from the feeder energy calculation and no electricity or payment is delivered. |
| 5:55–6:30 | **Close.** Summarize the value: consistent energy accounting, explicit safety/consent checks, fair rotation from persisted history, and honest residual shortages. Future scope includes tested hardware adapters and authorized market integrations; neither exists in this prototype. |

The timings are a target, not a claim about a measured presentation duration. The marketplace expected values are from the code's automated test scenario. The energy shortage depends on entered inputs; resident estimates do not close it without meter verification. Quote the values actually shown by the app.

## Suggested screenshots to capture manually

No genuine browser screenshots were captured automatically for this documentation run. To add evidence, start the app and capture these screens directly from the running dashboard:

1. `docs/screenshots/overview.png` — Overview page with the DEMO/simulated context visible.
2. `docs/screenshots/energy-management.png` — stage table and shortage status after running the 120 kW scenario.
3. `docs/screenshots/smart-plug-control.png` — no-control notice, request card, and accept/decline response state.
4. `docs/screenshots/fairness-monitoring.png` — persistent fairness table and clearly labeled synthetic illustration.
5. `docs/screenshots/historical-records.png` — saved energy event and notification responses with estimate/verified separation.
6. `docs/screenshots/marketplace.png` — simulated 150 kWh match and estimated INR 600 value.

Before sharing screenshots, check for API keys, personal data, private local paths, browser account details, and any real database records. Do not manufacture data or edit screenshots to imply that simulated actions occurred physically.
