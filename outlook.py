#!/usr/bin/env python3
"""
48-hour outlook for Olathe from the newest model runs.

For each model it finds the newest run that reaches 48 h, then every 6 hours:
  surface weather (temp, dew point, wind, gusts, clouds, model precip type, QPF),
  a 1000-500 mb profile (for the sounding precip type and Kuchera snow ratio),
and adds up 6-hour QPF and snow (10:1 and Kuchera).

Saves data/outlook/<MODEL>_<run>.csv and keeps the newest per model.

Usage:
  python outlook.py                         # HRRR, GFS, ECMWF
  python outlook.py --models HRRR RRFS GFS ECMWF --hours 48 --step 6
"""

from __future__ import annotations

import argparse
import logging
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

from models import MODELS, _as_list, _herbie, fetch_surface, select_point  # noqa: E402
from winter import winter_params  # noqa: E402

log = logging.getLogger("sounding_collector")

OLATHE = (38.8814, -94.8191)
LIGHT_PRS = {
    "ECMWF": r"^:(?:gh|t|r):(?:500|600|700|850|925|1000):pl:",
}
_NCEP_LIGHT = r":(?:HGT|TMP|DPT|RH):(?:[5-9]\d{2}|1000) mb:"


class _Pt:
    name, lat, lon = "Olathe", OLATHE[0], OLATHE[1]


def find_latest_run(model, hours: int, now: datetime) -> datetime | None:
    """Newest run that reaches `hours` and has that file posted."""
    t = now.replace(minute=0, second=0, microsecond=0)
    for back in range(0, 49):
        run = t - timedelta(hours=back)
        if model.max_lead(run) < hours or not model.has_lead(run, hours):
            continue
        try:
            H = _herbie(model, run, model.sfc_product, hours)
            if H.grib is not None and H.idx is not None:
                return run
        except Exception:
            continue
    return None


def fetch_light_profile(model, run, fxx) -> pd.DataFrame:
    H = _herbie(model, run, model.prs_product, fxx)
    ds = _as_list(H.xarray(LIGHT_PRS.get(model.name, _NCEP_LIGHT), remove_grib=True))
    ds = next(d for d in ds if "isobaricInhPa" in d.coords)
    col = select_point(ds, *OLATHE)
    df = pd.DataFrame({"pressure_hpa": np.atleast_1d(col["isobaricInhPa"].values).astype(float)})
    df["height_m"] = np.atleast_1d(col["gh"].values).astype(float)
    df["temp_c"] = np.atleast_1d(col["t"].values).astype(float) - 273.15
    if "dpt" in col:
        df["dewpoint_c"] = np.atleast_1d(col["dpt"].values).astype(float) - 273.15
    else:
        rh = np.clip(np.atleast_1d(col["r"].values).astype(float), 1, 100)
        t = df["temp_c"].values
        a, b = 17.67, 243.5
        g = np.log(rh / 100) + a * t / (b + t)
        df["dewpoint_c"] = b * g / (a - g)
    return df.sort_values("pressure_hpa", ascending=False)


def snow_fraction(sfc: dict, ptype_sounding: str | None) -> float:
    sn = (sfc.get("ptype_snow") or 0) >= 1
    other = any((sfc.get(k) or 0) >= 1 for k in ("ptype_rain", "ptype_freezing_rain", "ptype_sleet"))
    if sn and not other:
        return 1.0
    if sn and other:
        return 0.5
    if other:
        return 0.0
    if ptype_sounding == "snow":
        return 1.0
    if ptype_sounding and "snow" in ptype_sounding:
        return 0.5
    return 0.0


def model_ptype(sfc: dict) -> str:
    names = [n for k, n in (("ptype_snow", "snow"), ("ptype_rain", "rain"),
                            ("ptype_freezing_rain", "freezing rain"), ("ptype_sleet", "sleet"))
             if (sfc.get(k) or 0) >= 1]
    return "/".join(names) if names else "none"


