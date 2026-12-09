"""Grid-Saathi Streamlit dashboard, backed by its energy, fairness, and SQLite modules."""
from datetime import datetime
from datetime import timezone
import sqlite3
import uuid

import altair as alt
import pandas as pd
import pydeck as pdk
import plotly.express as px
import streamlit as st

import energy_manager
import fairness_engine
import smart_plug_manager as plugs
import sim_stub as sim  # seeded illustrative profile for the map and 30-evening comparison
import what_if
from database import db_manager as db
from modules import marketplace_engine as marketplace
from modules import notification_manager as notifications

GREEN, AMBER, RED, BLUE, PURPLE, GREY = "#1B7A5A", "#F2B134", "#D9534F", "#2F6FDE", "#7B4FD6", "#9AA8A0"


def time_axis(times):
    start = times[0]
    end = times[-1] + sim.STEP_MIN
    values = list(range(start, end + 1, 30))
    if values[-1] != end:
        values.append(end)
    return alt.Axis(
        values=values,
        labelExpr="floor(datum.value / 60) + ':' + (datum.value % 60 < 10 ? '0' : '') + (datum.value % 60)",
        title="Time (evening)",
    )

st.set_page_config(page_title="Grid-Saathi", page_icon="\u26a1", layout="wide")

try:
    db.initialize_database()
    # Import any records from a session created before Phase 4, but seed demo rows
    # only once. Existing database contents always take precedence.
    if db.household_count() == 0:
        legacy_households = st.session_state.get("smart_households")
        legacy_appliances = st.session_state.get("smart_appliances")
        if legacy_households is None or not legacy_households:
            legacy_households, legacy_appliances = plugs.make_demo_data()
        for household in legacy_households:
            db.add_household(household)
        for appliance in legacy_appliances:
            db.add_appliance(appliance)
        for index, event in enumerate(st.session_state.get("smart_participation_history", [])):
            migrated = dict(event)
            migrated.setdefault("event_id", f"LEGACY-{index}-{uuid.uuid4().hex}")
            migrated.setdefault("timestamp", datetime.now(timezone.utc).isoformat())
            db.save_fairness_history(migrated)
        for index, event in enumerate(st.session_state.get("smart_command_events", [])):
            migrated = dict(event)
            migrated.setdefault("event_id", migrated.get("command_id") or f"LEGACY-CMD-{index}-{uuid.uuid4().hex}")
            db.save_smart_plug_event(migrated)
    st.session_state.smart_households = db.fetch_households()
    st.session_state.smart_appliances = db.fetch_appliances()
    st.session_state.smart_command_events = db.fetch_smart_plug_events()
    notifications.expire_overdue_requests()
    st.session_state.smart_participation_history = db.fetch_participation_history()
except (sqlite3.Error, db.DatabaseValidationError) as exc:
    st.error(f"Could not open the Grid-Saathi database: {exc}")
    st.stop()
if "smart_last_result" not in st.session_state:
    st.session_state.smart_last_result = None
if "monthly_interruption_limit_setting" not in st.session_state:
    st.session_state.monthly_interruption_limit_setting = 2
if "notification_request_duration_hours" not in st.session_state:
    st.session_state.notification_request_duration_hours = 2.0
if "notification_response_window_minutes" not in st.session_state:
    st.session_state.notification_response_window_minutes = 30
capacity_profile = sim.build_neighbourhood(0, 1000, 1.0, 0, 1.5)
available_battery_capacity_kwh = sum(
    station["capacity_kw"] * sim.STATION_ENERGY_HOURS for station in capacity_profile["stations"]
)
for setting, default in (("sim_demand", 1000), ("sim_solar", 275), ("sim_grid_supply", 75),
                        ("sim_battery_energy_kwh", available_battery_capacity_kwh * 0.2),
                        ("sim_duration", 1.5)):
    if setting not in st.session_state:
        st.session_state[setting] = default

st.markdown(f"""
<style>
.block-container {{ padding-top: 3.2rem; max-width: 1250px; }}
#MainMenu, footer {{ visibility: hidden; }}
.hero {{ background:#142B45; color:#fff;
  border-radius:14px; padding:26px 32px; margin-bottom:18px; box-shadow:0 4px 14px rgba(20,43,69,.18); }}
.hero h1 {{ margin:0; font-size:2.1rem; color:#fff; padding:0; }}
.hero p {{ margin:6px 0 14px; opacity:.92; font-size:1.02rem; }}
.chip {{ display:inline-block; background:rgba(255,255,255,.18); border:1px solid rgba(255,255,255,.35);
  padding:3px 12px; border-radius:999px; font-size:.82rem; margin-right:8px; }}
.kpi {{ border-radius:16px; padding:16px 20px; color:#fff; box-shadow:0 4px 12px rgba(0,0,0,.10); }}
.kpi .lab {{ font-size:.85rem; opacity:.92; }}
.kpi .val {{ font-size:2.1rem; font-weight:700; line-height:1.15; }}
.kpi .sub {{ font-size:.78rem; opacity:.85; }}
.k-blue {{ background:#24486B; }}
.k-green {{ background:{GREEN}; }}
.k-amber {{ background:#F2B134; color:#2B1D00; }}
.k-red {{ background:#C0392B; }}
.banner {{ border-radius:14px; padding:14px 20px; margin-bottom:16px; font-size:1.05rem; display:flex; gap:14px; align-items:center; }}
.b-ok {{ background:#E3F4EC; border:1.5px solid {GREEN}; color:#0F4D39; }}
.b-warn {{ background:#FFF1D6; border:1.5px solid #D68F00; color:#6B4300; }}
.banner b {{ font-size:1.15rem; }}
.chk {{ width:100%; border-collapse:collapse; background:#fff; border-radius:12px; overflow:hidden; box-shadow:0 2px 8px rgba(0,0,0,.06); }}
.chk th {{ background:{BLUE}; color:#fff; text-align:left; padding:9px 14px; font-size:.85rem; }}
.chk td {{ padding:9px 14px; border-top:1px solid #E5ECE8; font-size:.92rem; }}
.pass {{ color:{GREEN}; font-weight:700; }} .fail {{ color:{RED}; font-weight:700; }}
.why {{ background:#FFF8E6; border-left:6px solid #D68F00; border-radius:12px; padding:12px 18px; margin-top:12px; }}
.why li {{ margin:3px 0; }}
.sec {{ border-radius:14px; padding:10px 18px; color:#fff; font-weight:700; font-size:1.05rem;
  margin:26px 0 10px; display:flex; justify-content:space-between; align-items:center; }}
.sec small {{ font-weight:400; opacity:.9; font-size:.85rem; }}
.s-green {{ background:{GREEN}; }} .s-amber {{ background:#D68F00; }}
.s-teal {{ background:#0E7C86; }} .s-red {{ background:#B03A48; }} .s-blue {{ background:{BLUE}; }} .s-purple {{ background:{PURPLE}; }}
.cmp {{ background:#fff; border-radius:14px; padding:12px 16px; border-left:6px solid {BLUE};
  box-shadow:0 2px 8px rgba(0,0,0,.06); margin-bottom:10px; }}
.cmp .lab {{ font-size:.82rem; color:#5B6B63; }}
.cmp .row {{ display:flex; gap:22px; align-items:baseline; }}
.good {{ color:{GREEN}; font-weight:700; font-size:1.5rem; }}
.bad {{ color:{RED}; font-weight:700; font-size:1.5rem; }}
.tag {{ font-size:.75rem; color:#5B6B63; }}
section[data-testid="stSidebar"] {{ background:#E8EDF2; }}
div[data-testid="stVerticalBlockBorderWrapper"] {{ background:#fff; border-radius:14px; }}
</style>
""", unsafe_allow_html=True)


