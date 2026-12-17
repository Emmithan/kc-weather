#!/usr/bin/env python3
"""
Sounding collector: observed weather-balloon sounding + HRRR model sounding.

For each balloon time (00Z and 12Z) it saves:
  1. The observed sounding from Topeka (KTOP), the launch site closest to
     Kansas City / Olathe, from the Iowa Environmental Mesonet (IEM).
  2. The HRRR model sounding (every pressure level) at Olathe and at the
     KTOP launch site, so you can compare model vs. observed on equal terms.
  3. HRRR surface fields at Olathe (2 m temp/dew point/RH, 10 m wind, gusts,
     MSLP, precipitation type and rate, QPF, cloud cover, precipitable water,
     CAPE/CIN, reflectivity), plus derived values (theta-e, wind chill/heat
     index).
  4. A summary row per sounding (LCL, CAPE/CIN, precipitable water, freezing
     level, 0-6 km shear) so soundings are easy to compare over time.

Usage examples:
  python sounding_collector.py                     # most recent 00Z/12Z
  python sounding_collector.py --time 2026-12-15T12
  python sounding_collector.py --start 2026-12-01T00 --end 2026-12-15T12
  python sounding_collector.py --fxx 12            # also save the HRRR 12 h
                                                   # forecast valid at that time
"""

from __future__ import annotations

import argparse
import logging
import math
import sys
import time
import warnings
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests

log = logging.getLogger("sounding_collector")
warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", category=UserWarning)

# --------------------------------------------------------------------------
# Settings you may want to change
# --------------------------------------------------------------------------
IEM_RAOB_URL = "https://mesonet.agron.iastate.edu/json/raob.py"


@dataclass(frozen=True)
class Point:
    name: str
    lat: float
    lon: float


OLATHE = Point("Olathe", 38.8814, -94.8191)
# Upper-air sites near Kansas City (IEM id -> launch location)
RAOB_SITES = {
    "KTOP": Point("KTOP", 39.0700, -95.6300),  # Topeka, KS (closest)
    "KSGF": Point("KSGF", 37.2300, -93.4000),  # Springfield, MO
    "KOAX": Point("KOAX", 41.3200, -96.3700),  # Omaha/Valley, NE
}
# Airports used to check HRRR's surface forecasts (ICAO id -> location)
AIRPORTS = {
    "KOJC": Point("KOJC", 38.8476, -94.7376),  # Olathe / Johnson County Executive
    "KIXD": Point("KIXD", 38.8309, -94.8903),  # New Century AirCenter (Gardner/Olathe)
}

KT_PER_MS = 1.943844


# --------------------------------------------------------------------------
# Time helpers
# --------------------------------------------------------------------------
def latest_sounding_time(now: datetime | None = None, lag_minutes: int = 90) -> datetime:
    """Most recent 00Z/12Z that is at least `lag_minutes` old (data needs time to post)."""
    now = (now or datetime.now(timezone.utc)) - timedelta(minutes=lag_minutes)
    hour = 12 if now.hour >= 12 else 0
    return now.replace(hour=hour, minute=0, second=0, microsecond=0)


