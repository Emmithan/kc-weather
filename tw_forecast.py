#!/usr/bin/env python3
"""
Timberwolf forecast recorder for Olathe.

Once a day (first run after 4 PM Central) it saves, for the next 3 days:
  - the Timberwolf forecast high and overnight low: HRRR, GFS and ECMWF blended, each corrected for its
    recent lean at KOJC and weighted by 1 / (recent average miss^2 + 0.25), the same recipe as the dashboard;
  - the NWS forecast high and low for the same days.
Every run it fills in what the Olathe airport (KOJC) actually recorded once a day is over, so the
dashboard can score Timberwolf against the NWS.

Highs are 7 AM-7 PM; lows are the overnight low after that day (6 PM-9 AM), like the NWS uses.

It also saves each model's own (uncorrected) forecast high and low, for the model leaderboard, and the
first time it runs it fills in the past month from the Open-Meteo forecast archive (marked src=backfill;
the NWS can't be backfilled, so it only appears from the first recorded day on).

Writes data/tw_forecasts.csv: issued, target, kind (high/low), lead (days), tw, nws, hrrr, gfs, ecmwf, obs, src.

Usage:
  python tw_forecast.py            # record (if due) and score
  python tw_forecast.py --force    # record now even if today's is saved
"""

from __future__ import annotations

import argparse
import io
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests

log = logging.getLogger("sounding_collector")
CT = ZoneInfo("America/Chicago")
LAT, LON, STATION = 38.8814, -94.8191, "KOJC"
MODEL_TRY = {"HRRR": ["ncep_hrrr_conus", "gfs_hrrr"], "GFS": ["ncep_gfs_global", "gfs_global", "ncep_gfs_seamless", "gfs_seamless"],
             "ECMWF": ["ecmwf_ifs", "ecmwf_ifs025"]}
UA = {"User-Agent": "TimberwolfWx (github.com/Emmithan/timberwolf-wx)"}
OUT = Path(__file__).resolve().parent / "data" / "tw_forecasts.csv"


def _get(url, **kw):
    r = requests.get(url, headers=UA, timeout=40, **kw)
    r.raise_for_status()
    return r


# ---------- observations ----------
def kojc_obs(days: int) -> pd.Series:
    """Hourly KOJC temperature (deg F) for the last `days` days, indexed by UTC hour."""
    end = datetime.now(timezone.utc) + timedelta(hours=1)
    start = end - timedelta(days=days)
    r = _get("https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py", params={
        "station": STATION[1:], "data": "tmpf", "tz": "Etc/UTC", "format": "onlycomma", "latlon": "no", "missing": "empty",
        "trace": "empty", "report_type": "3", "year1": start.year, "month1": start.month, "day1": start.day,
        "year2": end.year, "month2": end.month, "day2": end.day})
    df = pd.read_csv(io.StringIO(r.text))
    df["t"] = pd.to_datetime(df["valid"], utc=True)
    df = df.dropna(subset=["tmpf"])
    df["hr"] = df["t"].dt.round("h")
    df["dist"] = (df["t"] - df["hr"]).abs()
    df = df[df["dist"] <= pd.Timedelta(minutes=15)].sort_values("dist").drop_duplicates("hr")
    return df.set_index("hr")["tmpf"].astype(float).sort_index()


# ---------- model data ----------
def _model_json(base: str, ids: list[str], params: dict) -> dict | None:
    for mid in ids:
        try:
            j = _get(base, params={**params, "models": mid}).json()
            if j.get("hourly"):
                return j
        except Exception:
            continue
    return None


def accuracy(obs: pd.Series) -> dict:
    """Per model and lead day: bias, mean absolute miss and count of hourly temperature errors (deg F)."""
    stats = {}
    for mn, ids in MODEL_TRY.items():
        j = _model_json("https://previous-runs-api.open-meteo.com/v1/forecast", ids, {
            "latitude": LAT, "longitude": LON, "past_days": 7, "forecast_days": 1, "timezone": "GMT",
            "temperature_unit": "fahrenheit",
            "hourly": "temperature_2m_previous_day1,temperature_2m_previous_day2,temperature_2m_previous_day3"})
        if not j:
            continue
        h = j["hourly"]
        t = pd.to_datetime(h["time"], utc=True)
        now = pd.Timestamp.now(tz="UTC")
        stats[mn] = {}
        for L in (1, 2, 3):
            f = pd.Series(h.get(f"temperature_2m_previous_day{L}") or [None] * len(t), index=t, dtype=float)
            e = (f - obs.reindex(t)).dropna()
            e = e[e.index <= now]
            if len(e):
                stats[mn][f"t{L}"] = {"n": int(len(e)), "bias": float(e.mean()), "mae": float(e.abs().mean())}
    return stats