def hhmm(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def section(cls, title, note=""):
    st.markdown(f'<div class="sec {cls}"><span>{title}</span><small>{note}</small></div>', unsafe_allow_html=True)


def kpi(col, cls, label, value, sub=""):
    col.markdown(f'<div class="kpi {cls}"><div class="lab">{label}</div><div class="val">{value}</div>'
                 f'<div class="sub">{sub}</div></div>', unsafe_allow_html=True)


@st.cache_data(show_spinner=False)
def tonight(mode, seed, n_households, availability, peak, duration, trace_version):
    state = sim.build_neighbourhood(
        seed, n_households=n_households, battery_availability=availability, peak_shortfall_kw=peak,
        shortage_duration_hours=duration,
    )
    return sim.run_evening(state, mode)


@st.cache_data(show_spinner=False)
def month(mode, seed, n_households, availability, peak, duration):
    return sim.run_30_days(
        mode, seed=seed, n_households=n_households,
        battery_availability=availability, peak_shortfall_kw=peak, shortage_duration_hours=duration,
    )


# ---------------------------------------------------------------- navigation and scenario controls
PAGES = ["Overview", "Energy Management", "Smart Plug Control", "Fairness Monitoring",
         "Historical Records", "Community Solar Marketplace", "System Information"]
with st.sidebar:
    st.markdown("### Grid-Saathi")
    current_page = st.radio("Navigate", PAGES, key="dashboard_page", label_visibility="collapsed")
    run_grid = False
    if current_page == "Energy Management":
        st.markdown("#### Simulation inputs")
        with st.form("controls"):
            demand_input = st.number_input("Neighbourhood demand (kW)", min_value=0.0, max_value=2000.0,
                                           value=float(st.session_state.sim_demand), step=25.0,
                                           help="Average power demand for the selected interval.")
            solar_input = st.number_input("Current solar generation (kW)", min_value=0.0, max_value=1000.0,
                                          value=float(st.session_state.sim_solar), step=25.0)
            grid_input = st.number_input("Available grid supply (kW)", min_value=0.0, max_value=1000.0,
                                         value=float(st.session_state.sim_grid_supply), step=25.0)
            battery_energy_input = st.number_input(
                "Available battery energy (kWh)", min_value=0.0,
                max_value=float(available_battery_capacity_kwh),
                value=min(float(st.session_state.sim_battery_energy_kwh), available_battery_capacity_kwh),
                step=max(1.0, available_battery_capacity_kwh / 100),
                help=f"Demo stations contain up to {available_battery_capacity_kwh:.1f} kWh in total before reserves.",
            )
            duration_input = st.slider("Simulation duration (hours)", 0.5, 3.0,
                                       float(st.session_state.sim_duration), 0.5)
            run_grid = st.form_submit_button("Run Grid-Saathi", type="primary", width="stretch")
        if run_grid:
            st.session_state.sim_demand = demand_input
            st.session_state.sim_solar = solar_input
            st.session_state.sim_grid_supply = grid_input
            st.session_state.sim_battery_energy_kwh = battery_energy_input
            st.session_state.sim_duration = duration_input
    if current_page == "Fairness Monitoring":
        st.markdown("#### Fairness settings")
        monthly_limit_input = st.slider("Monthly participation limit", 0, 8,
                                        int(st.session_state.monthly_interruption_limit_setting),
                                        help="Maximum completed voluntary participations per household per calendar month.")
        st.session_state.monthly_interruption_limit_setting = monthly_limit_input
    if current_page == "Smart Plug Control":
        st.markdown("#### Request settings")
        st.number_input("Requested participation duration (hours)", min_value=0.25, max_value=8.0,
                        step=0.25, key="notification_request_duration_hours")
        st.number_input("Response window (minutes)", min_value=1, max_value=1440,
                        step=5, key="notification_response_window_minutes")
    st.caption("DEMO MODE - energy calculations are simulated; demand-response requests are voluntary in-app notifications. No device is controlled.")

# Input values remain in application state when navigating between pages.
demand = float(st.session_state.sim_demand)
solar = float(st.session_state.sim_solar)
grid_supply = float(st.session_state.sim_grid_supply)
battery_available_kwh = float(st.session_state.sim_battery_energy_kwh)
availability = 0.0 if available_battery_capacity_kwh == 0 else min(
    100.0, max(0.0, 100 * battery_available_kwh / available_battery_capacity_kwh),
)
duration = float(st.session_state.sim_duration)
monthly_limit = int(st.session_state.monthly_interruption_limit_setting)
base_peak = max(0.0, float(demand - solar - grid_supply))
peak = base_peak
params = dict(seed=0, n_households=1000, availability=availability / 100,
              peak=float(peak), duration=float(duration))
stage_state = sim.build_neighbourhood(
    seed=0, n_households=params["n_households"], battery_availability=availability / 100,
    peak_shortfall_kw=0, shortage_duration_hours=duration,
)
station_energy_hours = sim.STATION_ENERGY_HOURS
stage_stations = []
for station in stage_state["stations"]:
    available_energy = station["capacity_kw"] * station_energy_hours * availability / 100
    stage_stations.append({
        "station_id": station["id"],
        "capacity_kwh": station["capacity_kw"] * station_energy_hours,
        "available_energy_kwh": available_energy,
        "reserve_energy_kwh": station["capacity_kw"] * station_energy_hours * 0.1,
        "max_output_kw": station["capacity_kw"],
        "available": availability > 0,
        "operating_status": "operational",
    })
energy_result = energy_manager.run_energy_management(
    demand_kw=demand, battery_stations=stage_stations, solar_generation_kw=solar,
    grid_supply_kw=grid_supply, duration_hours=duration, households=[],
)
max_dispatchable_battery_kw = sum(
    min(station["max_output_kw"], max(0.0, station["available_energy_kwh"] - station["reserve_energy_kwh"]) / duration)
    for station in stage_stations if station["available"]
    and station["operating_status"] == "operational"
)
available_resource_energy_kwh = (
    max_dispatchable_battery_kw * duration + solar * duration + grid_supply * duration
)


def run_notification_event():
    """Save the supply calculation, then create voluntary requests if a gap remains."""
    timestamp = datetime.now(timezone.utc).isoformat()
    event_id = f"SIM-{uuid.uuid4().hex}"
    energy_record = {
        "event_id": event_id,
        "timestamp": timestamp,
        "total_demand_kwh": energy_result["original_demand_kwh"],
        "battery_energy_used_kwh": energy_result["battery_kwh"],
        "solar_energy_used_kwh": energy_result["solar_contribution_kwh"],
        "grid_energy_used_kwh": energy_result["grid_contribution_kwh"],
        "smart_plug_reduction_kwh": 0.0,
        "estimated_smart_plug_reduction_kwh": 0.0,
        "remaining_shortage_kwh": energy_result["shortage_before_response_kwh"],
        "demand_kw": demand,
        "duration_hours": duration,
        "battery_power_kw": energy_result["battery_kw"],
        "solar_generation_kw": solar,
        "grid_supply_kw": grid_supply,
        "available_supply_kwh": available_resource_energy_kwh,
    }
    try:
        if not db.save_energy_record(energy_record):
            st.error("This simulation event was already saved.")
            return
        requests = notifications.create_requests_for_shortage(
            event_id=event_id,
            shortage_kwh=energy_result["shortage_before_response_kwh"],
            households=st.session_state.smart_households,
            appliances=st.session_state.smart_appliances,
            participation_history=db.fetch_participation_history(),
            duration_hours=float(st.session_state.get("notification_request_duration_hours", 2.0)),
            response_window_minutes=int(st.session_state.get("notification_response_window_minutes", 30)),
            monthly_limit=int(st.session_state.get("monthly_interruption_limit_setting", 2)),
        )
    except (sqlite3.Error, db.DatabaseValidationError, ValueError) as exc:
        st.error(f"Demand-response event could not be saved: {exc}")
        return
    st.session_state.active_demand_response_event_id = event_id
    st.session_state.active_demand_response_signature = (
        demand, solar, grid_supply, battery_available_kwh, duration,
    )
    st.session_state.last_outreach_count = len(requests)
    st.session_state.smart_participation_history = db.fetch_participation_history()


if run_grid:
    run_notification_event()
    st.rerun()

with st.sidebar:
    st.caption(f"Net shortfall from demand, solar and grid supply: {peak:.0f} kW.")

fair = tonight("fair", **params, trace_version=2)
step = fair["step_min"]


def kwh(series):
    return sum(series) * step / 60


households = st.session_state.smart_households
appliances = st.session_state.smart_appliances
participation_history = db.fetch_participation_history()
eligible_appliances, eligibility_report = notifications.get_eligible_appliances(households, appliances)
eligible_households_now = notifications.eligible_households(households, eligible_appliances)
registered_summary = db.history_summary()
current_available_kwh = available_resource_energy_kwh
current_gap_kwh = energy_result["shortage_before_response_kwh"]
current_estimated_kwh = 0.0
current_reduction_kwh = 0.0
current_final_gap_kwh = current_gap_kwh
last_result = None
all_energy_records = db.fetch_energy_records()
latest_energy_records = all_energy_records[:1]
active_event_id = st.session_state.get("active_demand_response_event_id")
if not active_event_id and latest_energy_records:
    active_event_id = latest_energy_records[0]["event_id"]
active_energy_record = next((row for row in all_energy_records if row["event_id"] == active_event_id), None)
if active_event_id:
    event_reductions = notifications.reductions_for_event(active_event_id)
    requests_for_event = db.fetch_demand_response_requests(event_id=active_event_id)
    if active_energy_record and (requests_for_event or
            st.session_state.get("active_demand_response_event_id") == active_event_id):
        current_gap_kwh = max(
            0.0, float(active_energy_record["total_demand_kwh"])
            - float(active_energy_record["battery_energy_used_kwh"])
            - float(active_energy_record["solar_energy_used_kwh"])
            - float(active_energy_record["grid_energy_used_kwh"]),
        )
        current_estimated_kwh = event_reductions["estimated_reduction_kwh"]
        current_reduction_kwh = event_reductions["verified_reduction_kwh"]
        current_final_gap_kwh = max(0.0, current_gap_kwh - current_reduction_kwh)
        last_result = {
            "estimated_reduction_kwh": current_estimated_kwh,
            "confirmed_reduction_kw": current_reduction_kwh / max(duration, 1e-9),
            "fully_addressed": current_final_gap_kwh <= 1e-9,
        }

if current_page == "Energy Management":
    section("s-blue", "Energy Management", "Existing Phase 1 engine · common interval calculations")
    st.caption("Set interval inputs in the sidebar and click Run Grid-Saathi. If a gap remains, the app creates fair, voluntary in-app requests. Residents perform any action themselves.")
    energy_cols = st.columns(4)
    energy_cols[0].metric("Initial demand", f"{energy_result['original_demand_kwh']:.1f} kWh",
                          f"{demand:.0f} kW  {duration:g} h")
    energy_cols[1].metric("Battery contribution", f"{energy_result['battery_kwh']:.1f} kWh", "Priority 1")
    energy_cols[2].metric("Solar + grid contribution",
                          f"{energy_result['solar_contribution_kwh'] + energy_result['grid_contribution_kwh']:.1f} kWh",
                          "Priorities 2 and 3")
    energy_cols[3].metric("Shortage before response", f"{energy_result['shortage_before_response_kwh']:.1f} kWh")
    stage_table = pd.DataFrame([
        {"Priority": "1  Battery", "Power contributed (kW)": energy_result["battery_kw"],
         "Energy contributed (kWh)": energy_result["battery_kwh"],
         "Remaining demand (kW)": energy_result["remaining_after_battery_kw"]},
        {"Priority": "2  Current solar", "Power contributed (kW)": energy_result["solar_contribution_kw"],
         "Energy contributed (kWh)": energy_result["solar_contribution_kwh"],
         "Remaining demand (kW)": energy_result["remaining_after_solar_kw"]},
        {"Priority": "3  Available grid", "Power contributed (kW)": energy_result["grid_contribution_kw"],
         "Energy contributed (kWh)": energy_result["grid_contribution_kwh"],
         "Remaining demand (kW)": energy_result["shortage_before_response_kw"]},
        {"Priority": "4  Voluntary household response (verified only)",
         "Power contributed (kW)": last_result["confirmed_reduction_kw"] if last_result else 0.0,
         "Energy contributed (kWh)": current_reduction_kwh,
         "Remaining demand (kW)": current_final_gap_kwh / duration},
    ])
    st.dataframe(stage_table, hide_index=True, width="stretch")
    if current_final_gap_kwh > 1e-9:
        if last_result and current_reduction_kwh > 0:
            st.error(f"Unresolved shortage: {current_final_gap_kwh:.2f} kWh remains after source-verified demand reduction.")
        elif current_gap_kwh > 0:
            st.warning(f"Shortage detected: {current_gap_kwh:.2f} kWh remains after battery, solar, and grid. Notification requests ask residents to participate voluntarily; no reduction is assumed.")
        else:
            st.success("Sufficient energy for this interval. Demand response is not required.")
    elif last_result and current_reduction_kwh > 0:
        st.success("Source-verified demand reduction covered the remaining shortage.")
    else:
        st.success("Sufficient energy. No household notification was required.")

    flow_data = pd.DataFrame({
        "Stage": ["Battery supply", "Solar supply", "Grid supply", "Verified voluntary demand reduction"],
        "Energy (kWh)": [energy_result["battery_kwh"], energy_result["solar_contribution_kwh"],
                          energy_result["grid_contribution_kwh"], current_reduction_kwh],
        "Type": ["Supply", "Supply", "Supply", "Demand reduction"],
    })
    st.plotly_chart(px.bar(flow_data, x="Stage", y="Energy (kWh)", color="Type",
                           color_discrete_map={"Supply": GREEN, "Demand reduction": AMBER},
                           title="Energy supply and verified demand reduction"), width="stretch")


if current_page == "Overview":
    # ---------------------------------------------------------------- header
    st.markdown(f"""
    <div class="hero">
      <h1> Grid-Saathi</h1>
      <p>Keeping neighbourhood power on, fairly. Batteries, solar, and grid are accounted for first.
      If a shortage remains, opted-in residents may choose to reduce flexible demand.</p>
      <span class="chip">Simulated data</span>
      <span class="chip">{params['n_households']} households</span>
      <span class="chip">Batteries {availability}% available</span>
      <span class="chip">Net shortfall {peak:.0f} kW</span>
    </div>
    """, unsafe_allow_html=True)

    # ---------------------------------------------------------------- verdict banner
    phase_gap_kw = energy_result["final_shortage_kw"]
    gap_kwh = phase_gap_kw * duration
    if not energy_result["smart_plug_required"]:
        st.success("Battery, solar, and grid cover demand. No voluntary household request was needed.")
    elif last_result is None:
        st.warning(f"Shortage after battery, solar, and grid: {energy_result['shortage_before_response_kw']:.1f} kW. Run Grid-Saathi to create voluntary notification requests.")
    elif last_result["fully_addressed"]:
        st.success(f"Verified demand reduction covers this interval: {last_result['confirmed_reduction_kw']:.1f} kW.")
    else:
        st.error(f"Shortage remains unresolved: {phase_gap_kw:.1f} kW ({gap_kwh:.1f} kWh). No extra load was selected to force a zero result.")
    st.markdown("### Neighbourhood overview")
    cards = st.columns(3)
    cards[0].metric("Registered households", registered_summary["registered_households"])
    cards[1].metric("Registered appliances", registered_summary["registered_appliances"])
    cards[2].metric("Total demand", f"{energy_result['original_demand_kwh']:.1f} kWh",
                    f"{demand:.0f} kW over {duration:g} h")
    cards = st.columns(3)
    cards[0].metric("Available resource energy", f"{current_available_kwh:.1f} kWh",
                    "Battery + solar + grid contributions")
    cards[1].metric("Remaining verified shortage", f"{current_final_gap_kwh:.1f} kWh",
                    "estimated actions do not close the gap")
    cards[2].metric("Verified demand reduction", f"{current_reduction_kwh:.1f} kWh",
                    "requires reliable meter evidence")

    if current_final_gap_kwh > 1e-9:
        if last_result and current_reduction_kwh > 0:
            st.error(f"Unresolved shortage  {current_final_gap_kwh:.1f} kWh remains.")
        elif energy_result["shortage_before_response_kw"] > 0:
            st.warning(f"Shortage detected  {current_gap_kwh:.1f} kWh remains before demand response.")
        else:
            st.success("Sufficient Energy  available resources cover the interval.")
    elif last_result and current_reduction_kwh > 0:
        st.success("Demand Response Active  source-verified voluntary reduction covered this interval's shortage.")
    else:
        st.success("Sufficient Energy  no voluntary household request is needed.")

    overview_flow = pd.DataFrame({
        "Stage": ["Battery", "Solar", "Grid", "Verified voluntary reduction"],
        "Energy (kWh)": [energy_result["battery_kwh"], energy_result["solar_contribution_kwh"],
                          energy_result["grid_contribution_kwh"], current_reduction_kwh],
        "Category": ["Supply", "Supply", "Supply", "Demand reduction"],
    })
    st.plotly_chart(px.bar(overview_flow, x="Stage", y="Energy (kWh)", color="Category",
                           color_discrete_map={"Supply": GREEN, "Demand reduction": AMBER},
                           title="Energy supply and verified demand reduction"), width="stretch")

if current_page == "Smart Plug Control":
    section("s-teal", "Demand Response Management", "voluntary requests ? resident operated")
    st.warning("Grid-Saathi does not directly control household electricity supply or privately owned smart plugs. Demand response is voluntary and household-operated.")
    st.caption("DEMO MODE: this Notification Centre is an in-app prototype. It does not send SMS, email, WhatsApp, or push messages.")
    st.caption("For this demo, the operator uses Accept/Decline to record a resident response. A production resident-facing app would need household authentication.")

    households = db.fetch_households()
    appliances = db.fetch_appliances()
    participation_history = db.fetch_participation_history()
    all_requests = db.fetch_demand_response_requests()
    eligible_appliances, eligibility_report = notifications.get_eligible_appliances(households, appliances)
    eligible_households = notifications.eligible_households(households, eligible_appliances)
    # After declines, withdrawals, or expired responses, continue outreach to
    # the next fair households automatically when the event still has a gap.
    # Existing pending/accepted requests reserve their target; unique event and
    # household pairs prevent duplicate notifications.
    if active_energy_record and active_event_id:
        event_shortage = max(
            0.0, float(active_energy_record["total_demand_kwh"])
            - float(active_energy_record["battery_energy_used_kwh"])
            - float(active_energy_record["solar_energy_used_kwh"])
            - float(active_energy_record["grid_energy_used_kwh"]),
        )
        try:
            follow_up = notifications.create_requests_for_shortage(
                event_id=active_event_id, shortage_kwh=event_shortage,
                households=households, appliances=appliances,
                participation_history=participation_history,
                duration_hours=float(st.session_state.get("notification_request_duration_hours", 2.0)),
                response_window_minutes=int(st.session_state.get("notification_response_window_minutes", 30)),
                monthly_limit=monthly_limit,
            )
            if follow_up:
                all_requests = db.fetch_demand_response_requests()
                st.session_state.last_outreach_count = len(follow_up)
        except (ValueError, db.DatabaseValidationError, sqlite3.Error) as exc:
            st.error(f"Next fair household requests could not be created: {exc}")
    household_by_id = {str(home["household_id"]): home for home in households}
    current_event_reqs = db.fetch_demand_response_requests(event_id=active_event_id) if active_event_id else []
    eligible_ids = {str(home["household_id"]) for home in eligible_households}
    registered_count = sum(bool(home["registered"]) for home in households)
    smart_plug_count = sum(bool(home["registered"] and home["smart_plug_available"]) for home in households)
    no_plug_count = sum(bool(home["registered"] and not home["smart_plug_available"]) for home in households)
    participating_ids = {
        str(request["household_id"]) for request in all_requests
        if request["event_id"] == active_event_id and request["response_status"] == "ACCEPTED"
    }
    overview = st.columns(5)
    overview[0].metric("Total households", len(households))
    overview[1].metric("With household smart plugs", smart_plug_count)
    overview[2].metric("Without smart plugs", no_plug_count)
    overview[3].metric("Eligible for requests", len(eligible_ids))
    overview[4].metric("Currently participating", len(participating_ids))

    status_counts = notifications.request_counts(current_event_reqs)
    st.markdown("#### Notification Centre")
    st.caption(f"Monthly limit: {monthly_limit} completed participations per household. Declines do not count toward the limit; previous request exposure helps rotate outreach fairly.")
    st.caption("After a decline, withdrawal, or expired response, Grid-Saathi creates the next fair in-app requests when eligible households remain. Refresh after a response deadline to check for timeouts.")
    counters = st.columns(4)
    counters[0].metric("Pending · current event", status_counts["PENDING"])
    counters[1].metric("Accepted · current event", status_counts["ACCEPTED"])
    counters[2].metric("Declined · current event", status_counts["DECLINED"])
    counters[3].metric("No response / expired", status_counts["NO_RESPONSE"] + status_counts["EXPIRED"])
    counters = st.columns(3)
    counters[0].metric("Completed", status_counts["COMPLETED"])
    counters[1].metric("Withdrawn", status_counts["WITHDRAWN"])
    counters[2].metric("Current event requests", len(current_event_reqs))

    if active_energy_record:
        initial_shortage = max(
            0.0, float(active_energy_record["total_demand_kwh"])
            - float(active_energy_record["battery_energy_used_kwh"])
            - float(active_energy_record["solar_energy_used_kwh"])
            - float(active_energy_record["grid_energy_used_kwh"]),
        )
        impact = notifications.reductions_for_event(active_event_id)
        verified_gap = max(0.0, initial_shortage - impact["verified_reduction_kwh"])
        impact_cols = st.columns(4)
        impact_cols[0].metric("Initial energy shortage", f"{initial_shortage:.2f} kWh")
        impact_cols[1].metric("Cumulative request targets", f"{impact['requested_reduction_kwh']:.2f} kWh")
        impact_cols[2].metric("Estimated reduction", f"{impact['estimated_reduction_kwh']:.2f} kWh")
        impact_cols[3].metric("Verified reduction", f"{impact['verified_reduction_kwh']:.2f} kWh")
        st.error(f"Remaining verified shortage: {verified_gap:.2f} kWh. Accepting or completing an in-app request does not verify energy savings; no meter verification is connected.")
        if initial_shortage > 0:
            if st.button("Send next fair notification requests", type="primary", key="send_next_demand_response"):
                try:
                    created = notifications.create_requests_for_shortage(
                        event_id=active_event_id,
                        shortage_kwh=initial_shortage,
                        households=households,
                        appliances=appliances,
                        participation_history=participation_history,
                        duration_hours=float(st.session_state.get("notification_request_duration_hours", 2.0)),
                        response_window_minutes=int(st.session_state.get("notification_response_window_minutes", 30)),
                        monthly_limit=monthly_limit,
                    )
                    st.session_state.last_outreach_count = len(created)
                    st.success(f"Created {len(created)} voluntary in-app request(s).")
                    st.rerun()
                except (ValueError, db.DatabaseValidationError, sqlite3.Error) as exc:
                    st.error(f"Requests could not be created: {exc}")
    else:
        st.info("Run **Run Grid-Saathi** from Energy Management first. A notification event is created only when that calculation leaves a shortage.")

    st.markdown("#### Household responses")
    if not current_event_reqs:
        if active_energy_record and current_gap_kwh <= 1e-9:
            st.info("This event has sufficient supply. No voluntary household request was needed.")
        elif active_energy_record:
            st.warning("No eligible consenting households with safe, approved flexible appliances remain for this event.")
        else:
            st.info("Run an energy simulation with a shortage to create the first fair request batch.")
    else:
        for request in current_event_reqs:
            home = household_by_id.get(str(request["household_id"]), {})
            mode = "Use own smart plug app or operate manually" if request["participation_mode"] == "smart_plug_assisted" else "Manual voluntary reduction"
            title = f"{home.get('household_name', request['household_id'])} · {request['response_status']} · {mode}"
            with st.expander(title, expanded=False):
                copy = notifications.notification_copy(request["participation_mode"], request["requested_duration_hours"])
                st.markdown(f"**{copy['title']}**")
                st.write(copy["message"])
                st.caption(
                    f"Event {request['event_id']} ? Requested duration {request['requested_duration_hours']:g} h ? "
                    f"Requested {request['requested_at']} ? Deadline {request['response_deadline']} ? "
                    f"Response {request.get('response_timestamp') or 'not received'}"
                )
                if request["response_status"] == "PENDING":
                    yes, no = st.columns(2)
                    if yes.button("Accept", key=f"accept_{request['request_id']}"):
                        try:
                            notifications.accept_request(request["request_id"])
                            st.rerun()
                        except (ValueError, db.DatabaseValidationError, sqlite3.Error) as exc:
                            st.error(str(exc))
                    if no.button("Decline", key=f"decline_{request['request_id']}"):
                        try:
                            notifications.decline_request(request["request_id"])
                            st.rerun()
                        except (ValueError, db.DatabaseValidationError, sqlite3.Error) as exc:
                            st.error(str(exc))
                elif request["response_status"] == "ACCEPTED":
                    permitted = [item for item in eligible_appliances
                                 if str(item["household_id"]) == str(request["household_id"])]
                    labels = {str(item["appliance_id"]): f"{item['appliance_name']} ({item['rated_power_kw']} kW)"
                              for item in permitted}
                    selected = st.multiselect(
                        "Approved appliances you voluntarily switched off",
                        list(labels), format_func=lambda value: labels[value],
                        key=f"completed_appliances_{request['request_id']}",
                    )
                    reported_duration = st.number_input(
                        "Hours you actually reduced load",
                        min_value=0.01, max_value=float(request["requested_duration_hours"]),
                        value=float(request["requested_duration_hours"]), step=0.25,
                        key=f"reported_duration_{request['request_id']}",
                        help="Used only to calculate an estimate. It is not meter verification.",
                    )
                    done, withdraw = st.columns(2)
                    if done.button("Mark action completed", key=f"complete_{request['request_id']}", disabled=not selected):
                        try:
                            result = notifications.complete_request(
                                request["request_id"], selected,
                                reported_duration_hours=reported_duration,
                            )
                            st.success(
                                f"Participation recorded. Estimated reduction: {result['estimated_reduction_kwh']:.2f} kWh. "
                                "Verified reduction remains 0.00 kWh without reliable meter evidence."
                            )
                            st.rerun()
                        except (ValueError, db.DatabaseValidationError, sqlite3.Error) as exc:
                            st.error(str(exc))
                    if withdraw.button("Withdraw participation", key=f"withdraw_{request['request_id']}"):
                        try:
                            notifications.withdraw_request(request["request_id"])
                            st.rerun()
                        except (ValueError, db.DatabaseValidationError, sqlite3.Error) as exc:
                            st.error(str(exc))
                elif request["response_status"] == "COMPLETED":
                    st.caption(
                        f"Estimated: {request['estimated_reduction_kwh']:.2f} kWh ? "
                        f"Verified: {request['verified_reduction_kwh']:.2f} kWh ? "
                        f"Completed: {request.get('completion_timestamp') or 'unknown'}"
                    )

    st.markdown("#### Participation Monitoring")
    if current_event_reqs:
        rows = []
        for request in current_event_reqs:
            home = household_by_id.get(str(request["household_id"]), {})
            rows.append({
                "Household": home.get("household_name", request["household_id"]),
                "Mode": request["participation_mode"],
                "Duration (hours)": request["requested_duration_hours"],
                "Reported duration (hours)": request.get("reported_duration_hours"),
                "Status": request["response_status"],
                "Response timestamp": request.get("response_timestamp"),
                "Withdrawal timestamp": request.get("withdrawal_timestamp"),
                "Completion timestamp": request.get("completion_timestamp"),
                "Requested (kWh)": request["requested_reduction_kwh"],
                "Estimated (kWh)": request["estimated_reduction_kwh"],
                "Verified (kWh)": request["verified_reduction_kwh"],
                "Verification source": request.get("verification_source") or "Not meter-verified",
            })
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    else:
        st.caption("Participation records appear after notification requests are created.")

    st.markdown("#### Fairness Monitoring")
    fairness_report = fairness_engine.notification_fairness_report(
        households, participation_history, monthly_limit=monthly_limit,
    )
    ranked_homes = fairness_engine.rank_households_for_notifications(
        eligible_households, participation_history, monthly_limit=monthly_limit,
    )
    rank_by_id = {row["household_id"]: index + 1 for index, row in enumerate(ranked_homes)}
    fairness_rows = []
    request_counts_by_home = {}
    for request in all_requests:
        counts = request_counts_by_home.setdefault(request["household_id"], {})
        counts[request["response_status"]] = counts.get(request["response_status"], 0) + 1
    for row in fairness_report:
        eligibility_reason = row["eligibility_reason"]
        if row["eligible_for_request"] and row["household_id"] not in eligible_ids:
            eligibility_reason = "No safe, permitted flexible appliance is currently available"
        fairness_rows.append({
            "Fairness rank": (str(rank_by_id[row["household_id"]])
                              if row["household_id"] in rank_by_id else "Not ranked"),
            "Household": row["household_id"],
            "Mode": row["participation_mode"],
            "Completed participations": row["total_interruptions"],
            "This month": row["monthly_interruptions"],
            "Last participation": row["last_interruption_at"],
            "Requests received": sum(request_counts_by_home.get(row["household_id"], {}).values()),
            "Declined": request_counts_by_home.get(row["household_id"], {}).get("DECLINED", 0),
            "Eligibility / exclusion reason": eligibility_reason,
        })
    st.caption("Declines, expiry, and no response do not count as participation or consume the monthly limit. Request exposure is used only as a rotation tie-breaker so the same households are not repeatedly contacted.")
    st.dataframe(pd.DataFrame(fairness_rows), hide_index=True, width="stretch")

    with st.expander("Household and appliance records", expanded=False):
        st.dataframe(pd.DataFrame(households), hide_index=True, width="stretch")
        if eligibility_report:
            st.dataframe(pd.DataFrame(eligibility_report)[[
                "appliance_id", "household_id", "appliance_name", "rated_power_kw",
                "permission_active", "critical_status", "smart_plug_available", "eligible", "eligibility_reason",
            ]], hide_index=True, width="stretch", height=300)
        form_left, form_right = st.columns(2)
        with form_left:
            with st.form("add_household_form"):
                st.markdown("**Register household**")
                new_household_id = st.text_input("Household ID", key="new_household_id")
                new_household_name = st.text_input("Display name", key="new_household_name")
                new_registered = st.checkbox("Registered", value=True, key="new_registered")
                new_consent = st.checkbox("Consent active", value=False, key="new_consent")
                new_house_plug = st.checkbox("Household smart plug available", value=False, key="new_house_plug")
                add_house = st.form_submit_button("Add household")
            if add_house:
                try:
                    record = plugs.register_household(households, new_household_id, new_household_name,
                                                      registered=new_registered, consent_active=new_consent,
                                                      smart_plug_available=new_house_plug)
                    db.add_household(record)
                    st.rerun()
                except (ValueError, sqlite3.Error, db.DatabaseValidationError) as exc:
                    st.error(str(exc))
        with form_right:
            with st.form("add_appliance_form"):
                st.markdown("**Register approved flexible appliance**")
                appliance_house = st.selectbox("Household for appliance", [h["household_id"] for h in households], key="new_appliance_house")
                new_appliance_id = st.text_input("Appliance ID", key="new_appliance_id")
                new_appliance_name = st.text_input("Appliance name", key="new_appliance_name")
                new_category = st.text_input("Category", value="water heating", key="new_appliance_category")
                new_power = st.number_input("Rated power (kW)", min_value=0.01, value=1.0, step=0.1, key="new_appliance_power")
                new_permission = st.checkbox("Household explicitly permits voluntary pause", value=False, key="new_permission")
                new_critical = st.checkbox("Critical / protected appliance", value=False, key="new_critical")
                new_appliance_plug = st.checkbox("Appliance is compatible with household smart plug", value=False, key="new_appliance_plug")
                new_safety_approved = st.checkbox("Safety approved (required for water pumps)", value=False, key="new_safety_approved")
                new_conditions = st.checkbox("Operating conditions currently safe", value=False, key="new_conditions")
                add_appliance_button = st.form_submit_button("Add appliance")
            if add_appliance_button:
                try:
                    record = plugs.add_appliance(
                        appliances, households, appliance_id=new_appliance_id, household_id=appliance_house,
                        appliance_name=new_appliance_name, category=new_category, rated_power_kw=new_power,
                        permission_active=new_permission, critical_status=new_critical,
                        smart_plug_available=new_appliance_plug, safety_approved=new_safety_approved,
                        operating_conditions_met=new_conditions,
                    )
                    db.add_appliance(record)
                    st.rerun()
                except (ValueError, sqlite3.Error, db.DatabaseValidationError) as exc:
                    st.error(str(exc))
        if households and appliances:
            st.markdown("**Update consent and appliance permission**")
            setting_left, setting_right = st.columns(2)
            with setting_left:
                selected_home_id = st.selectbox(
                    "Household", [str(home["household_id"]) for home in households],
                    key="consent_edit_household",
                )
                selected_home = next(home for home in households
                                     if str(home["household_id"]) == selected_home_id)
                consent_value = st.checkbox(
                    "Consent active", value=bool(selected_home["consent_active"]),
                    key=f"consent_edit_value_{selected_home_id}",
                )
                if st.button("Save household consent", key="save_household_consent"):
                    try:
                        db.update_household_consent(selected_home_id, consent_value)
                        st.success("Household consent updated. Revocation takes effect immediately for new requests.")
                        st.rerun()
                    except (ValueError, sqlite3.Error, db.DatabaseValidationError) as exc:
                        st.error(str(exc))
            with setting_right:
                selected_appliance_id = st.selectbox(
                    "Appliance", [str(item["appliance_id"]) for item in appliances],
                    format_func=lambda value: next(
                        f"{item['appliance_name']} ({item['household_id']})" for item in appliances
                        if str(item["appliance_id"]) == value
                    ), key="permission_edit_appliance",
                )
                selected_appliance = next(item for item in appliances
                                          if str(item["appliance_id"]) == selected_appliance_id)
                permission_value = st.checkbox(
                    "Appliance permission active", value=bool(selected_appliance["permission_active"]),
                    key=f"permission_edit_value_{selected_appliance_id}",
                )
                if st.button("Save appliance permission", key="save_appliance_permission"):
                    try:
                        db.update_appliance_permission(selected_appliance_id, permission_value)
                        st.success("Appliance permission updated.")
                        st.rerun()
                    except (ValueError, sqlite3.Error, db.DatabaseValidationError) as exc:
                        st.error(str(exc))

if current_page == "Fairness Monitoring":
    section("s-blue", "Fairness Monitoring", "consent-based requests · persistent participation history")
    st.caption(f"Monthly limit: {monthly_limit} completed voluntary participations per household. Declines do not count toward the limit; prior request exposure is a rotation tie-breaker.")
    fairness_report = fairness_engine.notification_fairness_report(
        households, participation_history, monthly_limit=monthly_limit,
    )
    fairness_ranking = fairness_engine.rank_households_for_notifications(
        eligible_households_now, participation_history, monthly_limit=monthly_limit,
    )
    rank_positions = {row["household_id"]: index + 1 for index, row in enumerate(fairness_ranking)}
    eligible_now_ids = {str(home["household_id"]) for home in eligible_households_now}
    request_count_by_home = {}
    for request in db.fetch_demand_response_requests():
        stats = request_count_by_home.setdefault(request["household_id"], {})
        stats[request["response_status"]] = stats.get(request["response_status"], 0) + 1
    fair_rows = []
    for row in fairness_report:
        counts = request_count_by_home.get(row["household_id"], {})
        eligibility_reason = row["eligibility_reason"]
        if row["eligible_for_request"] and row["household_id"] not in eligible_now_ids:
            eligibility_reason = "No safe, permitted flexible appliance is currently available"
        fair_rows.append({
            "Fairness rank": (str(rank_positions[row["household_id"]])
                              if row["household_id"] in rank_positions else "Not ranked"),
            "Household": row["household_id"],
            "Mode": row["participation_mode"],
            "Completed participations": row["total_interruptions"],
            "This month": row["monthly_interruptions"],
            "Last participation": row["last_interruption_at"],
            "Requests": sum(counts.values()),
            "Declined": counts.get("DECLINED", 0),
            "Eligibility / exclusion reason": eligibility_reason,
        })
    f1, f2, f3 = st.columns(3)
    notification_history = [row for row in participation_history
                            if row.get("source", "notification") == "notification"]
    f1.metric("Completed household participations",
              sum(row["participation_status"] == "COMPLETED" for row in notification_history))
    f2.metric("Eligible households now", len(fairness_ranking))
    f3.metric("Monthly participation limit", monthly_limit)
    if fair_rows:
        st.dataframe(pd.DataFrame(fair_rows), hide_index=True, width="stretch")
    completed_history = [row for row in notification_history if row["participation_status"] == "COMPLETED"]
    if completed_history:
        counts = pd.DataFrame(completed_history).groupby("household_id", as_index=False).size()
        st.plotly_chart(px.bar(counts, x="household_id", y="size",
                               title="Completed participation distribution",
                               labels={"household_id": "Household", "size": "Completed requests"}),
                        width="stretch")
    else:
        st.info("No completed voluntary participation history yet.")

    # The following older profile is a separate illustration, not actual outreach.
    st.info("Illustrative fairness simulation below: its synthetic households and response assumptions are separate from the persistent notification records above. No requests are sent and no devices are controlled by this chart.")
    section("s-green", "Illustrative shortage and response profile",
            f"synthetic example  {hhmm(fair['times'][0])} to {hhmm(fair['times'][-1] + step)}")
    with st.container(border=True):
        layers = ["From batteries", "Potential voluntary reduction (illustrative)", "Still short"]
        df = pd.DataFrame({
            "minute": fair["times"],
            layers[0]: fair["battery_kw"],
            layers[1]: fair["household_kw"],
            layers[2]: fair["unserved_kw"],
        })
        long = df.melt("minute", var_name="source", value_name="kW")
        long["rank"] = long["source"].map({name: i for i, name in enumerate(layers)})
        chart = (
            alt.Chart(long)
            .mark_area(opacity=0.92)
            .encode(
                x=alt.X("minute:Q", axis=time_axis(fair["times"]),
                        scale=alt.Scale(domain=[fair["times"][0], fair["times"][-1] + step])),
                y=alt.Y("kW:Q", stack="zero", title="Shortfall (kW)"),
                color=alt.Color(
                    "source:N",
                    scale=alt.Scale(domain=layers, range=[GREEN, AMBER, RED]),
                    legend=alt.Legend(title=None, orient="top"),
                ),
                order=alt.Order("rank:Q"),
                tooltip=["source:N", "kW:Q"],
            )
            .properties(height=300)
        )
        st.altair_chart(chart, width="stretch")
        st.caption("Separate 1,000-home model profile. The amber area is hypothetical flexible demand that residents might voluntarily reduce; it is not measured or verified savings. Red is the remaining gap.")

    # ---------------------------------------------------------------- map
    def rgb(hex_):
        return [int(hex_[i:i + 2], 16) for i in (1, 3, 5)]


    @st.cache_data(show_spinner=False)
    def neighbourhood(seed, n_households, availability, peak, duration, data_version):
        return sim.build_neighbourhood(seed, n_households=n_households, battery_availability=availability,
                                       peak_shortfall_kw=peak, shortage_duration_hours=duration)


    def view():
        return pdk.ViewState(latitude=sim.CENTER[0], longitude=sim.CENTER[1], zoom=15.3, pitch=0)


    section("s-teal", "Neighbourhood map: Kumaraswamy Layout, Bengaluru", "Area is real; stations and homes are simulated")
    nb = neighbourhood(**params, data_version=2)
    with st.container(border=True):
        labels = [hhmm(t) for t in fair["times"]]
        peak_i = fair["shortfall_kw"].index(max(fair["shortfall_kw"]))
        when = st.select_slider("Time tonight", options=labels, value=labels[peak_i])
        i = labels.index(when)

        # Synthetic illustration: this marks hypothetical requests, not appliance state.
        active_ids, run = set(), 0.0
        for h in fair["asked"]:
            if run >= fair["household_kw"][i] - 1e-9:
                break
            active_ids.add(h["id"])
            run += h["kw"]

        total_avail = sum(s["available_kw"] for s in nb["stations"]) or 1
        stn = pd.DataFrame([{
            "lat": s["lat"], "lon": s["lon"], "name": f"Station {s['id']}", "id": "",
            "kw": round(fair["battery_kw"][i] * s["available_kw"] / total_avail),
            "can_pause_kw": s["available_kw"], "kind": "Battery station",
            "radius": 40 + 70 * (fair["battery_kw"][i] * s["available_kw"] / total_avail) / 150,
        } for s in nb["stations"]])
        stn["state"] = "Supplying " + stn["kw"].astype(str) + " kW"
        stn["label"] = stn["name"] + ": " + stn["kw"].astype(str) + " kW"
        lines = pd.DataFrame([{"a": [s.lon, s.lat], "b": [sim.CENTER[1], sim.CENTER[0]], "w": 2 + s.kw / 25}
                              for s in stn.itertuples()])

        homes = pd.DataFrame(nb["households"])
        homes = homes[homes["agreed"]].copy()
        homes["name"] = ""
        if "building_type" in homes:
            homes["kind"] = homes["building_type"]
        homes["state"] = homes.apply(
            lambda r: "Illustrative request" if r["id"] in active_ids else ("Protected load" if r["critical"] else "Opted in"), axis=1)
        palette = {"Illustrative request": rgb(AMBER) + [235], "Opted in": rgb(GREY) + [150], "Protected load": rgb(RED) + [230]}
        homes["color"] = homes["state"].map(palette)
        homes["radius"] = homes["state"].map({"Illustrative request": 11, "Opted in": 6, "Protected load": 9})

        layers_map = [
            pdk.Layer("LineLayer", lines, get_source_position="a", get_target_position="b",
                      get_width="w", get_color=rgb(GREEN) + [110]),
            pdk.Layer("ScatterplotLayer", homes, get_position="[lon, lat]", get_fill_color="color",
                      get_radius="radius", pickable=True),
            pdk.Layer("ScatterplotLayer", stn, get_position="[lon, lat]", get_fill_color=rgb(GREEN) + [240],
                      get_line_color=[255, 255, 255], stroked=True, line_width_min_pixels=2,
                      get_radius="radius", pickable=True),
            pdk.Layer("TextLayer", stn, get_position="[lon, lat]", get_text="label", get_size=14,
                      get_color=[20, 40, 30], get_pixel_offset=[0, -26]),
        ]
        tip = {"html": "<b>{name}{id}</b><br/>{state}<br/>Illustrative flexible load: {can_pause_kw} kW<br/>Type: {kind}",
               "style": {"color": "white"}}
        st.pydeck_chart(pdk.Deck(layers=layers_map, initial_view_state=view(), tooltip=tip,
                                 map_style="light"), height=480)
        st.caption(
            f"At {when}: batteries supply {fair['battery_kw'][i]:.0f} kW (green, line thickness shows output), "
            f"{len(active_ids)} households receive hypothetical requests (amber). Grey: opted in. Red: protected loads. "
            "Positions are simulated. Map tiles need an internet connection."
        )

    # ---------------------------------------------------------------- who was asked
    section("s-amber", "Households selected in the illustration", f"synthetic fairness profile · {len(fair['asked'])} homes and shops")
    with st.container(border=True):
        if fair["asked"]:
            asked = pd.DataFrame(fair["asked"])
            asked["how"] = asked["smart_plug"].map({True: "In-app request (resident uses own plug)", False: "In-app request (manual action)"})
            st.dataframe(
                asked[["id", "kind", "kw", "how", "pauses"]].rename(columns={
                    "id": "Home", "kind": "Type", "kw": "Flexible load estimate (kW)",
                    "how": "Request channel", "pauses": "Illustrative participations this month",
                }),
                hide_index=True, width="stretch", height=260,
            )
            pick = st.selectbox("Why was this home asked?", [h["id"] for h in fair["asked"]])
            h = next(x for x in fair["asked"] if x["id"] == pick)
            trace = h.get("trace")
            if not trace:
                trace = {
                    "agreed": True,
                    "critical": h["critical"],
                    "pauses_before": max(0, h["pauses"] - 1),
                    "monthly_cap": sim.MONTHLY_CAP,
                    "selection_order": [x["id"] for x in fair["asked"]].index(h["id"]) + 1,
                    "load_type": "signboard lights" if h["kind"] == "shop" else "water pump",
                    "pausable_kw": h["kw"],
                }
            st.markdown(f'**{h["id"]} ({h["kind"]}) would receive a voluntary request in this illustration:**')
            st.info(sim.explain_decision(trace))
        else:
            st.info("The batteries covered the whole gap, so no illustrative household request was needed.")

    with st.expander("Natural-language what-if", expanded=False):
        st.caption("Describe a scenario. Gemini converts it to bounded settings; the simulator computes the outcome.")
        with st.form("what_if_form"):
            what_if_prompt = st.text_input("What should change?", placeholder="What if two stations go offline?")
            run_what_if = st.form_submit_button("Run what-if")
        if run_what_if:
            try:
                changes = what_if.parse_prompt(what_if_prompt)
                overrides = changes.model_dump(exclude_none=True)
                offline = overrides.pop("offline_station_ids", [])
                scenario_demand = overrides.get("electricity_demand_kw", demand)
                scenario_solar = overrides.get("solar_generation_kw", solar)
                scenario_grid = overrides.get("grid_supply_kw", grid_supply)
                scenario_availability = overrides.get("battery_availability_pct", availability) / 100
                scenario_duration = overrides.get("shortage_duration_hours", duration)
                scenario_peak = max(0, scenario_demand - scenario_solar - scenario_grid)
                scenario_state = sim.build_neighbourhood(
                    0, 1000, scenario_availability, scenario_peak, scenario_duration,
                    offline_station_ids=offline,
                )
                scenario_result = sim.run_evening(scenario_state, "fair")
                st.session_state["what_if_result"] = {
                    "changes": overrides | {"offline_station_ids": offline},
                    "peak_kw": max(scenario_result["shortfall_kw"]),
                    "battery_kwh": kwh(scenario_result["battery_kw"]),
                    "asked": len(scenario_result["asked"]),
                    "gap_kwh": kwh(scenario_result["unserved_kw"]),
                }
                st.session_state.pop("what_if_error", None)
            except Exception as exc:
                st.session_state["what_if_error"] = str(exc)
        if st.session_state.get("what_if_error"):
            st.error(f"Could not apply that scenario: {st.session_state['what_if_error']}")
        result = st.session_state.get("what_if_result")
        if result:
            st.write("Validated changes:")
            st.json(result["changes"])
            wc1, wc2, wc3, wc4 = st.columns(4)
            wc1.metric("Peak shortfall", f"{result['peak_kw']:.0f} kW")
            wc2.metric("Battery energy", f"{result['battery_kwh']:.1f} kWh")
            wc3.metric("Homes and shops asked", result["asked"])
            wc4.metric("Gap remaining", f"{result['gap_kwh']:.1f} kWh")

    # ---------------------------------------------------------------- 30 days
    section("s-blue", "Fairness over 30 evenings", "Grid-Saathi rules vs a random pick")
    fair_m, naive_m = month("fair", **params), month("naive", **params)
    fm, nm = fair_m["metrics"], naive_m["metrics"]

    briefing_facts = {
        "peak_shortfall": f"{max(fair['shortfall_kw']):.1f} kW",
        "battery_energy": f"{kwh(fair['battery_kw']):.1f} kWh",
        "households_asked": str(len(fair["asked"])),
        "gap_left": f"{kwh(fair['unserved_kw']):.1f} kWh",
        "period": "30 evenings",
        "critical_paused": str(fm["critical_homes_paused"]),
        "over_cap": str(fm["homes_over_cap"]),
        "gini": f"{fm['evenness_gini']:.2f}",
        "gap_nights": str(fm["nights_with_gap_left"]),
    }
    briefing_text, briefing_source = sim.make_operator_briefing(briefing_facts)
    section("s-purple", "Illustrative operator briefing", "synthetic 30-evening fairness profile")
    with st.container(border=True):
        st.info(briefing_text)
        st.caption(f"{briefing_source} · based on the separate synthetic profile, not live records")

    cards = [
        ("Critical homes interrupted", "critical_homes_paused"),
        ("Most participations for one home", "max_pauses_one_home"),
        ("Homes over the monthly cap", "homes_over_cap"),
        ("Unevenness (0 = equal, 1 = one home takes all)", "evenness_gini"),
    ]
    cols = st.columns(4)
    for col, (label, key) in zip(cols, cards):
        col.markdown(
            f'<div class="cmp"><div class="lab">{label}</div><div class="row">'
            f'<div><div class="good">{fm[key]}</div><div class="tag">Grid-Saathi</div></div>'
            f'<div><div class="bad">{nm[key]}</div><div class="tag">Random pick</div></div></div></div>',
            unsafe_allow_html=True,
        )

    def mark(ok):
        return '<span class="pass"> Yes</span>' if ok else '<span class="fail"> No</span>'


    checks = [
        ("Only homes that opted in are asked", True, True),
        ("No critical home is selected for an illustrative request", fm["critical_homes_paused"] == 0, nm["critical_homes_paused"] == 0),
        (f"No home exceeds {sim.MONTHLY_CAP} illustrative requests per month", fm["homes_over_cap"] == 0, nm["homes_over_cap"] == 0),
        ("Illustrative requests are spread evenly (unevenness 0.2 or less)", fm["evenness_gini"] <= 0.2, nm["evenness_gini"] <= 0.2),
    ]
    rows_html = "".join(f"<tr><td>{t}</td><td>{mark(f)}</td><td>{mark(n)}</td></tr>" for t, f, n in checks)
    st.markdown(f'<table class="chk"><tr><th>Fairness guarantee</th><th>Grid-Saathi</th><th>Random pick</th></tr>{rows_html}</table>',
                unsafe_allow_html=True)
    st.write("")

    st.caption(f"Random pick skips the critical-load check and monthly cap. Nights with a gap left: Grid-Saathi {fm['nights_with_gap_left']}, random pick {nm['nights_with_gap_left']}.")

    # ---------------------------------------------------------------- confirm and replace
    @st.cache_data(show_spinner=False)
    def live_night(seed, n_households, availability, peak, rate, replace, duration):
        state = sim.build_neighbourhood(seed, n_households=n_households, battery_availability=availability,
                                        peak_shortfall_kw=peak, shortage_duration_hours=duration)
        return sim.run_evening_live(state, rate, replace)


    section("s-red", "Confirm, replace and hand off", "What happens when people do not reply")
    rate = st.slider("Share of homes that reply YES when asked (%)", 30, 100, 70, 5) / 100
    lv = live_night(params["seed"], params["n_households"], params["availability"], params["peak"], rate, True,
                    params["duration"])
    nl = live_night(params["seed"], params["n_households"], params["availability"], params["peak"], rate, False,
                    params["duration"])
    ls = lv["stats"]
    c1, c2, c3, c4 = st.columns(4)
    kpi(c1, "k-blue", "Homes asked", ls["asked"], f"{ls['replied']} said yes")
    kpi(c2, "k-red", "No reply", ls["no_reply"], "caught and replaced")
    kpi(c3, "k-amber", "Handoffs", ls["handoffs"], "thank-you plus next home asked")
    kpi(c4, "k-green", "Gap left tonight", f"{kwh(lv['unserved_kw']):.0f} kWh",
        f"without the loop: {kwh(nl['unserved_kw']):.0f} kWh")
    st.write("")

    with st.expander("Event log for tonight (asks, replies, replacements, handoffs)"):
        ev = pd.DataFrame(lv["events"])
        if len(ev):
            ev["time"] = ev["time"].map(hhmm)
            st.dataframe(ev.rename(columns={"time": "Time", "home": "Home", "event": "Event", "channel": "Channel", "message": "Message"}),
                         hide_index=True, width="stretch", height=320,
                         column_config={"Message": st.column_config.TextColumn(width="large")})

    # ---------------------------------------------------------------- message log
    section("s-purple", "Mock message log", "Nothing is actually sent")
    with st.container(border=True):
        if not fair["asked"] or not fair["window"]:
            st.info("The batteries covered the whole gap, so no messages were needed.")
        else:
            channel_names = {"sms": "SMS", "ivr": "Voice call (IVR)"}
            sent_at = hhmm(fair["window"][0] - 15)
            rows = [{
                "Sent at": sent_at,
                "Home": h["id"],
                "Channel": "In-app request (resident operates own plug)" if h["smart_plug"] else "In-app request (manual action)",
                "Language": "Hindi" if h["lang"] == "hi" else "English",
                "Message": sim.draft_message(h, fair["window"]),
            } for h in fair["asked"]]
            st.dataframe(
                pd.DataFrame(rows[:25]), hide_index=True, width="stretch", height=300,
                column_config={"Message": st.column_config.TextColumn(width="large")},
            )
            if len(rows) > 25:
                st.caption(f"Showing the first 25 of {len(rows)} messages. Gemini wording is cached; templates are used if Gemini is unavailable.")

if current_page == "Historical Records":
    section("s-blue", "Historical Records", "SQLite · energy events and voluntary participation")
    summary = db.history_summary()
    history_metrics = st.columns(5)
    history_metrics[0].metric("Registered households", summary["registered_households"])
    history_metrics[1].metric("Registered appliances", summary["registered_appliances"])
    history_metrics[2].metric("Energy simulations", summary["energy_simulations"])
    history_metrics[3].metric("Meter-verified reduction", f"{summary['confirmed_smart_plug_reduction_kwh']:.2f} kWh")
    history_metrics[4].metric("Completed voluntary participation", summary["household_interruptions"])

    energy_history = db.fetch_energy_records()
    request_history = db.fetch_demand_response_requests()
    legacy_commands = db.fetch_smart_plug_events()
    legacy_fairness = db.fetch_fairness_history()
    stamps = [row.get("timestamp") for row in energy_history + legacy_commands + legacy_fairness]
    stamps += [row.get("requested_at") for row in request_history]
    stamps = [stamp for stamp in stamps if stamp]
    household_ids = sorted({str(row["household_id"]) for row in request_history + legacy_commands + legacy_fairness})
    start_date = end_date = None
    selected_households: list[str] = []
    selected_status = "All"
    if stamps:
        parsed_dates = pd.to_datetime(stamps, errors="coerce", utc=True).dropna()
        if not parsed_dates.empty:
            minimum, maximum = parsed_dates.min().date(), parsed_dates.max().date()
            filters = st.columns(3)
            date_range = filters[0].date_input("Date range", value=(minimum, maximum),
                                               min_value=minimum, max_value=maximum)
            selected_households = filters[1].multiselect("Households", household_ids)
            statuses = sorted({row["response_status"] for row in request_history})
            selected_status = filters[2].selectbox("Request status", ["All"] + statuses)
            start_date, end_date = date_range if isinstance(date_range, tuple) and len(date_range) == 2 else (minimum, maximum)

    def date_filtered(rows, key):
        output = []
        for row in rows:
            stamp = pd.to_datetime(row.get(key), errors="coerce", utc=True)
            if start_date is None or pd.isna(stamp) or start_date <= stamp.date() <= end_date:
                output.append(row)
        return output

    energy_history = date_filtered(energy_history, "timestamp")
    request_history = [row for row in date_filtered(request_history, "requested_at")
                       if (not selected_households or str(row["household_id"]) in selected_households)
                       and (selected_status == "All" or row["response_status"] == selected_status)]
    legacy_commands = [row for row in date_filtered(legacy_commands, "timestamp")
                       if not selected_households or str(row["household_id"]) in selected_households]
    legacy_fairness = [row for row in date_filtered(legacy_fairness, "timestamp")
                       if not selected_households or str(row["household_id"]) in selected_households]

    if not energy_history and not request_history and not legacy_commands and not legacy_fairness:
        st.info("No matching records yet. Run an energy simulation, or adjust the filters.")
    if energy_history:
        energy_df = pd.DataFrame(energy_history)
        energy_df["timestamp"] = pd.to_datetime(energy_df["timestamp"], errors="coerce", utc=True)
        energy_df = energy_df.sort_values("timestamp")
        st.markdown("**Energy records**")
        st.dataframe(energy_df, hide_index=True, width="stretch")
        energy_lines = energy_df.melt(
            id_vars=["timestamp"], value_vars=["total_demand_kwh", "available_supply_kwh"],
            var_name="measure", value_name="energy_kwh",
        )
        energy_lines["measure"] = energy_lines["measure"].map({
            "total_demand_kwh": "Demand", "available_supply_kwh": "Battery + solar + grid supply",
        })
        st.plotly_chart(px.line(energy_lines, x="timestamp", y="energy_kwh", color="measure",
                                markers=True, title="Recorded demand and available supply"), width="stretch")

    st.markdown("**Demand-response requests and responses**")
    if request_history:
        request_df = pd.DataFrame(request_history)
        request_df["estimated_reduction_kwh"] = request_df["estimated_reduction_kwh"].astype(float)
        st.dataframe(request_df[[
            "event_id", "household_id", "participation_mode", "requested_duration_hours",
            "reported_duration_hours",
            "requested_at", "response_status", "response_timestamp", "completion_timestamp",
            "withdrawal_timestamp",
            "requested_reduction_kwh", "estimated_reduction_kwh", "verified_reduction_kwh",
            "verification_source",
        ]], hide_index=True, width="stretch")
        st.caption("Resident-reported reductions are estimates. Only source-backed meter evidence is counted as verified.")
        impact = request_df.groupby("response_status", as_index=False).size()
        st.plotly_chart(px.bar(impact, x="response_status", y="size", title="Request outcomes"), width="stretch")
    else:
        st.caption("No request records match the selected filters.")

    if legacy_commands or legacy_fairness:
        with st.expander("Legacy simulated device records (not physical control or verified savings)"):
            st.caption("These records came from the older simulation workflow. They are retained for history, excluded from current verified savings and fairness totals.")
            if legacy_commands:
                st.dataframe(pd.DataFrame(legacy_commands), hide_index=True, width="stretch")
            if legacy_fairness:
                st.dataframe(pd.DataFrame(legacy_fairness), hide_index=True, width="stretch")

if current_page == "Community Solar Marketplace":
    section("s-teal", "Community Solar Marketplace", "Surplus offers and shortage requests · simulated matching")
    st.warning("SIMULATION ONLY: A match is an estimated marketplace agreement. It does not represent delivered electricity or a real sale.")
    marketplace_feedback = st.session_state.pop("marketplace_feedback", None)
    if marketplace_feedback:
        st.success(marketplace_feedback)

    market_summary = marketplace.get_marketplace_overview()
    market_metrics = st.columns(3)
    market_metrics[0].metric("Active offers", market_summary["active_offers"])
    market_metrics[1].metric("Active requests", market_summary["active_requests"])
    market_metrics[2].metric("Surplus offered", f"{market_summary['surplus_offered_kwh']:.1f} kWh")
    market_metrics = st.columns(3)
    market_metrics[0].metric("Energy requested", f"{market_summary['energy_requested_kwh']:.1f} kWh")
    market_metrics[1].metric("Matched energy", f"{market_summary['matched_energy_kwh']:.1f} kWh")
    market_metrics[2].metric("Estimated transaction value", f"₹{market_summary['estimated_transaction_value']:.2f}")

    market_offers_all = db.fetch_marketplace_offers()
    market_requests_all = db.fetch_marketplace_requests()
    market_transactions = db.fetch_marketplace_transactions()
    market_neighborhoods = db.fetch_marketplace_neighborhoods()
    if not market_offers_all and not market_requests_all and not market_transactions:
        st.info("No marketplace records yet. Register a neighborhood, then submit an offer or request.")
    else:
        activity_rows = []
        for row in db.fetch_marketplace_offers(active_only=True):
            activity_rows.append({"Neighborhood": row["neighborhood_name"], "Type": "Surplus offered",
                                  "Energy (kWh)": row["remaining_energy_kwh"]})
        for row in db.fetch_marketplace_requests(active_only=True):
            activity_rows.append({"Neighborhood": row["neighborhood_name"], "Type": "Energy requested",
                                  "Energy (kWh)": row["remaining_energy_kwh"]})
        if activity_rows:
            st.plotly_chart(px.bar(pd.DataFrame(activity_rows), x="Neighborhood", y="Energy (kWh)",
                                   color="Type", barmode="group", title="Active surplus offered versus energy requested",
                                   color_discrete_map={"Surplus offered": GREEN, "Energy requested": AMBER}),
                            width="stretch")
        if market_transactions:
            transaction_chart = pd.DataFrame(market_transactions)
            by_buyer = transaction_chart.groupby("buyer_neighborhood", as_index=False)["matched_energy_kwh"].sum()
            st.plotly_chart(px.bar(by_buyer, x="buyer_neighborhood", y="matched_energy_kwh",
                                   title="Simulated matched energy by buyer neighborhood",
                                   labels={"buyer_neighborhood": "Buyer neighborhood", "matched_energy_kwh": "Matched energy (kWh)"}),
                            width="stretch")
            value_by_buyer = transaction_chart.groupby("buyer_neighborhood", as_index=False)["estimated_transaction_value"].sum()
            st.plotly_chart(px.bar(value_by_buyer, x="buyer_neighborhood", y="estimated_transaction_value",
                                   title="Estimated transaction value by buyer neighborhood",
                                   labels={"buyer_neighborhood": "Buyer neighborhood", "estimated_transaction_value": "Estimated value (₹)"}),
                            width="stretch")

    st.subheader("Energy Offers")
    with st.expander("Register a neighborhood", expanded=not bool(market_neighborhoods)):
        with st.form("market_neighborhood_form"):
            neighborhood_id_input = st.text_input("Neighborhood ID", key="market_neighborhood_id")
            neighborhood_name_input = st.text_input("Neighborhood name", key="market_neighborhood_name")
            declared_surplus_input = st.number_input(
                "Declared available solar surplus (kWh)", min_value=0.0, value=0.0, step=10.0,
                help="This cap prevents the same declared surplus from being listed in multiple offers.",
            )
            save_neighborhood = st.form_submit_button("Register or update neighborhood")
        if save_neighborhood:
            try:
                db.register_marketplace_neighborhood(
                    neighborhood_id_input, neighborhood_name_input, declared_surplus_input,
                )
                st.session_state.marketplace_feedback = "Neighborhood saved."
                st.rerun()
            except (db.DatabaseValidationError, sqlite3.Error) as exc:
                st.error(f"Neighborhood could not be saved: {exc}")

    if market_neighborhoods:
        neighborhood_options = {row["neighborhood_id"]: row for row in market_neighborhoods}
        offer_left, offer_right = st.columns(2)
        with offer_left:
            with st.form("market_offer_form"):
                st.markdown("**Submit surplus energy**")
                offer_neighborhood_id = st.selectbox(
                    "Seller neighborhood", list(neighborhood_options),
                    format_func=lambda value: f"{neighborhood_options[value]['neighborhood_name']} ({value})",
                )
                selected_offer_home = neighborhood_options[offer_neighborhood_id]
                st.caption(f"Declared surplus: {selected_offer_home['declared_surplus_kwh']:.2f} kWh. Active and already matched energy is reserved against this amount.")
                offer_quantity = st.number_input("Surplus energy offered (kWh)", min_value=0.01, value=10.0, step=1.0)
                offer_price = st.number_input("Minimum price (₹ per kWh)", min_value=0.0, value=1.0, step=0.1)
                submit_offer = st.form_submit_button("Submit energy offer")
            if submit_offer:
                try:
                    db.create_marketplace_offer(offer_neighborhood_id, offer_quantity, offer_price)
                    st.session_state.marketplace_feedback = "Surplus offer saved."
                    st.rerun()
                except (db.DatabaseValidationError, sqlite3.Error) as exc:
                    st.error(f"Offer could not be saved: {exc}")
        with offer_right:
            st.markdown("**Available offers**")
            active_offers = db.fetch_marketplace_offers(active_only=True)
            offer_neighborhood_filter = st.multiselect(
                "Filter offers by neighborhood", sorted({row["neighborhood_name"] for row in active_offers}),
                key="market_offer_filter",
            )
            visible_offers = [row for row in active_offers if not offer_neighborhood_filter
                              or row["neighborhood_name"] in offer_neighborhood_filter]
            if visible_offers:
                st.dataframe(pd.DataFrame(visible_offers), hide_index=True, width="stretch")
            else:
                st.caption("No active offers match this filter.")
            cancelable_offers = db.fetch_marketplace_offers(active_only=True)
            if cancelable_offers:
                with st.form("cancel_market_offer_form"):
                    offer_to_cancel = st.selectbox(
                        "Offer to cancel", [row["offer_id"] for row in cancelable_offers],
                        format_func=lambda value: next(f"{row['neighborhood_name']} · {row['remaining_energy_kwh']:.2f} kWh · {value}"
                                                       for row in cancelable_offers if row["offer_id"] == value),
                    )
                    cancel_offer = st.form_submit_button("Cancel active offer")
                if cancel_offer:
                    try:
                        db.cancel_marketplace_offer(offer_to_cancel)
                        st.session_state.marketplace_feedback = "Offer cancelled. Its unmatched quantity is released back to the declared surplus."
                        st.rerun()
                    except (db.DatabaseValidationError, sqlite3.Error) as exc:
                        st.error(f"Offer could not be cancelled: {exc}")

        st.subheader("Energy Requests")
        request_left, request_right = st.columns(2)
        with request_left:
            with st.form("market_request_form"):
                st.markdown("**Submit an energy request**")
                request_neighborhood_id = st.selectbox(
                    "Buyer neighborhood", list(neighborhood_options),
                    format_func=lambda value: f"{neighborhood_options[value]['neighborhood_name']} ({value})",
                )
                request_quantity = st.number_input("Energy required (kWh)", min_value=0.01, value=10.0, step=1.0)
                request_price = st.number_input("Maximum price (₹ per kWh)", min_value=0.0, value=2.0, step=0.1)
                submit_request = st.form_submit_button("Submit energy request")
            if submit_request:
                try:
                    db.create_marketplace_request(request_neighborhood_id, request_quantity, request_price)
                    st.session_state.marketplace_feedback = "Energy request saved."
                    st.rerun()
                except (db.DatabaseValidationError, sqlite3.Error) as exc:
                    st.error(f"Request could not be saved: {exc}")
        with request_right:
            st.markdown("**Active requests**")
            active_requests = db.fetch_marketplace_requests(active_only=True)
            request_neighborhood_filter = st.multiselect(
                "Filter requests by neighborhood", sorted({row["neighborhood_name"] for row in active_requests}),
                key="market_request_filter",
            )
            visible_requests = [row for row in active_requests if not request_neighborhood_filter
                                or row["neighborhood_name"] in request_neighborhood_filter]
            if visible_requests:
                st.dataframe(pd.DataFrame(visible_requests), hide_index=True, width="stretch")
            else:
                st.caption("No active requests match this filter.")
            cancelable_requests = db.fetch_marketplace_requests(active_only=True)
            if cancelable_requests:
                with st.form("cancel_market_request_form"):
                    request_to_cancel = st.selectbox(
                        "Request to cancel", [row["request_id"] for row in cancelable_requests],
                        format_func=lambda value: next(f"{row['neighborhood_name']} · {row['remaining_energy_kwh']:.2f} kWh · {value}"
                                                       for row in cancelable_requests if row["request_id"] == value),
                    )
                    cancel_request = st.form_submit_button("Cancel active request")
                if cancel_request:
                    try:
                        db.cancel_marketplace_request(request_to_cancel)
                        st.session_state.marketplace_feedback = "Energy request cancelled."
                        st.rerun()
                    except (db.DatabaseValidationError, sqlite3.Error) as exc:
                        st.error(f"Request could not be cancelled: {exc}")

        st.subheader("Matching and Transactions")
        st.caption("Matching creates simulated transactions at the offer price. It does not send energy into the Phase 1 energy balance.")
        if st.button("Run marketplace matching", type="primary", key="run_marketplace_matching"):
            try:
                new_matches = marketplace.run_marketplace_matching()
                if new_matches:
                    st.session_state.marketplace_feedback = f"Created {len(new_matches)} simulated transaction(s)."
                else:
                    st.session_state.marketplace_feedback = "No price-compatible active offer and request quantities could be matched."
                st.rerun()
            except (db.DatabaseValidationError, sqlite3.Error) as exc:
                st.error(f"Matching could not be completed: {exc}")
        if market_transactions:
            transaction_columns = [
                "seller_neighborhood", "buyer_neighborhood", "matched_energy_kwh",
                "agreed_price_per_kwh", "estimated_transaction_value", "transaction_timestamp",
                "transaction_status",
            ]
            transaction_df = pd.DataFrame(market_transactions)[transaction_columns].rename(columns={
                "agreed_price_per_kwh": "Agreed price (₹/kWh)",
                "estimated_transaction_value": "Estimated value (₹)",
            })
            st.dataframe(transaction_df, hide_index=True, width="stretch")
        else:
            st.info("No simulated transactions yet. Create compatible offers and requests, then run matching.")

if current_page == "System Information":
    section("s-blue", "System Information", "Grid-Saathi - software simulation")
    st.markdown("## Grid-Saathi")
    st.markdown("### Smarter Neighbourhood Energy, Shared Fairly.")
    info_cols = st.columns(3)
    info_cols[0].metric("Application mode", "Simulation / Demo")
    info_cols[1].metric("Database", "Connected" if db.DEFAULT_DB_PATH.exists() else "Not initialized")
    info_cols[2].metric("Completed phases", "1 through 7 + architecture update")
    st.markdown("#### Energy priority policy")
    st.info("Battery and inverter storage -> current solar generation -> available grid supply -> voluntary household demand reduction requests if a shortage remains.")
    st.markdown("#### Safety and consent")
    st.markdown("Only registered, consenting households with approved flexible appliances can receive requests. Residents decide whether to participate and operate their own devices. Declining is voluntary and does not count against the household.")
    st.warning("Grid-Saathi is software only. It does not physically generate or distribute electricity, send requests outside this dashboard, control household appliances, or connect to utility equipment. Accept/Decline is an operator demo control; a production resident app would need authentication. Resident-reported savings remain estimates until verified by a reliable meter source.")

    # ---------------------------------------------------------------- data sources
    with st.expander("Where the numbers come from"):
        st.markdown(
            "The households, stations and shortfall are **generated by code**. Published reports provide general context for some "
            "assumptions, but this is not a live feeder dataset or a measured local household dataset. Estimates and assumptions are marked as such."
        )
        for what, fact, who, url in sim.SOURCES:
            st.markdown(f"**{what}.** {fact} Source: [{who}]({url}).")
        st.markdown(
            "**Our own assumptions (not from a source):** the separate fairness illustration assumes 70% opt in, 6% have a critical load and 15% have a smart plug. The editable demo registry uses a separate 100-home example with 60 smart-plug households and 40 manual-only households. Appliance ratings and default feeder inputs are also illustrative. "
            "appliance ratings, and default feeder inputs of 1,000 kW demand, 275 kW solar and 75 kW grid supply."
        )

    # ---------------------------------------------------------------- assumptions
    with st.expander("What is simulated and what is assumed"):
        st.markdown(
            "- **Simulated:** all households, shops, stations, shortfall curves and the 30 evenings. Only the area (Kumaraswamy Layout) is real.\n"
            "- **Battery assumption:** usable station energy supports about 1.5 hours at rated output; longer shortages lower sustained battery kW.\n"
            "- **No external control assumed:** Grid-Saathi has no utility feeder-control access and cannot operate household devices. Residents act themselves.\n"
            "- **Not built:** external SMS, WhatsApp, email, calls or push delivery; smart-meter verification; physical smart-plug control; payments or rewards.\n"
            "- **Scenario inputs:** feeder demand, solar generation and grid supply are set in the sidebar.\n"
            "- The fairness results are outcomes of this simulation under these assumptions, not proof from a real deployment."
        )
