"""
Plain-language weather for the dashboard, from the National Weather Service API (api.weather.gov):

  update(data_dir)  saves
     data/nws_forecast.json   7-day forecast periods for each place
     data/now_obs.json        latest airport observation for each place

Run on its own:  python layman.py
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

log = logging.getLogger("sounding_collector")

API = "https://api.weather.gov"
HEADERS = {"User-Agent": "(KC sounding collector, personal weather project)", "Accept": "application/geo+json"}

PLACES = {
    "Olathe": {"lat": 38.8814, "lon": -94.8191, "station": "KOJC", "station_name": "Olathe / Johnson County Executive Airport"},
    "Gardner": {"lat": 38.8108, "lon": -94.9272, "station": "KIXD", "station_name": "New Century AirCenter (Gardner)"},
}


def _get(url: str) -> dict:
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.json()


_DUR = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?")


def _expand(series: dict, amount=False) -> dict:
    """NWS grid series ('2026-12-16T03:00:00+00:00/PT3H') -> {hour: value}; amounts are split evenly."""
    out = {}
    for item in (series or {}).get("values", []):
        start, dur = item["validTime"].split("/")
        m = _DUR.fullmatch(dur)
        hours = (int(m.group(1) or 0) * 24 + int(m.group(2) or 0)) if m else 1
        hours = max(hours, 1)
        t0 = datetime.fromisoformat(start).astimezone(timezone.utc)
        val = item["value"]
        for k in range(hours):
            key = (t0 + timedelta(hours=k)).strftime("%Y-%m-%dT%H")
            out[key] = None if val is None else (val / hours if amount else val)
    return out


def feels_like(temp_f, wind_mph, rh):
    """NWS 'feels like': wind chill when cold and breezy, heat index when hot, otherwise the temperature."""
    if temp_f is None:
        return None
    t, v = float(temp_f), float(wind_mph or 0)
    if t <= 50 and v > 3:
        return round(35.74 + 0.6215 * t - 35.75 * v ** 0.16 + 0.4275 * t * v ** 0.16)
    if t >= 80 and rh is not None:
        r = float(rh)
        hi = 0.5 * (t + 61 + (t - 68) * 1.2 + r * 0.094)
        if hi >= 80:
            hi = (-42.379 + 2.04901523 * t + 10.14333127 * r - 0.22475541 * t * r - 6.83783e-3 * t * t
                  - 5.481717e-2 * r * r + 1.22874e-3 * t * t * r + 8.5282e-4 * t * r * r - 1.99e-6 * t * t * r * r)
            if r < 13 and 80 <= t <= 112:
                hi -= (13 - r) / 4 * ((17 - abs(t - 95)) / 17) ** 0.5
            elif r > 85 and 80 <= t <= 87:
                hi += (r - 85) / 10 * (87 - t) / 5
        return round(hi)
    return round(t)


def first(*vals):
    """First value that isn't None (unlike `or`, keeps a real 0)."""
    return next((v for v in vals if v is not None), None)


def fetch_hourly(pt: dict) -> list[dict]:
    hourly = _get(pt["forecastHourly"])["properties"].get("periods", [])
    grid = _get(pt["forecastGridData"])["properties"]
    g = {k: _expand(grid.get(k)) for k in ("temperature", "dewpoint", "relativeHumidity", "apparentTemperature",
                                            "skyCover", "windDirection", "windSpeed", "windGust",
                                            "probabilityOfPrecipitation")}
    amt = {k: _expand(grid.get(k), amount=True) for k in ("quantitativePrecipitation", "snowfallAmount", "iceAccumulation")}
    c2f = lambda c: None if c is None else round(c * 9 / 5 + 32)
    kmh = lambda k: None if k is None else round(k * 0.621371)
    mm_in = lambda v, nd: None if v is None else round(v / 25.4, nd)
    rows = []
    for p in hourly:
        t = datetime.fromisoformat(p["startTime"]).astimezone(timezone.utc)
        key = t.strftime("%Y-%m-%dT%H")
        temp = p["temperature"] if p.get("temperatureUnit") == "F" else c2f(p["temperature"])
        wmph = kmh(g["windSpeed"].get(key))
        rows.append({
            "time": t.isoformat(), "is_day": p.get("isDaytime"), "short": p.get("shortForecast", ""),
            "temp_f": temp, "feels_f": first(c2f(g["apparentTemperature"].get(key)), feels_like(temp, wmph, g["relativeHumidity"].get(key))),
            "dewpoint_f": c2f(g["dewpoint"].get(key)), "rh": g["relativeHumidity"].get(key),
            "sky": g["skyCover"].get(key), "pop": (p.get("probabilityOfPrecipitation") or {}).get("value")
            if (p.get("probabilityOfPrecipitation") or {}).get("value") is not None else g["probabilityOfPrecipitation"].get(key),
            "wind_dir": g["windDirection"].get(key), "wind_mph": kmh(g["windSpeed"].get(key)),
            "gust_mph": kmh(g["windGust"].get(key)),
            "qpf_in": mm_in(amt["quantitativePrecipitation"].get(key), 3),
            "snow_in": mm_in(amt["snowfallAmount"].get(key), 2), "ice_in": mm_in(amt["iceAccumulation"].get(key), 3),
        })
    return rows


