"""Gemini-backed message writer with local multilingual templates and disk cache."""
import json
import os
from pathlib import Path
import re
import urllib.error
import urllib.request


CACHE_PATH = Path(__file__).with_name("data") / "message_cache.json"
LANGUAGES = {"en": "English", "hi": "Hindi", "kn": "Kannada"}
LOADS = {
    "water pump": {"en": "water pump", "hi": "\u092a\u093e\u0928\u0940 \u0915\u093e \u092a\u0902\u092a",
                   "kn": "\u0ca8\u0cc0\u0cb0\u0cbf\u0ca8 \u0caa\u0c82\u0caa\u0ccd"},
    "signboard lights": {"en": "signboard lights",
                         "hi": "\u0926\u0941\u0915\u093e\u0928 \u0915\u0947 \u0938\u093e\u0907\u0928\u092c\u094b\u0930\u094d\u0921 \u0915\u0940 \u0932\u093e\u0907\u091f\u0947\u0902",
                         "kn": "\u0cb8\u0cc8\u0ca8\u0ccd\u200c\u0cac\u0ccb\u0cb0\u0ccd\u0ca1\u0ccd \u0ca6\u0cc0\u0caa\u0c97\u0cb3\u0cc1"},
}


def _key(fields):
    return json.dumps(fields, ensure_ascii=False, sort_keys=True)


def _read_cache():
    try:
        return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_cache(cache):
    try:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass  # Read-only deployments still have the local template fallback.


def _template(fields):
    lang = fields["language"]
    load = LOADS[fields["load_type"]][lang]
    start, end = fields["start_time"], fields["end_time"]
    if lang == "hi":
        return (f"Grid-Saathi: \u092e\u094b\u0939\u0932\u094d\u0932\u0947 \u092e\u0947\u0902 \u092c\u093f\u091c\u0932\u0940 \u0915\u0940 \u0915\u092e\u0940 \u0939\u0948\u0964 "
                f"\u0915\u0943\u092a\u092f\u093e {start} \u0938\u0947 {end} \u0924\u0915 \u0905\u092a\u0928\u093e {load} \u0930\u094b\u0915\u0947\u0902\u0964 "
                "\u092d\u093e\u0917 \u0928 \u0932\u0947\u0928\u0947 \u0915\u0947 \u0932\u093f\u090f STOP \u0932\u093f\u0916\u0947\u0902\u0964")
    if lang == "kn":
        return (f"Grid-Saathi: \u0cb5\u0cbf\u0ca6\u0ccd\u0caf\u0cc1\u0ca4\u0ccd \u0c95\u0cca\u0cb0\u0ca4\u0cc6\u0caf\u0cbf\u0ca6\u0cc6. "
                f"\u0ca6\u0caf\u0cb5\u0cbf\u0c9f\u0ccd\u0c9f\u0cc1 {start} \u0cb0\u0cbf\u0c82\u0ca6 {end} \u0cb5\u0cb0\u0cc6\u0c97\u0cc6 "
                f"\u0ca8\u0cbf\u0cae\u0ccd\u0cae {load} \u0ca8\u0cbf\u0cb2\u0ccd\u0cb2\u0cbf\u0cb8\u0cbf. "
                "\u0cad\u0cbe\u0c97\u0cb5\u0cb9\u0cbf\u0cb8\u0ca6\u0cbf\u0cb0\u0cb2\u0cc1 STOP \u0c8e\u0c82\u0ca6\u0cc1 \u0c89\u0ca4\u0ccd\u0ca4\u0cb0\u0cbf\u0cb8\u0cbf.")
    return f"Grid-Saathi: the neighbourhood is short of power. Please pause your {load} from {start} to {end}. Reply STOP to opt out."


def _generate(fields):
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return None
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    prompt = (
        "Write one concise, respectful household power-saving message. Use only the supplied fields. "
        "Do not invent facts, add personal data, alter the time or duration, or decide who is contacted. "
        "Ask the resident to pause the named flexible load and include STOP as the opt-out reply. "
        f"Write in {LANGUAGES[fields['language']]}. Return only the message text.\n"
        + json.dumps(fields, ensure_ascii=False)
    )
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}],
                       "generationConfig": {"temperature": 0.2, "maxOutputTokens": 120}}).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json", "x-goog-api-key": api_key,
    })
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            data = json.loads(response.read().decode("utf-8"))
        text = "".join(part.get("text", "") for part in data["candidates"][0]["content"]["parts"]).strip()
        return text[:500] if text else None
    except (OSError, KeyError, IndexError, ValueError, urllib.error.URLError):
        return None