def build_outlook(model, run: datetime, hours: int, step: int) -> pd.DataFrame:
    rows, prev_qpf = [], 0.0
    tot10 = totk = 0.0
    for fxx in range(0, hours + 1, step):
        if not model.has_lead(run, fxx):
            continue
        sfc = fetch_surface(model, run, fxx, [_Pt])["Olathe"]
        try:
            prof = fetch_light_profile(model, run, fxx)
            psfc = sfc.get("surface_pressure_hpa")
            if psfc and psfc == psfc:
                prof = prof[prof["pressure_hpa"] <= psfc + 0.5]  # drop levels below the ground
            wp = winter_params(prof)
        except Exception as exc:
            log.debug("%s f%02d profile failed: %s", model.name, fxx, exc)
            wp = {}
        qpf = sfc.get("qpf_in")
        qpf = 0.0 if fxx == 0 or qpf is None or np.isnan(qpf) else float(qpf)
        dq = max(qpf - prev_qpf, 0.0)
        prev_qpf = qpf
        frac = snow_fraction(sfc, wp.get("ptype_sounding"))
        ratio = wp.get("kuchera_ratio", np.nan)
        s10 = dq * 10 * frac
        sk = dq * (ratio if ratio == ratio else 10) * frac
        tot10 += s10
        totk += sk
        valid = run + timedelta(hours=fxx)
        rows.append({
            "model": model.name, "run_utc": run.isoformat(), "valid_utc": valid.isoformat(), "fxx": fxx,
            "temp_f": sfc.get("temp_2m_f"), "dewpoint_f": sfc.get("dewpoint_2m_f"),
            "feels_like_f": sfc.get("feels_like_f"), "wind_dir": sfc.get("wind_dir_10m_deg"),
            "wind_mph": sfc.get("wind_speed_10m_mph"), "gust_mph": sfc.get("wind_gust_mph"),
            "cloud_pct": sfc.get("cloud_total_pct"), "mslp_hpa": sfc.get("mslp_hpa"),
            "model_ptype": model_ptype(sfc), "sounding_ptype": wp.get("ptype_sounding"),
            "kuchera_ratio": ratio, "wbz_ft": wp.get("wbz_m", np.nan) * 3.281 if "wbz_m" in wp else np.nan,
            "qpf_total_in": round(qpf, 2), "qpf_step_in": round(dq, 2),
            "snow10_step_in": round(s10, 1), "snowk_step_in": round(sk, 1),
            "snow10_total_in": round(tot10, 1), "snowk_total_in": round(totk, 1),
            "model_snow_total_in": sfc.get("asnow_in"),
        })
        log.info("Outlook %s %s f%02d: %.0fF %s, QPF %.2f\", snow %.1f\" (10:1)", model.name,
                 run.strftime("%m/%d %HZ"), fxx, sfc.get("temp_2m_f") or np.nan, rows[-1]["model_ptype"], qpf, tot10)
    return pd.DataFrame(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", nargs="*", default=["HRRR", "GFS", "ECMWF"], type=str.upper, choices=list(MODELS))
    ap.add_argument("--hours", type=int, default=48)
    ap.add_argument("--step", type=int, default=6)
    ap.add_argument("--outdir", type=Path, default=Path(__file__).resolve().parent / "data")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    odir = args.outdir / "outlook"
    odir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    for mname in args.models:
        model = MODELS[mname]
        run = find_latest_run(model, args.hours, now)
        if run is None:
            log.error("Outlook: no %s run found that reaches %d h", mname, args.hours)
            continue
        path = odir / f"{mname}_{run:%Y%m%d%H}.csv"
        if path.exists():
            log.info("Outlook %s %s already saved", mname, run.strftime("%m/%d %HZ"))
            continue
        try:
            df = build_outlook(model, run, args.hours, args.step)
        except Exception as exc:
            log.error("Outlook %s failed: %s", mname, exc)
            continue
        if len(df):
            df.to_csv(path, index=False)
            # keep only the 4 newest runs per model
            for old in sorted(odir.glob(f"{mname}_*.csv"))[:-4]:
                old.unlink()
            log.info("Outlook %s saved (run %s): %.2f\" QPF, %.1f\" snow 10:1, %.1f\" Kuchera", mname,
                     run.strftime("%m/%d %HZ"), df["qpf_total_in"].iloc[-1], df["snow10_total_in"].iloc[-1],
                     df["snowk_total_in"].iloc[-1])


if __name__ == "__main__":
    main()