def fetch_forecast(lat: float, lon: float) -> dict:
    pt = _get(f"{API}/points/{lat:.4f},{lon:.4f}")["properties"]
    fc = _get(pt["forecast"])["properties"]
    periods = [{
        "name": p["name"], "start": p["startTime"], "is_day": p["isDaytime"],
        "temp_f": p["temperature"] if p.get("temperatureUnit") == "F" else round(p["temperature"] * 9 / 5 + 32),
        "pop": (p.get("probabilityOfPrecipitation") or {}).get("value"),
        "wind": f'{p.get("windDirection", "")} {p.get("windSpeed", "")}'.strip(),
        "short": p.get("shortForecast", ""), "detail": p.get("detailedForecast", ""),
    } for p in fc.get("periods", [])]
    try:
        hourly = fetch_hourly(pt)
    except Exception as exc:
        log.warning("NWS hourly forecast failed: %s", exc)
        hourly = []
    return {"updated": fc.get("updateTime") or fc.get("generatedAt"), "office": pt.get("cwa"),
            "periods": periods, "hourly": hourly}


def _v(props: dict, key: str):
    val = (props.get(key) or {}).get("value")
    return None if val is None else float(val)


def fetch_latest_obs(station: str) -> dict:
    p = _get(f"{API}/stations/{station}/observations/latest")["properties"]
    c2f = lambda c: None if c is None else round(c * 9 / 5 + 32)
    kmh2mph = lambda k: None if k is None else round(k * 0.621371)
    temp = c2f(_v(p, "temperature"))
    feels = first(c2f(_v(p, "windChill")), c2f(_v(p, "heatIndex")),
                  feels_like(temp, kmh2mph(_v(p, "windSpeed")), _v(p, "relativeHumidity")))
    vis = _v(p, "visibility")
    pres = _v(p, "barometricPressure") or _v(p, "seaLevelPressure")
    return {
        "time": p.get("timestamp"), "text": p.get("textDescription") or "",
        "temp_f": temp, "dewpoint_f": c2f(_v(p, "dewpoint")), "feels_f": feels,
        "rh": None if _v(p, "relativeHumidity") is None else round(_v(p, "relativeHumidity")),
        "wind_dir": _v(p, "windDirection"), "wind_mph": kmh2mph(_v(p, "windSpeed")), "gust_mph": kmh2mph(_v(p, "windGust")),
        "vis_mi": None if vis is None else round(vis / 1609.34, 1),
        "pressure_inhg": None if pres is None else round(pres / 3386.39, 2),
        "raw": p.get("rawMessage", ""),
    }


def update(data: Path) -> None:
    fc, now = {}, {}
    for name, pl in PLACES.items():
        try:
            fc[name] = fetch_forecast(pl["lat"], pl["lon"])
        except Exception as exc:
            log.warning("NWS forecast for %s failed: %s", name, exc)
        try:
            now[name] = {**fetch_latest_obs(pl["station"]), "station": pl["station"], "station_name": pl["station_name"]}
        except Exception as exc:
            log.warning("Latest observation for %s failed: %s", name, exc)
    stamp = datetime.now(timezone.utc).isoformat()
    # Keep the last good copy if a download failed this time
    for fname, payload in (("nws_forecast.json", fc), ("now_obs.json", now)):
        path = data / fname
        if payload:
            old = json.loads(path.read_text()) if path.exists() else {}
            old.update(payload)
            old["_fetched"] = stamp
            path.write_text(json.dumps(old, indent=1))


def load(data: Path, fname: str) -> dict:
    path = data / fname
    return json.loads(path.read_text()) if path.exists() else {}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    d = Path(__file__).resolve().parent / "data"
    update(d)
    print(json.dumps(load(d, "now_obs.json"), indent=1)[:1500])
