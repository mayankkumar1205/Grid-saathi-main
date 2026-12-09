"""Convert a natural-language scenario into validated simulation settings."""
import json
import os
import urllib.request

from pydantic import BaseModel, ConfigDict, Field, model_validator


STATION_IDS = {"S1", "S2", "S3", "S4"}


class ScenarioChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    electricity_demand_kw: int | None = Field(default=None, ge=0, le=2000)
    solar_generation_kw: int | None = Field(default=None, ge=0, le=1000)
    grid_supply_kw: int | None = Field(default=None, ge=0, le=1000)
    battery_availability_pct: int | None = Field(default=None, ge=0, le=100)
    shortage_duration_hours: float | None = Field(default=None, ge=0.5, le=3.0)
    offline_station_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_a_change(self):
        changed = any(getattr(self, name) is not None for name in (
            "electricity_demand_kw", "solar_generation_kw", "grid_supply_kw",
            "battery_availability_pct", "shortage_duration_hours",
        )) or bool(self.offline_station_ids)
        if not changed:
            raise ValueError("The request did not produce any supported scenario changes.")
        if len(set(self.offline_station_ids)) != len(self.offline_station_ids):
            raise ValueError("Station IDs must not be repeated.")
        unknown = set(self.offline_station_ids) - STATION_IDS
        if unknown:
            raise ValueError(f"Unknown station ID(s): {', '.join(sorted(unknown))}.")
        return self


def parse_prompt(prompt: str) -> ScenarioChanges:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Set GEMINI_API_KEY in the terminal before starting Streamlit.")
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    schema = {
        "electricity_demand_kw": "integer 0-2000 or null",
        "solar_generation_kw": "integer 0-1000 or null",
        "grid_supply_kw": "integer 0-1000 or null",
        "battery_availability_pct": "integer 0-100 or null",
        "shortage_duration_hours": "number 0.5-3.0 or null",
        "offline_station_ids": "array of unique IDs from S1, S2, S3, S4; empty if none",
    }
    prompt_text = (
        "Translate the user's what-if request into JSON settings only. Do not answer the question or invent "
        "results. Change only settings explicitly requested; use null for unchanged scalar fields and [] "
        "for no station outages. For a count of stations offline, choose that many distinct IDs from S1-S4. "
        f"Return exactly these keys and respect these limits: {json.dumps(schema)}.\nRequest: {prompt}"
    )
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt_text}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
    }).encode("utf-8")
    request = urllib.request.Request(endpoint, data=body, headers={
        "Content-Type": "application/json", "x-goog-api-key": api_key,
    })
    with urllib.request.urlopen(request, timeout=12) as response:
        result = json.loads(response.read().decode("utf-8"))
    raw = "".join(part.get("text", "") for part in result["candidates"][0]["content"]["parts"])
    return ScenarioChanges.model_validate_json(raw)
