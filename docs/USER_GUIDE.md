# Grid-Saathi User Guide

## Start the application

From the repository root, activate the project environment, install dependencies if needed, and start Streamlit:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Open the local address printed by Streamlit. The sidebar **Navigate** control switches between seven pages. The interface is in DEMO MODE: energy and example profiles are simulated, household requests are local dashboard records, and no real equipment or external messaging service is controlled.

## Navigate the dashboard

### Overview

Shows the configured feeder scenario, demand/resource summary, energy status, and the distinction between supply and verified voluntary demand reduction. A positive final gap remains a shortage.

### Energy Management

Set the controls in the sidebar:

- **Neighbourhood demand (kW)**: average demand for the selected interval.
- **Current solar generation (kW)**: solar power available now, not installed panel capacity.
- **Available grid supply (kW)**: the grid supply limit for the scenario.
- **Available battery energy (kWh)**: stored demo battery energy before the reserve limit is applied.
- **Simulation duration (hours)**: interval used to convert power into energy.

Click **Run Grid-Saathi**. The app applies the battery, solar, and grid calculation; if a gap remains, it saves the event and creates fair, voluntary in-app requests. The selected resident can accept or decline. Accepting is not proof of reduced consumption. After accepting, a resident can mark their own action completed and provide the appliance(s) they acted on; the app records an estimate. No reduction is verified unless a meter source is connected.

### Smart Plug Control / Demand Response Management

Read the DEMO MODE notice. Review the household and appliance tables and each eligibility reason. On a new, empty database the demo registry seeds 100 illustrative households: 60 with their own smart plugs and 40 without. Existing databases are preserved. The registry includes non-consenting, protected, unavailable, and safety-limited examples so the eligibility table can show exclusions.

Use the household/appliance records section to:

1. Use **Register household** and **Add household**. New records default to no consent and no plug, so they are not eligible until those flags are explicitly enabled.
2. Use **Update consent and appliance permission** to change a household's consent or an appliance's explicit permission. Revoking household consent immediately excludes the household from future requests.
3. Use **Register appliance** and **Add appliance** to attach an appliance to a household. Enter its rated power and set permission, critical status, compatible plug, availability, and safety conditions deliberately.
4. The selected household's own smart plug is never controlled by Grid-Saathi. A resident can use their own plug app or act manually after accepting a request.

Water pumps require both safety approval and currently safe operating conditions. Critical appliances and appliances without explicit permission are excluded. After a decline or withdrawal, the next fair requests are queued automatically on rerun if eligible homes remain. Refresh after a response deadline so pending requests can become **NO_RESPONSE** and outreach can continue. The **Send next fair notification requests** control can also retry or top up the request batch without duplicating a household within an event.

The dashboard shows persisted request/response history, completed participations, request exposure, last participation, ranking, and eligibility reason. The monthly limit defaults to two completed participations. Declines and timeouts do not count as participation; request exposure is only a tie-breaker that helps rotate outreach.

### Fairness Monitoring

The first table and chart show persistent fairness information. Lower on the page, the evening chart/map, household explanation, 30-evening comparison, and operator briefing are explicitly marked as a separate synthetic illustration; they do not send requests and are not actual device states or measured outage outcomes.

The **Natural-language what-if** expander accepts a description, such as “What if two stations go offline?”. Click **Run what-if**. Gemini must be configured for this flow. The response is parsed as bounded settings and validated; the simulator, not Gemini, calculates the outcome. If the key or network is unavailable, the page shows an error and does not claim a scenario was run.

### Historical Records

This page reads saved database data and filters by date, household, and request status. It shows energy events plus notification/response outcomes, including estimates and meter-verified reduction separately. Older simulated command and fairness records remain in a labeled legacy section and do not count as verified savings or new participation.

### Community Solar Marketplace

1. Expand **Register a neighborhood** and provide **Neighborhood ID**, **Neighborhood name**, and **Declared available solar surplus (kWh)**. Register the seller and buyer separately. The buyer can have zero declared surplus.
2. Under **Submit surplus energy**, choose **Seller neighborhood**, enter **Surplus energy offered (kWh)** and **Minimum price**, then click **Submit energy offer**.
3. Under **Submit an energy request**, choose **Buyer neighborhood**, enter **Energy required (kWh)** and **Maximum price**, then click **Submit energy request**.
4. Click **Run marketplace matching**. Check remaining offer/request quantities and the transaction table.

Matching occurs only when offer price is within the request maximum. It matches partial quantities when appropriate and uses the offer price for the estimated value. A marketplace match is explicitly simulated; it is not electricity delivery, payment, or additional energy in the feeder calculation.

### System Information

Shows the demo mode, database status, priority policy, safety/consent principles, source notes, assumptions, and the distinction between simulation and physical energy systems.

## Optional Gemini setup

Set `GEMINI_API_KEY` in the same PowerShell terminal before starting Streamlit. See the README for the command. Do not place the key in project files or screenshots. Local message templates remain available without the key; the what-if feature does not.