def archive(days: int) -> dict:
    """Each model's forecasts from ~1 day before each hour (previous_day1), hourly deg F, for the last `days` days."""
    out = {}
    for mn, ids in MODEL_TRY.items():
        j = _model_json("https://previous-runs-api.open-meteo.com/v1/forecast", ids, {
            "latitude": LAT, "longitude": LON, "past_days": days, "forecast_days": 1, "timezone": "GMT",
            "temperature_unit": "fahrenheit", "hourly": "temperature_2m_previous_day1"})
        if j:
            out[mn] = pd.Series(j["hourly"]["temperature_2m_previous_day1"], index=pd.to_datetime(j["hourly"]["time"], utc=True), dtype=float)
    return out


def forecasts() -> dict:
    out = {}
    for mn, ids in MODEL_TRY.items():
        j = _model_json("https://api.open-meteo.com/v1/forecast", ids, {
            "latitude": LAT, "longitude": LON, "forecast_days": 5, "timezone": "GMT",
            "temperature_unit": "fahrenheit", "hourly": "temperature_2m"})
        if j:
            out[mn] = pd.Series(j["hourly"]["temperature_2m"], index=pd.to_datetime(j["hourly"]["time"], utc=True), dtype=float)
    return out


# ---------- the blend (same recipe as the dashboard) ----------
def shrink(st: dict | None) -> float:
    return st["bias"] * st["n"] / (st["n"] + 24) if st and st["n"] >= 12 and np.isfinite(st["bias"]) else 0.0


def weights(stats: dict, avail: list[str], key: str) -> dict:
    known = [m for m in avail if (stats.get(m) or {}).get(key) and stats[m][key]["n"] >= 12]
    w = {m: 1 / (stats[m][key]["mae"] ** 2 + 0.25) for m in known}
    fill = np.mean(list(w.values())) if w else 1.0
    for m in avail:
        w.setdefault(m, fill)
    tot = sum(w.values()) or 1
    return {m: v / tot for m, v in w.items()}


def blend(fc: dict, stats: dict, now: pd.Timestamp) -> pd.Series:
    df = pd.DataFrame(fc)
    df = df[df.index >= now - pd.Timedelta(hours=1)]
    vals = {}
    for ts, row in df.iterrows():
        avail = [m for m in row.index if pd.notna(row[m])]
        if not avail:
            continue
        L = int(min(3, max(1, np.ceil((ts - now).total_seconds() / 86400))))
        w = weights(stats, avail, f"t{L}")
        vals[ts] = sum(w[m] * (row[m] - shrink((stats.get(m) or {}).get(f"t{L}"))) for m in avail)
    return pd.Series(vals, dtype=float).sort_index()


def hi_lo(series: pd.Series) -> dict:
    """{(date, 'high'|'low'): value} using local 7 AM-7 PM highs and 6 PM-9 AM overnight lows."""
    if series.empty:
        return {}
    loc = series.copy()
    loc.index = loc.index.tz_convert(CT)
    out = {}
    for d in sorted(set(loc.index.date)):
        day0 = pd.Timestamp(d, tz=CT)
        day = loc[(loc.index >= day0 + pd.Timedelta(hours=7)) & (loc.index <= day0 + pd.Timedelta(hours=19))]
        night = loc[(loc.index >= day0 + pd.Timedelta(hours=18)) & (loc.index <= day0 + pd.Timedelta(hours=33))]
        if len(day) >= 8:
            out[(d.isoformat(), "high")] = round(float(day.max()))
        if len(night) >= 10:
            out[(d.isoformat(), "low")] = round(float(night.min()))
    return out


def nws_hi_lo() -> dict:
    pt = _get(f"https://api.weather.gov/points/{LAT:.4f},{LON:.4f}").json()["properties"]
    ps = _get(pt["forecast"]).json()["properties"]["periods"]
    out = {}
    for p in ps:
        d = datetime.fromisoformat(p["startTime"]).astimezone(CT).date().isoformat()
        t = p["temperature"] if p.get("temperatureUnit", "F") == "F" else round(p["temperature"] * 9 / 5 + 32)
        out.setdefault((d, "high" if p["isDaytime"] else "low"), t)
    return out


# ---------- record + score ----------
def record(df: pd.DataFrame, force: bool) -> pd.DataFrame:
    now_ct = datetime.now(CT)
    today = now_ct.date().isoformat()
    if not force and (now_ct.hour < 16 or (len(df) and (df["issued"] == today).any())):
        return df
    obs = kojc_obs(9)
    stats = accuracy(obs)
    fc = forecasts()
    if not fc:
        log.warning("Timberwolf: no model forecasts")
        return df
    tw = hi_lo(blend(fc, stats, pd.Timestamp.now(tz="UTC")))
    raw = {mn: hi_lo(ser[ser.index >= pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=1)]) for mn, ser in fc.items()}
    try:
        nws = nws_hi_lo()
    except Exception as exc:
        log.warning("Timberwolf: NWS forecast failed: %s", exc)
        nws = {}
    rows = []
    for k in range(0, 4):
        d = (now_ct.date() + timedelta(days=k)).isoformat()
        for kind in ("high", "low"):
            lead = k + (1 if kind == "low" else 0)          # tonight's low is ~1 day out, tomorrow's high ~1 day out
            if kind == "high" and k == 0:
                continue
            if lead > 3:
                continue
            if (d, kind) in tw:
                rows.append({"issued": today, "target": d, "kind": kind, "lead": lead,
                             "tw": tw[(d, kind)], "nws": nws.get((d, kind)), "obs": None, "src": "recorded",
                             **{mn.lower(): raw.get(mn, {}).get((d, kind)) for mn in MODEL_TRY}})
    df = df[df["issued"] != today] if len(df) else df
    df = pd.concat([df, pd.DataFrame(rows)], ignore_index=True)
    log.info("Timberwolf: recorded %d forecasts for Olathe (weights from %s)", len(rows),
             ", ".join(f"{m} {s.get('t1', {}).get('mae', float('nan')):.1f}F" for m, s in stats.items()))
    return df


