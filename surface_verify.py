"""
Check model surface forecasts against airport observations (ASOS/METAR).

  update_obs()          downloads routine hourly METARs from the Iowa Environmental
                        Mesonet into data/asos_obs.csv
  build_verification()  matches every HRRR surface forecast in
                        data/surface_hrrr_points.csv to the airport report at that
                        time and writes data/surface_verification.csv

Run on its own to rebuild everything for the last 7 days:
  python surface_verify.py
"""

from __future__ import annotations

import io
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests

log = logging.getLogger("sounding_collector")

ASOS_URL = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
KT_TO_MPH = 1.15078
NUMERIC = ["tmpf", "dwpf", "relh", "drct", "sknt", "p01i", "alti", "mslp", "vsby", "gust"]


# --------------------------------------------------------------------------
# Observations
# --------------------------------------------------------------------------
def fetch_asos(stations: list[str], start: datetime, end: datetime) -> pd.DataFrame:
    """Routine hourly METARs for the stations (ICAO ids like KOJC)."""
    params = [("station", s[1:] if len(s) == 4 and s.startswith("K") else s) for s in stations]
    params += [("data", "all"), ("tz", "UTC"), ("format", "onlycomma"), ("latlon", "no"),
               ("elev", "no"), ("missing", "M"), ("trace", "T"), ("direct", "no"),
               ("report_type", "3"),
               ("sts", start.strftime("%Y-%m-%dT%H:%MZ")), ("ets", end.strftime("%Y-%m-%dT%H:%MZ"))]
    r = requests.get(ASOS_URL, params=params, timeout=90)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text), dtype=str)
    if df.empty or "valid" not in df:
        return pd.DataFrame()
    df["station"] = df["station"].map(lambda s: "K" + s if len(s) == 3 else s)
    for c in NUMERIC:
        if c in df:
            v = df[c].replace({"M": None, "T": "0.001", "": None})
            df[c] = pd.to_numeric(v, errors="coerce")
    if "wxcodes" in df:
        df["wxcodes"] = df["wxcodes"].replace({"M": ""}).fillna("")
    df["valid"] = pd.to_datetime(df["valid"], utc=True).dt.strftime("%Y-%m-%dT%H:%M:%S+00:00")
    keep = ["station", "valid"] + [c for c in NUMERIC if c in df] + \
           [c for c in ("wxcodes", "skyc1", "skyl1", "skyc2", "skyl2", "skyc3", "skyl3", "metar") if c in df]
    return df[keep]


def update_obs(outdir: Path, stations: list[str], start: datetime, end: datetime):
    path = outdir / "asos_obs.csv"
    new = fetch_asos(stations, start, end)
    if new.empty:
        log.warning("No airport observations returned")
        return
    if path.exists():
        new = pd.concat([pd.read_csv(path, dtype={"wxcodes": str}), new], ignore_index=True)
    new = new.drop_duplicates(["station", "valid"], keep="last").sort_values(["station", "valid"])
    new.to_csv(path, index=False)
    log.info("Airport observations: %d reports saved (%s)", len(new), ", ".join(stations))


# --------------------------------------------------------------------------
# Matching and scoring
# --------------------------------------------------------------------------
def obs_ptype(wx) -> str:
    """Main precipitation type in a METAR weather string."""
    if not isinstance(wx, str) or not wx.strip():
        return "none"
    w = wx.upper()
    if "FZRA" in w or "FZDZ" in w:
        return "freezing rain"
    if "PL" in w or "IP" in w:
        return "sleet"
    if "SN" in w or "SG" in w:
        return "snow"
    if "RA" in w or "DZ" in w:
        return "rain"
    if "UP" in w:
        return "unknown"
    return "none"


def model_ptype(row) -> str:
    row = {k: (0 if pd.isna(v) else v) for k, v in dict(row).items() if str(k).startswith("ptype")}
    if row.get("ptype_freezing_rain", 0) >= 1:
        return "freezing rain"
    if row.get("ptype_sleet", 0) >= 1:
        return "sleet"
    if row.get("ptype_snow", 0) >= 1:
        return "snow"
    if row.get("ptype_rain", 0) >= 1:
        return "rain"
    return "none"


def angle_diff(a, b):
    return (a - b + 180) % 360 - 180