def parse_time(text: str) -> datetime:
    """Accepts 2026-12-15T12, 2026-12-15 12, 2026121512, etc. Returns UTC."""
    text = text.strip().replace(" ", "T").rstrip("Zz")
    for fmt in ("%Y-%m-%dT%H", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y%m%d%H"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    raise argparse.ArgumentTypeError(f"Can't read time '{text}'. Try 2026-12-15T12")


def sounding_times(start: datetime, end: datetime):
    t = start.replace(minute=0, second=0, microsecond=0)
    while t.hour not in (0, 12):
        t += timedelta(hours=1)
    while t <= end:
        yield t
        t += timedelta(hours=12)


# --------------------------------------------------------------------------
# Observed sounding (IEM)
# --------------------------------------------------------------------------
def fetch_observed(station: str, valid: datetime, retries: int = 3) -> pd.DataFrame | None:
    params = {"station": station, "ts": valid.strftime("%Y-%m-%dT%H:%M:%SZ")}
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(IEM_RAOB_URL, params=params, timeout=30)
            r.raise_for_status()
            data = r.json()
            break
        except (requests.RequestException, ValueError) as exc:
            log.warning("IEM request failed (%s/%s): %s", attempt, retries, exc)
            if attempt == retries:
                return None
            time.sleep(5 * attempt)

    profiles = data.get("profiles") or []
    if not profiles or not profiles[0].get("profile"):
        log.warning("No observed sounding yet for %s %s", station, valid)
        return None

    df = pd.DataFrame(profiles[0]["profile"])
    df = df.rename(columns={
        "pres": "pressure_hpa", "hght": "height_m", "tmpc": "temp_c",
        "dwpc": "dewpoint_c", "drct": "wind_dir_deg", "sknt": "wind_speed_kt",
    })
    keep = ["pressure_hpa", "height_m", "temp_c", "dewpoint_c", "wind_dir_deg", "wind_speed_kt"]
    for col in keep:
        if col not in df:
            df[col] = np.nan
    df = df[keep].apply(pd.to_numeric, errors="coerce")
    df = df.dropna(subset=["pressure_hpa"]).sort_values("pressure_hpa", ascending=False)
    df = df.drop_duplicates("pressure_hpa").reset_index(drop=True)
    # Drop empty levels below the ground (e.g. 1000 mb when the station is higher)
    valid = df["temp_c"].notna()
    if valid.any():
        df = df.loc[valid.idxmax():].reset_index(drop=True)
    return df


from models import MODELS, fetch_sounding, fetch_surface  # noqa: E402


# --------------------------------------------------------------------------
# Per-level derived values and sounding summary (MetPy)
# --------------------------------------------------------------------------
def add_derived_levels(df: pd.DataFrame, surface_pressure_hpa: float | None = None) -> pd.DataFrame:
    import metpy.calc as mpcalc
    from metpy.units import units

    df = df.copy()
    if surface_pressure_hpa and not math.isnan(surface_pressure_hpa):
        # Model levels below the ground are extrapolated; drop them.
        df = df[df["pressure_hpa"] <= surface_pressure_hpa + 0.5].reset_index(drop=True)

    p = units.Quantity(df["pressure_hpa"].values, "hPa")
    T = units.Quantity(df["temp_c"].values, "degC")
    Td = units.Quantity(df["dewpoint_c"].values, "degC")
    if "rh_pct" not in df:
        df["rh_pct"] = (mpcalc.relative_humidity_from_dewpoint(T, Td).m * 100).round(1)
    df["mixing_ratio_gkg"] = (mpcalc.mixing_ratio_from_relative_humidity(
        p, T, units.Quantity(df["rh_pct"].values, "percent")).to("g/kg").m).round(2)
    df["theta_k"] = mpcalc.potential_temperature(p, T).m.round(2)
    df["theta_e_k"] = mpcalc.equivalent_potential_temperature(p, T, Td).m.round(2)
    for c, n in (("temp_c", 2), ("dewpoint_c", 2), ("height_m", 1), ("rh_pct", 1), ("omega_pa_s", 3)):
        if c in df:
            df[c] = df[c].round(n)
    return df


def summarize(df: pd.DataFrame) -> dict:
    import metpy.calc as mpcalc
    from metpy.units import units

    out = {}
    d = df.dropna(subset=["pressure_hpa", "temp_c", "dewpoint_c"])
    if len(d) < 5:
        return out
    p = units.Quantity(d["pressure_hpa"].values, "hPa")
    T = units.Quantity(d["temp_c"].values, "degC")
    Td = units.Quantity(d["dewpoint_c"].values, "degC")
    z = d["height_m"].values
    try:
        lcl_p, lcl_t = mpcalc.lcl(p[0], T[0], Td[0])
        out["lcl_hpa"] = round(float(lcl_p.m), 1)
        out["lcl_height_m_agl"] = round(float(np.interp(-lcl_p.m, -d["pressure_hpa"], z) - z[0]))
    except Exception:
        pass
    try:
        cape, cin = mpcalc.surface_based_cape_cin(p, T, Td)
        out["sbcape_jkg"], out["sbcin_jkg"] = round(float(cape.m)), round(float(cin.m))
    except Exception:
        pass
    try:
        out["precipitable_water_in"] = round(float(mpcalc.precipitable_water(p, Td).to("inch").m), 2)
    except Exception:
        pass
    # Freezing level (highest 0 C crossing from the ground up: first crossing)
    t = d["temp_c"].values
    if t[0] <= 0:
        out["freezing_level_m_agl"] = 0
    else:
        for i in range(1, len(t)):
            if t[i - 1] > 0 >= t[i]:
                frac = t[i - 1] / (t[i - 1] - t[i])
                out["freezing_level_m_agl"] = round(float(z[i - 1] + frac * (z[i] - z[i - 1]) - z[0]))
                break
    # Warm nose aloft (important for sleet/freezing rain)
    above = t[(z - z[0]) > 0]
    out["max_temp_aloft_c"] = round(float(np.nanmax(above)), 1) if len(above) else np.nan
    # 0-6 km bulk shear
    w = d.dropna(subset=["wind_dir_deg", "wind_speed_kt"])
    if len(w) > 3:
        rad = np.radians(w["wind_dir_deg"].values)
        u = -w["wind_speed_kt"].values * np.sin(rad)
        v = -w["wind_speed_kt"].values * np.cos(rad)
        h = w["height_m"].values - z[0]
        if np.nanmax(h) >= 6000:
            u6, v6 = np.interp(6000, h, u), np.interp(6000, h, v)
            out["shear_0_6km_kt"] = round(float(np.hypot(u6 - u[0], v6 - v[0])), 1)
    for level in (850, 700, 500, 250):
        row = d[np.isclose(d["pressure_hpa"], level)]
        if len(row):
            r = row.iloc[0]
            out[f"t{level}_c"] = round(float(r["temp_c"]), 1)
            out[f"td{level}_c"] = round(float(r["dewpoint_c"]), 1)
            out[f"z{level}_m"] = round(float(r["height_m"]))
            out[f"wdir{level}"] = round(float(r.get("wind_dir_deg", np.nan)))  if pd.notna(r.get("wind_dir_deg")) else np.nan
            out[f"wspd{level}_kt"] = round(float(r.get("wind_speed_kt", np.nan)), 1)
    try:
        from severe import severe_params
        sev = severe_params(df)
        for k in ("sbcape", "sbcin", "sb_lcl_m"):
            sev.pop(k, None)
        out.update(sev)
    except Exception as exc:
        log.debug("Severe parameters failed: %s", exc)
    try:
        from winter import winter_params
        out.update(winter_params(df))
    except Exception as exc:
        log.debug("Winter parameters failed: %s", exc)
    return out


def resummarize(outdir: Path):
    """Rebuild sounding_summary.csv from every saved sounding (after adding new parameters)."""
    rows = []
    for f in sorted((outdir / "soundings").glob("*.csv")):
        parts = f.stem.split("_")
        try:
            if parts[1] == "observed":
                stamp, source, point, fxx = parts[2], "observed", parts[0], ""
            else:
                source, point, stamp, fxx = parts[0], parts[1], parts[2], int(parts[3].lstrip("f"))
            valid = datetime.strptime(stamp, "%Y%m%d%H").replace(tzinfo=timezone.utc)
        except (IndexError, ValueError):
            continue
        rows.append({"valid_utc": valid.isoformat(), "source": source, "point": point, "fxx": fxx,
                     **summarize(pd.read_csv(f))})
    if rows:
        df = pd.DataFrame(rows).sort_values(["valid_utc", "source", "point", "fxx"])
        df.to_csv(outdir / "sounding_summary.csv", index=False)
        log.info("Rebuilt sounding_summary.csv from %d soundings", len(df))


# --------------------------------------------------------------------------
# Saving
# --------------------------------------------------------------------------
def upsert_csv(path: Path, row: dict, keys: list[str]):
    new = pd.DataFrame([row])
    if path.exists():
        old = pd.read_csv(path)
        new = pd.concat([old, new], ignore_index=True)
        new = new.drop_duplicates(subset=keys, keep="last")
    new = new.sort_values(keys).reset_index(drop=True)
    new.to_csv(path, index=False)


def collect(valid: datetime, station: str, outdir: Path, fxx_list: list[int], force: bool,
            model_names: list[str] = ("HRRR",)):
    stamp = valid.strftime("%Y%m%d%H")
    sdir = outdir / "soundings"
    sdir.mkdir(parents=True, exist_ok=True)
    site = RAOB_SITES[station]
    log.info("=== %s (%s) ===", valid.strftime("%Y-%m-%d %HZ"), station)

    # 1. Observed
    obs_path = sdir / f"{station}_observed_{stamp}.csv"
    if obs_path.exists() and not force:
        log.info("Observed already saved: %s", obs_path.name)
    else:
        obs = fetch_observed(station, valid)
        if obs is not None:
            obs = add_derived_levels(obs)
            obs.to_csv(obs_path, index=False)
            summ = {"valid_utc": valid.isoformat(), "source": "observed", "point": station,
                    "fxx": "", **summarize(obs)}
            upsert_csv(outdir / "sounding_summary.csv", summ, ["valid_utc", "source", "point", "fxx"])
            log.info("Saved observed sounding (%d levels)", len(obs))

    # 2. Models, for each lead time, valid at the balloon time
    pts_csv = outdir / "surface_hrrr_points.csv"
    have_pts = pd.read_csv(pts_csv) if pts_csv.exists() else pd.DataFrame(columns=["valid_utc", "fxx", "point", "model"])
    for mname in model_names:
        model = MODELS[mname]
        for fxx in fxx_list:
            run = valid - timedelta(hours=fxx)
            tag = f"f{fxx:02d}"
            if not model.has_lead(run, fxx):
                log.debug("%s has no %s forecast from the %s run", mname, tag, run.strftime("%HZ"))
                continue
            model_paths = {pt.name: sdir / f"{mname}_{pt.name}_{stamp}_{tag}.csv" for pt in (OLATHE, site)}
            need_snd = force or not all(p.exists() for p in model_paths.values())
            got = have_pts[(have_pts["valid_utc"] == valid.isoformat()) & (have_pts["fxx"] == fxx)
                           & (have_pts["model"] == mname)]
            need_sfc = force or need_snd or not set(AIRPORTS) <= set(got["point"])
            if not (need_snd or need_sfc):
                log.debug("%s %s already saved", mname, tag)
                continue
            base = {"valid_utc": valid.isoformat(), "run_utc": run.isoformat(), "fxx": fxx, "model": mname}
            try:
                sfc_all = fetch_surface(model, run, fxx, [OLATHE, site, *AIRPORTS.values()])
                upsert_csv(outdir / "surface_olathe.csv", {**base, **sfc_all[OLATHE.name]},
                           ["valid_utc", "fxx", "model"])
                for code in AIRPORTS:
                    upsert_csv(pts_csv, {**base, "point": code, **sfc_all[code]},
                               ["valid_utc", "fxx", "point", "model"])
                if need_snd:
                    profiles = fetch_sounding(model, run, fxx, [OLATHE, site])
                    for name, prof in profiles.items():
                        psfc = sfc_all[name].get("surface_pressure_hpa")
                        prof = add_derived_levels(prof, psfc)
                        prof.to_csv(model_paths[name], index=False)
                        summ = {"valid_utc": valid.isoformat(), "source": mname, "point": name,
                                "fxx": fxx, **summarize(prof)}
                        upsert_csv(outdir / "sounding_summary.csv", summ, ["valid_utc", "source", "point", "fxx"])
                    log.info("Saved %s %s (run %s): soundings + surface", mname, tag, run.strftime("%Y-%m-%d %HZ"))
                else:
                    log.info("Saved %s %s (run %s): airport surface points", mname, tag, run.strftime("%Y-%m-%d %HZ"))
            except Exception as exc:
                log.error("%s %s failed for %s: %s", mname, tag, stamp, exc)


def migrate(outdir: Path):
    """Older files were HRRR-only: add a 'model' column to them."""
    for name in ("surface_olathe.csv", "surface_hrrr_points.csv"):
        path = outdir / name
        if path.exists():
            df = pd.read_csv(path)
            if "model" not in df.columns:
                df.insert(3, "model", "HRRR")
                df.to_csv(path, index=False)
                log.info("Added model column to %s", name)


# --------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--time", type=parse_time, help="Balloon time in UTC, e.g. 2026-12-15T12")
    ap.add_argument("--start", type=parse_time, help="Backfill start (UTC)")
    ap.add_argument("--end", type=parse_time, help="Backfill end (UTC)")
    ap.add_argument("--catchup", type=int, metavar="HOURS",
                    help="Also collect any balloon times from the last HOURS hours that were missed")
    ap.add_argument("--station", default="KTOP", choices=sorted(RAOB_SITES))
    ap.add_argument("--models", nargs="*", default=["HRRR"], type=str.upper,
                    choices=list(MODELS), help="Models to save (default HRRR). Example: --models HRRR RAP RRFS GFS ECMWF")
    ap.add_argument("--fxx", type=int, nargs="*", default=[0],
                    help="HRRR lead times (h) valid at the balloon time. 0 = analysis. "
                         "Example: --fxx 0 6 12 18")
    ap.add_argument("--outdir", type=Path, default=Path(__file__).resolve().parent / "data")
    ap.add_argument("--force", action="store_true", help="Re-download even if files exist")
    ap.add_argument("--resummarize", action="store_true",
                    help="Only recompute sounding_summary.csv from the saved soundings, then stop")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    if args.catchup:
        latest = latest_sounding_time()
        times = list(sounding_times(latest - timedelta(hours=args.catchup), latest))
    elif args.start:
        times = list(sounding_times(args.start, args.end or latest_sounding_time()))
    else:
        times = [args.time or latest_sounding_time()]
    args.outdir.mkdir(parents=True, exist_ok=True)
    migrate(args.outdir)
    if args.resummarize:
        resummarize(args.outdir)
        return 0
    for t in times:
        collect(t, args.station, args.outdir, args.fxx, args.force, args.models)

    # 3. Airport observations + surface forecast check
    try:
        import surface_verify
        start = min(times) - timedelta(hours=max(args.fxx) + 3)
        surface_verify.update_obs(args.outdir, list(AIRPORTS), start, datetime.now(timezone.utc))
        surface_verify.build_verification(args.outdir)
    except Exception as exc:
        log.error("Surface verification failed: %s", exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