def backfill(df: pd.DataFrame, days: int = 32) -> pd.DataFrame:
    """One-time: day-ahead highs/lows for each model and the Timberwolf blend over the past month."""
    if len(df) and (df["src"] == "backfill").any():
        return df
    obs = kojc_obs(days + 9)
    arc = archive(days + 8)
    if not arc:
        return df
    real = hi_lo(obs)
    first_rec = df.loc[df["src"] == "recorded", "target"].min() if len(df) and (df["src"] == "recorded").any() else "9999"
    frame = pd.DataFrame(arc)
    now = pd.Timestamp.now(tz="UTC")
    raw = {mn: hi_lo(ser) for mn, ser in arc.items()}
    rows = []
    now_ct = datetime.now(CT)
    for (d, kind), o in sorted(real.items()):
        if d >= first_rec:
            continue
        if now_ct < pd.Timestamp(d, tz=CT) + pd.Timedelta(hours=19 if kind == "high" else 33):
            continue                       # that day (or night) isn't over yet
        day0 = pd.Timestamp(d, tz=CT)
        # Timberwolf as it would have been built: weights from the 7 days before this day only
        hist = frame[(frame.index < day0) & (frame.index >= day0 - pd.Timedelta(days=7))]
        stats = {}
        for mn in frame.columns:
            e = (hist[mn] - obs.reindex(hist.index)).dropna()
            if len(e):
                stats[mn] = {"t1": {"n": int(len(e)), "bias": float(e.mean()), "mae": float(e.abs().mean())}}
        win = frame[(frame.index >= day0) & (frame.index <= day0 + pd.Timedelta(hours=33))]
        blended = {}
        for ts, row in win.iterrows():
            avail = [m for m in row.index if pd.notna(row[m])]
            if avail:
                w = weights(stats, avail, "t1")
                blended[ts] = sum(w[m] * (row[m] - shrink((stats.get(m) or {}).get("t1"))) for m in avail)
        twv = hi_lo(pd.Series(blended, dtype=float).sort_index()).get((d, kind))
        mods = {mn.lower(): raw.get(mn, {}).get((d, kind)) for mn in MODEL_TRY}
        if not any(v is not None for v in mods.values()):
            continue
        rows.append({"issued": (day0 - pd.Timedelta(days=1)).date().isoformat(), "target": d, "kind": kind, "lead": 1,
                     "tw": twv, "nws": None, "obs": o, "src": "backfill", **mods})
    if rows:
        log.info("Timberwolf: backfilled %d day-ahead highs/lows from the forecast archive", len(rows))
        df = pd.concat([df, pd.DataFrame(rows)], ignore_index=True)
    return df


def score(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    need = df[df["obs"].isna()]
    if need.empty:
        return df
    try:
        obs = kojc_obs(12)
    except Exception as exc:
        log.warning("Timberwolf: KOJC observations failed: %s", exc)
        return df
    real = hi_lo(obs)
    now_ct = datetime.now(CT)
    for i, r in need.iterrows():
        d0 = pd.Timestamp(r["target"], tz=CT)
        done = d0 + pd.Timedelta(hours=19 if r["kind"] == "high" else 33)
        if now_ct >= done and (r["target"], r["kind"]) in real:
            df.at[i, "obs"] = real[(r["target"], r["kind"])]
    return df


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    cols = ["issued", "target", "kind", "lead", "tw", "nws", "hrrr", "gfs", "ecmwf", "obs", "src"]
    df = pd.read_csv(args.out) if args.out.exists() else pd.DataFrame(columns=cols)
    for c in cols:
        if c not in df.columns:
            df[c] = "recorded" if c == "src" else None
    try:
        df = record(df, args.force)
    except Exception:
        log.exception("Timberwolf: recording failed (full error below; it will retry next run)")
    try:
        df = backfill(df)
    except Exception:
        log.exception("Timberwolf: backfill failed (will retry next run)")
    df = score(df)
    df = df[cols].sort_values(["issued", "target", "kind"]).tail(4000)
    df.to_csv(args.out, index=False)
    scored = df.dropna(subset=["obs", "tw", "nws"])
    if len(scored):
        log.info("Timberwolf vs NWS so far: %.2fF vs %.2fF average miss over %d checks",
                 (scored["tw"] - scored["obs"]).abs().mean(), (scored["nws"] - scored["obs"]).abs().mean(), len(scored))


if __name__ == "__main__":
    main()
