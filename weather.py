"""Open-Meteo input for tonight's shortfall. Falls back to a fixed value if offline.

Heuristic (simple on purpose): the more solar the neighbourhood had in the afternoon,
the more it relies on it, so the bigger the drop after sunset. Scale: 0.6x to 1.2x of base.
"""
import json
import urllib.parse
import urllib.request

CITIES = {"Delhi": (28.61, 77.21), "Mumbai": (19.08, 72.88), "Bengaluru": (12.97, 77.59),
          "Jaipur": (26.91, 75.79), "Chennai": (13.08, 80.27)}


def tonight_peak(city, base_peak_kw):
    """Returns (peak_kw, note). Never raises."""
    lat, lon = CITIES[city]
    q = urllib.parse.urlencode({"latitude": lat, "longitude": lon, "forecast_days": 1,
                                "hourly": "shortwave_radiation", "timezone": "Asia/Kolkata"})
    try:
        with urllib.request.urlopen(f"https://api.open-meteo.com/v1/forecast?{q}", timeout=6) as r:
            rad = json.load(r)["hourly"]["shortwave_radiation"]
        afternoon = [v for v in rad[12:16] if v is not None]
        strength = min(max(sum(afternoon) / len(afternoon) / 800, 0), 1)  # ~800 W/m2 = clear peak
        return round(base_peak_kw * (0.6 + 0.6 * strength)), f"Open-Meteo forecast for {city} (afternoon sunlight {strength:.0%} of clear-sky)"
    except Exception:
        return base_peak_kw, "Could not reach Open-Meteo, so the slider value is used"