def build_verification(outdir: Path) -> pd.DataFrame:
    fpath, opath = outdir / "surface_hrrr_points.csv", outdir / "asos_obs.csv"
    if not (fpath.exists() and opath.exists()):
        return pd.DataFrame()
    fc = pd.read_csv(fpath)
    ob = pd.read_csv(opath, dtype={"wxcodes": str})
    ob["t"] = pd.to_datetime(ob["valid"], utc=True)
    rows = []
    for _, f in fc.iterrows():
        valid = pd.Timestamp(f["valid_utc"])
        run = pd.Timestamp(f["run_utc"])
        so = ob[ob["station"] == f["point"]]
        # Routine report closest to the forecast time (usually HH:53 just before it)
        near = so[(so["t"] >= valid - pd.Timedelta(minutes=35)) & (so["t"] <= valid + pd.Timedelta(minutes=10))]
        if near.empty:
            continue
        o = near.loc[(near["t"] - valid).abs().idxmin()]

        r = {"valid_utc": f["valid_utc"], "run_utc": f["run_utc"], "fxx": int(f["fxx"]),
             "model": f.get("model", "HRRR") if pd.notna(f.get("model")) else "HRRR",
             "station": f["point"], "obs_time": o["valid"]}

        def pair(name, fval, oval):
            r[f"fcst_{name}"], r[f"obs_{name}"] = fval, oval
            r[f"err_{name}"] = fval - oval if pd.notna(fval) and pd.notna(oval) else np.nan

        pair("temp_f", f.get("temp_2m_f"), o.get("tmpf"))
        pair("dewpoint_f", f.get("dewpoint_2m_f"), o.get("dwpf"))
        pair("rh_pct", f.get("rh_2m_pct"), o.get("relh"))
        obs_wind = o.get("sknt") * KT_TO_MPH if pd.notna(o.get("sknt")) else np.nan
        pair("wind_mph", f.get("wind_speed_10m_mph"), obs_wind)
        # No gust in the METAR means it wasn't gusty: compare against the steady wind
        obs_gust = o.get("gust") * KT_TO_MPH if pd.notna(o.get("gust")) else obs_wind
        pair("gust_mph", f.get("wind_gust_mph"), obs_gust)
        pair("mslp_hpa", f.get("mslp_hpa"), o.get("mslp"))
        pair("vis_mi", min(f.get("visibility_mi", np.nan), 10), min(o.get("vsby", np.nan), 10)
             if pd.notna(o.get("vsby")) else np.nan)
        fd, od = f.get("wind_dir_10m_deg"), o.get("drct")
        if pd.notna(fd) and pd.notna(od) and f.get("wind_speed_10m_mph", 0) >= 5 and obs_wind >= 5:
            r["fcst_wind_dir"], r["obs_wind_dir"], r["err_wind_dir"] = fd, od, angle_diff(fd, od)

        r["fcst_ptype"], r["obs_ptype"] = model_ptype(f), obs_ptype(o.get("wxcodes"))
        r["obs_wx"] = o.get("wxcodes") if isinstance(o.get("wxcodes"), str) else ""
        r["ptype_match"] = int(r["fcst_ptype"] == r["obs_ptype"]) if r["obs_ptype"] != "unknown" else np.nan

        # Precipitation total from the run start to this time
        if r["fxx"] > 0:
            hourly = so[(so["t"] > run) & (so["t"] <= valid)]
            if len(hourly) >= 0.8 * r["fxx"]:
                pair("qpf_in", f.get("qpf_in"), round(float(hourly["p01i"].fillna(0).sum()), 3))
        rows.append(r)

    out = pd.DataFrame(rows)
    if len(out):
        out = out.sort_values(["valid_utc", "model", "station", "fxx"])
        num = out.select_dtypes("number").columns
        out[num] = out[num].round(2)
    out.to_csv(outdir / "surface_verification.csv", index=False)
    log.info("Surface check: %d forecast/observation pairs", len(out))
    return out


if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    data = Path(__file__).resolve().parent / "data"
    now = datetime.now(timezone.utc)
    update_obs(data, ["KOJC", "KIXD"], now - timedelta(days=7), now)
    build_verification(data)
    sys.exit(0)