def draft_message(household, window, lang=None):
    """Generate from load, time, duration, and language; cache output and fall back locally."""
    language = lang or household.get("lang", "en")
    language = language if language in LANGUAGES else "en"
    load_type = household.get("load_type") or ("signboard lights" if household.get("kind") == "shop" else "water pump")
    if load_type not in LOADS:
        load_type = "water pump"
    start, end = window
    fields = {
        "load_type": load_type,
        "start_time": f"{start // 60:02d}:{start % 60:02d}",
        "end_time": f"{end // 60:02d}:{end % 60:02d}",
        "duration_minutes": max(0, end - start),
        "language": language,
    }
    cache = _read_cache()
    cache_key = _key(fields)
    if cache_key in cache:
        return cache[cache_key]
    generated = _generate(fields)
    if generated:
        cache[cache_key] = generated
        _write_cache(cache)
        return generated
    return _template(fields)


def explain_trace(trace):
    """Rephrase scheduler facts without changing them; use a factual local fallback."""
    facts = {key: trace[key] for key in (
        "agreed", "critical", "pauses_before", "monthly_cap", "selection_order", "load_type", "pausable_kw"
    )}
    cache = _read_cache()
    cache_key = _key({"kind": "why_explanation", **facts})
    if cache_key in cache:
        return cache[cache_key]
    fallback = (
        f"This household opted in, has no critical load, and had {facts['pauses_before']} pauses "
        f"before this request (under the monthly cap of {facts['monthly_cap']}). The scheduler ranked it "
        f"at position {facts['selection_order']} among selected homes and can pause {facts['pausable_kw']} kW of {facts['load_type']}."
    )
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return fallback
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    prompt = ("Rewrite these scheduler facts as one plain-language explanation. Do not add or alter facts. "
              "The scheduler, not you, selected the household. Return only the explanation.\n" +
              json.dumps(facts, ensure_ascii=False))
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}],
                       "generationConfig": {"temperature": 0.1, "maxOutputTokens": 120}}).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json", "x-goog-api-key": api_key,
    })
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            data = json.loads(response.read().decode("utf-8"))
        result = "".join(part.get("text", "") for part in data["candidates"][0]["content"]["parts"]).strip()
    except (OSError, KeyError, IndexError, ValueError, urllib.error.URLError):
        return fallback
    if not result:
        return fallback
    cache[cache_key] = result[:700]
    _write_cache(cache)
    return result[:700]


def operator_briefing(facts):
    """Summarize computed dashboard facts; reject generated text that changes the figures."""
    cache = _read_cache()
    cache_key = _key({"kind": "operator_briefing_notification_v2", **facts})
    expected = set(re.findall(r"\d+(?:\.\d+)?", " ".join(str(v) for v in facts.values())))
    fallback = (
        f"In this illustrative profile, the peak shortfall was {facts['peak_shortfall']}; batteries supplied "
        f"{facts['battery_energy']}, and {facts['households_asked']} homes and shops would receive voluntary requests. "
        f"The example's remaining gap was {facts['gap_left']}. Across {facts['period']}, {facts['critical_paused']} "
        f"critical homes were selected for a hypothetical request and {facts['over_cap']} homes exceeded the "
        f"illustrative cap; participation unevenness (Gini) was {facts['gini']}, with gaps on {facts['gap_nights']} nights. "
        "These are simulated outcomes, not real messages or device actions."
    )
    if cache_key in cache:
        return cache[cache_key], "Cached Gemini wording"
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return fallback, "Computed template (Gemini key not configured)"
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    prompt = (
        "Write a concise briefing for an illustrative simulation using only the supplied computed facts. Describe "
        "households as selected for voluntary requests, never as automatically paused or physically controlled. "
        "State that no messages are actually sent and no device actions are real. Include every figure exactly; "
        "do not add, estimate, or change any numbers. Clearly distinguish tonight from the 30-evening metrics. "
        "Return only the briefing.\n" + json.dumps(facts, ensure_ascii=False)
    )
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}],
                       "generationConfig": {"temperature": 0.1, "maxOutputTokens": 160}}).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json", "x-goog-api-key": api_key,
    })
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            data = json.loads(response.read().decode("utf-8"))
        result = "".join(part.get("text", "") for part in data["candidates"][0]["content"]["parts"]).strip()
        generated_numbers = set(re.findall(r"\d+(?:\.\d+)?", result))
        if not result or not expected.issubset(generated_numbers) or not generated_numbers.issubset(expected):
            return fallback, "Computed template (Gemini output failed figure check)"
    except (OSError, KeyError, IndexError, ValueError, urllib.error.URLError):
        return fallback, "Computed template (Gemini unavailable)"
    cache[cache_key] = result[:1000]
    _write_cache(cache)
    return result[:1000], "Gemini wording"
