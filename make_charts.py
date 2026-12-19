#!/usr/bin/env python3
"""
Make charts from the data the sounding collector saved.

Creates, inside the data folder:
  charts/skewt_YYYYMMDDHH.png  - Skew-T: Topeka balloon vs. HRRR (at Topeka and Olathe)
  dashboard.html               - Open in a browser: latest conditions, skew-T viewer,
                                 HRRR-vs-balloon comparison over time, Olathe surface trends

Usage:
  python make_charts.py            # make any missing skew-Ts and rebuild the dashboard
  python make_charts.py --force    # redraw every skew-T
"""

from __future__ import annotations

import argparse
import json
import math
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import metpy.calc as mpcalc
import layman
from metpy.plots import SkewT
from metpy.units import units

LOCAL_TZ = "America/Chicago"
MODEL_COLORS = {"HRRR": "#ff9f1c", "RAP": "#e377c2", "RRFS": "#1f77b4", "GFS": "#2ca02c", "ECMWF": "#9467bd"}

OBS_T, OBS_TD = "#d62728", "#2ca02c"
HRRR_T, HRRR_TD = "#ff9f1c", "#17becf"
OLA_T, OLA_TD = "#9467bd", "#8c564b"


def read_profile(path: Path) -> pd.DataFrame | None:
    if not path.exists():
        return None
    df = pd.read_csv(path)
    df = df.dropna(subset=["pressure_hpa"]).sort_values("pressure_hpa", ascending=False)
    return df


def uv(df):
    w = df.dropna(subset=["wind_dir_deg", "wind_speed_kt"])
    rad = np.radians(w["wind_dir_deg"].values)
    spd = w["wind_speed_kt"].values
    return w["pressure_hpa"].values, -spd * np.sin(rad), -spd * np.cos(rad)


def thin_by_pressure(p, *arrays, step=50):
    """Keep about one value per `step` hPa so wind barbs don't overlap."""
    keep, last = [], None
    for i, pi in enumerate(p):
        if last is None or last - pi >= step:
            keep.append(i)
            last = pi
    return (p[keep],) + tuple(a[keep] for a in arrays)


def fmt(v, unit="", nd=0):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "–"
    return f"{v:.{nd}f}{unit}"


def draw_skewt(stamp: str, sdir: Path, summary: pd.DataFrame, out: Path, station="KTOP"):
    from metpy.plots import Hodograph
    from severe import severe_params, wind_components_kt

    obs = read_profile(sdir / f"{station}_observed_{stamp}.csv")
    hk = read_profile(sdir / f"HRRR_{station}_{stamp}_f00.csv")
    ho = read_profile(sdir / f"HRRR_Olathe_{stamp}_f00.csv")
    if obs is None and hk is None:
        return False

    fig = plt.figure(figsize=(15, 10.5), dpi=100)
    skew = SkewT(fig, rotation=45, rect=(0.05, 0.20, 0.55, 0.74))
    skew.ax.set_ylim(1050, 100)
    skew.ax.set_xlim(-40, 40)
    skew.plot_dry_adiabats(alpha=0.18, linewidth=0.8)
    skew.plot_moist_adiabats(alpha=0.18, linewidth=0.8)
    skew.plot_mixing_lines(alpha=0.18, linewidth=0.8)
    skew.ax.axvline(0, color="#4a90d9", linestyle="--", linewidth=1, alpha=0.7)

    def plot(df, ct, ctd, label, ls, lw):
        d = df.dropna(subset=["temp_c"])
        skew.plot(d["pressure_hpa"].values, d["temp_c"].values, ct, linestyle=ls, linewidth=lw, label=f"{label} temp")
        d = df.dropna(subset=["dewpoint_c"])
        skew.plot(d["pressure_hpa"].values, d["dewpoint_c"].values, ctd, linestyle=ls, linewidth=lw, label=f"{label} dew pt")

    if ho is not None:
        plot(ho, OLA_T, OLA_TD, "HRRR Olathe", ":", 1.6)
    fc = sorted(sdir.glob(f"HRRR_{station}_{stamp}_f*.csv"), key=lambda q: int(q.stem.split("_f")[-1]))
    fc = [q for q in fc if int(q.stem.split("_f")[-1]) > 0]
    if fc:
        lead = int(fc[-1].stem.split("_f")[-1])
        plot(read_profile(fc[-1]), "#7f7f7f", "#b5b5b5", f"HRRR {lead} h fcst", "-.", 1.3)
    if hk is not None:
        plot(hk, HRRR_T, HRRR_TD, f"HRRR {station}", "--", 2)
    if obs is not None:
        plot(obs, OBS_T, OBS_TD, f"Balloon {station}", "-", 2.4)
        from winter import wet_bulb
        d = obs.dropna(subset=["temp_c", "dewpoint_c"])
        d = d[d["pressure_hpa"] >= 400]
        skew.plot(d["pressure_hpa"].values, wet_bulb(d["pressure_hpa"], d["temp_c"], d["dewpoint_c"]),
                  color="#1f77b4", linewidth=1.3, label="Balloon wet bulb")
        dg = obs.dropna(subset=["temp_c"])
        dg = dg[(dg["temp_c"] <= -12) & (dg["temp_c"] >= -18)]
        if len(dg):
            skew.ax.axhspan(dg["pressure_hpa"].max(), dg["pressure_hpa"].min(), color="#4dabf7", alpha=0.12,
                            label="Dendritic growth zone")
        d = obs.dropna(subset=["temp_c", "dewpoint_c"])
        try:
            p = units.Quantity(d["pressure_hpa"].values, "hPa")
            prof = mpcalc.parcel_profile(p, units.Quantity(d["temp_c"].values[0], "degC"),
                                         units.Quantity(d["dewpoint_c"].values[0], "degC")).to("degC")
            skew.plot(p, prof, "k", linewidth=1, alpha=0.6, label="Surface parcel")
            skew.shade_cape(p, units.Quantity(d["temp_c"].values, "degC"), prof, alpha=0.2)
            skew.shade_cin(p, units.Quantity(d["temp_c"].values, "degC"), prof,
                           units.Quantity(d["dewpoint_c"].values, "degC"), alpha=0.15)
        except Exception:
            pass

    if obs is not None:
        p_, u, v = uv(obs)
        p_, u, v = thin_by_pressure(p_, u, v)
        skew.plot_barbs(p_, u, v, xloc=1.06, length=6, color=OBS_T)
    if hk is not None:
        p_, u, v = uv(hk)
        p_, u, v = thin_by_pressure(p_, u, v)
        skew.plot_barbs(p_, u, v, xloc=1.13, length=6, color=HRRR_T)
    fig.text(0.598, 0.945, "Balloon", color=OBS_T, ha="center", fontsize=8.5, weight="bold")
    fig.text(0.636, 0.945, "HRRR", color=HRRR_T, ha="center", fontsize=8.5, weight="bold")
    skew.ax.set_xlabel("Temperature (°C)")
    skew.ax.set_ylabel("Pressure (hPa)")
    skew.ax.legend(loc="lower right", fontsize=8, framealpha=0.95)
    label = label_for(pd.Timestamp(pd.to_datetime(stamp, format="%Y%m%d%H"), tz="UTC").isoformat())
    fig.suptitle(f"Topeka balloon vs. HRRR analysis   {label}", fontsize=14, weight="bold", y=0.985)

    # ---- Hodograph (0-10 km), colored by height
    sev = {}
    hax = fig.add_axes((0.72, 0.60, 0.26, 0.29))
    spd = [df_.loc[(df_["height_m"] - df_["height_m"].iloc[0]) <= 10000, "wind_speed_kt"].max()
           for df_ in (obs, hk) if df_ is not None and "wind_speed_kt" in df_]
    rng = int(max(40, math.ceil((np.nanmax(spd) if spd else 40) / 10) * 10 + 10))
    hodo = Hodograph(hax, component_range=rng)
    hodo.add_grid(increment=20 if rng > 80 else 10, linewidth=0.6, alpha=0.5)
    colors = ["#d62728", "#2ca02c", "#e6b800", "#17becf"]
    for name, df_, ls, lw in (("Balloon", obs, "-", 2.2), ("HRRR", hk, "--", 1.6)):
        if df_ is None:
            continue
        w = df_.dropna(subset=["wind_dir_deg", "wind_speed_kt", "height_m"])
        w = w[(w["height_m"] - w["height_m"].iloc[0]) <= 10000]
        if len(w) < 3:
            continue
        uu, vv = wind_components_kt(w)
        hh = w["height_m"].values - w["height_m"].values[0]
        for (lo, hi), c in zip(((0, 1000), (1000, 3000), (3000, 6000), (6000, 10000)), colors):
            m = (hh >= lo) & (hh <= hi)
            if m.sum() >= 2:
                hax.plot(uu[m], vv[m], color=c, linestyle=ls, linewidth=lw)
        from winter import winter_params
        sev[name] = {**severe_params(df_), **winter_params(df_)}
        rm_u, rm_v = sev[name].get("bunkers_rm_u"), sev[name].get("bunkers_rm_v")
        if rm_u is not None:
            hax.plot(rm_u, rm_v, marker="o" if name == "Balloon" else "s", ms=7, mfc="none",
                     mec=OBS_T if name == "Balloon" else HRRR_T, mew=2)
    hax.set_title("Hodograph (kt): solid = balloon, dashed = HRRR\n"
                  "red 0–1 km, green 1–3, yellow 3–6, cyan 6–10\n○ / □ = Bunkers right mover",
                  fontsize=8.5)
    hax.tick_params(labelsize=8)

    # ---- Parameter panel
    pax = fig.add_axes((0.815, 0.13, 0.17, 0.43))
    fig.text(0.70, 0.075, "* Bourgouin method on the wet-bulb profile:\n   the type the sounding supports IF precipitation falls.",
             fontsize=8, color="#555")
    pax.axis("off")
    rows_def = [("SBCAPE / CIN", lambda q: f"{_i(q, 'sbcape')} / {_i(q, 'sbcin')}"),
                ("MLCAPE / CIN", lambda q: f"{_i(q, 'mlcape')} / {_i(q, 'mlcin')}"),
                ("MUCAPE", lambda q: _i(q, "mucape")),
                ("SB / ML LCL (m)", lambda q: f"{_i(q, 'sb_lcl_m')} / {_i(q, 'ml_lcl_m')}"),
                ("700–500 LR (°C/km)", lambda q: _f1(q, "lr_700_500")),
                ("0–3 km LR (°C/km)", lambda q: _f1(q, "lr_0_3km")),
                ("0–1 / 0–6 km shear (kt)", lambda q: f"{_i(q, 'shear_0_1km')} / {_i(q, 'shear_0_6km')}"),
                ("0–1 / 0–3 km SRH", lambda q: f"{_i(q, 'srh_0_1km')} / {_i(q, 'srh_0_3km')}"),
                ("Bunkers RM", lambda q: f"{_i(q, 'bunkers_rm_dir')}° @ {_i(q, 'bunkers_rm_kt')} kt"),
                ("STP (fixed)", lambda q: _f1(q, "stp")),
                ("SCP", lambda q: _f1(q, "scp")),
                ("WINTER: precip type*", lambda q: q.get("ptype_sounding", "–")),
                ("Warm aloft / refreeze (J/kg)", lambda q: f"{_i(q, 'warm_area_aloft')} / {_i(q, 'refreeze_area')}"),
                ("Wet-bulb 0 height (ft)", lambda q: _i({"x": q.get("wbz_m", np.nan) * 3.281}, "x")),
                ("Max wet bulb aloft (°C)", lambda q: _f1(q, "max_tw_aloft_c")),
                ("DGZ depth (m) / RH (%)", lambda q: f"{_i(q, 'dgz_depth_m')} / {_i(q, 'dgz_rh')}"),
                ("Kuchera snow ratio", lambda q: _f1(q, "kuchera_ratio"))]
    cols = [c for c in ("Balloon", "HRRR") if c in sev]
    if cols:
        tbl = pax.table(cellText=[[fn(sev[c]) for c in cols] for _, fn in rows_def],
                        rowLabels=[r for r, _ in rows_def], colLabels=cols, loc="center", cellLoc="center")
        tbl.auto_set_font_size(False)
        tbl.set_fontsize(8.5)
        tbl.scale(1, 1.3)

    # ---- Numbers box under the chart
    valid = pd.Timestamp(pd.to_datetime(stamp, format="%Y%m%d%H"), tz="UTC").isoformat()
    rows = []
    for src, pt, name in (("observed", station, "Balloon " + station), ("HRRR", station, "HRRR " + station),
                          ("HRRR", "Olathe", "HRRR Olathe")):
        r = summary[(summary.valid_utc == valid) & (summary.source == src) & (summary.point == pt)]
        if src == "HRRR":
            r = r[r.fxx == 0]
        if len(r):
            r = r.iloc[0]
            ft = lambda k: r.get(k) * 3.281 if pd.notna(r.get(k)) else np.nan
            rows.append([name, fmt(r.get("precipitable_water_in"), '"', 2), fmt(ft("freezing_level_m_agl"), " ft"),
                         fmt(r.get("max_temp_aloft_c"), "°C", 1), fmt(r.get("t850_c"), "°C", 1),
                         fmt(r.get("t500_c"), "°C", 1), fmt(r.get("z500_m"), " m")])
    if rows:
        ax = fig.add_axes((0.05, 0.02, 0.55, 0.11))
        ax.axis("off")
        tbl = ax.table(cellText=rows, colLabels=["", "PW", "Freezing lvl", "Max T aloft", "850 T", "500 T", "500 hgt"],
                       loc="center", cellLoc="center")
        tbl.auto_set_font_size(False)
        tbl.set_fontsize(9)
        tbl.scale(1, 1.4)
    fig.savefig(out, facecolor="white")
    plt.close(fig)
    return True


def _i(q, k):
    v = q.get(k)
    return "–" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.0f}"


def _f1(q, k):
    v = q.get(k)
    return "–" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.1f}"


def draw_models_skewt(stamp: str, sdir: Path, out: Path, station="KTOP", lead=24) -> bool:
    """Balloon vs. every model's forecast from about `lead` hours earlier (temps solid, dew points dashed)."""
    obs = read_profile(sdir / f"{station}_observed_{stamp}.csv")
    curves = []
    for mn, color in MODEL_COLORS.items():
        files = {int(q.stem.split("_f")[-1]): q for q in sdir.glob(f"{mn}_{station}_{stamp}_f*.csv")}
        if not files:
            continue
        L = min(files, key=lambda k: (abs(k - lead), -k))
        curves.append((mn, color, L, read_profile(files[L])))
    if obs is None or not curves:
        return False
    fig = plt.figure(figsize=(10, 9.5), dpi=110)
    skew = SkewT(fig, rotation=45, rect=(0.08, 0.08, 0.86, 0.84))
    skew.ax.set_ylim(1050, 100)
    skew.ax.set_xlim(-40, 40)
    skew.plot_dry_adiabats(alpha=0.15, linewidth=0.8)
    skew.plot_moist_adiabats(alpha=0.15, linewidth=0.8)
    skew.plot_mixing_lines(alpha=0.15, linewidth=0.8)
    skew.ax.axvline(0, color="#4a90d9", linestyle="--", linewidth=1, alpha=0.7)
    for mn, color, L, df in curves:
        d = df.dropna(subset=["temp_c"])
        skew.plot(d["pressure_hpa"].values, d["temp_c"].values, color=color, linewidth=1.4, label=f"{mn} ({L} h fcst)")
        d = df.dropna(subset=["dewpoint_c"])
        skew.plot(d["pressure_hpa"].values, d["dewpoint_c"].values, color=color, linewidth=1.2, linestyle="--")
    d = obs.dropna(subset=["temp_c"])
    skew.plot(d["pressure_hpa"].values, d["temp_c"].values, "k", linewidth=2.6, label=f"Balloon {station}")
    d = obs.dropna(subset=["dewpoint_c"])
    skew.plot(d["pressure_hpa"].values, d["dewpoint_c"].values, "k", linewidth=2.2, linestyle="--")
    skew.ax.set_xlabel("Temperature (°C)   ·   solid = temperature, dashed = dew point")
    skew.ax.set_ylabel("Pressure (hPa)")
    skew.ax.legend(loc="lower right", fontsize=9, framealpha=0.95)
    label = label_for(pd.Timestamp(pd.to_datetime(stamp, format="%Y%m%d%H"), tz="UTC").isoformat())
    fig.suptitle(f"All models vs. Topeka balloon   {label}", fontsize=13, weight="bold", y=0.975)
    fig.savefig(out, facecolor="white")
    plt.close(fig)
    return True


# --------------------------------------------------------------------------
DASH_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<script>(() => { const g = k => { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return null; } };
  const th = g('tw_theme') || 'dark', tx = g('tw_text') || 'n', lg = g('tw_lang') || 'en', h = document.documentElement;
  const light = th === 'light' || (th === 'auto' && window.matchMedia && matchMedia('(prefers-color-scheme: light)').matches);
  if (light) h.classList.add('light'); if (tx === 'l' || tx === 'xl') h.classList.add('text-' + tx); if (lg === 'es') { h.classList.add('lang-es'); h.lang = 'es'; }
  window.TW_THEME = light ? 'light' : 'dark'; window.TW_LANG = lg;
  const e = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/', k = light ? 'World_Light_Gray_' : 'World_Dark_Gray_';
  window.TWMAP = {base: e + k + 'Base/MapServer/tile/{z}/{y}/{x}', ref: e + k + 'Reference/MapServer/tile/{z}/{y}/{x}'}; })();</script>
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<meta name="theme-color" content="#0f1720">
<script>__I18NJS__</script>
<script>if (window.TW_THEME === "light") document.querySelector('meta[name="theme-color"]').content = "#f3f5f8";</script>
<link rel="icon" type="image/svg+xml" href="icons/icon.svg">
<link rel="icon" type="image/png" sizes="32x32" href="icons/icon-32.png">
<link rel="apple-touch-icon" href="icons/icon-180.png">
<link rel="manifest" href="manifest.webmanifest">
<meta name="apple-mobile-web-app-title" content="Timberwolf Wx">
<title>Timberwolf Wx</title>
<meta name="description" content="Five models, graded against real weather balloons and airport observations. Olathe and Gardner, Kansas.">
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<style>
:root{--bg:#0f1720;--card:#17212c;--line:#263445;--text:#e6edf3;--muted:#8ea0b4;--obs:#ff6b6b;--hrrr:#ffb347;--ola:#b197fc;--good:#51cf66}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.45 system-ui,Segoe UI,Roboto,sans-serif}
header{padding:20px 28px;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:8px}
h1{margin:0;font-size:22px}h2{font-size:16px;margin:0 0 12px;color:var(--muted);font-weight:600;text-transform:uppercase;letter-spacing:.05em}
.muted{color:var(--muted)}main{padding:20px 28px;display:grid;gap:20px;grid-template-columns:repeat(12,1fr)}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px}
.c12{grid-column:span 12}.c7{grid-column:span 7}.c5{grid-column:span 5}.c6{grid-column:span 6}
@media(max-width:1000px){.c7,.c5,.c6{grid-column:span 12}}
.stats{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:10px}
.stat{background:#0f1720;border:1px solid var(--line);border-radius:10px;padding:10px 12px}
.stat .v{font-size:24px;font-weight:700}.stat .l{font-size:12px;color:var(--muted)}
select{background:#0f1720;color:var(--text);border:1px solid var(--line);border-radius:8px;padding:6px 10px;font-size:14px}
img.skewt{width:100%;border-radius:8px;margin-top:10px;background:#fff}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{padding:6px 8px;border-bottom:1px solid var(--line);text-align:right}
th:first-child,td:first-child{text-align:left}th{color:var(--muted);font-weight:600}
.pos{color:var(--obs)}.neg{color:#74c0fc}.chart{position:relative;height:280px}
.btn{background:#0f1720;color:var(--text);border:1px solid var(--line);border-radius:999px;padding:6px 14px;font-size:14px;cursor:pointer;margin-right:6px}
.btn.on{background:#263445;border-color:#8ea0b4}
.day{background:#0f1720;border:1px solid var(--line);border-radius:12px;padding:12px;cursor:pointer;text-align:center}
.day:hover,.day.on{border-color:#8ea0b4}
.day .ic{font-size:38px;line-height:1.2}.day .hi{font-size:22px;font-weight:700}.day .lo{color:var(--muted);font-size:16px}
.day .sm{font-size:12px;color:var(--muted);min-height:32px}.day .pop{font-size:13px;color:#74c0fc}
.hr{min-width:62px;text-align:center;background:#0f1720;border:1px solid var(--line);border-radius:10px;padding:8px 4px}
.hr .t{font-size:13px;font-weight:700}.hr .i{font-size:24px;line-height:1.4}.hr .v{font-size:16px;font-weight:700}.hr .p{font-size:11px;color:#74c0fc;min-height:14px}
#hrTable td,#hrTable th{white-space:nowrap}#hrTable th{position:sticky;top:0;background:var(--card)}
#simMap{width:100%;aspect-ratio:1/1;border-radius:10px;border:1px solid var(--line);background:#0b1118}
.simwrap{display:grid;grid-template-columns:minmax(0,620px) minmax(260px,1fr);gap:18px;align-items:start}
.simside{display:flex;flex-direction:column;gap:12px}
.simside .simread{grid-template-columns:1fr;margin-top:0}
#simSlider{-webkit-appearance:none;appearance:none;height:6px;border-radius:3px;background:#263445;outline:none}
#simSlider::-webkit-slider-thumb{-webkit-appearance:none;width:18px;height:18px;border-radius:50%;background:#ffb347;border:2px solid #0f1720;cursor:pointer}
#simSlider::-moz-range-thumb{width:16px;height:16px;border-radius:50%;background:#ffb347;border:2px solid #0f1720;cursor:pointer}
.leaflet-tooltip.simlbl{background:rgba(15,23,32,.85);color:#e6edf3;border:1px solid #8ea0b4;border-radius:6px;padding:1px 6px;font-size:12px;box-shadow:none}
.leaflet-tooltip.simlbl::before{display:none}
.leaflet-container{font:13px system-ui,Segoe UI,sans-serif}
.simbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:10px}
.simbar .btn{margin-right:0}.btn:disabled{opacity:.35;cursor:default}
#simSlider{flex:1;min-width:200px;accent-color:#ffb347}
.legend{display:flex;align-items:center;gap:2px;flex-wrap:wrap;font-size:11px;color:var(--muted)}
.legend span.sw{display:inline-block;width:20px;height:10px}
.simread{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(260px,100%),1fr));gap:10px;margin-top:10px}
@media(max-width:900px){.simwrap{grid-template-columns:1fr}}
.now{background:#0f1720;border:1px solid var(--line);border-radius:12px;padding:16px;display:flex;gap:18px;align-items:center}
.now .big{font-size:52px;font-weight:700;line-height:1}.now .ic{font-size:56px}
@media(max-width:700px){
  header{padding:14px 16px} main{padding:12px;gap:12px} .card{padding:14px;border-radius:10px}
  h1{font-size:19px} h2{font-size:13px}
  #fcDays{display:flex !important;overflow-x:auto;gap:8px;scroll-snap-type:x mandatory;padding-bottom:6px}
  #fcDays .day{flex:0 0 132px;scroll-snap-align:start}
  .now{padding:12px;gap:12px} .now .big{font-size:42px} .now .ic{font-size:44px}
  [style*="grid-template-columns:minmax(0"]{grid-template-columns:1fr !important}
  .chart{height:240px !important} .stats{grid-template-columns:repeat(auto-fill,minmax(105px,1fr))}
  .stat .v{font-size:19px} table{font-size:12px} th,td{padding:5px 6px}
  select{font-size:13px}
}
details.why{margin:14px 28px 0;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px 16px}
details.why summary{cursor:pointer;font-weight:600;color:#ffb347}
details.why p{margin:8px 0 2px;line-height:1.55;max-width:900px}
@media(max-width:700px){details.why{margin:10px 12px 0}}
#userArea>section{margin-bottom:20px}
@media(max-width:900px){.acgrid{grid-template-columns:1fr !important}}
.tag{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px;background:#263445;margin-right:4px}
header{padding-right:126px}main section{scroll-margin-top:14px}
#menuBtn{position:fixed;top:14px;right:14px;z-index:2001;width:46px;height:46px;border-radius:12px;border:1px solid var(--line);
  background:rgba(23,33,44,.95);color:var(--text);font-size:22px;cursor:pointer;box-shadow:0 4px 14px rgba(0,0,0,.35)}
#menuBtn:hover{border-color:#8ea0b4}
#menuBack{position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:2002;display:none}
#menu{position:fixed;top:0;right:0;height:100%;width:min(320px,86vw);background:var(--card);border-left:1px solid var(--line);z-index:2003;
  transform:translateX(105%);transition:transform .22s ease;overflow-y:auto;padding:16px 16px 30px}
body.menuOpen #menu{transform:none}body.menuOpen #menuBack{display:block}
#menu .mhead{display:flex;justify-content:space-between;align-items:center;font-weight:700;font-size:17px;margin-bottom:14px}
#menu .mhead button{background:none;border:none;color:var(--muted);font-size:20px;cursor:pointer}
#menu .msec{font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);margin:16px 0 8px;font-weight:600}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:999px;overflow:hidden}
.seg button{background:#0f1720;color:var(--text);border:none;padding:7px 16px;font-size:14px;cursor:pointer}
.seg button.on{background:#ffb347;color:#0f1720;font-weight:700}
#menuList a{display:block;padding:9px 10px;border-radius:8px;color:var(--text);text-decoration:none;font-size:15px}
#menuList a:hover{background:#263445}
#setBtn{position:fixed;top:14px;right:70px;z-index:2001;width:46px;height:46px;border-radius:12px;border:1px solid var(--line);
  background:rgba(23,33,44,.95);color:var(--text);font-size:20px;cursor:pointer;box-shadow:0 4px 14px rgba(0,0,0,.35)}
#setBtn:hover{border-color:#8ea0b4}
#setBack{position:fixed;inset:0;background:rgba(0,0,0,.55);z-index:2004;display:none}
#settings{position:fixed;top:4vh;left:50%;transform:translateX(-50%);width:min(760px,94vw);max-height:92vh;overflow-y:auto;background:var(--card);
  border:1px solid var(--line);border-radius:16px;z-index:2005;padding:16px 18px 24px;display:none;box-shadow:0 20px 60px rgba(0,0,0,.6)}
body.setOpen #settings,body.setOpen #setBack{display:block}
#settings .mhead{display:flex;justify-content:space-between;align-items:center;font-weight:700;font-size:19px;margin-bottom:6px;position:sticky;top:-16px;background:var(--card);padding:6px 0}
#settings .mhead button{background:none;border:none;color:var(--muted);font-size:22px;cursor:pointer}
#settings .msec{font-size:13px;text-transform:uppercase;letter-spacing:.06em;color:#ffb347;margin:18px 0 8px;font-weight:700}
#menuList a.mset{background:#263445;font-weight:700;margin-bottom:6px}
@media(max-width:700px){#menuBtn{top:10px;right:10px;width:42px;height:42px}#setBtn{top:10px;right:60px;width:42px;height:42px}header{padding-right:108px}}
@media(max-width:700px){[data-cf]{grid-template-columns:1fr !important;gap:6px !important}}
/* light mode */
html.light{--bg:#f3f5f8;--card:#ffffff;--line:#d7dde4;--text:#16212c;--muted:#566779;color-scheme:light}
html.light .btn,html.light .seg button,html.light select.btn{background:#f6f8fa;color:var(--text);border-color:var(--line)}
html.light .btn.on{background:#e3e9f0;border-color:#8ea0b4}html.light .seg button.on{background:#ffb347;color:#0f1720}
html.light #menuBtn,html.light #setBtn{background:rgba(255,255,255,.95);box-shadow:0 4px 14px rgba(0,0,0,.12)}
html.light #menuList a:hover{background:#eef2f6}html.light #menuList a.mset{background:#e3e9f0}html.light .tag{background:#e3e9f0}
html.light [style*="background:#0b1118"]{background:#f1f4f7 !important}html.light [style*="background:#0f1720"]{background:#eef2f6 !important}
html.light [style*="background:#263445"]{background:#e3e9f0 !important}html.light [style*="background:#16212d"]{background:#ffffff !important}
html.light [style*="background:#ffffff05"],html.light [style*="background:#ffffff08"],html.light [style*="background:#ffffff0a"]{background:rgba(15,23,32,.035) !important}
html.light [style*="background:#ffffff12"]{background:rgba(15,23,32,.08) !important}
html.light [style*="color:#e6edf3"],html.light [style*="color:#c9d4df"]{color:var(--text) !important}
html.light .leaflet-container{background:#e8ecf0}
html.light [style*="background:#5c1f24"]{background:#ffe3e3 !important}html.light [style*="background:#4a3f12"],html.light [style*="background:#4a3a12"]{background:#fff3bf !important}
html.light [style*="background:#3b3a14"]{background:#fff9db !important}html.light [style*="background:#1d3349"]{background:#e7f5ff !important}
/* bright accent text made darker so it stays readable on white */
html.light [style*="color:#ffd43b"],html.light [style*="color:#fcc419"]{color:#9c7a00 !important}html.light [style*="color:#ffa8a8"],html.light [style*="color:#ff8787"]{color:#c92a2a !important}
html.light [style*="color:#ff6b6b"]{color:#e03131 !important}html.light [style*="color:#74c0fc"],html.light [style*="color:#a5d8ff"]{color:#1971c2 !important}
html.light [style*="color:#69db7c"],html.light [style*="color:#51cf66"]{color:#2b8a3e !important}html.light [style*="color:#ffb347"]{color:#d9480f !important}
html.light [style*="font-weight:800;color:#fff"]{color:var(--text) !important}
/* bigger text: scales the whole page evenly */
html.text-l body{zoom:1.12}html.text-xl body{zoom:1.25}
#twLoad{position:fixed;inset:0;z-index:3000;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:22px;
  background:rgba(11,17,24,.9);-webkit-backdrop-filter:blur(4px);backdrop-filter:blur(4px);transition:opacity .35s ease}
#twLoad.hide{opacity:0;pointer-events:none}
#twLoad .ring{position:relative;width:168px;height:168px}
#twLoad .ring .wolf{position:absolute;left:42px;top:34px;width:84px;height:100px;animation:twlPulse 2s ease-in-out infinite;
  filter:drop-shadow(0 0 18px rgba(255,212,59,.12))}
#twLoad .dots{position:absolute;inset:0;animation:twlSpin 1.4s steps(12) infinite}
#twLoad .dots i{position:absolute;left:50%;top:50%;width:11px;height:11px;margin:-5.5px;border-radius:50%;background:#ffb347;
  transform:rotate(calc(var(--k) * 30deg)) translateY(-76px);opacity:calc(.12 + var(--k) * .08)}
#twLoad .txt{color:var(--text);font-size:16px;letter-spacing:.02em;text-align:center;padding:0 20px}
#twLoad .sub{color:var(--muted);font-size:13px;margin-top:-14px}
@keyframes twlSpin{to{transform:rotate(360deg)}}
@keyframes twlPulse{0%,100%{opacity:.75;transform:scale(.97)}50%{opacity:1;transform:scale(1)}}
@media(prefers-reduced-motion:reduce){#twLoad .dots{animation-duration:3s}#twLoad .ring .wolf{animation:none}}
</style></head><body data-updated="__UPDATED__">
<div id="twLoad" role="status" aria-live="polite"><div class="ring"><svg class="wolf" viewBox="94 52 324 428" aria-hidden="true"><g opacity="0.6"><polygon points="256,470 160,382 104,282 118,62 205,165 256,182 307,165 394,62 408,282 352,382" fill="#5b7088"/> <polygon points="118,62 205,165 150,212" fill="#3b4d61"/> <polygon points="394,62 307,165 362,212" fill="#3b4d61"/> <polygon points="104,282 150,212 205,165 256,182 196,262" fill="#6d849e"/> <polygon points="408,282 362,212 307,165 256,182 316,262" fill="#6d849e"/> <polygon points="104,282 196,262 214,340 160,382" fill="#4c5f75"/> <polygon points="408,282 316,262 298,340 352,382" fill="#4c5f75"/> <polygon points="256,182 316,262 298,340 256,440 214,340 196,262" fill="#9fb3c8"/> <polygon points="214,340 256,440 256,470 160,382" fill="#3b4d61"/> <polygon points="298,340 256,440 256,470 352,382" fill="#3b4d61"/> <polygon points="186,262 232,276 204,288" fill="#ffd43b"/> <polygon points="326,262 280,276 308,288" fill="#ffd43b"/> <polygon points="238,418 274,418 256,442" fill="#0f1720"/></g></svg>
  <div class="dots"></div></div><div class="txt" id="twLoadTxt">Loading the latest weather…</div><div class="sub">Timberwolf Wx</div></div>
<script>
// loading screen: shown on arrival and while a location loads; always clears after 15 s
(() => { const el = document.getElementById('twLoad'); el.querySelector('.dots').innerHTML = Array.from({length: 12}, (_, k) => `<i style="--k:${k}"></i>`).join('');
  let since = Date.now(), cap = null, depth = 0;
  const hideNow = () => { el.classList.add('hide'); clearTimeout(cap); };
  window.twLoading = {
    show(text) { depth++; document.getElementById('twLoadTxt').textContent = text || 'Loading the latest weather…';
      if (el.classList.contains('hide')) since = Date.now(); el.classList.remove('hide'); clearTimeout(cap); cap = setTimeout(() => { depth = 0; hideNow(); }, 15000); },
    hide() { depth = Math.max(0, depth - 1); if (depth) return; const wait = Math.max(0, 450 - (Date.now() - since)); setTimeout(() => { if (!depth) hideNow(); }, wait); }
  };
  window.twLoading.show('Loading the latest weather…');
})();
</script>
<button id="menuBtn" aria-label="Open menu" title="Menu">☰</button>
<div id="menuBack"></div>
<nav id="menu" aria-label="Menu">
  <div class="mhead"><span>Timberwolf Wx</span><button id="menuX" aria-label="Close menu">✕</button></div>
  <div class="msec">Jump to</div>
  <div id="menuList"></div>
</nav>
<button id="setBtn" aria-label="Settings" title="Settings">⚙️</button>
<div id="setBack"></div>
<div id="settings" role="dialog" aria-label="Settings">
  <div class="mhead"><span>⚙️ Settings</span><button id="setX" aria-label="Close settings">✕</button></div>
  <div class="muted" style="font-size:13px">Saved on this device only.</div>
  <div class="msec" id="setAlerts">🔔 Phone alerts</div>
  <div id="puSet"></div>
  <div class="msec">🌡️ Temperature units</div>
  <div class="seg" data-units><button data-u="F">°F</button><button data-u="C">°C</button></div>
  <div class="muted" style="font-size:12px;margin-top:6px">For balloon and upper-air numbers. Forecasts and current conditions are always in °F.</div>
  <div class="msec">🎨 Display</div>
  <div id="dispSet" data-noes></div>
</div>
<header>
  <div style="display:flex;align-items:center;gap:12px">
    <img src="icons/icon-192.png" alt="" style="width:40px;height:40px;border-radius:10px">
    <div><h1>Timberwolf Wx</h1>
      <div class="muted" style="font-size:14px">Five models, graded against real weather balloons and airport observations.</div></div>
  </div>
  <div class="muted" style="font-size:13px;display:flex;align-items:center;gap:10px;flex-wrap:wrap">
    <span>Olathe &amp; Gardner, KS · updated __UPDATED__ · <a href="#" id="verTag" title="What's new" style="color:#74c0fc;text-decoration:none"></a></span>
    <button class="btn" id="installBtn" style="display:none;padding:5px 12px">📲 Install app</button>
    <span class="seg" data-units title="Temperature units for balloon and upper-air numbers"><button data-u="F">°F</button><button data-u="C">°C</button></span></div>
</header>
<details class="why">
  <summary>Why Timberwolf Wx?</summary>
  <p>Most weather apps show one computer model's guess. Timberwolf Wx runs <b>five models side by side</b>
  (HRRR, RRFS, RAP, GFS and ECMWF) and checks every one of them against what really happened:
  the <b>Topeka weather balloon</b> launched twice a day, and <b>hourly reports from the Olathe and New Century airports</b>.
  So you can see which forecast has actually been getting it right lately, and how much to trust today's.</p>
</details>
<main>
<section class="card c12" id="locBar" style="padding:12px 16px">
  <div class="simbar" style="margin-bottom:0"><span class="muted">📍 Location</span> <span id="locChips"></span>
    <button class="btn" id="locAdd">＋ Add a location</button></div>
  <div id="locPanel" style="display:none;margin-top:10px">
    <div class="simbar" style="margin-bottom:6px"><input id="locQ" placeholder="City, ST or ZIP (US only)" autocomplete="off"
      style="flex:1;min-width:200px;background:#0f1720;color:var(--text);border:1px solid var(--line);border-radius:8px;padding:8px 10px;font-size:15px">
      <button class="btn" id="locGo">Search</button><button class="btn" id="locGeo">📍 Use my location</button></div>
    <div id="locResults"></div>
    <div class="muted" style="font-size:12px;margin-top:6px">Saved on this device only. Other cities get current conditions from their nearest airport, NWS forecasts and alerts, and model forecasts for that exact spot.</div>
  </div>
</section>
<section class="c12" id="userArea" style="display:none"></section>

<section class="c12" id="alertBox" style="display:none"></section>

<section class="card c12"><h2>Today's briefing (Olathe &amp; Gardner)</h2><div id="brKC"></div></section>

<section class="card c12"><h2>Phone alerts (Olathe &amp; Gardner)</h2><div id="puKC"></div></section>

<section class="card c12"><h2>Right now</h2>
<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(420px,100%),1fr));gap:16px" id="nowCards"></div>
</section>

<section class="card c12"><h2>Storm mode (Olathe &amp; Gardner)</h2><div id="stKC"></div></section>

<section class="card c12"><h2>Storm outlook: next 3 days (Olathe &amp; Gardner)</h2><div id="olKC"></div></section>

<section class="card c12"><h2>What to wear (Olathe)</h2><div id="wrKC"></div></section>

<section class="card c12"><h2>Radar &amp; rain timing</h2><div id="rdKC"></div></section>

<section class="card c12"><h2>Rain totals: how much fell (Olathe &amp; Gardner)</h2><div id="rnKC"></div></section>

<section class="card c12"><h2>7-day forecast</h2>
<div style="margin-bottom:12px"><span id="fcBtns"></span> <button class="btn" id="fcShare" title="Share a picture of this forecast">📤 Share</button> <span class="muted" id="fcMeta" style="margin-left:8px"></span></div>
<div id="fcDays" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px"></div>
<div id="fcDetail" class="stat" style="margin-top:12px;display:none;font-size:15px;line-height:1.5"></div>
<h2 style="margin-top:22px">Hour by hour: <span id="hrTitle" style="color:var(--text)"></span></h2>
<div id="hrStrip" style="display:flex;gap:4px;overflow-x:auto;padding-bottom:8px"></div>
<div class="chart" style="height:320px;margin-top:8px"><canvas id="hrChart"></canvas></div>
<div style="overflow-x:auto;margin-top:12px;max-height:520px;overflow-y:auto"><table id="hrTable"></table></div>
</section>

<section class="card c12"><h2>Timberwolf forecast: Olathe</h2><div id="twKC"></div></section>

<section class="card c12"><h2>How sure are we? (Olathe)</h2><div id="cfKC"><div class="muted">Checking how much the models agree…</div></div></section>

<section class="card c12"><h2>Best time to… (Olathe)</h2><div id="plKC"><div class="muted">Finding the best times this week…</div></div></section>

<section class="card c12"><h2>Garden &amp; lawn (Olathe)</h2><div id="gdKC"></div></section>

<section class="card c12"><h2>Sky tonight (Olathe)</h2><div id="skKC"></div></section>

<section class="card c12"><h2>Morning commute (Olathe &amp; Gardner)</h2><div id="scKC"><div class="muted">Checking morning-commute weather…</div></div></section>

<section class="card c12"><h2>Air quality, UV &amp; pollen (Olathe)</h2><div id="aqKC"></div></section>

<section class="card c12"><h2>Today vs. normal &amp; records (Kansas City)</h2><div id="clKC"></div></section>

<section class="card c12"><h2>Snow season (Kansas City)</h2><div id="snKC"></div></section>

<section class="card c12"><h2>Storm history (Olathe &amp; Gardner)</h2><div id="shKC"></div></section>

<section class="card c12"><h2>Model leaderboard (Olathe)</h2><div id="lbKC"></div></section>

<section class="card c12"><h2>Simulation: the next 24 hours, model by model</h2>
<div class="simbar"><span class="muted">Model</span> <span id="simModels"></span></div>
<div class="simbar"><span class="muted">Map</span> <span id="simLayers"></span></div>
<div class="simbar"><button class="btn" id="simPlay" style="min-width:84px">▶ Play</button>
  <input type="range" id="simSlider" min="0" max="0" value="0">
  <select id="simSpeed"><option value="900">Slow</option><option value="500" selected>Normal</option><option value="250">Fast</option></select></div>
<div class="simwrap">
  <div id="simMap"></div>
  <div class="simside">
    <div id="simTime" style="font-size:20px;font-weight:700"></div>
    <div id="simLegend" class="legend"></div>
    <div class="simread" id="simRead"></div>
    <div class="muted" id="simNote" style="font-size:12px"></div>
  </div>
</div>
</section>

<section class="card c12"><h2>Sky view: the next 48 hours over Gardner &amp; Olathe</h2><div id="sky2d"></div></section>

<section class="card c12"><h2>Forecast vs. reality: the last 24 hours</h2><div id="skyReplay"></div></section>

<section class="card c12"><h2>HRRR analysis at Olathe (last balloon time: <span id="sfcTime"></span>)</h2><div class="stats" id="stats"></div></section>

<section class="card c7"><h2>Skew-T</h2>
<select id="pick"></select> <select id="view"><option value="">HRRR detail</option><option value="models_">All models (24 h forecast)</option></select>
<img class="skewt" id="skewt" alt="Skew-T chart">
</section>

<section class="card c5"><h2>How close was HRRR? (HRRR Topeka − balloon)</h2>
<div class="muted" style="margin-bottom:8px">Positive = HRRR too warm / too moist / too high. Averages over all saved soundings.</div>
<table id="bias"></table>
<div class="chart" style="margin-top:16px"><canvas id="errChart"></canvas></div>
</section>

<section class="card c12"><h2>HRRR accuracy by lead time (Topeka, vs. balloon)</h2>
<div class="muted" style="margin-bottom:8px">Average size of the miss (|HRRR − balloon|) for forecasts made this many hours before launch. 0 h = analysis. Lower is better.</div>
<div style="display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.3fr);gap:20px">
<div style="overflow-x:auto"><table id="lead"></table></div>
<div class="chart"><canvas id="leadChart"></canvas></div></div>
</section>

<section class="card c12"><h2>HRRR surface forecasts vs. airport observations (KOJC Olathe, KIXD New Century)</h2>
<div class="muted" style="margin-bottom:8px">Average miss by lead time. Gust is compared with the reported gust, or the steady wind when no gust was reported. Precip type = how often HRRR's type matched the airport's. QPF = forecast precip from run start vs. what the airport measured.</div>
<div style="overflow-x:auto"><table id="sfcLead"></table></div>
<div style="display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:20px;margin-top:16px">
<div class="chart"><canvas id="sfcLeadChart"></canvas></div>
<div><div class="muted" style="margin-bottom:6px">Latest check (HRRR analysis vs. airport report)</div><div style="overflow-x:auto"><table id="sfcLatest"></table></div></div>
</div></section>

<section class="card c12"><h2>48-hour outlook for Olathe</h2>
<div class="muted" style="margin-bottom:8px">From the newest model runs, every 6 hours. Snow = 6-hour QPF × snow fraction (from the model's precip type, or the sounding's when the model shows none) × ratio (10:1 or Kuchera). Times are Central.</div>
<div class="muted" style="margin-bottom:8px">Model: <select id="olModel"></select> <span id="olRun"></span></div>
<div class="stats" id="olTotals" style="margin-bottom:14px"></div>
<div class="chart" style="height:300px"><canvas id="olChart"></canvas></div>
<div style="overflow-x:auto;margin-top:14px"><table id="olTable"></table></div>
</section>

<section class="card c12"><h2>Model scoreboard (average miss; lower is better)</h2>
<div class="muted" style="margin-bottom:8px">Upper air: each model at Topeka vs. the balloon. Surface: each model at KOJC/KIXD vs. the airport reports. Best model in each column is highlighted.</div>
<div class="muted" style="margin-bottom:8px">Lead time: <select id="sbLead"></select></div>
<div style="overflow-x:auto"><table id="board"></table></div>
<div style="display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:20px;margin-top:16px">
<div class="chart"><canvas id="sb850"></canvas></div><div class="chart"><canvas id="sbT2"></canvas></div></div>
</section>

<section class="card c12"><h2>Severe-weather parameters (Topeka)</h2>
<div class="muted" style="margin-bottom:8px">Balloon vs. HRRR analysis and HRRR forecasts. Fixed-layer STP/SCP. Shading: yellow = worth watching, red = significant (rough SPC-style rules of thumb).</div>
<div class="muted" style="margin-bottom:8px">Show: <select id="svSrc"><option value="observed">Balloon</option></select></div>
<div style="overflow-x:auto"><table id="severe"></table></div>
</section>

<section class="card c12"><h2>Winter-weather diagnosis (Topeka sounding vs. what fell at KOJC)</h2>
<div class="muted" style="margin-bottom:8px">Sounding precip type = Bourgouin energy method on the wet-bulb profile; it's the type the profile supports <i>if</i> precipitation falls. KOJC column = the Olathe airport's weather at that time. Kuchera ratio = snow-to-liquid ratio (10 = 10:1).</div>
<div class="muted" style="margin-bottom:8px">Show: <select id="wxSrc"><option value="observed">Balloon</option></select></div>
<div style="overflow-x:auto"><table id="winter"></table></div>
</section>

<section class="card c6"><h2>850 & 500 mb temperature</h2><div class="chart"><canvas id="upperChart"></canvas></div></section>
<section class="card c6"><h2>Olathe surface (HRRR)</h2><div class="chart"><canvas id="sfcChart"></canvas></div></section>

<section class="card c12"><h2>All soundings</h2><div style="overflow-x:auto"><table id="all"></table></div></section>
</main>
<script>
const SUMMARY = __SUMMARY__;
const SURFACE = __SURFACE__;
const STAMPS = __STAMPS__;
const MODELS = __MODELS__;
const OBSWX = __OBSWX__;
const OUTLOOK = __OUTLOOK__;
const NWS = __NWS__;
const NOWOBS = __NOWOBS__;
const ALERTS = __ALERTS__;
const SIM = __SIM__;
const SIMLEG = __SIMLEG__;
const SURFVER = __SURFVER__;
const TWREC = __TWREC__;

// ---- temperature units (balloon / upper-air numbers are stored in °C)
const UNIT = (() => { try { return localStorage.getItem('tw_units') || 'C'; } catch (e) { return 'C'; } })();
const isF = UNIT === 'F', UT = isF ? '°F' : '°C', UL = isF ? '°F/kft' : '°C/km';
const num = v => v !== null && v !== undefined && !Number.isNaN(v) && typeof v === 'number';
const cT = v => num(v) && isF ? v * 1.8 + 32 : v;          // temperature
const cL = v => num(v) && isF ? v * 1.8 / 3.281 : v;       // lapse rate: °C per km -> °F per 1000 ft
if (isF) SUMMARY.forEach(r => { for (const k in r) { if (/_c$/.test(k)) r[k] = cT(r[k]); else if (/^lr_/.test(k)) r[k] = cL(r[k]); } });
document.querySelectorAll('[data-units] button').forEach(b => {
  b.classList.toggle('on', b.dataset.u === UNIT);
  b.onclick = () => { if (b.dataset.u === UNIT) return;
    try { localStorage.setItem('tw_units', b.dataset.u); sessionStorage.setItem('tw_scroll', String(window.scrollY)); } catch (e) { }
    location.reload(); };
});
(() => { let y = null; try { y = sessionStorage.getItem('tw_scroll'); sessionStorage.removeItem('tw_scroll'); } catch (e) { }
  if (y === null) return; const go = () => window.scrollTo(0, +y); setTimeout(go, 60); window.addEventListener('load', go); setTimeout(go, 1500); })();

// ---- menu: jump to any section on the page
(() => {
  const open = () => { build(); document.body.classList.add('menuOpen'); }, close = () => document.body.classList.remove('menuOpen');
  const build = () => {
    const hs = [...document.querySelectorAll('main section > h2:first-child')].filter(h => h.offsetParent !== null);
    const items = [['Locations', document.getElementById('locBar')]].concat(hs.map(h => {
      let t = h.textContent.replace(/\s+/g, ' ').trim(); t = t.split(' (')[0]; if (t.includes(':') && t.indexOf(':') > 4) t = t.split(':')[0];
      return [t, h.parentElement]; }));
    const list = document.getElementById('menuList'); list.innerHTML = '';
    const st = document.createElement('a'); st.href = '#'; st.className = 'mset'; st.textContent = '⚙️ Settings (alerts, units)';
    st.onclick = e => { e.preventDefault(); close(); setTimeout(() => window.twSettings.open(), 60); }; list.appendChild(st);
    items.forEach(([t, el]) => { const a = document.createElement('a'); a.href = '#'; a.textContent = t;
      a.onclick = e => { e.preventDefault(); close(); setTimeout(() => el.scrollIntoView({behavior: 'smooth', block: 'start'}), 60); }; list.appendChild(a); });
    const top = document.createElement('a'); top.href = '#'; top.textContent = '↑ Back to top';
    top.onclick = e => { e.preventDefault(); close(); window.scrollTo({top: 0, behavior: 'smooth'}); }; list.appendChild(top);
  };
  document.getElementById('menuBtn').onclick = open; document.getElementById('menuX').onclick = close; document.getElementById('menuBack').onclick = close;
  document.addEventListener('keydown', e => { if (e.key === 'Escape') { close(); window.twSettings.close(); } });
})();
// Settings panel (gear button, the menu, and the "Phone alerts" card on each location open it)
window.twSettings = (() => {
  const b = document.body, close = () => b.classList.remove('setOpen');
  const open = section => { b.classList.remove('menuOpen'); b.classList.add('setOpen');
    const el = section && document.getElementById(section === 'alerts' ? 'setAlerts' : section); const box = document.getElementById('settings');
    setTimeout(() => { box.scrollTop = el ? el.offsetTop - 50 : 0; }, 30); };
  document.getElementById('setBtn').onclick = () => open(); document.getElementById('setX').onclick = close; document.getElementById('setBack').onclick = close;
  // Display: theme, text size, language (labels in the language you're reading)
  const es = window.TW_LANG === 'es', L = es ? {theme: 'Tema', dark: '🌙 Oscuro', light: '☀️ Claro', auto: '🔄 Automático', autoNote: 'Automático sigue la configuración de tu teléfono.',
      text: 'Tamaño del texto', n: 'Normal', l: 'Grande', xl: 'Muy grande', lang: 'Idioma', beta: 'Español (beta): las secciones principales están traducidas; las secciones técnicas y las alertas del teléfono siguen en inglés por ahora.'}
    : {theme: 'Theme', dark: '🌙 Dark', light: '☀️ Light', auto: '🔄 Automatic', autoNote: 'Automatic follows your phone\'s light/dark setting.', text: 'Text size', n: 'Normal', l: 'Large', xl: 'Extra large', lang: 'Language',
      beta: 'Español (beta): main sections are translated; technical sections and phone alerts stay in English for now.'};
  const get = k => { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return null; } }, put = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { } };
  const seg = (key, cur, opts) => `<div class="seg" data-k="${key}">${opts.map(([v, t]) => `<button data-v="${v}" class="${v === cur ? 'on' : ''}">${t}</button>`).join('')}</div>`;
  const ds = document.getElementById('dispSet');
  ds.innerHTML = `<div style="margin-bottom:4px;font-weight:600">${L.theme}</div>${seg('tw_theme', get('tw_theme') || 'dark', [['dark', L.dark], ['light', L.light], ['auto', L.auto]])}
    <div class="muted" style="font-size:12px;margin:4px 0 12px">${L.autoNote}</div>
    <div style="margin-bottom:4px;font-weight:600">${L.text}</div>${seg('tw_text', get('tw_text') || 'n', [['n', `<span style="font-size:13px">A</span> ${L.n}`], ['l', `<span style="font-size:16px">A</span> ${L.l}`], ['xl', `<span style="font-size:19px">A</span> ${L.xl}`]])}
    <div style="margin:12px 0 4px;font-weight:600">${L.lang}</div>${seg('tw_lang', get('tw_lang') || 'en', [['en', '🇺🇸 English'], ['es', '🇲🇽 Español']])}
    <div class="muted" style="font-size:12px;margin-top:4px">${L.beta}</div>`;
  ds.querySelectorAll('.seg').forEach(g => g.querySelectorAll('button').forEach(b => b.onclick = () => { const k = g.dataset.k, v = b.dataset.v; put(k, v);
    g.querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b));
    if (k === 'tw_text') { const h = document.documentElement; h.classList.remove('text-l', 'text-xl'); if (v !== 'n') h.classList.add('text-' + v); window.dispatchEvent(new Event('resize')); }
    else { try { sessionStorage.setItem('tw_scroll', '0'); sessionStorage.setItem('tw_reopen_settings', '1'); } catch (e) { } location.reload(); } }));   // theme/language redraw the whole page
  try { if (sessionStorage.getItem('tw_reopen_settings')) { sessionStorage.removeItem('tw_reopen_settings'); setTimeout(() => open('dispSet'), 400); } } catch (e) { }
  return {open, close};
})();
if (window.TW_LANG === 'es') Chart.register({id: 'twEs', beforeInit(c) { const t = window.TW_ES.T, o = c.options.plugins || {};   // chart titles, legends and day labels in Spanish
  if (o.title && o.title.text) o.title.text = Array.isArray(o.title.text) ? o.title.text.map(t) : t(String(o.title.text));
  (c.data.datasets || []).forEach(d => { if (typeof d.label === 'string') d.label = t(d.label); });
  if (Array.isArray(c.data.labels)) c.data.labels = c.data.labels.map(l => typeof l === 'string' ? t(l) : l); }});
Chart.defaults.color = window.TW_THEME === 'light' ? '#566779' : '#8ea0b4'; Chart.defaults.borderColor = window.TW_THEME === 'light' ? '#dfe4ea' : '#263445';
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const f = (v, d=0) => (v === null || v === undefined || Number.isNaN(v)) ? '–' : Number(v).toFixed(d);

// ---- latest surface
const isH = r => (r.model ?? 'HRRR') === 'HRRR';
const SFC_H = SURFACE.filter(r => isH(r) && Number(r.fxx) === 0);
const s = SFC_H[SFC_H.length - 1];
if (s) {
  document.getElementById('sfcTime').textContent = s.label;
  const ptype = [['ptype_rain','Rain'],['ptype_snow','Snow'],['ptype_freezing_rain','Frz rain'],['ptype_sleet','Sleet']]
      .filter(([k]) => s[k] >= 1).map(([,n]) => n).join(', ') || 'None';
  const items = [
    [f(s.temp_2m_f) + '°F','Temperature'],[f(s.dewpoint_2m_f) + '°F','Dew point'],[f(s.rh_2m_pct) + '%','Humidity'],
    [f(s.feels_like_f) + '°F','Feels like'],[f(s.wind_dir_10m_deg) + '° @ ' + f(s.wind_speed_10m_mph),'Wind (mph)'],
    [f(s.wind_gust_mph),'Gusts (mph)'],[f(s.mslp_hpa,1),'MSLP (mb)'],[ptype,'Precip type'],
    [f(s.cloud_total_pct) + '%','Cloud cover'],[f(s.precipitable_water_in,2) + '"','Precip. water'],
    [f(s.sbcape_jkg),'SBCAPE (J/kg)'],[f(s.visibility_mi,1) + ' mi','Visibility']];
  document.getElementById('stats').innerHTML = items.map(([v,l]) => `<div class="stat"><div class="v">${v}</div><div class="l">${l}</div></div>`).join('');
}

// ---- plain-language: right now + 7-day forecast
const icon = (txt, day=true) => { const t = (txt || '').toLowerCase();
  if (t.includes('thunder')) return '⛈️'; if (t.includes('freezing') || t.includes('sleet') || t.includes('ice')) return '🧊';
  if (t.includes('snow') || t.includes('flurr')) return '🌨️'; if (t.includes('rain') || t.includes('shower') || t.includes('drizzle')) return '🌧️';
  if (t.includes('fog') || t.includes('haze') || t.includes('mist')) return '🌫️';
  if (t.includes('partly') || t.includes('mostly sunny') || t.includes('mostly clear')) return day ? '⛅' : '☁️';
  if (t.includes('cloudy') || t.includes('overcast')) return '☁️';
  if (t.includes('wind') || t.includes('breezy') || t.includes('blustery')) return '💨';
  if (t.includes('sunny') || t.includes('clear') || t.includes('fair')) return day ? '☀️' : '🌙';
  return day ? '🌤️' : '🌙'; };
const ago = iso => { if (!iso) return ''; const m = Math.round((Date.now() - new Date(iso)) / 60000);
  return m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m/60)} h ago` : `${Math.round(m/1440)} d ago`; };
const compass = d => d == null ? '' : ['N','NNE','NE','ENE','E','ESE','SE','SSE','S','SSW','SW','WSW','W','WNW','NW','NNW'][Math.round(d / 22.5) % 16];
// ---- alerts banner
// alert text from the collector is in °C: convert it when °F is chosen (misses are differences, the balloon reading is a temperature)
const alertUnits = t => !isF || !t ? t : t
  .replace(/by ≥ (-?[\d.]+) °C/g, (_, x) => `by ≥ ${+(x * 1.8).toFixed(1)} °F`)
  .replace(/Balloon (-?[\d.]+) °C/g, (_, x) => `Balloon ${(x * 1.8 + 32).toFixed(1)} °F`)
  .replace(/Worst: (.*?) °C/g, (_, l) => 'Worst: ' + l.replace(/( h )(-?\d+\.\d+)/g, (m, h, x) => h + (x * 1.8).toFixed(1)) + ' °F');
(() => { const al = (ALERTS.alerts || []).map(a => ({...a, title: alertUnits(a.title), message: alertUnits(a.message)})); if (!al.length) return;
  const st = window.TW_THEME === 'light' ? {warning:['#fff0f0','#c92a2a','⚠️'], watch:['#fff4e6','#d9480f','🔶'], advisory:['#fff9db','#9c7a00','🟡'], info:['#e7f5ff','#1864ab','ℹ️']}
    : {warning:['#5c1f24','#ff6b6b','⚠️'], watch:['#4a3a12','#ffb347','🔶'], advisory:['#3b3a14','#ffd43b','🟡'], info:['#1d3349','#74c0fc','ℹ️']};
  const box = document.getElementById('alertBox'); box.style.display = 'block';
  box.innerHTML = al.map(a => { const [bg, fg, ic] = st[a.level] || st.info;
    return `<div style="background:${bg};border:1px solid ${fg};border-radius:12px;padding:12px 16px;margin-bottom:10px">
      <div style="font-weight:700;color:${fg};font-size:16px">${ic} ${a.title}</div>
      <div style="margin-top:4px">${a.message}</div>
      <div class="muted" style="font-size:12px;margin-top:4px">${a.source}${a.until ? ' · until ' + new Date(a.until).toLocaleString('en-US', {timeZone:'America/Chicago', weekday:'short', hour:'numeric', minute:'2-digit'}) : ''}</div></div>`; }).join('') +
    `<div class="muted" style="font-size:12px">Alerts checked ${ago(ALERTS.checked)}</div>`; })();

(() => {
  const el = document.getElementById('nowCards');
  const places = ['Olathe', 'Gardner'].filter(n => NOWOBS[n]);
  if (!places.length) { el.innerHTML = '<div class="muted">No airport observation yet (needs internet when the dashboard is built).</div>'; return; }
  el.innerHTML = places.map(n => { const o = NOWOBS[n]; const hr = new Date(o.time).getHours(); const isDay = hr >= 7 && hr < 18;
    const wind = o.wind_mph == null ? '–' : o.wind_mph === 0 ? 'Calm' : `${compass(o.wind_dir)} ${o.wind_mph} mph` + (o.gust_mph ? `, gusts ${o.gust_mph}` : '');
    return `<div class="now"><div class="ic">${icon(o.text, isDay)}</div><div>
      <div style="font-size:15px;color:var(--muted)">${n} <span style="font-size:12px">(${o.station})</span></div>
      <div class="big">${o.temp_f ?? '–'}°</div>
      <div style="font-size:16px;margin-top:4px">${o.text || ''}${o.feels_f != null ? ` · feels like ${o.feels_f}°` : ''}</div>
      <div class="muted" style="font-size:13px;margin-top:6px">Wind ${wind} · Dew pt ${o.dewpoint_f ?? '–'}° · Humidity ${o.rh ?? '–'}% · Visibility ${o.vis_mi ?? '–'} mi · ${o.pressure_inhg ?? '–'} in</div>
      <div class="muted" style="font-size:12px;margin-top:4px">${o.station_name}, observed ${ago(o.time)}</div></div></div>`; }).join('');
})();
(() => {
  const places = ['Olathe', 'Gardner'].filter(n => NWS[n] && NWS[n].periods && NWS[n].periods.length);
  const btns = document.getElementById('fcBtns');
  if (!places.length) { document.getElementById('fcMeta').textContent = 'No forecast yet (needs internet when the dashboard is built).'; return; }
  const dateKey = iso => new Date(iso).toLocaleDateString('en-CA', {timeZone:'America/Chicago'});
  // what the models say, per Central date, from the 48 h outlook (Olathe)
  const modelLine = key => { const parts = [];
    Object.entries(OUTLOOK).forEach(([mn, o]) => { const rs = o.rows.filter(r => dateKey(r.valid_utc) === key); if (rs.length < 2) return;
      const temps = rs.map(r => r.temp_f).filter(v => v != null); const q = rs.reduce((a, r) => a + (r.qpf_step_in || 0), 0);
      const sn = rs.reduce((a, r) => a + (r.snowk_step_in || 0), 0);
      parts.push(`<b style="color:${MODELS[mn]}">${mn}</b> ${Math.round(Math.max(...temps))}°/${Math.round(Math.min(...temps))}°` +
        (q >= 0.01 ? `, ${q.toFixed(2)}" precip` : ', dry') + (sn >= 0.1 ? `, ${sn.toFixed(1)}" snow` : '')); });
    return parts.length ? `<div style="font-size:11px;margin-top:8px;text-align:left;line-height:1.5">${parts.join('<br>')}</div>` : ''; };
  const shareBtn = document.getElementById('fcShare');
  const render = name => {
    if (shareBtn) shareBtn.onclick = () => shareCard({place: name, periods: NWS[name].periods, tz: 'America/Chicago'});
    btns.querySelectorAll('.btn').forEach(b => b.classList.toggle('on', b.dataset.n === name));
    const fc = NWS[name]; const ps = fc.periods;
    document.getElementById('fcMeta').textContent = `National Weather Service (${fc.office || 'EAX'}) · updated ${ago(fc.updated)}` +
      (Object.keys(OUTLOOK).length ? ' · colored lines = your model outlook (6-hourly points at Olathe)' : '');
    const days = []; let cur = null;
    ps.forEach(p => { const k = dateKey(p.start);
      if (!cur || cur.key !== k) { cur = {key: k, name: p.is_day ? p.name : (days.length ? p.name : 'Tonight'), day: null, night: null}; days.push(cur); }
      if (p.is_day) cur.day = p; else cur.night = p; });
    // a night period belongs with the day before it for display: shift lows onto the right card
    const cards = days.map((d, i) => { const main = d.day || d.night; const lo = d.night;
      const pop = Math.max(d.day?.pop ?? 0, d.night?.pop ?? 0);
      return {key: d.key, title: d.day ? (i === 0 && d.day.name !== 'Today' ? d.day.name : d.day.name.replace('This Afternoon', 'Today')) : 'Tonight',
        ic: icon(main.short, !!d.day), short: main.short, hi: d.day?.temp_f, lo: lo?.temp_f, pop, wind: main.wind,
        detail: [d.day, d.night].filter(Boolean).map(p => `<b>${p.name}:</b> ${p.detail}`).join('<br><br>')}; });
    const el = document.getElementById('fcDays');
    const dlabel = (k, withDay) => new Date(k + 'T12:00:00').toLocaleDateString('en-US', withDay ? {weekday: 'short', month: 'short', day: 'numeric'} : {month: 'short', day: 'numeric'});
    el.innerHTML = cards.map((c, i) => `<div class="day" data-i="${i}"><div style="font-weight:700">${c.title}</div>
      <div class="muted" style="font-size:12px;margin-top:1px">${dlabel(c.key, /today|tonight|night|afternoon/i.test(c.title))}</div>
      <div class="ic">${c.ic}</div><div class="sm">${c.short}</div>
      <div><span class="hi">${c.hi != null ? c.hi + '°' : ''}</span> <span class="lo">${c.lo != null ? c.lo + '°' : ''}</span></div>
      <div class="pop">${c.pop ? '💧 ' + c.pop + '%' : '&nbsp;'}</div><div class="muted" style="font-size:12px">${c.wind}</div>
      ${i < 3 ? modelLine(c.key) : ''}</div>`).join('');
    const det = document.getElementById('fcDetail');
    el.querySelectorAll('.day').forEach(d => d.onclick = () => { el.querySelectorAll('.day').forEach(x => x.classList.remove('on'));
      d.classList.add('on'); det.style.display = 'block'; det.innerHTML = cards[d.dataset.i].detail;
      renderHourly(name, cards[d.dataset.i], Number(d.dataset.i) === 0); });
    det.style.display = 'none';
    el.querySelector('.day')?.classList.add('on');
    if (cards.length) renderHourly(name, cards[0], true);
  };
  let hrChart;
  const renderHourly = (name, card, first) => {
    const all = (NWS[name].hourly || []);
    const now = Date.now();
    const rows = first ? all.filter(r => new Date(r.time) >= now - 3600e3).slice(0, 24) : all.filter(r => dateKey(r.time) === card.key);
    const hl = iso => new Date(iso).toLocaleString('en-US', {timeZone:'America/Chicago', hour:'numeric'});
    document.getElementById('hrTitle').textContent = `${name}, ${first ? 'next 24 hours' : card.title + ' ' + new Date(card.key + 'T12:00:00').toLocaleDateString('en-US', {month: 'short', day: 'numeric'})}`;
    if (!rows.length) { document.getElementById('hrStrip').innerHTML = '<span class="muted">No hourly data for this day.</span>';
      document.getElementById('hrTable').innerHTML = ''; if (hrChart) hrChart.destroy(); return; }
    document.getElementById('hrStrip').innerHTML = rows.map((r, i) => `<div class="hr"><div class="t">${i === 0 && first ? 'Now' : hl(r.time)}</div>
      <div class="i">${icon(r.short, r.is_day)}</div><div class="v">${r.temp_f}°</div><div class="p">${r.pop ? '💧' + r.pop + '%' : ''}</div></div>`).join('');
    // model temps from the outlook, placed at the nearest hour
    const modelSets = Object.entries(OUTLOOK).map(([mn, o]) => ({label: `${mn} temp (6-hourly)`, type: 'line', showLine: false,
      pointRadius: 5, pointStyle: 'rectRot', borderColor: MODELS[mn], backgroundColor: MODELS[mn], yAxisID: 'y',
      data: rows.map(r => { const m = o.rows.find(x => Math.abs(new Date(x.valid_utc) - new Date(r.time)) < 1800e3); return m ? m.temp_f : null; })}))
      .filter(d => d.data.some(v => v !== null));
    if (hrChart) hrChart.destroy();
    hrChart = new Chart(document.getElementById('hrChart'), {data: {labels: rows.map(r => hl(r.time)), datasets: [
      {type:'line', label:'Temp (°F)', data: rows.map(r => r.temp_f), borderColor: css('--obs'), backgroundColor: css('--obs'), tension:.35, yAxisID:'y', pointRadius:2},
      {type:'line', label:'Feels like (°F)', data: rows.map(r => r.feels_f), borderColor:'#74c0fc', borderDash:[5,4], tension:.35, yAxisID:'y', pointRadius:0},
      {type:'line', label:'Dew point (°F)', data: rows.map(r => r.dewpoint_f), borderColor: css('--good'), tension:.35, yAxisID:'y', pointRadius:0},
      ...modelSets,
      {type:'bar', label:'Precip chance (%)', data: rows.map(r => r.pop ?? 0), backgroundColor:'rgba(116,192,252,.45)', yAxisID:'y2', barPercentage:.9},
      {type:'line', label:'Cloud cover (%)', data: rows.map(r => r.sky), borderColor:'rgba(173,181,189,.6)', backgroundColor:'rgba(173,181,189,.12)', fill:true, tension:.35, yAxisID:'y2', pointRadius:0}]},
      options: {maintainAspectRatio:false, interaction:{mode:'index', intersect:false}, plugins:{legend:{position:'bottom'}},
        scales: {y:{title:{display:true,text:'°F'}}, y2:{position:'right', min:0, max:100, grid:{display:false}, title:{display:true,text:'%'}}}}});
    const amt = r => { const parts = [];
      if (r.snow_in >= 0.05) parts.push(`${r.snow_in.toFixed(1)}" snow`); if (r.ice_in >= 0.01) parts.push(`${r.ice_in.toFixed(2)}" ice`);
      if (!parts.length) parts.push(`${(r.qpf_in ?? 0).toFixed(2)}"`); return parts.join(', '); };
    document.getElementById('hrTable').innerHTML = '<tr><th>Time</th><th>Conditions</th><th>Temp</th><th>Feels like</th><th>Precip</th><th>Amount</th><th>Cloud cover</th><th>Dew point</th><th>Humidity</th><th>Wind</th><th>Gusts</th></tr>' +
      rows.map(r => `<tr><td>${new Date(r.time).toLocaleString('en-US', {timeZone:'America/Chicago', weekday:'short', hour:'numeric', minute:'2-digit'})}</td>
        <td style="text-align:left">${icon(r.short, r.is_day)} ${r.short}</td><td>${r.temp_f}°F</td><td>${r.feels_f ?? '–'}°F</td>
        <td style="color:#74c0fc">${r.pop ?? 0}%</td><td style="color:#74c0fc">${amt(r)}</td><td>${r.sky ?? '–'}%</td><td>${r.dewpoint_f ?? '–'}°F</td>
        <td>${r.rh != null ? Math.round(r.rh) + '%' : '–'}</td><td>${r.wind_mph ?? '–'} mph ${compass(r.wind_dir)}</td><td>${r.gust_mph ? r.gust_mph + ' mph' : '–'}</td></tr>`).join('');
  };
  btns.innerHTML = places.map(n => `<button class="btn" data-n="${n}">${n}</button>`).join('');
  btns.querySelectorAll('.btn').forEach(b => b.onclick = () => render(b.dataset.n));
  render(places[0]);
})();

// ---- simulation window
(() => {
  const ms = Object.keys(SIM.models || {});
  if (!ms.length || typeof L === 'undefined') { document.getElementById('simTime').textContent = 'No simulation yet. Run: python simulate.py'; return; }
  const [s, w, n, e] = SIM.bounds, bounds = [[s, w], [n, e]];
  // Show a view a bit smaller than the data, so the frames' straight edges stay just out of sight
  const dLat = (n - s) * 0.07, dLon = (e - w) * 0.07;
  const view = [[s + dLat, w + dLon], [n - dLat, e - dLon]];
  const my = lat => Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360));
  const ratio = (my(view[1][0]) - my(view[0][0])) / ((view[1][1] - view[0][1]) * Math.PI / 180);
  const mapEl = document.getElementById('simMap'); mapEl.style.aspectRatio = `1 / ${ratio.toFixed(4)}`;
  const map = L.map('simMap', {zoomSnap: 0, zoomDelta: 0.5, maxBounds: view, maxBoundsViscosity: 1.0,
    attributionControl: true});
  const fit = () => { map.setMinZoom(0); map.fitBounds(view, {padding: [0, 0], animate: false}); map.setMinZoom(map.getZoom()); };
  fit(); map.setMaxZoom(11);
  const esri = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/';
  L.tileLayer(TWMAP.base, {maxZoom: 16,
    attribution: 'Map: Esri, HERE, Garmin, &copy; OpenStreetMap contributors'}).addTo(map);
  map.createPane('labels'); map.getPane('labels').style.zIndex = 650; map.getPane('labels').style.pointerEvents = 'none';
  L.tileLayer(TWMAP.ref, {pane: 'labels', maxZoom: 16}).addTo(map);
  new ResizeObserver(() => { map.invalidateSize(); if (map.getZoom() <= map.getMinZoom() + 0.01) fit(); }).observe(mapEl);
  const pin = (ll, name, dir) => L.circleMarker(ll, {radius: 5, color: '#fff', weight: 2, fillColor: '#ffb347', fillOpacity: 1, pane: 'labels'})
    .bindTooltip(name, {permanent: true, direction: dir, className: 'simlbl', offset: dir === 'left' ? [-6, 0] : [6, 0]}).addTo(map);
  const pins = [pin([38.8814, -94.8191], 'Olathe', 'right'), pin([38.8108, -94.9272], 'Gardner', 'left')];
  // the base map names towns itself once zoomed in, so hide our tags then (keep the dots)
  const tags = () => pins.forEach(p => map.getZoom() >= map.getMinZoom() + 0.6 ? p.closeTooltip() : p.openTooltip());
  map.on('zoomend', tags);
  const overlay = L.imageOverlay('', bounds, {opacity: 1, interactive: false}).addTo(map);
  const names = {radar: 'Simulated radar', ptype: 'Precip type', temp: 'Temperature', wind: 'Wind & gusts'};
  let model = ms.includes('HRRR') ? 'HRRR' : ms[0], layer = 'radar', i = 0, timer = null;
  const v = encodeURIComponent(SIM.built || '');
  const url = (m, ly, f) => `sim/${m}/${ly}_f${String(f.fxx).padStart(2, '0')}.png?v=${v}`;
  const fr = () => SIM.models[model].frames;
  const preload = () => fr().forEach(f => { if (f.layers.includes(layer)) { const im = new Image(); im.src = url(model, layer, f); } });
  const lt = iso => new Date(iso).toLocaleString('en-US', {timeZone: 'America/Chicago', weekday: 'short', hour: 'numeric'});
  const legend = () => { const el = document.getElementById('simLegend');
    if (layer === 'radar') el.innerHTML = 'dBZ ' + SIMLEG.radar.map((c, k) => `<span class="sw" style="background:${c}"></span>${k % 2 ? '' : '<span>' + SIMLEG.radar_levels[k] + '</span>'}`).join('') + `<span>${SIMLEG.radar_levels[SIMLEG.radar_levels.length-1]}</span>`;
    else if (layer === 'ptype') el.innerHTML = Object.entries(SIMLEG.ptype).map(([k, cs]) => `<span style="margin:0 6px 0 10px">${k}</span>` + cs.map(c => `<span class="sw" style="background:${c}"></span>`).join('')).join('') + '<span style="margin-left:8px">(light → heavy)</span>';
    else if (layer === 'temp') el.innerHTML = '°F ' + SIMLEG.temp.map((c, k) => `<span class="sw" style="background:${c};opacity:.8"></span>${k % 4 ? '' : '<span>' + SIMLEG.temp_levels[k] + '</span>'}`).join('') + ' <span style="margin-left:8px">white line = 32 °F</span>';
    else el.innerHTML = 'Gusts (mph) ' + SIMLEG.wind.map((c, k) => `<span class="sw" style="background:${c}"></span><span>${SIMLEG.wind_levels[k]}</span>`).join('') + ' <span style="margin-left:8px">arrows = wind direction</span>'; };
  const spotCard = (name, o) => { if (!o) return '';
    const wind = o.wind ? `${compass(o.wind.dir)} ${o.wind.mph} mph` : '–';
    const radar = o.dbz == null ? '–' : o.dbz < 8 ? 'no precipitation' : `${o.dbz} dBZ${o.ptype && o.ptype !== 'none' ? ' · ' + o.ptype : ''}`;
    return `<div class="stat"><div class="l" style="margin-bottom:4px">${name} in this frame</div>
      <div style="font-size:15px"><b style="font-size:20px">${o.temp_f ?? '–'}°F</b> · ${radar}</div>
      <div class="muted" style="font-size:13px">Wind ${wind}${o.gust_mph ? `, gusts ${o.gust_mph} mph` : ''}</div></div>`; };
  const show = () => { const f = fr()[i], ly = f.layers.includes(layer) ? layer : f.layers[0];
    overlay.setUrl(url(model, ly, f));
    const m = SIM.models[model];
    document.getElementById('simTime').innerHTML = `${lt(f.valid)} <span class="muted" style="font-size:13px;font-weight:400">(+${f.fxx} h) · ${model} ${new Date(m.run).toISOString().slice(11, 13)}Z run · ${names[ly]}</span>`;
    document.getElementById('simSlider').value = i;
    document.getElementById('simRead').innerHTML = spotCard('Olathe', f.olathe) + spotCard('Gardner', f.gardner);
    document.getElementById('simNote').textContent = (model === 'ECMWF' && m.radar_estimated ? 'ECMWF radar is estimated from its precipitation rate (no simulated reflectivity in the free data). ' : '') +
      `Frames every ${m.step} h. Base map: Esri, HERE, Garmin, © OpenStreetMap contributors.`; };
  const setModel = mn => { model = mn; const fs = fr(), now = Date.now();
    i = fs.reduce((best, f, k) => Math.abs(new Date(f.valid) - now) < Math.abs(new Date(fs[best].valid) - now) ? k : best, 0);
    document.getElementById('simSlider').max = fs.length - 1;
    document.querySelectorAll('#simModels .btn').forEach(b => b.classList.toggle('on', b.dataset.m === mn));
    const avail = new Set(fs.flatMap(f => f.layers));
    document.querySelectorAll('#simLayers .btn').forEach(b => b.disabled = !avail.has(b.dataset.l));
    if (!avail.has(layer)) setLayer([...avail][0]); else { preload(); show(); } };
  const setLayer = ly => { layer = ly; document.querySelectorAll('#simLayers .btn').forEach(b => b.classList.toggle('on', b.dataset.l === ly)); legend(); preload(); show(); };
  document.getElementById('simModels').innerHTML = ms.map(m => `<button class="btn" data-m="${m}" style="border-color:${MODELS[m] || '#8ea0b4'}">${m}</button>`).join('');
  document.getElementById('simLayers').innerHTML = Object.entries(names).map(([k, n]) => `<button class="btn" data-l="${k}">${n}</button>`).join('');
  document.querySelectorAll('#simModels .btn').forEach(b => b.onclick = () => setModel(b.dataset.m));
  document.querySelectorAll('#simLayers .btn').forEach(b => b.onclick = () => setLayer(b.dataset.l));
  const slider = document.getElementById('simSlider'); slider.oninput = () => { i = Number(slider.value); show(); };
  const play = document.getElementById('simPlay'), speed = document.getElementById('simSpeed');
  const stop = () => { clearInterval(timer); timer = null; play.textContent = '▶ Play'; };
  const start = () => { stop(); play.textContent = '❚❚ Pause'; timer = setInterval(() => { i = (i + 1) % fr().length; show(); }, Number(speed.value)); };
  play.onclick = () => timer ? stop() : start(); speed.onchange = () => { if (timer) start(); };
  setLayer('radar'); setModel(model);
})();

// ---- user locations (saved on this device only) ----
(() => {
  const LS = (k, v) => { try { if (v === undefined) return JSON.parse(localStorage.getItem(k)); localStorage.setItem(k, JSON.stringify(v)); } catch (e) { return null; } };
  const MAX_PLACES = 12;
  const esc = v => String(v ?? '').replace(/[&<>"']/g, ch => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]));
  const cleanName = v => String(v ?? '').replace(/[^\p{L}\p{N} .,'’()\/-]/gu, '').replace(/\s+/g, ' ').trim().slice(0, 60) || 'Saved place';
  const inUS = (lat, lon) => isFinite(lat) && isFinite(lon) && lat >= 17 && lat <= 72 && lon >= -180 && lon <= -64;
  const validPlace = p => p && typeof p === 'object' && inUS(+p.lat, +p.lon);
  let places = (Array.isArray(LS('tw_places')) ? LS('tw_places') : []).filter(validPlace).slice(0, MAX_PLACES)
    .map(p => ({name: cleanName(p.name), lat: +p.lat, lon: +p.lon, id: `${(+p.lat).toFixed(3)},${(+p.lon).toFixed(3)}`, sub: cleanName(p.sub || '')}));
  let active = LS('tw_active') || 'kc'; if (typeof active !== 'string') active = 'kc';
  // save the list; if the device's storage is full, drop cached forecasts (they refill) and try again
  const savePlaces = () => { setTimeout(() => { try { window.twPushResync && window.twPushResync(); } catch (e) { } }, 100);   // phone alerts follow your saved cities
    try { localStorage.setItem('tw_places', JSON.stringify(places)); return true; } catch (e) { }
    try { Object.keys(localStorage).filter(k => /^tw_(cache|acc|snd\d*|sky)_/.test(k)).forEach(k => localStorage.removeItem(k));
      localStorage.setItem('tw_places', JSON.stringify(places)); return true; } catch (e) { return false; } };
  // ask the browser to keep this site's saved data (Safari otherwise clears it after ~7 days without a visit)
  const keepStorage = () => { try { navigator.storage && navigator.storage.persist && navigator.storage.persist(); } catch (e) { } };
  if (places.length) keepStorage();
  const $ = id => document.getElementById(id);
  const MODEL_TRY = {HRRR: ['ncep_hrrr_conus', 'gfs_hrrr'], GFS: ['ncep_gfs_global', 'gfs_global', 'ncep_gfs_seamless', 'gfs_seamless'],
                     ECMWF: ['ecmwf_ifs', 'ecmwf_ifs025']};
  const MCOL = {HRRR: '#ff9f1c', GFS: '#2ca02c', ECMWF: '#9467bd'};
  // fetch with a time limit, so a stalled server can't leave a section stuck on "loading" forever
  const reqLog = [];   // at most 200 weather-service requests per minute from this page; extra ones wait their turn
  const budget = async () => { for (;;) { const now = Date.now(); while (reqLog.length && now - reqLog[0] > 60e3) reqLog.shift();
    if (reqLog.length < 200) { reqLog.push(now); return; } await new Promise(z => setTimeout(z, 60e3 - (now - reqLog[0]) + 50)); } };
  const tfetch = async (url, opt = {}, ms = 20000) => { await budget(); const c = new AbortController(), t = setTimeout(() => c.abort(), ms);
    return fetch(url, {...opt, signal: c.signal}).finally(() => clearTimeout(t)); };
  const nws = async (url, ms = 20000) => { let err;
    for (let k = 0; k < 3; k++) { try { const r = await tfetch(url, {headers: {Accept: 'application/geo+json'}}, ms); if (r.ok) return r.json(); err = new Error(`NWS ${r.status}`); }
      catch (e) { err = e.name === 'AbortError' ? new Error('the weather service took too long to answer') : e; }
      await new Promise(z => setTimeout(z, 800 * (k + 1))); }
    throw err || new Error('NWS ' + url); };
  // NWS "feels like": wind chill when cold and breezy, heat index when hot, else the temperature
  const feelsLike = (t, v, rh) => { if (t == null) return null; v = v || 0;
    if (t <= 50 && v > 3) return Math.round(35.74 + 0.6215 * t - 35.75 * Math.pow(v, 0.16) + 0.4275 * t * Math.pow(v, 0.16));
    if (t >= 80 && rh != null) { let hi = 0.5 * (t + 61 + (t - 68) * 1.2 + rh * 0.094);
      if (hi >= 80) { hi = -42.379 + 2.04901523 * t + 10.14333127 * rh - 0.22475541 * t * rh - 6.83783e-3 * t * t - 5.481717e-2 * rh * rh
          + 1.22874e-3 * t * t * rh + 8.5282e-4 * t * rh * rh - 1.99e-6 * t * t * rh * rh;
        if (rh < 13 && t <= 112) hi -= (13 - rh) / 4 * Math.sqrt((17 - Math.abs(t - 95)) / 17); else if (rh > 85 && t <= 87) hi += (rh - 85) / 10 * (87 - t) / 5; }
      return Math.round(hi); }
    return Math.round(t); };
  const c2f = c => c == null ? null : Math.round(c * 9 / 5 + 32), kmh = k => k == null ? null : Math.round(k * 0.621371);
  const expand = (series, amount) => { const out = {}; ((series || {}).values || []).forEach(it => { const [st, dur] = it.validTime.split('/');
      const m = /P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?/.exec(dur); const h = Math.max(1, (+(m && m[1] || 0)) * 24 + (+(m && m[2] || 0)));
      const t0 = Date.parse(st); for (let k = 0; k < h; k++) out[new Date(t0 + k * 3600e3).toISOString().slice(0, 13)] = it.value == null ? null : (amount ? it.value / h : it.value); }); return out; };

  // ---------- fetch everything for one place ----------
  async function modelData(lat, lon) {
    const out = {}, known = LS('tw_model_ids') || {};
    for (const [mn, ids] of Object.entries(MODEL_TRY)) {
      for (const id of (known[mn] ? [known[mn]] : ids)) {
        const u = `https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}&models=${id}&timezone=auto&forecast_days=7` +
          '&temperature_unit=fahrenheit&precipitation_unit=inch&wind_speed_unit=mph&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,snowfall_sum' +
          '&hourly=temperature_2m,dew_point_2m,precipitation,snowfall,wind_speed_10m,cloud_cover';
        try { const r = await tfetch(u); if (!r.ok) continue; const j = await r.json(); if (!j.daily) continue;
          out[mn] = j; known[mn] = id; break; } catch (e) { /* try next name */ }
      }
    }
    LS('tw_model_ids', known); return out;
  }
  async function loadPlace(p, force) {
    try { return await loadPlace1(p, force); }
    catch (e) { const c = LS('tw_cache_' + p.id); if (c && c.d) return {...c.d, stale: c.t}; throw e; }   // offline: the last saved copy
  }
  async function loadPlace1(p, force) {
    const ck = 'tw_cache_' + p.id, c = LS(ck);
    if (!force && c && Date.now() - c.t < 15 * 60e3) return c.d;
    const pt = (await nws(`https://api.weather.gov/points/${(+p.lat).toFixed(4)},${(+p.lon).toFixed(4)}`)).properties;
    const tz = pt.timeZone || 'America/Chicago';
    const [fc, fh, grid, sts, al, models] = await Promise.all([nws(pt.forecast), nws(pt.forecastHourly), nws(pt.forecastGridData),
      nws(pt.observationStations), nws(`https://api.weather.gov/alerts/active?point=${(+p.lat).toFixed(4)},${(+p.lon).toFixed(4)}`).catch(() => ({features: []})),
      modelData(p.lat, p.lon).catch(() => ({}))]);
    // nearest airport with a current temperature
    let obs = null, station = null;
    for (const f of (sts.features || []).slice(0, 4)) {
      try { const o = (await nws(`https://api.weather.gov/stations/${f.properties.stationIdentifier}/observations/latest`)).properties;
        if (o.temperature && o.temperature.value != null) { obs = o; station = f.properties; break; } } catch (e) { }
    }
    const g = {}; ['temperature', 'dewpoint', 'relativeHumidity', 'apparentTemperature', 'skyCover', 'windDirection', 'windSpeed', 'windGust'].forEach(k => g[k] = expand(grid.properties[k]));
    const amt = {}; ['quantitativePrecipitation', 'snowfallAmount', 'iceAccumulation'].forEach(k => amt[k] = expand(grid.properties[k], true));
    const hourly = fh.properties.periods.map(h => { const key = new Date(h.startTime).toISOString().slice(0, 13);
      return {time: h.startTime, is_day: h.isDaytime, short: h.shortForecast, temp_f: h.temperature, feels_f: c2f(g.apparentTemperature[key]) ?? feelsLike(h.temperature, kmh(g.windSpeed[key]), g.relativeHumidity[key]),
        dewpoint_f: c2f(g.dewpoint[key]), rh: g.relativeHumidity[key], sky: g.skyCover[key], pop: (h.probabilityOfPrecipitation || {}).value ?? 0,
        wind_dir: g.windDirection[key], wind_mph: kmh(g.windSpeed[key]), gust_mph: kmh(g.windGust[key]),
        qpf_in: amt.quantitativePrecipitation[key] == null ? null : amt.quantitativePrecipitation[key] / 25.4,
        snow_in: amt.snowfallAmount[key] == null ? null : amt.snowfallAmount[key] / 25.4, ice_in: amt.iceAccumulation[key] == null ? null : amt.iceAccumulation[key] / 25.4}; });
    const v = k => obs && obs[k] && obs[k].value != null ? obs[k].value : null;
    const now = obs ? {time: obs.timestamp, text: obs.textDescription, temp_f: c2f(v('temperature')), dewpoint_f: c2f(v('dewpoint')),
      feels_f: c2f(v('windChill')) ?? c2f(v('heatIndex')) ?? feelsLike(c2f(v('temperature')), kmh(v('windSpeed')), v('relativeHumidity')), rh: v('relativeHumidity') == null ? null : Math.round(v('relativeHumidity')),
      wind_dir: v('windDirection'), wind_mph: kmh(v('windSpeed')), gust_mph: kmh(v('windGust')),
      vis_mi: v('visibility') == null ? null : Math.round(v('visibility') / 160.934) / 10,
      pressure_inhg: (v('barometricPressure') || v('seaLevelPressure')) == null ? null : Math.round((v('barometricPressure') || v('seaLevelPressure')) / 338.639) / 10,
      station: station.stationIdentifier, station_name: station.name} : null;
    const d = {tz, office: pt.cwa, rel: pt.relativeLocation && pt.relativeLocation.properties, updated: fc.properties.updateTime || fc.properties.generatedAt,
      periods: fc.properties.periods.map(q => ({name: q.name, start: q.startTime, is_day: q.isDaytime, temp_f: q.temperature, pop: (q.probabilityOfPrecipitation || {}).value,
        wind: `${q.windDirection || ''} ${q.windSpeed || ''}`.trim(), short: q.shortForecast, detail: q.detailedForecast})),
      hourly, now, alerts: (al.features || []).map(f => f.properties).map(a => ({event: a.event, headline: a.headline, ends: a.ends || a.expires, severity: a.severity})),
      models, fetched: Date.now()};
    LS(ck, {t: Date.now(), d}); return d;
  }

  // ---------- render ----------
  let hrChartU, mChart;
  function render(p, d) {
    const tz = d.tz, dk = iso => new Date(iso).toLocaleDateString('en-CA', {timeZone: tz});
    const hl = iso => new Date(iso).toLocaleString('en-US', {timeZone: tz, hour: 'numeric'});
    const sev = {Extreme: ['#5c1f24', '#ff6b6b'], Severe: ['#5c1f24', '#ff6b6b'], Moderate: ['#4a3a12', '#ffb347'], Minor: ['#3b3a14', '#ffd43b']};
    const alerts = d.alerts.map(a => { const [bg, fg] = sev[a.severity] || sev.Minor;
      return `<div style="background:${bg};border:1px solid ${fg};border-radius:10px;padding:10px 14px;margin-bottom:8px"><b style="color:${fg}">⚠️ ${a.event}</b><div style="margin-top:3px">${a.headline || ''}</div></div>`; }).join('');
    const o = d.now;
    const nowHtml = o ? (() => { const hr = +new Date(o.time).toLocaleString('en-US', {timeZone: tz, hour: 'numeric', hour12: false}); const isDay = hr >= 7 && hr < 18;
      const wind = o.wind_mph == null ? '–' : o.wind_mph === 0 ? 'Calm' : `${compass(o.wind_dir)} ${o.wind_mph} mph` + (o.gust_mph ? `, gusts ${o.gust_mph}` : '');
      return `<div class="now"><div class="ic">${icon(o.text, isDay)}</div><div><div style="font-size:15px;color:var(--muted)">${p.name} <span style="font-size:12px">(${o.station})</span></div>
        <div class="big">${o.temp_f ?? '–'}°</div><div style="font-size:16px;margin-top:4px">${o.text || ''}${o.feels_f != null ? ` · feels like ${o.feels_f}°` : ''}</div>
        <div class="muted" style="font-size:13px;margin-top:6px">Wind ${wind} · Dew pt ${o.dewpoint_f ?? '–'}° · Humidity ${o.rh ?? '–'}% · Visibility ${o.vis_mi ?? '–'} mi · ${o.pressure_inhg ?? '–'} in</div>
        <div class="muted" style="font-size:12px;margin-top:4px">${o.station_name}, observed ${ago(o.time)}</div></div></div>`; })()
      : '<div class="muted">No nearby airport report right now.</div>';
    // day cards
    const days = []; let cur = null;
    d.periods.forEach(q => { const k = dk(q.start); if (!cur || cur.key !== k) { cur = {key: k, day: null, night: null}; days.push(cur); } if (q.is_day) cur.day = q; else cur.night = q; });
    const cards = days.map(x => { const m = x.day || x.night; return {key: x.key, title: x.day ? x.day.name.replace('This Afternoon', 'Today') : 'Tonight', ic: icon(m.short, !!x.day), short: m.short,
      hi: x.day && x.day.temp_f, lo: x.night && x.night.temp_f, pop: Math.max((x.day || {}).pop || 0, (x.night || {}).pop || 0), wind: m.wind,
      detail: [x.day, x.night].filter(Boolean).map(q => `<b>${q.name}:</b> ${q.detail}`).join('<br><br>')}; });
    // Model highs/lows that match NWS: daytime high (7 AM-7 PM) and the overnight low that follows (6 PM-9 AM)
    const nextDay = k => { const t = new Date(k + 'T12:00:00Z'); t.setUTCDate(t.getUTCDate() + 1); return t.toISOString().slice(0, 10); };
    const span = (j, a, b) => { const v = []; j.hourly.time.forEach((t, i) => { if (t >= a && t <= b && j.hourly.temperature_2m[i] != null) v.push(j.hourly.temperature_2m[i]); }); return v; };
    const dayHi = (j, k) => { const v = span(j, k + 'T07:00', k + 'T19:00'); return v.length >= 8 ? Math.round(Math.max(...v)) : null; };
    const nightLo = (j, k) => { const v = span(j, k + 'T18:00', nextDay(k) + 'T09:00'); return v.length >= 10 ? Math.round(Math.min(...v)) : null; };
    const mline = key => Object.entries(d.models).map(([mn, j]) => { const i = j.daily.time.indexOf(key); const hi = dayHi(j, key), lo = nightLo(j, key);
      if (i < 0 || (hi == null && lo == null)) return '';
      const q = j.daily.precipitation_sum[i] || 0, sn = j.daily.snowfall_sum[i] || 0;
      return `<b style="color:${MCOL[mn]}">${mn}</b> ${hi ?? '–'}°/${lo ?? '–'}°` + (q >= 0.01 ? `, ${q.toFixed(2)}" precip` : ', dry') + (sn >= 0.1 ? `, ${sn.toFixed(1)}" snow` : ''); }).filter(Boolean).join('<br>');
    const dl = (k, wd) => new Date(k + 'T12:00:00').toLocaleDateString('en-US', wd ? {weekday: 'short', month: 'short', day: 'numeric'} : {month: 'short', day: 'numeric'});
    const rel = d.rel ? `${d.rel.city}, ${d.rel.state}` : p.name;
    $('userArea').innerHTML = `
      ${alerts ? `<section class="card c12" style="margin-bottom:20px"><h2>Alerts for ${p.name}</h2>${alerts}</section>` : ''}
      <section class="card c12" style="margin-bottom:20px"><h2>Today's briefing: ${p.name}</h2><div id="uBr"></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>Phone alerts: ${p.name}</h2><div id="uPu"></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>Right now: ${p.name}</h2>${nowHtml}</section>
      <section class="card c12" style="margin-bottom:20px"><h2>Storm mode: ${p.name}</h2><div id="uSt"></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>Storm outlook: next 3 days (${p.name})</h2><div id="uOl"></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>What to wear: ${p.name}</h2><div id="uWr"></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>Radar &amp; rain timing: ${p.name}</h2><div id="uRd"></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>Rain totals: how much fell (${p.name})</h2><div id="uRn"></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>7-day forecast: ${p.name}</h2>
        <div class="muted" style="margin-bottom:10px"><button class="btn" id="uShare" title="Share a picture of this forecast">📤 Share</button> National Weather Service (${d.office}) · updated ${ago(d.updated)}${d.stale ? ` · <b style="color:#ffb347">saved copy from ${ago(new Date(d.stale).toISOString())} (offline)</b>` : ''} · colored lines = model forecasts for this spot</div>
        <div id="uDays" class="fcdays" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px">${cards.map((c, i) => `<div class="day" data-i="${i}">
          <div style="font-weight:700">${c.title}</div><div class="muted" style="font-size:12px;margin-top:1px">${dl(c.key, /today|tonight|night/i.test(c.title))}</div>
          <div class="ic">${c.ic}</div><div class="sm">${c.short}</div><div><span class="hi">${c.hi != null ? c.hi + '°' : ''}</span> <span class="lo">${c.lo != null ? c.lo + '°' : ''}</span></div>
          <div class="pop">${c.pop ? '💧 ' + c.pop + '%' : '&nbsp;'}</div><div class="muted" style="font-size:12px">${c.wind}</div>
          <div style="font-size:11px;margin-top:8px;text-align:left;line-height:1.5">${mline(c.key)}</div></div>`).join('')}</div>
        <div id="uDetail" class="stat" style="margin-top:12px;display:none;font-size:15px;line-height:1.5"></div>
        <h2 style="margin-top:22px">Hour by hour: <span id="uHrTitle" style="color:var(--text)"></span></h2>
        <div id="uHrStrip" style="display:flex;gap:4px;overflow-x:auto;padding-bottom:8px"></div>
        <div class="chart" style="height:320px;margin-top:8px"><canvas id="uHrChart"></canvas></div>
        <div style="overflow-x:auto;margin-top:12px;max-height:520px;overflow-y:auto"><table id="uHrTable"></table></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>Timberwolf forecast: ${p.name}</h2><div id="uTw"><div class="muted">Building the Timberwolf forecast…</div></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>How sure are we? (${p.name})</h2><div id="uCf"><div class="muted">Checking how much the models agree…</div></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>Best time to… (${p.name})</h2><div id="uPl"><div class="muted">Finding the best times this week…</div></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>Garden &amp; lawn (${p.name})</h2><div id="uGd"></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>Sky tonight (${p.name})</h2><div id="uSk"></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>Morning commute (${p.name})</h2><div id="uSc"><div class="muted">Checking morning-commute weather…</div></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>Air quality, UV &amp; pollen (${p.name})</h2><div id="uAq"></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>Today vs. normal &amp; records: ${p.name}</h2><div id="uCl"></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>Snow season: ${p.name}</h2><div id="uSn"></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>Storm history: ${p.name}</h2><div id="uSh"></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>Model leaderboard (${p.name})</h2><div id="uLb"><div class="muted">${d.now ? 'Scoring the last 7 days…' : 'No nearby airport to score against.'}</div></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>What the models say: ${p.name}</h2>
        <div class="muted" style="margin-bottom:8px">Each model's daytime high and the overnight low that follows it, at this exact spot, next to the NWS forecast. HRRR only reaches about 2 days out.</div>
        <div class="chart" style="height:280px"><canvas id="uModelChart"></canvas></div>
        <div style="overflow-x:auto;margin-top:12px"><table id="uModelTable"></table></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>How accurate have the models been here?${d.now ? ` (last 7 days vs. ${d.now.station})` : ''}</h2>
        <div id="uAcc"><div class="muted">${d.now ? 'Checking the last 7 days of forecasts against the airport…' : 'No nearby airport to check against.'}</div></div></section>
      <section class="card c12" style="margin-bottom:20px"><h2>Soundings: ${p.name}</h2>
        <div id="uSnd"><div class="muted">Loading the nearest weather balloon and model soundings…</div></div></section>
      <div class="muted" style="font-size:12px;margin:0 4px 20px">Forecast point: ${rel} (${(+p.lat).toFixed(3)}, ${(+p.lon).toFixed(3)}) · Forecasts, alerts and observations: National Weather Service ·
        Model data: <a href="https://open-meteo.com/" style="color:#74c0fc">Open-Meteo.com</a> (CC BY 4.0) · loaded ${ago(new Date(d.fetched).toISOString())}
        · <a href="#" id="uRefresh" style="color:#74c0fc">refresh</a></div>`;
    $('uRefresh').onclick = e => { e.preventDefault(); const k = 'tw_refresh_' + p.id, last = +(sessionStorage.getItem(k) || 0);
      if (Date.now() - last < 60e3) { e.target.textContent = 'already up to date (try again in a minute)'; return; }
      try { sessionStorage.setItem(k, String(Date.now())); } catch (er) { } show(p, true); };
    // hourly
    const renderHr = (card, first) => {
      const rows = first ? d.hourly.filter(r => new Date(r.time) >= Date.now() - 3600e3).slice(0, 24) : d.hourly.filter(r => dk(r.time) === card.key);
      $('uHrTitle').textContent = first ? 'next 24 hours' : `${card.title} ${dl(card.key)}`;
      $('uHrStrip').innerHTML = rows.map((r, i) => `<div class="hr"><div class="t">${i === 0 && first ? 'Now' : hl(r.time)}</div><div class="i">${icon(r.short, r.is_day)}</div><div class="v">${r.temp_f}°</div><div class="p">${r.pop ? '💧' + r.pop + '%' : ''}</div></div>`).join('');
      const ms = Object.entries(d.models).map(([mn, j]) => { const off = j.utc_offset_seconds * 1000, times = j.hourly.time.map(t => Date.parse(t + 'Z') - off);
        return {label: `${mn} temp`, type: 'line', showLine: false, pointRadius: 4, pointStyle: 'rectRot', borderColor: MCOL[mn], backgroundColor: MCOL[mn], yAxisID: 'y',
          data: rows.map(r => { const k = times.indexOf(Date.parse(r.time)); return k < 0 ? null : j.hourly.temperature_2m[k]; })}; }).filter(x => x.data.some(v => v != null));
      if (hrChartU) hrChartU.destroy();
      hrChartU = new Chart($('uHrChart'), {data: {labels: rows.map(r => hl(r.time)), datasets: [
        {type: 'line', label: 'Temp (°F)', data: rows.map(r => r.temp_f), borderColor: css('--obs'), backgroundColor: css('--obs'), tension: .35, yAxisID: 'y', pointRadius: 2},
        {type: 'line', label: 'Feels like (°F)', data: rows.map(r => r.feels_f), borderColor: '#74c0fc', borderDash: [5, 4], tension: .35, yAxisID: 'y', pointRadius: 0},
        {type: 'line', label: 'Dew point (°F)', data: rows.map(r => r.dewpoint_f), borderColor: css('--good'), tension: .35, yAxisID: 'y', pointRadius: 0}, ...ms,
        {type: 'bar', label: 'Precip chance (%)', data: rows.map(r => r.pop ?? 0), backgroundColor: 'rgba(116,192,252,.45)', yAxisID: 'y2'},
        {type: 'line', label: 'Cloud cover (%)', data: rows.map(r => r.sky), borderColor: 'rgba(173,181,189,.6)', backgroundColor: 'rgba(173,181,189,.12)', fill: true, tension: .35, yAxisID: 'y2', pointRadius: 0}]},
        options: {maintainAspectRatio: false, interaction: {mode: 'index', intersect: false}, plugins: {legend: {position: 'bottom'}},
          scales: {y: {title: {display: true, text: '°F'}}, y2: {position: 'right', min: 0, max: 100, grid: {display: false}, title: {display: true, text: '%'}}}}});
      const amt = r => r.snow_in >= 0.05 ? `${r.snow_in.toFixed(1)}" snow` : r.ice_in >= 0.01 ? `${r.ice_in.toFixed(2)}" ice` : `${(r.qpf_in || 0).toFixed(2)}"`;
      $('uHrTable').innerHTML = '<tr><th>Time</th><th>Conditions</th><th>Temp</th><th>Feels like</th><th>Precip</th><th>Amount</th><th>Cloud cover</th><th>Dew point</th><th>Humidity</th><th>Wind</th><th>Gusts</th></tr>' +
        rows.map(r => `<tr><td>${new Date(r.time).toLocaleString('en-US', {timeZone: tz, weekday: 'short', hour: 'numeric', minute: '2-digit'})}</td><td style="text-align:left">${icon(r.short, r.is_day)} ${r.short}</td>
          <td>${r.temp_f}°F</td><td>${r.feels_f ?? '–'}°F</td><td style="color:#74c0fc">${r.pop ?? 0}%</td><td style="color:#74c0fc">${amt(r)}</td><td>${r.sky ?? '–'}%</td><td>${r.dewpoint_f ?? '–'}°F</td>
          <td>${r.rh != null ? Math.round(r.rh) + '%' : '–'}</td><td>${r.wind_mph ?? '–'} mph ${compass(r.wind_dir)}</td><td>${r.gust_mph ? r.gust_mph + ' mph' : '–'}</td></tr>`).join(''); };
    const el = $('uDays');
    el.querySelectorAll('.day').forEach(x => x.onclick = () => { el.querySelectorAll('.day').forEach(y => y.classList.remove('on')); x.classList.add('on');
      $('uDetail').style.display = 'block'; $('uDetail').innerHTML = cards[x.dataset.i].detail; renderHr(cards[x.dataset.i], +x.dataset.i === 0); });
    el.querySelector('.day') && el.querySelector('.day').classList.add('on');
    if (cards.length) renderHr(cards[0], true);
    // models vs NWS daily highs/lows
    const keys = cards.map(c => c.key);
    if (mChart) mChart.destroy();
    const ds = [{label: 'NWS high', data: cards.map(c => c.hi ?? null), borderColor: '#e6edf3', borderWidth: 3, tension: .3},
                {label: 'NWS low', data: cards.map(c => c.lo ?? null), borderColor: '#adb5bd', borderDash: [5, 4], borderWidth: 2, tension: .3}];
    Object.entries(d.models).forEach(([mn, j]) => {
      ds.push({label: `${mn} high`, data: cards.map(c => c.hi == null ? null : dayHi(j, c.key)), borderColor: MCOL[mn], tension: .3, spanGaps: false});
      ds.push({label: `${mn} low`, data: cards.map(c => nightLo(j, c.key)), borderColor: MCOL[mn], borderDash: [4, 4], tension: .3}); });
    mChart = new Chart($('uModelChart'), {type: 'line', data: {labels: cards.map(c => `${c.title.slice(0, 3)} ${dl(c.key)}`), datasets: ds},
      options: {maintainAspectRatio: false, plugins: {legend: {position: 'bottom'}}, scales: {y: {title: {display: true, text: '°F'}}}}});
    $('uModelTable').innerHTML = '<tr><th>Day</th><th>NWS</th>' + Object.keys(d.models).map(m => `<th style="color:${MCOL[m]}">${m}</th>`).join('') + '</tr>' +
      cards.map(c => '<tr><td>' + `${c.title} ${dl(c.key)}` + `</td><td>${c.hi ?? '–'}° / ${c.lo ?? '–'}°${c.pop ? ' · 💧' + c.pop + '%' : ''}</td>` +
        Object.values(d.models).map(j => { const i = j.daily.time.indexOf(c.key), hi = c.hi == null ? null : dayHi(j, c.key), lo = nightLo(j, c.key);
          if (i < 0 || (hi == null && lo == null)) return '<td class="muted">–</td>';
          const q = j.daily.precipitation_sum[i] || 0, sn = j.daily.snowfall_sum[i] || 0;
          return `<td>${hi ?? '–'}° / ${lo ?? '–'}°${q >= 0.01 ? ` · ${q.toFixed(2)}"` : ''}${sn >= 0.1 ? ` · ❄ ${sn.toFixed(1)}"` : ''}</td>`; }).join('') + '</tr>').join('');
  }

  // ---------- Phase 2: how accurate have the models been here? ----------
  async function loadAccuracy(p, stationId, force) {
    const ck = 'tw_acc_' + p.id, c = LS(ck);
    if (!force && c && c.d.station === stationId && Date.now() - c.t < 60 * 60e3) return c.d;
    const start = new Date(Date.now() - 7 * 86400e3).toISOString().slice(0, 19) + 'Z';
    const ob = await nws(`https://api.weather.gov/stations/${stationId}/observations?start=${start}&limit=500`, 25000);
    const obs = {};   // 'YYYY-MM-DDTHH' (UTC) -> {t, td, w, dist}
    (ob.features || []).forEach(f => { const q = f.properties, t = Date.parse(q.timestamp); if (!q.temperature || q.temperature.value == null) return;
      const hr = Math.round(t / 3600e3) * 3600e3, dist = Math.abs(t - hr); if (dist > 15 * 60e3) return;
      const key = new Date(hr).toISOString().slice(0, 13);
      if (!obs[key] || dist < obs[key].dist) obs[key] = {t: q.temperature.value, td: q.dewpoint && q.dewpoint.value,
        w: q.windSpeed && q.windSpeed.value, dist}; });
    const known = LS('tw_model_ids') || {}, vars = ['temperature_2m_previous_day1', 'temperature_2m_previous_day2', 'temperature_2m_previous_day3',
      'dew_point_2m_previous_day1', 'wind_speed_10m_previous_day1'];
    const out = {station: stationId, obs, models: {}};
    await Promise.all(Object.entries(MODEL_TRY).map(async ([mn, ids]) => {
      for (const id of [...new Set([known[mn], ...ids].filter(Boolean))]) {
        try { const r = await tfetch(`https://previous-runs-api.open-meteo.com/v1/forecast?latitude=${p.lat}&longitude=${p.lon}&models=${id}` +
            `&hourly=${vars.join(',')}&past_days=7&forecast_days=1&timezone=GMT`);
          if (!r.ok) continue; const j = await r.json(); if (!j.hourly) continue; out.models[mn] = j.hourly; return; } catch (e) { }
      }
    }));
    if (!Object.keys(out.models).length) throw new Error("the model archive didn't answer");
    LS(ck, {t: Date.now(), d: out}); return out;
  }
  function scoreAccuracy(a) {
    const now = Date.now(), res = {};
    for (const [mn, h] of Object.entries(a.models)) {
      const st = {};
      const add = (k, e) => { if (e == null || isNaN(e)) return; (st[k] = st[k] || []).push(e); };
      h.time.forEach((t, i) => { const tm = Date.parse(t + 'Z'); if (tm > now) return; const o = a.obs[t.slice(0, 13)]; if (!o) return;
        [1, 2, 3].forEach(L => { const f = h[`temperature_2m_previous_day${L}`]; if (f && f[i] != null) add('t' + L, (f[i] - o.t) * 9 / 5); });
        if (h.dew_point_2m_previous_day1 && h.dew_point_2m_previous_day1[i] != null && o.td != null) add('td1', (h.dew_point_2m_previous_day1[i] - o.td) * 9 / 5);
        if (h.wind_speed_10m_previous_day1 && h.wind_speed_10m_previous_day1[i] != null && o.w != null) add('w1', (h.wind_speed_10m_previous_day1[i] - o.w) * 0.621371); });
      const m = arr => arr && arr.length ? arr.reduce((x, y) => x + y, 0) / arr.length : NaN;
      res[mn] = {}; Object.entries(st).forEach(([k, arr]) => res[mn][k] = {mae: m(arr.map(Math.abs)), bias: m(arr), n: arr.length});
    }
    return res;
  }
  let accCharts = [];
  function renderAccuracy(p, a, tz) {
    const s = scoreAccuracy(a), ms = Object.keys(s).filter(m => s[m].t1 || s[m].t2);
    const box = $('uAcc'); if (!box) return;
    if (!ms.length) { box.innerHTML = `<div class="muted">Not enough matching data yet for ${a.station}.</div>`; return; }
    const f1 = v => v == null || isNaN(v) ? '–' : v.toFixed(1);
    const best = (k) => { const v = ms.map(m => s[m][k] ? s[m][k].mae : Infinity); const b = Math.min(...v); return b === Infinity ? null : ms[v.indexOf(b)]; };
    const b1 = best('t1');
    const headline = b1 ? `<b style="color:${MCOL[b1]}">${b1}</b> has been the best here lately: its temperature forecasts made a day ahead missed by <b>${f1(s[b1].t1.mae)}°F</b> on average` +
      (ms.filter(m => m !== b1 && s[m].t1).length ? ` (${ms.filter(m => m !== b1 && s[m].t1).map(m => `${m} ${f1(s[m].t1.mae)}°F`).join(', ')}).` : '.') : '';
    const cols = [['t1', 'Temp, 1 day ahead'], ['t2', 'Temp, 2 days ahead'], ['t3', 'Temp, 3 days ahead'], ['td1', 'Dew pt, 1 day ahead'], ['w1', 'Wind, 1 day ahead']];
    const bests = Object.fromEntries(cols.map(([k]) => [k, best(k)]));
    const lean = x => !x ? '–' : Math.abs(x.bias) < 0.5 ? 'about right' : x.bias > 0 ? `${f1(x.bias)}° too warm` : `${f1(-x.bias)}° too cold`;
    box.innerHTML = `<div style="font-size:16px;margin-bottom:10px">${headline}</div>
      <div style="overflow-x:auto"><table><tr><th>Model</th>${cols.map(c => `<th>${c[1]}</th>`).join('')}<th>Usually runs</th><th>Hours checked</th></tr>
      ${ms.map(m => `<tr><td style="color:${MCOL[m]};font-weight:700">${m}</td>` + cols.map(([k]) => { const x = s[m][k];
        const u = k === 'w1' ? ' mph' : '°F'; return `<td${x && bests[k] === m ? ' style="color:#51cf66;font-weight:700"' : ''}>${x ? f1(x.mae) + u : '–'}</td>`; }).join('') +
        `<td>${lean(s[m].t1)}</td><td>${s[m].t1 ? s[m].t1.n : 0}</td></tr>`).join('')}</table></div>
      <div class="muted" style="font-size:12px;margin-top:6px">Average miss (lower is better) against ${a.station}'s hourly reports over the last 7 days. Green = best in that column. HRRR only forecasts 2 days ahead.</div>
      <div style="display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:20px;margin-top:14px" class="acgrid">
        <div class="chart" style="height:280px"><canvas id="uAccLine"></canvas></div><div class="chart" style="height:280px"><canvas id="uAccLead"></canvas></div></div>`;
    accCharts.forEach(c => c.destroy()); accCharts = [];
    const hours = Object.keys(a.obs).sort(), lbl = hours.map(k => new Date(k + ':00:00Z').toLocaleString('en-US', {timeZone: tz, weekday: 'short', hour: 'numeric'}));
    const ds = [{label: `${a.station} actual`, data: hours.map(k => Math.round(a.obs[k].t * 9 / 5 + 32)), borderColor: '#e6edf3', borderWidth: 2.5, pointRadius: 0, tension: .25}];
    ms.forEach(m => { const h = a.models[m], idx = Object.fromEntries(h.time.map((t, i) => [t.slice(0, 13), i])), f = h.temperature_2m_previous_day1;
      if (f) ds.push({label: `${m} (1 day ahead)`, data: hours.map(k => idx[k] != null && f[idx[k]] != null ? f[idx[k]] * 9 / 5 + 32 : null), borderColor: MCOL[m], borderWidth: 1.5, pointRadius: 0, tension: .25}); });
    accCharts.push(new Chart($('uAccLine'), {type: 'line', data: {labels: lbl, datasets: ds}, options: {maintainAspectRatio: false, spanGaps: true,
      interaction: {mode: 'index', intersect: false}, plugins: {legend: {position: 'bottom'}, title: {display: true, text: 'Temperature: forecast a day ahead vs. what happened (°F)', color: '#8ea0b4'}},
      scales: {x: {ticks: {maxTicksLimit: 8}}}}}));
    accCharts.push(new Chart($('uAccLead'), {type: 'line', data: {labels: ['1 day', '2 days', '3 days'], datasets: ms.map(m => ({label: m,
      data: [1, 2, 3].map(L => s[m]['t' + L] ? s[m]['t' + L].mae : null), borderColor: MCOL[m], backgroundColor: MCOL[m], tension: .2}))},
      options: {maintainAspectRatio: false, plugins: {legend: {position: 'bottom'}, title: {display: true, text: 'Temperature miss by how far ahead (°F)', color: '#8ea0b4'}},
        scales: {y: {beginAtZero: true}, x: {title: {display: true, text: 'Forecast made … ahead'}}}}}));
  }

  // ---------- Phase 3: soundings for any city ----------
  const RAOB = [['KABQ','Albuquerque, NM',35.04,-106.62],['KABR','Aberdeen, SD',45.46,-98.41],['KALB','Albany, NY',42.69,-73.83],['KAMA','Amarillo, TX',35.23,-101.71],
    ['KAPX','Gaylord, MI',44.91,-84.72],['KBIS','Bismarck, ND',46.77,-100.76],['KBMX','Birmingham, AL',33.17,-86.77],['KBNA','Nashville, TN',36.25,-86.56],
    ['KBOI','Boise, ID',43.57,-116.21],['KBRO','Brownsville, TX',25.92,-97.42],['KBUF','Buffalo, NY',42.94,-78.72],['KCAR','Caribou, ME',46.87,-68.02],
    ['KCHH','Chatham, MA',41.67,-69.97],['KCHS','Charleston, SC',32.90,-80.03],['KCRP','Corpus Christi, TX',27.77,-97.50],['KDDC','Dodge City, KS',37.76,-99.97],
    ['KDNR','Denver, CO',39.77,-104.87],['KDRT','Del Rio, TX',29.37,-100.92],['KDTX','Detroit, MI',42.70,-83.47],['KDVN','Davenport, IA',41.61,-90.58],
    ['KEPZ','Santa Teresa, NM',31.87,-106.70],['KFFC','Peachtree City, GA',33.36,-84.57],['KFGZ','Flagstaff, AZ',35.23,-111.82],['KFWD','Fort Worth, TX',32.83,-97.30],
    ['KGGW','Glasgow, MT',48.21,-106.63],['KGJT','Grand Junction, CO',39.12,-108.53],['KGRB','Green Bay, WI',44.48,-88.13],['KGSO','Greensboro, NC',36.10,-79.94],
    ['KGYX','Gray, ME',43.89,-70.26],['KIAD','Sterling, VA',38.98,-77.49],['KILN','Wilmington, OH',39.42,-83.82],['KILX','Lincoln, IL',40.15,-89.34],
    ['KINL','International Falls, MN',48.57,-93.38],['KJAN','Jackson, MS',32.32,-90.08],['KJAX','Jacksonville, FL',30.48,-81.70],['KKEY','Key West, FL',24.55,-81.79],
    ['KLBF','North Platte, NE',41.13,-100.68],['KLCH','Lake Charles, LA',30.12,-93.22],['KLIX','Slidell, LA',30.34,-89.83],['KLKN','Elko, NV',40.86,-115.74],
    ['KLZK','Little Rock, AR',34.83,-92.26],['KMAF','Midland, TX',31.95,-102.19],['KMFL','Miami, FL',25.75,-80.38],['KMFR','Medford, OR',42.37,-122.88],
    ['KMHX','Newport, NC',34.78,-76.88],['KMPX','Chanhassen, MN',44.85,-93.57],['KNKX','San Diego, CA',32.85,-117.12],['KOAK','Oakland, CA',37.73,-122.22],
    ['KOAX','Omaha, NE',41.32,-96.37],['KOKX','Upton, NY',40.87,-72.86],['KOTX','Spokane, WA',47.68,-117.63],['KOUN','Norman, OK',35.18,-97.44],
    ['KPIT','Pittsburgh, PA',40.53,-80.22],['KREV','Reno, NV',39.57,-119.80],['KRIW','Riverton, WY',43.06,-108.48],['KRNK','Blacksburg, VA',37.20,-80.41],
    ['KSGF','Springfield, MO',37.23,-93.40],['KSHV','Shreveport, LA',32.45,-93.84],['KSLC','Salt Lake City, UT',40.77,-111.96],['KSLE','Salem, OR',44.92,-123.02],
    ['KTBW','Tampa Bay, FL',27.70,-82.40],['KTFX','Great Falls, MT',47.46,-111.38],['KTLH','Tallahassee, FL',30.45,-84.30],['KTOP','Topeka, KS',39.07,-95.63],
    ['KTUS','Tucson, AZ',32.23,-110.96],['KUIL','Quillayute, WA',47.94,-124.55],['KUNR','Rapid City, SD',44.07,-103.21],['KVEF','Las Vegas, NV',36.05,-115.18],
    ['KWAL','Wallops Island, VA',37.93,-75.47],['KXMR','Cape Canaveral, FL',28.48,-80.55],['PANC','Anchorage, AK',61.16,-150.00],['PAFA','Fairbanks, AK',64.82,-147.88],
    ['PABR','Utqiagvik, AK',71.29,-156.78],['PAOM','Nome, AK',64.50,-165.43],['PABE','Bethel, AK',60.78,-161.84],['PAMC','McGrath, AK',62.96,-155.61],
    ['PAKN','King Salmon, AK',58.68,-156.65],['PACD','Cold Bay, AK',55.20,-162.72],['PAYA','Yakutat, AK',59.51,-139.67],['PANT','Annette Island, AK',55.04,-131.57],
    ['PASN','St. Paul Island, AK',57.15,-170.22],['PAOT','Kotzebue, AK',66.87,-162.63],['PADQ','Kodiak, AK',57.75,-152.49],['PHLI','Lihue, HI',21.98,-159.34],
    ['PHTO','Hilo, HI',19.72,-155.05],['TJSJ','San Juan, PR',18.43,-66.00]];
  const miles = (a, b, c, d) => { const r = Math.PI / 180, x = (d - b) * r * Math.cos((a + c) / 2 * r), y = (c - a) * r; return 3959 * Math.hypot(x, y); };
  const nearestRaob = (lat, lon) => RAOB.map(s => ({id: s[0], name: s[1], lat: s[2], lon: s[3], mi: miles(lat, lon, s[2], s[3])})).sort((a, b) => a.mi - b.mi);

  // ---- thermodynamics (same formulas as the Python side) ----
  const Rd = 287.04, Cp = 1005.7, Lv = 2.501e6, EPS = 0.622, G = 9.80665;
  const es = t => 6.112 * Math.exp(17.67 * t / (t + 243.5));                 // hPa, t in C
  const wmix = (p, td) => EPS * es(td) / (p - es(td));                      // kg/kg
  const tdFromRh = (t, rh) => { const g = Math.log(Math.max(rh, 1) / 100) + 17.67 * t / (t + 243.5); return 243.5 * g / (17.67 - g); };
  const wetBulb = (p, t, td) => { const e = es(td); let tw = (t + td) / 2;
    for (let k = 0; k < 12; k++) { const gm = 0.00066 * (1 + 0.00115 * tw) * p, f = es(tw) - gm * (t - tw) - e, d = es(tw) * 17.67 * 243.5 / Math.pow(tw + 243.5, 2); tw -= f / (d + gm); }
    return Math.min(tw, t); };
  const lcl = (p, t, td) => { const T = t + 273.15, D = td + 273.15, Tl = 1 / (1 / (D - 56) + Math.log(T / D) / 800) + 56; return {p: p * Math.pow(Tl / T, 1 / 0.2857), t: Tl - 273.15}; };
  const moistLapse = (p, tC) => { const T = tC + 273.15, w = wmix(p, tC);         // dT/dp (K/hPa) along a saturated (pseudo) adiabat
    return (Rd * T + Lv * w) / (p * (Cp + Lv * Lv * w * EPS / (Rd * T * T))); };
  function parcelPath(ps, p0, t0, td0) {      // parcel temperature (C) at each pressure in ps (descending)
    const L = lcl(p0, t0, td0), out = []; let p = L.p, t = L.t;
    for (const q of ps) {
      if (q >= L.p) { out.push((t0 + 273.15) * Math.pow(q / p0, 0.2857) - 273.15); continue; }
      while (p > q + 1e-6) { const dp = Math.min(5, p - q), k1 = moistLapse(p, t), k2 = moistLapse(p - dp, t - k1 * dp); t -= 0.5 * (k1 + k2) * dp; p -= dp; }
      out.push(t);
    }
    return {path: out, lcl: L};
  }
  function capeCin(ps, te, tp) {            // integrate Rd*(Tp-Te) dln p; CAPE above LFC, CIN below it
    let cape = 0, cin = 0, lfc = -1;
    for (let i = 1; i < ps.length; i++) { if (tp[i] > te[i]) { lfc = i; break; } }
    if (lfc < 0) return {cape: 0, cin: 0};
    for (let i = 1; i < ps.length; i++) {
      const b = Rd * 0.5 * ((tp[i] - te[i]) + (tp[i - 1] - te[i - 1])) * Math.log(ps[i - 1] / ps[i]);
      if (i <= lfc) { if (b < 0) cin += b; } else if (b > 0) cape += b; else if (ps[i] < 500 && cape > 0 && tp[i] < te[i]) { /* above EL: stop adding */ }
    }
    return {cape: Math.round(cape), cin: Math.round(cin)};
  }
  const interpH = (h, v, x) => { if (x < h[0] || x > h[h.length - 1]) return null; for (let i = 1; i < h.length; i++) if (h[i] >= x) { const f = (x - h[i - 1]) / ((h[i] - h[i - 1]) || 1); return v[i - 1] + f * (v[i] - v[i - 1]); } return null; };
  const interpLogP = (ps, v, x) => { for (let i = 1; i < ps.length; i++) if (ps[i] <= x && ps[i - 1] >= x) { const f = Math.log(ps[i - 1] / x) / Math.log(ps[i - 1] / ps[i]); return v[i - 1] + f * (v[i] - v[i - 1]); } return null; };

  function analyze(prof) {   // prof: [{p, z, t, td, wd, ws(kt)}] surface first, pressure decreasing
    const blank = {l850: {}, l700: {}, l500: {}, n: 0};
    if (!prof || !prof.length) return blank;
    const P = prof.filter(r => r && r.t != null && r.td != null && r.p != null && r.z != null && isFinite(r.t) && isFinite(r.td));
    if (P.length < 5) return Object.assign(blank, {n: P.length});
    const ps = P.map(r => r.p), te = P.map(r => r.t), td = P.map(r => r.td), z0 = P[0].z, h = P.map(r => r.z - z0), o = {};
    const sb = parcelPath(ps, ps[0], te[0], td[0]); Object.assign(o, (c => ({sbcape: c.cape, sbcin: c.cin}))(capeCin(ps, te, sb.path)));
    o.sb_lcl_m = Math.round(interpLogP(ps, h, sb.lcl.p) ?? 0);
    // 100 mb mixed layer
    const ml = P.filter(r => r.p >= ps[0] - 100); if (ml.length) {
      const th = ml.reduce((a, r) => a + (r.t + 273.15) * Math.pow(1000 / r.p, 0.2857), 0) / ml.length, w = ml.reduce((a, r) => a + wmix(r.p, r.td), 0) / ml.length;
      const t0 = th * Math.pow(ps[0] / 1000, 0.2857) - 273.15, e = w * ps[0] / (EPS + w), d0 = 243.5 * Math.log(e / 6.112) / (17.67 - Math.log(e / 6.112));
      const mp = parcelPath(ps, ps[0], t0, Math.min(d0, t0)), c = capeCin(ps, te, mp.path); o.mlcape = c.cape; o.mlcin = c.cin; o.ml_lcl_m = Math.round(interpLogP(ps, h, mp.lcl.p) ?? 0); }
    // most unstable (lowest 300 mb)
    o.mucape = 0; P.forEach((r, i) => { if (r.p < ps[0] - 300) return; const sub = ps.slice(i), pp = parcelPath(sub, r.p, r.t, r.td), c = capeCin(sub, te.slice(i), pp.path); if (c.cape > o.mucape) o.mucape = c.cape; });
    // lapse rates
    const t7 = interpLogP(ps, te, 700), t5 = interpLogP(ps, te, 500), z7 = interpLogP(ps, h, 700), z5 = interpLogP(ps, h, 500);
    if (t7 != null && t5 != null) o.lr_700_500 = +((t7 - t5) / ((z5 - z7) / 1000)).toFixed(1);
    const t3 = interpH(h, te, 3000); if (t3 != null) o.lr_0_3km = +((te[0] - t3) / 3).toFixed(1);
    // precipitable water (inches)
    let pw = 0; for (let i = 1; i < P.length; i++) pw += 0.5 * (wmix(ps[i], td[i]) + wmix(ps[i - 1], td[i - 1])) * (ps[i - 1] - ps[i]) * 100 / G; o.pw_in = +(pw / 25.4).toFixed(2);
    // freezing level, wet bulb, winter (Bourgouin on wet-bulb)
    const tw = P.map(r => wetBulb(r.p, r.t, r.td));
    o.frz_ft = te[0] <= 0 ? 0 : (() => { for (let i = 1; i < te.length; i++) if (te[i - 1] > 0 && te[i] <= 0) return Math.round((h[i - 1] + te[i - 1] / (te[i - 1] - te[i]) * (h[i] - h[i - 1])) * 3.281); return null; })();
    o.wbz_ft = tw[0] <= 0 ? 0 : (() => { for (let i = 1; i < tw.length; i++) if (tw[i - 1] > 0 && tw[i] <= 0) return Math.round((h[i - 1] + tw[i - 1] / (tw[i - 1] - tw[i]) * (h[i] - h[i - 1])) * 3.281); return null; })();
    const low = P.map((r, i) => i).filter(i => ps[i] >= 450), segs = []; let warm = tw[0] > 0, area = 0, bot = 0;
    for (let k = 1; k < low.length; k++) { const i = low[k], j = low[k - 1], thj = (tw[j] + 273.15) * Math.pow(1000 / ps[j], 0.2857), thi = (tw[i] + 273.15) * Math.pow(1000 / ps[i], 0.2857);
      if ((tw[i] > 0) === warm || tw[i] === tw[j]) { area += Cp * 0.5 * (tw[j] + tw[i]) * Math.log(thi / thj); continue; }
      const f = tw[j] / (tw[j] - tw[i]), lx = Math.log(thj) + f * (Math.log(thi) - Math.log(thj)), hx = h[j] + f * (h[i] - h[j]);
      area += Cp * 0.5 * tw[j] * (lx - Math.log(thj)); segs.push({warm, area: Math.abs(area), bottom: bot, top: hx}); warm = tw[i] > 0; area = Cp * 0.5 * tw[i] * (Math.log(thi) - lx); bot = hx; }
    segs.push({warm, area: Math.abs(area), bottom: bot, top: 1e9});
    const sfcWarm = segs[0].warm ? segs[0].area : 0, aloft = segs.filter(s => s.warm && s.bottom > 0);
    const big = aloft.sort((a, b) => b.area - a.area)[0], wa = big ? big.area : 0, rf = big ? segs.filter(s => !s.warm && s.top <= big.bottom + 1).reduce((a, s) => a + s.area, 0) : 0;
    o.warm_aloft = Math.round(wa); o.refreeze = Math.round(rf); o.sfc_warm = Math.round(sfcWarm);
    o.ptype = wa < 2 ? (tw[0] > 0 && sfcWarm > 13.2 ? 'rain' : tw[0] > 0 && sfcWarm > 5.6 ? 'rain/snow' : 'snow') : tw[0] > 0 ? (rf > 66 + 0.66 * wa ? 'rain/sleet' : 'rain')
      : wa < 5.6 ? 'snow/sleet' : rf > 66 + 0.66 * wa ? 'sleet' : rf < 46 + 0.66 * wa ? 'freezing rain' : 'freezing rain/sleet';
    const twmax = Math.max(...low.map(i => tw[i])) + 273.15; o.kuchera = +Math.min(30, Math.max(0, twmax > 271.16 ? 12 + 2 * (271.16 - twmax) : 12 + (271.16 - twmax))).toFixed(1);
    o.moist = P.some(r => r.p >= 450 && r.t - r.td <= 2) ? 1 : 0;
    const cross = tc => { for (let i = 1; i < te.length; i++) if (te[i - 1] > tc && te[i] <= tc) return h[i - 1] + (te[i - 1] - tc) / (te[i - 1] - te[i]) * (h[i] - h[i - 1]); return te[0] <= tc ? 0 : null; };
    const hb = cross(-12), ht = cross(-18); if (hb != null && ht != null) o.dgz_m = Math.round(ht - hb);
    // winds: shear, Bunkers right mover, storm-relative helicity
    const W = P.filter(r => r.wd != null && r.ws != null), hw = W.map(r => r.z - z0), u = W.map(r => -r.ws * Math.sin(r.wd * Math.PI / 180) * 0.514444), v = W.map(r => -r.ws * Math.cos(r.wd * Math.PI / 180) * 0.514444);
    if (W.length >= 4 && hw[hw.length - 1] >= 6000) {
      const U = x => interpH(hw, u, x), V = x => interpH(hw, v, x), sh = d => Math.hypot(U(d) - u[0], V(d) - v[0]) * 1.94384;
      o.shear_0_1 = Math.round(sh(1000)); o.shear_0_6 = Math.round(sh(6000));
      const avg = (a, b, f) => { let s = 0, n = 0; for (let x = a; x <= b; x += 250) { s += f(x); n++; } return s / n; };
      const mu = avg(0, 6000, U), mv = avg(0, 6000, V), su = avg(5500, 6000, U) - avg(0, 500, U), sv = avg(5500, 6000, V) - avg(0, 500, V), sm = Math.hypot(su, sv) || 1;
      const ru = mu + 7.5 * sv / sm, rv = mv - 7.5 * su / sm;
      o.rm = {u: ru * 1.94384, v: rv * 1.94384, dir: Math.round((Math.atan2(-ru, -rv) * 180 / Math.PI + 360) % 360), kt: Math.round(Math.hypot(ru, rv) * 1.94384)};
      const srh = d => { let s = 0; for (let x = 0; x < d; x += 250) { const a1 = U(x) - ru, b1 = V(x) - rv, a2 = U(x + 250) - ru, b2 = V(x + 250) - rv; s += a2 * b1 - a1 * b2; } return Math.round(s); };
      o.srh_0_1 = srh(1000); o.srh_0_3 = srh(3000);
      const s6 = o.shear_0_6 / 1.94384, lclT = o.sb_lcl_m < 1000 ? 1 : o.sb_lcl_m > 2000 ? 0 : (2000 - o.sb_lcl_m) / 1000;
      o.stp = +((o.sbcape / 1500) * lclT * (o.srh_0_1 / 150) * (s6 < 12.5 ? 0 : s6 > 30 ? 1.5 : s6 / 20)).toFixed(1);
      o.scp = +((o.mucape / 1000) * (o.srh_0_3 / 50) * (s6 < 10 ? 0 : s6 > 20 ? 1 : s6 / 20)).toFixed(1);
      if (o.stp < 0) o.stp = 0; if (o.scp < 0) o.scp = 0;
    }
    const at = pp => ({t: interpLogP(ps, te, pp), td: interpLogP(ps, td, pp), z: interpLogP(ps, P.map(r => r.z), pp)});
    o.l850 = at(850); o.l700 = at(700); o.l500 = at(500);
    const w250 = W.find(r => Math.abs(r.p - 250) < 1); o.wind250 = w250 ? w250.ws : null;
    o.tw = tw; o.parcel = sb.path; o.n = P.length; o.used = P;
    return o;
  }

  // ---- data: balloon (IEM) and model profiles (Open-Meteo) ----
  const LEVELS = [1000, 975, 950, 925, 900, 850, 800, 750, 700, 650, 600, 550, 500, 450, 400, 350, 300, 250, 200, 150, 100];
  async function balloon(site) {
    const now = Date.now(); let t = new Date(Math.floor((now - 100 * 60e3) / 43200e3) * 43200e3);
    for (let k = 0; k < 4; k++, t = new Date(t - 43200e3)) {
      try { const r = await tfetch(`https://mesonet.agron.iastate.edu/json/raob.py?station=${site.id}&ts=${t.toISOString().slice(0, 19)}Z`);
        if (!r.ok) continue; const j = await r.json(), pr = ((j.profiles || [])[0] || {}).profile || [];
        const prof = pr.filter(q => q.pres != null && q.hght != null).map(q => ({p: q.pres, z: q.hght, t: q.tmpc, td: q.dwpc, wd: q.drct, ws: q.sknt}))
          .sort((a, b) => b.p - a.p).filter((q, i, a) => i === 0 || q.p < a[i - 1].p);
        const first = prof.findIndex(q => q.t != null); if (first < 0 || prof.filter(q => q.t != null && q.td != null).length < 10) continue;
        return {valid: t.toISOString(), prof: prof.slice(first)}; } catch (e) { }
    }
    return null;
  }
  // Each model can come from a few Open-Meteo feeds; keep the first one that really has upper-air data
  const SND_TRY = {HRRR: ['ncep_hrrr_conus', 'gfs_hrrr'], GFS: ['ncep_gfs_global', 'gfs_global', 'ncep_gfs_seamless', 'gfs_seamless', 'ncep_gfs025', 'gfs025'],
                   ECMWF: ['ecmwf_ifs025', 'ecmwf_ifs', 'ecmwf_aifs025', 'ecmwf_aifs025_single']};
  function hasUpper(j, iso) {
    if (iso) return !!profileAt(j, iso);
    const now = Math.floor(Date.now() / 3600e3) * 3600e3;
    return [0, 6, 12, 24].some(h => profileAt(j, new Date(now + h * 3600e3).toISOString()));
  }
  async function modelProfiles(lat, lon, pastDays, iso) {
    const known = LS('tw_snd_ids2') || {}, mk = LS('tw_model_ids') || {}, out = {};
    const vars = ['temperature_2m', 'dew_point_2m', 'surface_pressure', 'wind_speed_10m', 'wind_direction_10m'];
    LEVELS.forEach(L => ['temperature', 'relative_humidity', 'geopotential_height', 'wind_speed', 'wind_direction'].forEach(v => vars.push(`${v}_${L}hPa`)));
    await Promise.all(Object.entries(SND_TRY).map(async ([mn, ids]) => {
      const first = [known[mn], mk[mn]].filter(Boolean), order = [...new Set([...first, ...ids])];
      for (const id of order) {
        try { const r = await tfetch(`https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}&models=${id}&hourly=${vars.join(',')}` +
            `&wind_speed_unit=kn&timezone=GMT&past_days=${pastDays}&forecast_days=3`);
          if (!r.ok) continue; const j = await r.json(); if (!j.hourly || !hasUpper(j, iso)) continue;
          out[mn] = j; if (!iso) { known[mn] = id; LS('tw_snd_ids2', known); } return; } catch (e) { }
      }
    }));
    return out;
  }
  function profileAt(j, iso) {          // model profile at the hour nearest iso
    const H = j.hourly, want = Date.parse(iso); let i = -1, best = 1e15;
    H.time.forEach((t, k) => { const d = Math.abs(Date.parse(t + 'Z') - want); if (d < best) { best = d; i = k; } });
    if (i < 0 || best > 2 * 3600e3) return null;
    const sf = k => (H[k] || [])[i] ?? null, z0 = j.elevation || 0;
    const ps = sf('surface_pressure') ?? 1013.25 * Math.pow(1 - z0 / 44330, 5.255);
    const prof = sf('temperature_2m') != null && sf('dew_point_2m') != null
      ? [{p: ps, z: z0, t: sf('temperature_2m'), td: Math.min(sf('temperature_2m'), sf('dew_point_2m')), wd: sf('wind_direction_10m'), ws: sf('wind_speed_10m')}] : [];
    const g = (k, L) => (H[`${k}_${L}hPa`] || [])[i] ?? null;
    LEVELS.forEach(L => { const t = g('temperature', L), rh = g('relative_humidity', L), z = g('geopotential_height', L);
      if (L >= ps - 2 || t == null || z == null || z <= z0) return;
      prof.push({p: L, z, t, td: rh == null ? null : Math.min(t, tdFromRh(t, rh)), wd: g('wind_direction', L), ws: g('wind_speed', L)}); });
    if (prof.filter(r => r.t != null && r.td != null).length < 6 || !prof.some(r => r.p <= 500)) return null;
    return {valid: new Date(Date.parse(H.time[i] + 'Z')).toISOString(), prof};
  }
  async function loadSoundings(p, force) {
    const ck = 'tw_snd4_' + p.id, c = LS(ck);
    if (!force && c && Date.now() - c.t < 30 * 60e3) return c.d;
    const sites = nearestRaob(p.lat, p.lon);
    let site = sites[0], b = await balloon(site);
    if (!b) { site = sites[1]; b = await balloon(site); if (!b) site = sites[0]; }
    const [here, atSite] = await Promise.all([modelProfiles(p.lat, p.lon, 0), b ? modelProfiles(site.lat, site.lon, 2, b.valid) : Promise.resolve({})]);
    // keep only what we draw: profiles at a few times (keeps the saved copy small)
    const steps = [0, 3, 6, 9, 12, 18, 24, 30, 36, 42, 48], now = Math.floor(Date.now() / 3600e3) * 3600e3, models = {}, verify = {};
    for (const [mn, j] of Object.entries(here)) models[mn] = steps.map(s => profileAt(j, new Date(now + s * 3600e3).toISOString())).filter(Boolean);
    if (b) for (const [mn, j] of Object.entries(atSite)) { const pr = profileAt(j, b.valid); if (pr) verify[mn] = pr; }
    const notes = [];
    Object.keys(SND_TRY).forEach(mn => { if (!here[mn]) notes.push(`${mn}: no upper-air data returned`); else if (!models[mn].length) notes.push(`${mn}: upper-air data came back empty`); });
    if (!b) notes.push(`No balloon data from ${sites[0].id} or ${sites[1].id} in the last 2 days`);
    else Object.keys(SND_TRY).forEach(mn => { if (!verify[mn]) notes.push(`${mn}: no run saved for the balloon time, so it's left out of the comparison`); });
    const d = {site, balloon: b, models, verify, notes};
    LS(ck, {t: Date.now(), d}); return d;
  }

  // ---- drawing: skew-T + hodograph on canvas ----
  function drawSkewT(cv, layers) {     // layers: [{prof, color, width, dash, label, tw, parcel}]
    const dpr = window.devicePixelRatio || 1, W = cv.clientWidth || 600, H = W * 1.05;
    cv.width = W * dpr; cv.height = H * dpr; cv.style.height = H + 'px'; const g = cv.getContext('2d'); g.scale(dpr, dpr);
    const L = 44, R = 70, T = 10, B = 28, pw = W - L - R, ph = H - T - B, PMAX = 1050, PMIN = 100, TMIN = -40, TMAX = 50;
    const Y = p => T + ph * Math.log(p / PMIN) / Math.log(PMAX / PMIN), X = (t, p) => L + (t - TMIN) / (TMAX - TMIN) * pw + (ph - (Y(p) - T)) * 0.9;
    g.fillStyle = '#0f1720'; g.fillRect(0, 0, W, H); g.save(); g.beginPath(); g.rect(L, T, pw, ph); g.clip();
    const line = (pts, col, w, dash) => { g.strokeStyle = col; g.lineWidth = w; g.setLineDash(dash || []); g.beginPath(); pts.forEach(([x, y], k) => k ? g.lineTo(x, y) : g.moveTo(x, y)); g.stroke(); g.setLineDash([]); };
    const pr = []; for (let p = PMAX; p >= PMIN; p -= 10) pr.push(p);
    const iso = isF ? Array.from({length: 18}, (_, k) => (-220 + 20 * k - 32) / 1.8) : Array.from({length: 18}, (_, k) => -120 + 10 * k);
    iso.forEach(t => { if (Math.abs(t) > 0.01) line(pr.map(p => [X(t, p), Y(p)]), 'rgba(142,160,180,.18)', 1); });
    line(pr.map(p => [X(0, p), Y(p)]), 'rgba(116,192,252,.85)', 1.4, [7, 5]);
    for (let th = 250; th <= 460; th += 10) line(pr.map(p => [X(th * Math.pow(p / 1000, 0.2857) - 273.15, p), Y(p)]), 'rgba(255,179,71,.13)', 1);
    for (let t0 = -10; t0 <= 35; t0 += 5) { let t = t0; const pts = []; for (let p = 1000; p >= 200; p -= 10) { pts.push([X(t, p), Y(p)]); t -= moistLapse(p, t) * 10; } line(pts, 'rgba(81,207,102,.13)', 1, [4, 4]); }
    layers.forEach(Lr => { const P = Lr.prof.filter(r => r.t != null);
      if (Lr.parcel) line(P.map((r, k) => [X(Lr.parcel[k], r.p), Y(r.p)]).filter(q => !isNaN(q[0])), 'rgba(230,237,243,.55)', 1.2, [5, 4]);
      if (Lr.tw) line(P.map((r, k) => [X(Lr.tw[k], r.p), Y(r.p)]), '#4dabf7', 1.2);
      line(P.filter(r => r.td != null).map(r => [X(r.td, r.p), Y(r.p)]), Lr.tdColor || '#51cf66', Lr.width, Lr.dash);
      line(P.map(r => [X(r.t, r.p), Y(r.p)]), Lr.color, Lr.width, Lr.dash); });
    g.restore();
    g.fillStyle = '#8ea0b4'; g.font = '11px system-ui'; g.textAlign = 'right';
    [1000, 850, 700, 500, 300, 200, 100].forEach(p => { g.fillText(p, L - 5, Y(p) + 4); g.strokeStyle = 'rgba(142,160,180,.25)'; g.beginPath(); g.moveTo(L, Y(p)); g.lineTo(L + pw, Y(p)); g.stroke(); });
    g.textAlign = 'center';
    if (isF) for (let tf = -40; tf <= 120; tf += 20) g.fillText(tf + '°F', X((tf - 32) / 1.8, PMAX), T + ph + 16);
    else for (let t = -40; t <= 50; t += 10) g.fillText(t + '°', X(t, PMAX), T + ph + 16);
    { // label the 0°C line where it leaves the plot (right edge or top)
      let pl = PMIN; for (let p = PMAX; p >= PMIN; p -= 5) { if (X(0, p) > L + pw - 4) { pl = p + 5; break; } }
      const lx = Math.min(X(0, pl), L + pw - 4), ly = Y(pl);
      g.font = 'bold 11px system-ui'; g.fillStyle = '#74c0fc'; g.textAlign = 'right'; g.fillText(isF ? '32°F' : '0°C', lx - 4, Math.max(T + 12, ly + 14)); g.font = '11px system-ui'; }
    g.strokeStyle = '#263445'; g.strokeRect(L, T, pw, ph);
    // wind barbs (first layer with wind)
    const wl = layers.find(l => l.prof.some(r => r.ws != null)); if (wl) { let last = 1e9;
      wl.prof.filter(r => r.ws != null && r.wd != null && r.p >= PMIN).forEach(r => { if (last - Y(r.p) < 24) return; last = Y(r.p); barb(g, L + pw + 32, Y(r.p), r.wd, r.ws, wl.color); }); }
  }
  function barb(g, x, y, dir, kt, col) {
    const a = dir * Math.PI / 180, len = 26, ux = Math.sin(a), uy = -Math.cos(a);
    g.strokeStyle = col; g.fillStyle = col; g.lineWidth = 1.4; g.beginPath(); g.moveTo(x, y); g.lineTo(x + ux * len, y + uy * len); g.stroke();
    if (kt < 2.5) { g.beginPath(); g.arc(x, y, 3, 0, 7); g.stroke(); return; }
    let k = Math.round(kt / 5) * 5, pos = len; const px = -uy, py = ux;
    const at = s => [x + ux * s, y + uy * s];
    while (k >= 50) { const [x1, y1] = at(pos), [x2, y2] = at(pos - 7); g.beginPath(); g.moveTo(x1, y1); g.lineTo(x1 + px * 10, y1 + py * 10); g.lineTo(x2, y2); g.fill(); pos -= 8; k -= 50; }
    while (k >= 10) { const [x1, y1] = at(pos); g.beginPath(); g.moveTo(x1, y1); g.lineTo(x1 + px * 11 + ux * 3, y1 + py * 11 + uy * 3); g.stroke(); pos -= 4; k -= 10; }
    if (k >= 5) { const [x1, y1] = at(pos === len ? pos - 4 : pos); g.beginPath(); g.moveTo(x1, y1); g.lineTo(x1 + px * 6 + ux * 1.5, y1 + py * 6 + uy * 1.5); g.stroke(); }
  }
  function drawHodo(cv, prof, rm, col) {
    const dpr = window.devicePixelRatio || 1, S = cv.clientWidth || 260; cv.width = S * dpr; cv.height = S * dpr; cv.style.height = S + 'px';
    const g = cv.getContext('2d'); g.scale(dpr, dpr); g.fillStyle = '#0f1720'; g.fillRect(0, 0, S, S);
    const z0 = prof[0].z, W = prof.filter(r => r.ws != null && r.wd != null && r.z - z0 <= 10000).map(r => ({h: r.z - z0, u: -r.ws * Math.sin(r.wd * Math.PI / 180), v: -r.ws * Math.cos(r.wd * Math.PI / 180)}));
    const mx = Math.max(40, ...W.map(q => Math.hypot(q.u, q.v))) * 1.1, c = S / 2, sc = (S / 2 - 6) / mx;
    g.strokeStyle = 'rgba(142,160,180,.25)'; g.fillStyle = '#8ea0b4'; g.font = '10px system-ui';
    for (let r = 20; r < mx; r += 20) { g.beginPath(); g.arc(c, c, r * sc, 0, 7); g.stroke(); g.fillText(r, c + r * sc + 2, c - 2); }
    g.beginPath(); g.moveTo(0, c); g.lineTo(S, c); g.moveTo(c, 0); g.lineTo(c, S); g.stroke();
    const cols = [[0, 1000, '#ff6b6b'], [1000, 3000, '#51cf66'], [3000, 6000, '#ffd43b'], [6000, 10001, '#4dabf7']];
    cols.forEach(([a, b, co]) => { const seg = W.filter(q => q.h >= a - 300 && q.h <= b + 300); if (seg.length < 2) return; g.strokeStyle = co; g.lineWidth = 2.4; g.beginPath();
      seg.forEach((q, k) => { const x = c + q.u * sc, y = c - q.v * sc; k ? g.lineTo(x, y) : g.moveTo(x, y); }); g.stroke(); });
    if (rm) { g.strokeStyle = col || '#e6edf3'; g.lineWidth = 2; g.beginPath(); g.arc(c + rm.u * sc, c - rm.v * sc, 5, 0, 7); g.stroke(); }
  }

  // ---- render the soundings section ----
  function renderSoundings(p, s, tz) {
    const box = $('uSnd'); if (!box) return;
    const lt = iso => new Date(iso).toLocaleString('en-US', {timeZone: tz, weekday: 'short', hour: 'numeric'});
    const srcs = []; if (s.balloon) srcs.push({k: 'balloon', label: `Balloon ${s.site.id.replace(/^K/, '')}`});
    Object.keys(SND_TRY).forEach(m => { if ((s.models[m] || []).length) srcs.push({k: m, label: m}); });
    if (!srcs.length) { box.innerHTML = '<div class="muted">No sounding data available right now.</div>'; return; }
    let src = srcs[0].k, step = 0;
    box.innerHTML = `<div class="muted" style="margin-bottom:8px">Nearest weather balloon: <b>${s.site.name}</b> (${s.site.id}), ${Math.round(s.site.mi)} mi away${s.balloon ? `, launched for ${lt(s.balloon.valid)}` : ', no recent launch found'}.
        Model soundings are for ${p.name} itself.</div>
      ${(s.notes || []).length ? `<div class="muted" style="font-size:12px;margin-bottom:8px">Data check: ${s.notes.join(' · ')}</div>` : ''}
      <div class="simbar"><span class="muted">Sounding</span> <span id="sSrc"></span> <select id="sTime"></select></div>
      <div class="simwrap" style="grid-template-columns:minmax(0,600px) minmax(260px,1fr)">
        <div><canvas id="sSkew" style="width:100%;border-radius:10px;border:1px solid var(--line)"></canvas>
          <div class="muted" style="font-size:12px;margin-top:4px">Red = temperature · green = dew point · solid blue = wet bulb · dashed blue = ${isF ? '32°F' : '0°C'} (freezing) line · dashed white = surface parcel · barbs = wind (kt)</div></div>
        <div class="simside"><canvas id="sHodo" style="width:100%;max-width:300px;border-radius:10px;border:1px solid var(--line)"></canvas>
          <div class="muted" style="font-size:12px">Hodograph (kt): red 0–1 km, green 1–3, yellow 3–6, blue 6–10 · circle = Bunkers right mover</div>
          <div style="overflow-x:auto"><table id="sParams"></table></div></div></div>
      <h2 style="margin-top:20px">Models vs. the ${s.site.id} balloon${s.balloon ? ` (${lt(s.balloon.valid)})` : ''}</h2><div style="overflow-x:auto"><table id="sVerify"></table></div>
      <div class="muted" style="font-size:12px;margin-top:4px">Each model's most recent run at the balloon site, for the launch time. Positive = model too warm / too moist / too high.</div>`;
    const sel = $('sTime');
    const draw = () => {
      $('sSrc').innerHTML = srcs.map(x => `<button class="btn${x.k === src ? ' on' : ''}" data-k="${x.k}" style="${MCOL[x.k] ? 'border-color:' + MCOL[x.k] : ''}">${x.label}</button>`).join('');
      $('sSrc').querySelectorAll('.btn').forEach(b => b.onclick = () => { src = b.dataset.k; step = 0; draw(); });
      let prof, color, valid;
      if (src === 'balloon') { prof = s.balloon.prof; color = '#ff6b6b'; valid = s.balloon.valid; sel.style.display = 'none'; }
      else { const list = s.models[src]; sel.style.display = ''; sel.innerHTML = list.map((x, i) => `<option value="${i}"${i === step ? ' selected' : ''}>${i === 0 ? 'Now' : lt(x.valid)}</option>`).join('');
        sel.onchange = () => { step = +sel.value; draw(); }; prof = list[Math.min(step, list.length - 1)].prof; color = '#ff6b6b'; valid = list[Math.min(step, list.length - 1)].valid; }
      const a = analyze(prof);
      drawSkewT($('sSkew'), [{prof, color, width: 2.4, tw: a.tw, parcel: a.parcel}]);
      drawHodo($('sHodo'), prof, a.rm, '#e6edf3');
      const f = (v, d = 0) => v == null || isNaN(v) ? '–' : (+v).toFixed(d), sevCell = (v, lo, hi) => v == null ? '' : v >= hi ? ' style="background:#5c1f24"' : v >= lo ? ' style="background:#4a3f12"' : '';
      const ptc = a.ptype === 'snow' ? '#74c0fc' : (a.ptype || '').includes('freezing') ? '#ff6b9e' : (a.ptype || '').includes('sleet') ? '#e599f7' : a.ptype === 'rain' ? '#51cf66' : '#ffd43b';
      $('sParams').innerHTML = `<tr><th colspan="2" style="text-align:left">${src === 'balloon' ? 'Balloon ' + s.site.id : src} · ${lt(valid)}</th></tr>` + [
        ['SBCAPE / CIN', `${f(a.sbcape)} / ${f(a.sbcin)}`, sevCell(a.sbcape, 500, 2000)], ['MLCAPE / CIN', `${f(a.mlcape)} / ${f(a.mlcin)}`, sevCell(a.mlcape, 250, 1000)],
        ['MUCAPE', f(a.mucape), sevCell(a.mucape, 500, 2000)], ['SB / ML LCL (m)', `${f(a.sb_lcl_m)} / ${f(a.ml_lcl_m)}`, ''],
        ['700–500 lapse rate', `${f(cL(a.lr_700_500), 1)} ${UL}`, sevCell(a.lr_700_500, 7, 8)], ['0–3 km lapse rate', `${f(cL(a.lr_0_3km), 1)} ${UL}`, ''],
        ['0–1 / 0–6 km shear', `${f(a.shear_0_1)} / ${f(a.shear_0_6)} kt`, sevCell(a.shear_0_6, 35, 50)], ['0–1 / 0–3 km SRH', `${f(a.srh_0_1)} / ${f(a.srh_0_3)} m²/s²`, sevCell(a.srh_0_1, 100, 200)],
        ['Bunkers right mover', a.rm ? `${a.rm.dir}° @ ${a.rm.kt} kt` : '–', ''], ['STP (fixed)', f(a.stp, 1), sevCell(a.stp, 0.5, 1)], ['SCP', f(a.scp, 1), sevCell(a.scp, 1, 4)],
        ['Precipitable water', `${f(a.pw_in, 2)}"`, ''], ['Freezing level', a.frz_ft == null ? '–' : `${f(a.frz_ft)} ft`, ''],
        ['Precip type if it falls*', `<b style="color:${ptc}">${a.ptype || '–'}</b>${a.moist ? '' : ' <span class="muted">(no saturated layer)</span>'}`, ''],
        ['Warm aloft / refreeze', `${f(a.warm_aloft)} / ${f(a.refreeze)} J/kg`, ''], ['Wet-bulb zero', a.wbz_ft == null ? '–' : `${f(a.wbz_ft)} ft`, ''],
        ['DGZ depth', a.dgz_m == null ? '–' : `${f(a.dgz_m)} m`, ''], ['Kuchera snow ratio', a.kuchera > 0 ? `${f(a.kuchera, 1)}:1` : '–', '']
      ].map(([k, v, st]) => `<tr><td style="text-align:left">${k}</td><td${st}>${v}</td></tr>`).join('') +
        '<tr><td colspan="2" class="muted" style="font-size:11px;text-align:left">* Bourgouin method on the wet-bulb profile. Yellow / red = notable / significant.</td></tr>';
    };
    try { draw(); } catch (e) { $('sParams').innerHTML = `<tr><td class="muted">Couldn't draw this sounding (${e.message}).</td></tr>`; }
    // verification table
    const ob0 = s.balloon ? analyze(s.balloon.prof) : null;
    if (s.balloon && ob0.n >= 5 && Object.keys(s.verify).length) {
      const ob = ob0, rows = [[`850 mb temp (${UT})`, x => cT(x.l850.t), 1], [`850 mb dew pt (${UT})`, x => cT(x.l850.td), 1], [`700 mb temp (${UT})`, x => cT(x.l700.t), 1],
        [`500 mb temp (${UT})`, x => cT(x.l500.t), 1], ['500 mb height (m)', x => x.l500.z, 0], ['Precipitable water (in)', x => x.pw_in, 2], ['MUCAPE (J/kg)', x => x.mucape, 0],
        ['0–6 km shear (kt)', x => x.shear_0_6, 0]];
      const an = {}; Object.keys(s.verify).forEach(m => { try { const a = analyze(s.verify[m].prof); if (a.n >= 5) an[m] = a; } catch (e) { } }); const ms = Object.keys(SND_TRY).filter(m => an[m]);
      $('sVerify').innerHTML = `<tr><th>Level</th><th>Balloon</th>${ms.map(m => `<th style="color:${MCOL[m]}">${m}</th>`).join('')}</tr>` + rows.map(([n, fn, d]) => {
        const o = (() => { try { const v = fn(ob); return v == null || !isFinite(v) ? null : v; } catch (e) { return null; } })(); return `<tr><td style="text-align:left">${n}</td><td>${o == null ? '–' : o.toFixed(d)}</td>` + ms.map(m => { let v = null; try { v = fn(an[m]); if (v != null && !isFinite(v)) v = null; } catch (e) { }
          if (v == null || o == null) return '<td>–</td>'; const e = v - o, big = Math.abs(e) >= (d === 0 && n.includes('height') ? 20 : d === 0 ? 300 : d === 2 ? 0.15 : (isF ? 3.6 : 2));
          return `<td>${v.toFixed(d)} <span class="${e > 0 ? 'pos' : 'neg'}" style="font-size:11px${big ? ';font-weight:700' : ''}">(${e > 0 ? '+' : ''}${e.toFixed(d)})</span></td>`; }).join('') + '</tr>'; }).join('');
    } else $('sVerify').innerHTML = '<tr><td class="muted">No balloon comparison available right now.</td></tr>';
  }

  // ---------- Timberwolf forecast: accuracy-weighted, bias-corrected blend of HRRR, GFS and ECMWF ----------
  // Each model is corrected for how it has been running lately at the nearest airport (its average miss, shrunk
  // toward zero when there's little data), then weighted by 1 / (recent average miss² + 0.25) for that lead day.
  const TW_MODELS = ['HRRR', 'GFS', 'ECMWF'];
  const twShrink = st => st && st.n >= 12 && isFinite(st.bias) ? st.bias * st.n / (st.n + 24) : 0;
  function twWeights(stats, avail, key) {
    const w = {}, known = avail.filter(m => stats[m] && stats[m][key] && stats[m][key].n >= 12 && isFinite(stats[m][key].mae));
    known.forEach(m => w[m] = 1 / (stats[m][key].mae ** 2 + 0.25));
    const fill = known.length ? known.reduce((a, m) => a + w[m], 0) / known.length : 1;
    avail.forEach(m => { if (w[m] == null) w[m] = fill; });
    const tot = avail.reduce((a, m) => a + w[m], 0) || 1; avail.forEach(m => w[m] /= tot); return w;
  }
  function twBlend(models, stats, nowMs) {
    const rows = {};
    for (const [mn, j] of Object.entries(models || {})) { if (!TW_MODELS.includes(mn) || !j || !j.hourly) continue;
      const H = j.hourly, off = (j.utc_offset_seconds || 0) * 1000;
      H.time.forEach((t, i) => { const ms = Date.parse(t + 'Z') - off; if (ms < nowMs - 3600e3 || H.temperature_2m[i] == null) return;
        (rows[ms] = rows[ms] || {})[mn] = {t: H.temperature_2m[i], td: (H.dew_point_2m || [])[i], p: (H.precipitation || [])[i], sn: (H.snowfall || [])[i],
          w: (H.wind_speed_10m || [])[i], cc: (H.cloud_cover || [])[i]}; }); }
    return Object.keys(rows).map(Number).sort((a, b) => a - b).map(ms => {
      const r = rows[ms], avail = Object.keys(r), L = Math.min(3, Math.max(1, Math.ceil((ms - nowMs) / 864e5))), w = twWeights(stats, avail, 't' + L);
      const corr = avail.map(m => r[m].t - twShrink((stats[m] || {})['t' + L]));
      const sum = (fn, mods = avail) => { let s = 0, W = 0; mods.forEach(m => { const v = fn(m); if (v == null || !isFinite(v)) return; s += w[m] * v; W += w[m]; }); return W ? s / W : null; };
      return {ms, L, n: avail.length, w,
        t: sum(m => r[m].t - twShrink((stats[m] || {})['t' + L])),
        td: sum(m => r[m].td == null ? null : r[m].td - twShrink((stats[m] || {}).td1)),
        wind: sum(m => r[m].w == null ? null : Math.max(0, r[m].w - twShrink((stats[m] || {}).w1))),
        p: sum(m => r[m].p), sn: sum(m => r[m].sn), cc: sum(m => r[m].cc),
        wet: sum(m => r[m].p == null ? null : (r[m].p >= 0.01 ? 1 : 0)),
        lo: Math.min(...corr), hi: Math.max(...corr),
        mt: Object.fromEntries(avail.map((m, i) => [m, corr[i]])), mp: Object.fromEntries(avail.map(m => [m, r[m].p ?? 0])), msn: Object.fromEntries(avail.map(m => [m, r[m].sn ?? 0]))};
    });
  }
  // daily highs (7 AM–7 PM) and the overnight low after each day (6 PM–9 AM), like NWS
  function twDaily(H, tz, days = 7) {
    const parts = ms => { const s = new Date(ms).toLocaleString('en-CA', {timeZone: tz, hour12: false}); return {d: s.slice(0, 10), h: +s.slice(12, 14) % 24}; };
    const by = {}; H.forEach(r => { const q = parts(r.ms); (by[q.d] = by[q.d] || []).push({...r, h: q.h}); });
    const keys = Object.keys(by).sort(), out = [];
    keys.forEach((k, i) => { const day = by[k], next = by[keys[i + 1]] || [];
      const dayH = day.filter(r => r.h >= 7 && r.h <= 19), night = day.filter(r => r.h >= 18).concat(next.filter(r => r.h <= 9));
      const hi = dayH.length >= 8 ? Math.max(...dayH.map(r => r.t)) : null, lo = night.length >= 10 ? Math.min(...night.map(r => r.t)) : null;
      const pm = day.map(r => r.p || 0).reduce((a, b) => a + b, 0), sn = day.map(r => r.sn || 0).reduce((a, b) => a + b, 0);
      const agree = day.length ? Math.max(...day.map(r => r.wet ?? 0)) : 0, cc = day.length ? day.reduce((a, r) => a + (r.cc ?? 50), 0) / day.length : 50;
      const spread = dayH.length ? Math.max(...dayH.map(r => r.hi)) - Math.min(...dayH.map(r => r.lo)) : null;
      if (hi != null || lo != null) out.push({key: k, hi, lo, p: pm, sn, agree, cc, n: Math.max(...day.map(r => r.n)), spread: dayH.length ? Math.max(...dayH.map(r => r.hi - r.lo)) : null});
    });
    return out.slice(0, days);
  }
  // honest check: blend the 1-day-ahead forecasts of the last week using only what was known before each day
  function twBacktest(acc, tz) {
    if (!acc || !acc.models) return null;
    const hours = {};   // utc hour -> {obs, m:{mn:fcstF}}
    for (const [mn, h] of Object.entries(acc.models)) { if (!TW_MODELS.includes(mn)) continue;
      h.time.forEach((t, i) => { const o = acc.obs[t.slice(0, 13)], f = (h.temperature_2m_previous_day1 || [])[i]; if (!o || f == null || Date.parse(t + 'Z') > Date.now()) return;
        const e = hours[t] = hours[t] || {obs: o.t * 9 / 5 + 32, m: {}}; e.m[mn] = f * 9 / 5 + 32; }); }
    const keys = Object.keys(hours).sort(), day = t => new Date(Date.parse(t + 'Z')).toLocaleDateString('en-CA', {timeZone: tz});
    const days = [...new Set(keys.map(day))], err = {blend: []};
    days.forEach((d, di) => {
      const past = keys.filter(t => days.indexOf(day(t)) < di), stats = {};
      TW_MODELS.forEach(m => { const e = past.filter(t => hours[t].m[m] != null).map(t => hours[t].m[m] - hours[t].obs);
        if (e.length) stats[m] = {t1: {n: e.length, bias: e.reduce((a, b) => a + b, 0) / e.length, mae: e.reduce((a, b) => a + Math.abs(b), 0) / e.length}}; });
      keys.filter(t => day(t) === d).forEach(t => { const hh = hours[t], avail = Object.keys(hh.m); if (avail.length < 2) return;
        const w = twWeights(stats, avail, 't1'); let b = 0; avail.forEach(m => b += w[m] * (hh.m[m] - twShrink((stats[m] || {}).t1)));
        err.blend.push(Math.abs(b - hh.obs)); avail.forEach(m => (err[m] = err[m] || []).push(Math.abs(hh.m[m] - hh.obs))); });
    });
    const mae = a => a && a.length ? a.reduce((x, y) => x + y, 0) / a.length : null;
    const res = {n: err.blend.length, blend: mae(err.blend)}; TW_MODELS.forEach(m => res[m] = mae(err[m])); return res.n >= 24 ? res : null;
  }
  const twIcon = r => { const sn = r.sn >= 0.1, wet = r.agree >= 0.5 && r.p >= 0.02;
    return icon(wet ? (sn && r.p < r.sn / 6 ? 'Snow' : sn ? 'Rain and Snow' : 'Rain') : r.cc > 75 ? 'Cloudy' : r.cc > 35 ? 'Partly Cloudy' : 'Sunny', true); };
  let twChart = {};
  function renderTimberwolf(box, opt) {
    // opt: {name, tz, models, acc, nws (periods), nowMs, chartId, record (scored rows, Olathe only)}
    if (!box) return;
    const stats = opt.acc ? scoreAccuracy(opt.acc) : {}, H = twBlend(opt.models, stats, opt.nowMs || Date.now());
    if (H.length < 24) { box.innerHTML = '<div class="muted">Not enough model data to build the Timberwolf forecast right now.</div>'; return; }
    const conf = twConfidence(H, stats, opt.tz, {soundings: opt.soundings}), cfBy = Object.fromEntries(conf.map(c => [c.key, c]));
    try { renderConfidence(opt.confBox, conf, opt.name); } catch (e) { if (opt.confBox) opt.confBox.innerHTML = `<div class="muted">Couldn't work out confidence (${esc(e.message)}).</div>`; }
    try { renderPlanner(opt.planBox, H, opt); } catch (e) { if (opt.planBox) opt.planBox.innerHTML = `<div class="muted">Couldn't build the planner (${esc(e.message)}).</div>`; }
    try { renderSchool(opt.schoolBox, H, opt); } catch (e) { if (opt.schoolBox) opt.schoolBox.innerHTML = `<div class="muted">Couldn't build the morning-commute outlook (${esc(e.message)}).</div>`; }
    const days = twDaily(H, opt.tz), bt = twBacktest(opt.acc, opt.tz), f0 = v => v == null || !isFinite(v) ? '–' : Math.round(v), f1 = v => v == null || !isFinite(v) ? '–' : v.toFixed(1);
    const dl = k => { const d = new Date(k + 'T12:00:00Z'); return {w: d.toLocaleDateString('en-US', {weekday: 'short', timeZone: 'UTC'}), md: d.toLocaleDateString('en-US', {month: 'short', day: 'numeric', timeZone: 'UTC'})}; };
    const nwsFor = k => { const ps = opt.nws || []; const dk = iso => new Date(iso).toLocaleDateString('en-CA', {timeZone: opt.tz});
      const d = ps.find(q => q.is_day && dk(q.start) === k), n = ps.find(q => !q.is_day && dk(q.start) === k); return {hi: d ? d.temp_f : null, lo: n ? n.temp_f : null}; };
    const s1 = TW_MODELS.filter(m => stats[m] && stats[m].t1), w1 = twWeights(stats, TW_MODELS.filter(m => (opt.models || {})[m]), 't1');
    const why = TW_MODELS.filter(m => (opt.models || {})[m]).map(m => { const st = (stats[m] || {}).t1, b = twShrink(st);
      return `<tr><td style="color:${MCOL[m]};font-weight:700">${m}</td><td>${Math.round(w1[m] * 100)}%</td>` +
        ['t2', 't3'].map(k => { const ws = twWeights(stats, TW_MODELS.filter(x => (opt.models || {})[x] && (x !== 'HRRR' || k === 't2')), k); return `<td>${ws[m] == null ? '–' : Math.round(ws[m] * 100) + '%'}</td>`; }).join('') +
        `<td>${st ? f1(st.mae) + '°F' : '<span class="muted">no data yet</span>'}</td><td>${Math.abs(b) < 0.3 ? '<span class="muted">none needed</span>' : `${b > 0 ? '−' : '+'}${f1(Math.abs(b))}°F <span class="muted">(runs ${b > 0 ? 'warm' : 'cold'})</span>`}</td></tr>`; }).join('');
    const best = bt ? TW_MODELS.filter(m => bt[m] != null).sort((a, b) => bt[a] - bt[b])[0] : null;
    const btLine = bt ? (bt.blend <= bt[best] + 0.05
      ? `Over the last week, a day ahead, this blend missed the real temperature by <b>${f1(bt.blend)}°F</b> on average, vs. ${f1(bt[best])}°F for the best single model (${best})${TW_MODELS.filter(m => bt[m] != null && m !== best).map(m => `, ${f1(bt[m])}°F ${m}`).join('')}.`
      : `Over the last week, a day ahead, this blend missed by <b>${f1(bt.blend)}°F</b> on average; ${best} alone did a bit better (${f1(bt[best])}°F). The weights adjust as the scores change.`) : '';
    const rec = (opt.record || []).filter(r => r.obs != null && r.tw != null && r.nws != null && r.lead === 1);
    let recLine = '';
    if (opt.record) {
      if (rec.length) { const tw = rec.reduce((a, r) => a + Math.abs(r.tw - r.obs), 0) / rec.length, nw = rec.reduce((a, r) => a + Math.abs(r.nws - r.obs), 0) / rec.length;
        const wins = rec.filter(r => Math.abs(r.tw - r.obs) < Math.abs(r.nws - r.obs)).length, ties = rec.filter(r => Math.abs(r.tw - r.obs) === Math.abs(r.nws - r.obs)).length;
        recLine = `<div class="stat" style="margin-top:12px"><b>Timberwolf vs. the National Weather Service</b> (highs and lows forecast a day ahead, checked against the Olathe airport):
          Timberwolf was closer <b>${wins}</b> time${wins === 1 ? '' : 's'}, NWS <b>${rec.length - wins - ties}</b>${ties ? `, tied ${ties}` : ''}.
          Average miss: Timberwolf <b>${f1(tw)}°F</b>, NWS <b>${f1(nw)}°F</b> <span class="muted">(${rec.length} checks since ${dl(rec[0].target).md})</span></div>`; }
      else recLine = `<div class="stat muted" style="margin-top:12px">Timberwolf vs. the National Weather Service: both forecasts are saved every afternoon and scored against the Olathe airport once each day is over. The first results appear after the first full day.</div>`;
    }
    const cid = opt.chartId;
    box.innerHTML = `<div class="muted" style="margin-bottom:10px">Our own forecast for ${opt.name}: HRRR, GFS and ECMWF blended together, each corrected for how it has been running lately at ${opt.station || 'the nearest airport'} and weighted by how accurate it has been. NWS shown underneath for comparison.</div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:10px">${days.map(d => { const n = nwsFor(d.key), l = dl(d.key);
        return `<div class="day" style="cursor:default"><div style="font-weight:700">${l.w}</div><div class="muted" style="font-size:12px">${l.md}</div><div class="ic">${twIcon(d)}</div>
          <div><span class="hi">${f0(d.hi)}°</span> <span class="lo">${f0(d.lo)}°</span></div>
          <div class="pop" style="min-height:18px">${d.agree >= 0.34 && d.p >= 0.01 ? `${d.sn >= 0.1 ? '❄ ' + f1(d.sn) + '"' : '💧 ' + d.p.toFixed(2) + '"'} · ${Math.round(d.agree * d.n)}/${d.n} models` : '<span class="muted">dry</span>'}</div>
          <div class="sm" style="min-height:0;margin-top:4px">NWS ${f0(n.hi)}° / ${f0(n.lo)}°</div>
          ${cfBy[d.key] ? `<div style="font-size:11px;margin-top:6px;color:${cfBy[d.key].color}" title="How sure we are (see the next section)">● ${cfBy[d.key].label} confidence</div>` : ''}</div>`; }).join('')}</div>
      <div class="chart" style="height:260px;margin-top:14px"><canvas id="${cid}"></canvas></div>
      <div class="muted" style="font-size:12px;margin-top:4px">Line = Timberwolf temperature; shaded band = the range of the corrected models (narrow = they agree).</div>
      ${btLine ? `<div style="margin-top:12px">${btLine}</div>` : ''}
      ${recLine}
      <details style="margin-top:12px"><summary style="cursor:pointer;color:#ffb347">How the blend is built right now</summary>
        <div style="overflow-x:auto;margin-top:8px"><table><tr><th>Model</th><th>Weight, 1 day</th><th>2 days</th><th>3+ days</th><th>Recent miss (1 day)</th><th>Correction</th></tr>${why}</table></div>
        <div class="muted" style="font-size:12px;margin-top:6px">Weights come from each model's average temperature miss over the last 7 days (bigger miss = less say). Corrections remove each model's recent warm or cold lean, scaled down when there's little data. HRRR only reaches 2 days ahead.</div></details>`;
    if (twChart[cid]) twChart[cid].destroy();
    const lbl = H.map(r => new Date(r.ms).toLocaleString('en-US', {timeZone: opt.tz, weekday: 'short', hour: 'numeric'}));
    twChart[cid] = new Chart(document.getElementById(cid), {type: 'line', data: {labels: lbl, datasets: [
      {label: 'Model range (high)', data: H.map(r => r.hi), borderWidth: 0, pointRadius: 0, backgroundColor: 'rgba(255,179,71,.18)', fill: '+1'},
      {label: 'Model range (low)', data: H.map(r => r.lo), borderWidth: 0, pointRadius: 0},
      {label: 'Timberwolf temp (°F)', data: H.map(r => r.t), borderColor: '#ffb347', borderWidth: 2.4, pointRadius: 0, tension: .3},
      {label: 'Timberwolf dew point (°F)', data: H.map(r => r.td), borderColor: '#51cf66', borderWidth: 1.4, pointRadius: 0, tension: .3, borderDash: [5, 4]}]},
      options: {maintainAspectRatio: false, interaction: {mode: 'index', intersect: false},
        plugins: {legend: {position: 'bottom', labels: {filter: i => !i.text.startsWith('Model range')}}, tooltip: {filter: i => !i.dataset.label.startsWith('Model range')}},
        scales: {x: {ticks: {maxTicksLimit: 14}}, y: {title: {display: true, text: '°F'}}}}});
  }
  // Olathe & Gardner page: same engine, nearest airport KOJC, plus the saved Timberwolf-vs-NWS record
  (() => {
    const box = document.getElementById('twKC'); if (!box) return;
    const P0 = {id: 'kc', lat: 38.8814, lon: -94.8191, name: 'Olathe'};
    let started = false;
    const go = async force => {
      box.innerHTML = '<div class="muted">Building the Timberwolf forecast…</div>';
      try {
        const ck = 'tw_twkc', c = LS(ck);
        const models = !force && c && Date.now() - c.t < 30 * 60e3 ? c.d : await modelData(P0.lat, P0.lon);
        if (!c || force || Date.now() - c.t >= 30 * 60e3) LS(ck, {t: Date.now(), d: models});
        let acc = null; try { acc = await loadAccuracy(P0, 'KOJC', force); } catch (e) { }
        // sounding precip type per model per day from the 48-hour outlook (only while it's precipitating)
        const snd = {}; Object.entries(typeof OUTLOOK !== 'undefined' ? OUTLOOK : {}).forEach(([m, o]) => (o.rows || []).forEach(r => {
          if (!r.sounding_ptype || !(r.qpf_step_in >= 0.01)) return; const k = new Date(r.valid_utc).toLocaleDateString('en-CA', {timeZone: 'America/Chicago'});
          (snd[k] = snd[k] || {}); if (!snd[k][m]) snd[k][m] = r.sounding_ptype; }));
        renderTimberwolf(box, {name: 'Olathe', station: 'KOJC (Olathe)', tz: 'America/Chicago', models, acc, nws: (NWS.Olathe || {}).periods, chartId: 'twChartKC', record: TWREC,
          confBox: document.getElementById('cfKC'), soundings: snd, planBox: document.getElementById('plKC'), nwsHourly: (NWS.Olathe || {}).hourly, lat: 38.8814, lon: -94.8191,
          schoolBox: document.getElementById('scKC'), districts: DISTRICTS});
      } catch (e) { box.innerHTML = `<div class="muted">Couldn't build the Timberwolf forecast (${esc(e.message)}). <a href="#" style="color:#74c0fc">Try again</a></div>`;
        box.querySelector('a').onclick = ev => { ev.preventDefault(); go(true); }; }
    };
    const start = () => { if (!started) { started = true; go(false); } };
    if ('IntersectionObserver' in window) { const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { io.disconnect(); start(); } }, {rootMargin: '800px'}); io.observe(box); }
    else start();
  })();

  // ---------- "How sure are we?" confidence meter ----------
  // Per day: how much the corrected models disagree (temps, rain/no rain, snow totals, rain-vs-snow near freezing),
  // how well they've been doing here lately, and how far out it is. Reasons are written out with real numbers.
  function twConfidence(H, stats, tz, opt = {}) {
    const parts = ms => { const s = new Date(ms).toLocaleString('en-CA', {timeZone: tz, hour12: false}); return {d: s.slice(0, 10), h: +s.slice(12, 14) % 24}; };
    const by = {}; H.forEach(r => { const q = parts(r.ms); (by[q.d] = by[q.d] || []).push({...r, h: q.h}); });
    const keys = Object.keys(by).sort(), out = [], f0 = v => Math.round(v), f1 = v => v.toFixed(1);
    const nowMs = opt.nowMs || Date.now();
    keys.forEach((k, i) => {
      const day = by[k], next = by[keys[i + 1]] || [], mods = TW_MODELS.filter(m => day.some(r => r.mt && r.mt[m] != null));
      if (!mods.length) return;
      const per = {};
      mods.forEach(m => { const dh = day.filter(r => r.h >= 7 && r.h <= 19 && r.mt[m] != null), nt = day.filter(r => r.h >= 18).concat(next.filter(r => r.h <= 9)).filter(r => r.mt && r.mt[m] != null);
        per[m] = {hi: dh.length >= 8 ? Math.max(...dh.map(r => r.mt[m])) : null, lo: nt.length >= 10 ? Math.min(...nt.map(r => r.mt[m])) : null,
          p: day.reduce((a, r) => a + ((r.mp || {})[m] || 0), 0), sn: day.reduce((a, r) => a + ((r.msn || {})[m] || 0), 0),
          wetT: day.filter(r => ((r.mp || {})[m] || 0) >= 0.01).map(r => r.mt[m])}; });
      const reasons = [], pen = [];
      // temperatures
      const rng = key => { const v = mods.filter(m => per[m][key] != null).map(m => [m, per[m][key]]); if (v.length < 2) return null;
        v.sort((a, b) => a[1] - b[1]); return {lo: v[0], hi: v[v.length - 1], sp: v[v.length - 1][1] - v[0][1]}; };
      const rh = rng('hi'), rl = rng('lo'), sp = Math.max(rh ? rh.sp : 0, rl ? rl.sp : 0);
      const T = clampN(1 - (sp - 2) / 10, 0.12, 1);
      if (rh && rh.sp >= 4) reasons.push([rh.sp, `Highs range from ${f0(rh.lo[1])}° (${rh.lo[0]}) to ${f0(rh.hi[1])}° (${rh.hi[0]}).`]);
      else if (rl && rl.sp >= 4) reasons.push([rl.sp, `Overnight lows range from ${f0(rl.lo[1])}° (${rl.lo[0]}) to ${f0(rl.hi[1])}° (${rl.hi[0]}).`]);
      else if (rh) reasons.push([0, `The models agree on the high within ${Math.max(1, f0(rh.sp))}° (${f0(rh.lo[1])}–${f0(rh.hi[1])}°).`]);
      // rain / no rain
      const wet = mods.filter(m => per[m].p >= 0.02), dry = mods.filter(m => per[m].p < 0.02), all = n => n === 2 ? 'Both' : `All ${n}`;
      const amt = (a, b) => Math.abs(a - b) < 0.01 ? `${a.toFixed(2)}"` : `${a.toFixed(2)}–${b.toFixed(2)}"`;
      let W = 1;
      if (wet.length && dry.length) { const f = wet.length / mods.length; W = Math.min(W, 1 - 0.8 * (1 - Math.abs(2 * f - 1)) - 0.15);
        reasons.push([9, `Only ${wet.length} of ${mods.length} models ${wet.length === 1 ? 'shows' : 'show'} ${wet.some(m => per[m].sn >= 0.1) ? 'precipitation' : 'rain'} (${dry.join(' and ')} ${dry.length > 1 ? 'stay' : 'stays'} dry).`]); }
      else if (wet.length > 1) { const ps = wet.map(m => per[m].p), mx = Math.max(...ps), mn = Math.min(...ps);
        if (mx >= 0.15 && mx / Math.max(mn, 0.02) >= 3) { W = Math.min(W, 0.7); reasons.push([6, `${all(wet.length)} models show precipitation, but amounts range from ${mn.toFixed(2)}" to ${mx.toFixed(2)}".`]); }
        else reasons.push([1, `${all(wet.length)} models show precipitation (${amt(mn, mx)}).`]); }
      else if (!wet.length && mods.length > 1) reasons.push([0, `${all(mods.length)} models keep it dry.`]);
      // snow totals
      const sn = mods.map(m => [m, per[m].sn]).sort((a, b) => a[1] - b[1]);
      if (sn[sn.length - 1][1] >= 0.5 && sn.length > 1) { const r = sn[sn.length - 1][1] - sn[0][1];
        const lopsided = sn[0][1] < 0.35 * sn[sn.length - 1][1];
        if (r >= 1.5 || (lopsided && r >= 0.8)) { W = Math.min(W, clampN(1 - (r - 1) / 6, 0.15, 1), lopsided ? 0.6 : 1); reasons.push([8 + r, `Snow totals range from ${f1(sn[0][1])}" (${sn[0][0]}) to ${f1(sn[sn.length - 1][1])}" (${sn[sn.length - 1][0]}).`]); }
        else reasons.push([2, `The models agree on about ${f1((sn[0][1] + sn[sn.length - 1][1]) / 2)}" of snow.`]); }
      // rain vs. snow near freezing
      const wt = mods.flatMap(m => per[m].wetT);
      if (wt.length >= 3) { const a = Math.min(...wt), b = Math.max(...wt);
        if (a <= 36 && b >= 30) { W = Math.min(W, 0.65); reasons.push([7, `Temperatures sit near freezing (${f0(a)}–${f0(b)}°) while it's precipitating, so rain vs. snow vs. ice is a close call.`]); } }
      // what the site's own model soundings say (Olathe page only)
      if (opt.soundings && wet.length) { const st = opt.soundings[k];
        if (st) { const kinds = Object.entries(st).map(([m, t]) => [m, t.includes('sleet') ? 'sleet' : t.includes('freezing') ? 'freezing rain' : t.includes('snow') ? 'snow' : 'rain']);
          const set = [...new Set(kinds.map(x => x[1]))];
          if (set.length > 1) { W = Math.min(W, 0.55); reasons.push([10, `The model soundings disagree on precip type (${kinds.map(([m, t]) => `${m}: ${t}`).join(', ')}), a sign of a warm layer aloft that's hard to pin down.`]); }
          else if (set[0] !== 'rain' && kinds.length > 1) reasons.push([3, `The model soundings agree it would fall as ${set[0]}.`]); } }
      // recent skill and lead time
      const L = Math.min(3, Math.max(1, Math.ceil((Date.parse(k + 'T18:00:00Z') - nowMs) / 864e5))), maes = mods.map(m => ((stats[m] || {})['t' + L] || {}).mae).filter(v => isFinite(v));
      const mae = maes.length ? maes.reduce((a, b) => a + b, 0) / maes.length : null, K = mae == null ? 0.85 : clampN(1 - (mae - 2) / 5, 0.3, 1);
      if (mae != null && mae >= 3.5) reasons.push([5, `The models have been missing by about ${f0(mae)}° here lately, so even close agreement is less certain.`]);
      const ahead = Math.round((Date.parse(k + 'T12:00:00Z') - nowMs) / 864e5), Lm = ahead <= 2 ? 1 : ahead === 3 ? 0.95 : ahead === 4 ? 0.9 : ahead === 5 ? 0.85 : 0.8;
      if (ahead >= 4) reasons.push([4, `${ahead} days out, so forecasts naturally get shakier.`]);
      if (mods.length === 1) reasons.push([4, `Only ${mods[0]} reaches this far, so there's nothing to compare it against.`]);
      const score = Math.round(clampN(100 * Math.pow(T, 0.35) * Math.pow(K, 0.2) * Math.pow(clampN(W, 0.05, 1), 0.45) * Lm * (mods.length === 1 ? 0.8 : 1), 5, 99));
      out.push({key: k, score, label: score >= 75 ? 'High' : score >= 50 ? 'Medium' : 'Low', color: score >= 75 ? '#51cf66' : score >= 50 ? '#ffd43b' : '#ff6b6b',
        reasons: reasons.sort((a, b) => b[0] - a[0]).slice(0, 3).map(x => x[1])});
    });
    return out;
  }
  const clampN = (v, a, b) => Math.max(a, Math.min(b, v));
  function renderConfidence(box, conf, name) {
    if (!box) return;
    if (!conf.length) { box.innerHTML = '<div class="muted">Not enough model data to judge confidence right now.</div>'; return; }
    const dl = k => new Date(k + 'T12:00:00Z').toLocaleDateString('en-US', {weekday: 'short', month: 'short', day: 'numeric', timeZone: 'UTC'});
    const near = conf.slice(0, 3).filter(c => c.score != null), low = conf.filter(c => c.label === 'Low');
    box.innerHTML = `<div class="muted" style="margin-bottom:10px">How much to trust the forecast for ${esc(name)}, day by day. We check how much the models disagree, how well they've been doing here lately, and how far out it is.</div>
      <div style="font-size:15px;margin-bottom:12px">${low.length === conf.length ? '<b style="color:#ff6b6b">The models disagree a lot this week.</b> ' : low.length ? `<b style="color:#ff6b6b">Least certain:</b> ${low.map(c => dl(c.key).split(',')[0]).join(', ')}. ` : ''}<b style="color:${conf[0].color}">${conf[0].label}</b> confidence for ${dl(conf[0].key).split(',')[0]}${conf[1] ? `, <b style="color:${conf[1].color}">${conf[1].label.toLowerCase()}</b> for ${dl(conf[1].key).split(',')[0]}` : ''}.</div>
      <div style="display:grid;gap:10px">${conf.map(c => `<div class="stat" style="display:grid;grid-template-columns:minmax(110px,150px) minmax(140px,240px) 1fr;gap:14px;align-items:center" data-cf>
        <div><b>${dl(c.key)}</b></div>
        <div><div style="display:flex;justify-content:space-between;font-size:13px"><b style="color:${c.color}">${c.label}</b><span class="muted">${c.score}/100</span></div>
          <div style="height:8px;background:#263445;border-radius:4px;margin-top:4px;overflow:hidden"><div style="height:100%;width:${c.score}%;background:${c.color};border-radius:4px"></div></div></div>
        <div style="font-size:14px;line-height:1.45">${c.reasons.map(r => `<div>• ${esc(r)}</div>`).join('')}</div></div>`).join('')}</div>`;
  }

  // ---------- Model leaderboard: who has been closest on the daily high and low ----------
  const LB = {TW: ['Timberwolf', '#ffd43b'], HRRR: ['HRRR', '#ff9f1c'], GFS: ['GFS', '#51cf66'], ECMWF: ['ECMWF', '#b197fc'], NWS: ['NWS', '#74c0fc']};
  const lbHiLo = (series, tz) => {     // series: [[ms, valueF]] -> {date: {high, low}} (7 AM-7 PM highs, 6 PM-9 AM overnight lows)
    const parts = ms => { const s = new Date(ms).toLocaleString('en-CA', {timeZone: tz, hour12: false}); return {d: s.slice(0, 10), h: +s.slice(12, 14) % 24}; };
    const by = {}; series.forEach(([ms, v]) => { if (v == null || !isFinite(v)) return; const q = parts(ms); (by[q.d] = by[q.d] || []).push([q.h, v]); });
    const keys = Object.keys(by).sort(), out = {};
    keys.forEach((k, i) => { const day = by[k].filter(([h]) => h >= 7 && h <= 19), night = by[k].filter(([h]) => h >= 18).concat((by[keys[i + 1]] || []).filter(([h]) => h <= 9));
      out[k] = {high: day.length >= 8 ? Math.max(...day.map(x => x[1])) : null, low: night.length >= 10 ? Math.min(...night.map(x => x[1])) : null}; });
    return out;
  };
  // rows: [{target, kind, obs, tw, nws, hrrr, gfs, ecmwf}] -> [{date, miss: {E: avg |err|}, err: {E: {high, low}}}]
  function lbDays(rows) {
    const by = {}; rows.forEach(r => { if (r.obs == null) return; const d = by[r.target] = by[r.target] || {date: r.target, err: {}};
      [['TW', r.tw], ['HRRR', r.hrrr], ['GFS', r.gfs], ['ECMWF', r.ecmwf], ['NWS', r.nws]].forEach(([e, v]) => { if (v == null || !isFinite(v)) return;
        (d.err[e] = d.err[e] || {})[r.kind] = Math.round(v) - Math.round(r.obs); }); });
    return Object.values(by).sort((a, b) => a.date.localeCompare(b.date)).map(d => { d.miss = {};
      Object.entries(d.err).forEach(([e, x]) => { const v = Object.values(x).map(Math.abs); d.miss[e] = v.reduce((a, b) => a + b, 0) / v.length; }); return d; })
      .filter(d => Object.keys(d.miss).length >= 2);
  }
  function lbStand(days) {
    const st = {};
    days.forEach(d => { const es = Object.keys(d.miss), best = Math.min(...es.map(e => d.miss[e]));
      es.forEach(e => { const s = st[e] = st[e] || {e, n: 0, sum: 0, wins: 0, nailed: 0, kinds: 0};
        s.n++; s.sum += d.miss[e]; if (d.miss[e] <= best + 1e-9) s.wins++;
        Object.values(d.err[e]).forEach(v => { s.kinds++; if (Math.abs(v) <= 2) s.nailed++; }); }); });
    return Object.values(st).map(s => ({...s, avg: s.sum / s.n, pct: s.kinds ? 100 * s.nailed / s.kinds : 0}))
      .sort((a, b) => (b.wins / b.n) - (a.wins / a.n) || a.avg - b.avg);
  }
  function lbStreaks(days) {
    const out = [];
    Object.keys(LB).forEach(e => {
      const seq = days.filter(d => d.err[e] && d.err[e].high != null).map(d => d.err[e].high); if (seq.length < 3) return;
      let nail = 0; for (let i = seq.length - 1; i >= 0 && Math.abs(seq[i]) <= 2; i--) nail++;
      let cold = 0; for (let i = seq.length - 1; i >= 0 && seq[i] <= -2; i--) cold++;
      let warm = 0; for (let i = seq.length - 1; i >= 0 && seq[i] >= 2; i--) warm++;
      if (nail >= 3) out.push([nail + 0.5, `🔥 <b style="color:${LB[e][1]}">${LB[e][0]}</b> has nailed the high (within 2°) <b>${nail} days running</b>.`]);
      if (cold >= 3) out.push([cold, `🧊 <b style="color:${LB[e][1]}">${LB[e][0]}</b>'s highs have been too cold <b>${cold} days straight</b>.`]);
      if (warm >= 3) out.push([warm, `🌡️ <b style="color:${LB[e][1]}">${LB[e][0]}</b>'s highs have been too warm <b>${warm} days straight</b>.`]);
    });
    return out.sort((a, b) => b[0] - a[0]).slice(0, 3).map(x => x[1]);
  }
  function renderLeaderboard(box, allDays, opt) {
    if (!box) return;
    if (allDays.length < 2) { box.innerHTML = `<div class="muted">The leaderboard needs a couple of finished days of results. Check back tomorrow.</div>`; return; }
    const lastD = allDays[allDays.length - 1].date, cut = n => { const t = new Date(lastD + 'T12:00:00Z'); t.setUTCDate(t.getUTCDate() - n + 1); return t.toISOString().slice(0, 10); };
    const periods = opt.weekOnly ? [['week', 'Last 7 days', 7]] : [['week', 'Last 7 days', 7], ['month', 'Last 30 days', 30], ['all', 'All time', 9999]];
    let per = 'week';
    const dl = k => new Date(k + 'T12:00:00Z').toLocaleDateString('en-US', {weekday: 'short', month: 'short', day: 'numeric', timeZone: 'UTC'});
    const draw = () => {
      const P = periods.find(p => p[0] === per), days = allDays.filter(d => d.date >= cut(P[2])), st = lbStand(days), wk = lbStand(allDays.filter(d => d.date >= cut(7)));
      const top = wk.filter(s => s.n >= Math.min(4, allDays.filter(d => d.date >= cut(7)).length))[0], streaks = lbStreaks(allDays);
      const name = e => `<b style="color:${LB[e][1]}">${LB[e][0]}</b>`;
      const share = top ? `${LB[top.e][0]} is the Timberwolf Wx forecast of the week in ${opt.place}: closest on ${top.wins} of ${top.n} days, average miss ${top.avg.toFixed(1)}°F.` : '';
      box.innerHTML = `<div class="muted" style="margin-bottom:10px">Who has been closest on the daily high and overnight low at ${esc(opt.station)}, judged a day ahead.
          ${opt.note || ''}</div>
        ${top ? `<div style="font-size:18px;margin-bottom:8px">🏆 Forecast of the week: ${name(top.e)} <span class="muted" style="font-size:14px">closest on ${top.wins} of ${top.n} days · average miss ${top.avg.toFixed(1)}°F</span></div>` : ''}
        ${streaks.map(s => `<div style="margin-bottom:4px">${s}</div>`).join('')}
        <div class="simbar" style="margin:12px 0 8px">${periods.map(p => `<button class="btn${p[0] === per ? ' on' : ''}" data-lb="${p[0]}">${p[1]}</button>`).join('')}
          ${share ? '<button class="btn" data-share>📤 Share</button>' : ''}<span class="muted" data-shared style="font-size:13px"></span></div>
        <div style="overflow-x:auto"><table><tr><th>#</th><th style="text-align:left">Forecast</th><th>Days closest</th><th>Average miss</th><th>Within 2°</th><th>Days scored</th></tr>
          ${st.map((s, i) => `<tr><td>${['🥇', '🥈', '🥉'][i] || i + 1}</td><td style="text-align:left">${name(s.e)}</td><td>${s.wins} <span class="muted">(${Math.round(100 * s.wins / s.n)}%)</span></td>
            <td>${s.avg.toFixed(1)}°F</td><td>${Math.round(s.pct)}%</td><td>${s.n}</td></tr>`).join('')}</table></div>
        <div class="muted" style="font-size:12px;margin-top:6px">A day's score is the average miss on that day's high and overnight low. "Days closest" counts ties for everyone tied.${opt.nwsNote ? ' ' + opt.nwsNote : ''}</div>
        <h2 style="margin-top:18px">Daily winners</h2>
        <div style="display:flex;gap:6px;overflow-x:auto;padding-bottom:6px">${allDays.slice(-14).reverse().map(d => { const best = Math.min(...Object.values(d.miss)), w = Object.keys(d.miss).filter(e => d.miss[e] <= best + 1e-9);
          return `<div class="stat" style="min-width:104px;text-align:center"><div style="font-size:12px" class="muted">${dl(d.date)}</div>
            <div style="font-weight:700;margin-top:3px">${w.map(name).join(' / ')}</div><div class="muted" style="font-size:12px">missed by ${best.toFixed(1)}°</div></div>`; }).join('')}</div>`;
      box.querySelectorAll('[data-lb]').forEach(b => b.onclick = () => { per = b.dataset.lb; draw(); });
      const sb = box.querySelector('[data-share]');
      if (sb) sb.onclick = async () => { const url = location.href.split('#')[0], txt = share;
        try { if (navigator.share) { await navigator.share({title: 'Timberwolf Wx', text: txt, url}); return; }
          await navigator.clipboard.writeText(`${txt} ${url}`); box.querySelector('[data-shared]').textContent = 'Copied! Paste it anywhere.'; }
        catch (e) { box.querySelector('[data-shared]').textContent = txt; } };
    };
    draw();
  }
  // a city's week, from the 7 days of archived forecasts the accuracy check already downloads
  function cityLbDays(acc, tz) {
    if (!acc || !acc.models) return [];
    const obs = Object.entries(acc.obs).map(([k, o]) => [Date.parse(k + ':00:00Z'), o.t * 9 / 5 + 32]), real = lbHiLo(obs, tz);
    const ser = {}, now = Date.now();
    for (const [mn, h] of Object.entries(acc.models)) { if (!TW_MODELS.includes(mn)) continue;
      ser[mn] = h.time.map((t, i) => [Date.parse(t + 'Z'), (h.temperature_2m_previous_day1 || [])[i] == null ? null : h.temperature_2m_previous_day1[i] * 9 / 5 + 32]).filter(x => x[0] <= now); }
    // Timberwolf as it would have been built each day (weights from the 7 days before it only)
    const obsBy = Object.fromEntries(obs), tws = [], dk = new Map(), dayOf = ms => { let d = dk.get(ms); if (d === undefined) { d = new Date(ms).toLocaleDateString('en-CA', {timeZone: tz}); dk.set(ms, d); } return d; };
    const vals = {}; TW_MODELS.forEach(m => (ser[m] || []).forEach(([t, v]) => { if (v != null) (vals[t] = vals[t] || {})[m] = v; }));
    const hours = Object.keys(vals).map(Number).sort((a, b) => a - b), days = [...new Set(hours.map(dayOf))].sort();
    days.forEach(d => {
      const start = hours.find(t => dayOf(t) === d), stats = {};
      TW_MODELS.forEach(m => { const e = []; hours.forEach(t => { if (t < start && start - t <= 7 * 864e5 && vals[t][m] != null && obsBy[t] != null) e.push(vals[t][m] - obsBy[t]); });
        if (e.length) stats[m] = {t1: {n: e.length, bias: e.reduce((a, b) => a + b, 0) / e.length, mae: e.reduce((a, b) => a + Math.abs(b), 0) / e.length}}; });
      hours.forEach(t => { if (dayOf(t) !== d) return; const av = Object.keys(vals[t]); const w = twWeights(stats, av, 't1');
        tws.push([t, av.reduce((a, m) => a + w[m] * (vals[t][m] - twShrink((stats[m] || {}).t1)), 0)]); });
    });
    const hl = {TW: lbHiLo(tws, tz)}; Object.entries(ser).forEach(([m, s]) => hl[m] = lbHiLo(s, tz));
    const rows = [];
    Object.entries(real).forEach(([d, o]) => ['high', 'low'].forEach(kind => { if (o[kind] == null) return;
      rows.push({target: d, kind, obs: o[kind], tw: (hl.TW[d] || {})[kind], hrrr: (hl.HRRR && hl.HRRR[d] || {})[kind], gfs: (hl.GFS && hl.GFS[d] || {})[kind], ecmwf: (hl.ECMWF && hl.ECMWF[d] || {})[kind]}); }));
    return lbDays(rows);
  }
  // Olathe page: the full saved record
  (() => {
    const box = document.getElementById('lbKC'); if (!box) return;
    try { renderLeaderboard(box, lbDays((typeof TWREC !== 'undefined' ? TWREC : []).filter(r => +r.lead === 1)), {place: 'Olathe', station: 'the Olathe airport (KOJC)',
      nwsNote: 'The NWS joins from the first day Timberwolf Wx started saving its forecast; earlier days were rebuilt from the model forecast archive.'}); }
    catch (e) { box.innerHTML = `<div class="muted">Couldn't build the leaderboard (${esc(e.message)}).</div>`; }
  })();

  // ---------- Radar + rain timing ----------
  // Past hour: NWS NEXRAD mosaic tiles from the Iowa Environmental Mesonet (5-minute steps).
  // Next 3 hours: HRRR forecast radar tiles from IEM (15-minute steps), labelled as forecast.
  // "Rain starts at...": Open-Meteo's 15-minute HRRR precipitation for each point.
  const IEM_TMS = 'https://mesonet.agron.iastate.edu/cache/tile.py/1.0.0/';
  const radarMaps = {};
  // HRRR forecast radar comes on a 3 km grid. Each tile is resampled smoothly to that grid, then (when the server
  // allows pixel access) the edges are made crisp again and colors snapped back to the radar color bands, giving
  // smooth, rounded, sharp-edged shapes. Finished tiles are kept (compressed) so looping doesn't redo the work.
  const smoothCache = new Map(); let smoothNoCors = false;
  const SmoothTiles = (typeof L !== 'undefined') ? L.GridLayer.extend({
    initialize(url, options) { this._url = url; L.GridLayer.prototype.initialize.call(this, options); },
    createTile(c, done) {
      const tile = document.createElement('canvas'); tile.width = tile.height = 256; const g = tile.getContext('2d');
      const url = this._url.replace('{z}', c.z).replace('{x}', c.x).replace('{y}', c.y), lat = this.options.lat || 38;
      const cached = smoothCache.get(url);
      if (cached) { const im = new Image(); im.onload = () => { g.drawImage(im, 0, 0); done(null, tile); }; im.src = cached; return tile; }
      const mpp = 156543.03 * Math.cos(lat * Math.PI / 180) / Math.pow(2, c.z), box = Math.max(1, 3000 / mpp);
      const step = (src, size) => { const c2 = document.createElement('canvas'); c2.width = c2.height = size; const g2 = c2.getContext('2d');
        g2.imageSmoothingEnabled = true; g2.imageSmoothingQuality = 'high'; g2.drawImage(src, 0, 0, size, size); return c2; };
      const finish = (img, pix) => {
        g.imageSmoothingEnabled = true; g.imageSmoothingQuality = 'high';
        if (!pix) { g.drawImage(step(img, Math.max(8, Math.round(256 / (box * 1.2)))), 0, 0, 256, 256); done(null, tile); return; }
        // palette of the original tile's colors
        const o = step(img, 256).getContext('2d').getImageData(0, 0, 256, 256).data, pal = [], seen = new Set();
        for (let i = 0; i < o.length; i += 4) { if (o[i + 3] < 100) continue; const k = (o[i] << 16) | (o[i + 1] << 8) | o[i + 2]; if (!seen.has(k) && pal.length < 48) { seen.add(k); pal.push([o[i], o[i + 1], o[i + 2], o[i + 3]]); } }
        g.drawImage(step(step(img, Math.max(8, Math.round(256 / box))), 128), 0, 0, 256, 256);
        if (!pal.length) { done(null, tile); try { smoothCache.set(url, tile.toDataURL()); } catch (e) { } return; }
        const id = g.getImageData(0, 0, 256, 256), d = id.data, memo = new Map();
        for (let i = 0; i < d.length; i += 4) {
          if (d[i + 3] < 105) { d[i + 3] = 0; continue; }              // crisp edge where the smoothed outline crosses halfway
          const k = ((d[i] >> 3) << 10) | ((d[i + 1] >> 3) << 5) | (d[i + 2] >> 3); let best = memo.get(k);
          if (best === undefined) { let bd = 1e9; best = 0; pal.forEach((q, j) => { const dd = (q[0] - d[i]) ** 2 + (q[1] - d[i + 1]) ** 2 + (q[2] - d[i + 2]) ** 2; if (dd < bd) { bd = dd; best = j; } }); memo.set(k, best); }
          const q = pal[best]; d[i] = q[0]; d[i + 1] = q[1]; d[i + 2] = q[2]; d[i + 3] = q[3];
        }
        g.putImageData(id, 0, 0); done(null, tile);
        try { if (smoothCache.size > 600) smoothCache.delete(smoothCache.keys().next().value); smoothCache.set(url, tile.toDataURL()); } catch (e) { }
      };
      const load = (cors, retry) => { const img = new Image(); if (cors) img.crossOrigin = 'anonymous';
        img.onload = () => { try { finish(img, cors); } catch (e) { finish(img, false); } };
        img.onerror = () => { if (cors) { smoothNoCors = true; load(false, retry); } else if (!retry) setTimeout(() => load(false, true), 4000); else done(new Error('tile'), tile); };
        img.src = url + (retry ? '?retry=' + Date.now() : ''); };
      load(!smoothNoCors, false); return tile; }
  }) : null;
  async function rainTiming(points) {
    const r = await tfetch(`https://api.open-meteo.com/v1/forecast?latitude=${points.map(p => (+p.lat).toFixed(4)).join(',')}&longitude=${points.map(p => (+p.lon).toFixed(4)).join(',')}` +
      '&minutely_15=precipitation,rain,snowfall&forecast_minutely_15=24&past_minutely_15=1&precipitation_unit=inch&timezone=GMT', {}, 20000);
    if (!r.ok) throw new Error('the 15-minute forecast is unavailable');
    let j = await r.json(); if (!Array.isArray(j)) j = [j];
    return j.map((x, i) => { const m = x.minutely_15 || {};
      return {name: points[i].name, steps: (m.time || []).map((t, k) => ({ms: Date.parse(t + 'Z'), p: (m.precipitation || [])[k] ?? 0, sn: (m.snowfall || [])[k] ?? 0}))}; });
  }
  function rainSentence(pt, tz, nowWx) {
    const T = ms => new Date(ms).toLocaleTimeString('en-US', {timeZone: tz, hour: 'numeric', minute: '2-digit'});
    const inMin = ms => { const m = Math.max(0, Math.round((ms - Date.now()) / 60e3)); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} hr${m % 60 >= 10 ? ` ${m % 60} min` : ''}`; };
    const now = Date.now(), st = pt.steps.filter(s => s.ms + 15 * 60e3 > now), wet = s => s.p >= 0.003;
    const kind = s => s.sn > 0.01 && s.sn * 0.1 >= s.p * 0.5 ? 'Snow' : 'Rain';
    const rate = s => { const r = s.p * 4; return r >= 0.3 ? 'heavy ' : r >= 0.1 ? '' : 'light '; };
    if (!st.length) return `${pt.name}: no 15-minute forecast available.`;
    const nowWet = wet(st[0]) || !!nowWx;
    if (nowWet) { const end = st.findIndex(s => !wet(s)), k = kind(wet(st[0]) ? st[0] : (st.find(wet) || st[0]));
      return end < 0 ? `<b>${pt.name}:</b> ${k.toLowerCase()} now, and it doesn't let up in the next 6 hours.`
        : end === 0 ? `<b>${pt.name}:</b> ${nowWx ? esc(nowWx).toLowerCase() + ' reported now; ' : ''}it should taper off shortly.`
        : `<b>${pt.name}:</b> ${k.toLowerCase()} now; it should end around <b>${T(st[end].ms)}</b> (in about ${inMin(st[end].ms)}).`; }
    const s0 = st.findIndex(wet);
    if (s0 < 0) return `<b>${pt.name}:</b> no rain or snow expected in the next 6 hours. ☀️`;
    const e0 = st.findIndex((s, i) => i > s0 && !wet(s)), peak = st.slice(s0, e0 < 0 ? undefined : e0).reduce((a, s) => s.p > a.p ? s : a, st[s0]);
    return `<b>${pt.name}:</b> ${rate(peak)}${kind(peak).toLowerCase()} likely starts around <b>${T(st[s0].ms)}</b> (in about ${inMin(st[s0].ms)})` +
      (e0 < 0 ? ' and keeps going past the 6-hour mark.' : `, ending around <b>${T(st[e0].ms)}</b>.`);
  }
  async function radarWidget(box, opt) {
    // opt: {id, lat, lon, tz, points: [{name, lat, lon}], nowWx: {name: 'Light Rain'}, zoom}
    if (!box || typeof L === 'undefined') return;
    if (radarMaps[opt.id]) { try { radarMaps[opt.id].destroy(); } catch (e) { } delete radarMaps[opt.id]; }
    box.innerHTML = `<div id="${opt.id}Txt" style="font-size:15px;line-height:1.6;margin-bottom:10px"><span class="muted">Checking when rain or snow arrives…</span></div>
      <div class="simwrap" style="grid-template-columns:minmax(0,640px) minmax(240px,1fr)">
        <div><div id="${opt.id}Map" style="width:100%;aspect-ratio:1/1;border-radius:10px;border:1px solid var(--line);background:#0b1118"></div>
          <div class="simbar" style="margin-top:8px;margin-bottom:0"><button class="btn" id="${opt.id}Play" style="min-width:84px">▶ Play</button>
            <input type="range" id="${opt.id}Sl" min="0" max="0" value="0" style="flex:1;min-width:160px;accent-color:#ffb347">
            <span id="${opt.id}Lbl" style="font-weight:700;min-width:170px"></span></div></div>
        <div class="simside"><div class="chart" style="height:220px"><canvas id="${opt.id}Ch"></canvas></div>
          <div class="muted" style="font-size:12px">Next 6 hours in 15-minute steps (liquid amount; snow shown in blue). The loop shows the last hour of real radar, then HRRR's forecast radar for the next 3 hours (marked FORECAST).</div>
          <div class="muted" style="font-size:12px">Radar: NWS NEXRAD and NOAA HRRR via the <a href="https://mesonet.agron.iastate.edu/" target="_blank" rel="noopener" style="color:#74c0fc">Iowa Environmental Mesonet</a>. Timing: <a href="https://open-meteo.com/" target="_blank" rel="noopener" style="color:#74c0fc">Open-Meteo</a> (HRRR 15-minute).</div></div></div>`;
    // rain timing text + chart
    rainTiming(opt.points).then(res => {
      const tx = document.getElementById(opt.id + 'Txt'); if (!tx) return;
      tx.innerHTML = res.map(pt => `<div>${rainSentence(pt, opt.tz, (opt.nowWx || {})[pt.name])}</div>`).join('');
      const s = res[0].steps.filter(q => q.ms + 15 * 60e3 > Date.now()), cv = document.getElementById(opt.id + 'Ch'); if (!cv) return;
      if (twChart[opt.id]) twChart[opt.id].destroy();
      const alpha = ['', '88'], ds = res.map((pt, i) => { const ss = pt.steps.filter(q => q.ms + 15 * 60e3 > Date.now()).slice(0, s.length);
        return {label: pt.name, data: ss.map(q => q.p), backgroundColor: ss.map(q => (q.sn > 0.01 ? '#a5d8ff' : '#51cf66') + (alpha[i] || '66'))}; });
      twChart[opt.id] = new Chart(cv, {type: 'bar', data: {labels: s.map(q => new Date(q.ms).toLocaleTimeString('en-US', {timeZone: opt.tz, hour: 'numeric', minute: '2-digit'})), datasets: ds},
        options: {maintainAspectRatio: false, plugins: {legend: {display: res.length > 1, position: 'bottom'}, title: {display: true, text: 'Next 6 hours', color: '#8ea0b4'}},
          scales: {y: {beginAtZero: true, suggestedMax: 0.05, title: {display: true, text: 'inches'}}, x: {ticks: {maxTicksLimit: 7}}}}});
    }).catch(e => { const tx = document.getElementById(opt.id + 'Txt'); if (tx) tx.innerHTML = `<span class="muted">Couldn't get the 15-minute forecast (${esc(e.message)}). The radar loop below still works.</span>`; });
    // radar map: only the frame on screen (plus the next one, preloading) is on the map at any time,
    // so panning, zooming and smoothing stay cheap; every loop stops when its map goes away.
    const mapEl = document.getElementById(opt.id + 'Map');
    const map = L.map(mapEl, {zoomControl: true, attributionControl: false, minZoom: 5, maxZoom: 10}).setView([opt.lat, opt.lon], opt.zoom || 7);
    L.tileLayer(TWMAP.base, {maxZoom: 16}).addTo(map);
    map.createPane('labels'); map.getPane('labels').style.zIndex = 650; map.getPane('labels').style.pointerEvents = 'none';
    L.tileLayer(TWMAP.ref, {maxZoom: 16, pane: 'labels'}).addTo(map);
    opt.points.forEach((p, i) => L.circleMarker([p.lat, p.lon], {radius: 6, color: '#fff', weight: 2, fillColor: '#ffb347', fillOpacity: 1, pane: 'labels'})
      .bindTooltip(p.name, {permanent: opt.points.length > 1, direction: opt.points.length > 1 ? (i ? 'left' : 'right') : 'top', offset: opt.points.length > 1 ? [i ? -8 : 8, 0] : [0, -6], className: 'simlbl'}).addTo(map));
    map.createPane('radar'); const rp = map.getPane('radar'); rp.style.zIndex = 400;
    // newest mosaic that's surely finished (they're made every 5 minutes and take a few minutes to post)
    const latest = Math.floor((Date.now() - 7 * 60e3) / 300e3) * 300e3, frames = [], T = ms => new Date(ms).toLocaleTimeString('en-US', {timeZone: opt.tz, hour: 'numeric', minute: '2-digit'});
    const stampOf = ms => new Date(ms).toISOString().replace(/[-:T]/g, '').slice(0, 12);
    for (let m = 55; m >= 0; m -= 5) frames.push({layer: `ridge::USCOMP-N0Q-${stampOf(latest - m * 60e3)}`, ms: latest - m * 60e3, fc: false, now: m === 0});
    const tl = fr => { if (fr.tl) return fr.tl;
      fr.tl = fr.fc && SmoothTiles
        ? new SmoothTiles(IEM_TMS + fr.layer + '/{z}/{x}/{y}.png', {opacity: 0.8, maxNativeZoom: 9, maxZoom: 10, pane: 'radar', updateWhenIdle: true, keepBuffer: 1, lat: opt.lat})
        : L.tileLayer((fr.fc ? IEM_TMS : 'https://mesonet.agron.iastate.edu/c/tile.py/1.0.0/') + fr.layer + '/{z}/{x}/{y}.png',
          {opacity: 0.8, maxNativeZoom: fr.fc ? 9 : 10, maxZoom: 10, pane: 'radar', updateWhenIdle: true, keepBuffer: 1});
      // a tile that fails (still being made, or a hiccup) gets one more try a few seconds later instead of leaving a hole
      fr.tl.on('tileerror', e => { const img = e.tile; if (!img || img.dataset.retried) return; img.dataset.retried = '1';
        setTimeout(() => { if (!dead) img.src = e.tile.src.split('?')[0] + '?retry=' + Date.now(); }, 4000); });
      return fr.tl; };
    // smooth the blocky source grids (radar ~1 km, HRRR 3 km): blur by about half a grid box at the current zoom
    const setBlur = () => { const f = frames[cur]; if (!f) return; const mpp = 156543.03 * Math.cos(opt.lat * Math.PI / 180) / Math.pow(2, map.getZoom());
      rp.style.filter = f.fc ? `blur(${smoothNoCors ? Math.min(2.5, Math.max(0.8, 3000 / mpp * 0.25)).toFixed(2) : '0.7'}px) saturate(1.2)` : `blur(${Math.min(2.2, Math.max(0.5, 1000 / mpp * 0.45)).toFixed(2)}px) saturate(1.15) contrast(1.08)`; };
    const sl = document.getElementById(opt.id + 'Sl'), lbl = document.getElementById(opt.id + 'Lbl'), play = document.getElementById(opt.id + 'Play');
    let cur = frames.length - 1, timer = null, onMap = new Set(), dead = false;
    const show = i => {
      if (dead) return; cur = i; const want = new Set([i, (i + 1) % frames.length]);
      want.forEach(k => { const L1 = tl(frames[k]); if (!onMap.has(k)) { L1.addTo(map); onMap.add(k); } L1.setOpacity(k === i ? 0.8 : 0); });
      [...onMap].forEach(k => { if (!want.has(k)) { map.removeLayer(frames[k].tl); onMap.delete(k); } });
      sl.max = frames.length - 1; sl.value = i; setBlur(); const f = frames[i];
      lbl.innerHTML = f.fc ? `<span style="color:#ffb347">FORECAST</span> ${T(f.ms)} <span class="muted" style="font-weight:400">(HRRR)</span>` : `Radar ${T(f.ms)}${f.now ? ' <span class="muted" style="font-weight:400">(latest)</span>' : ''}`;
    };
    const stop = () => { clearInterval(timer); timer = null; if (play) play.textContent = '▶ Play'; };
    const alive = () => !dead && document.body.contains(mapEl);
    play.onclick = () => { if (timer) return stop(); play.textContent = '❚❚ Pause';
      timer = setInterval(() => { if (!alive()) return destroy(); if (document.hidden || mapEl.offsetParent === null) return; show((cur + 1) % frames.length); }, 600); };
    sl.oninput = () => { stop(); show(+sl.value); };
    map.on('zoomend', setBlur);
    const onResize = () => { if (alive()) try { map.invalidateSize(); } catch (e) { } };
    window.addEventListener('resize', onResize);
    const io = 'IntersectionObserver' in window ? new IntersectionObserver(es => { if (!es[0].isIntersecting) stop(); }) : null; if (io) io.observe(mapEl);
    const destroy = () => { if (dead) return; dead = true; stop(); window.removeEventListener('resize', onResize); if (io) io.disconnect();
      try { map.remove(); } catch (e) { } if (radarMaps[opt.id] && radarMaps[opt.id].map === map) delete radarMaps[opt.id]; };
    radarMaps[opt.id] = {map, stop, destroy};
    show(cur);
    // forecast frames arrive when the HRRR run time is known (the real radar works without it)
    try { const ctl = new AbortController(), to = setTimeout(() => ctl.abort(), 10000);
      const r = await fetch('https://mesonet.agron.iastate.edu/data/gis/images/4326/hrrr/refd_1080.json', {signal: ctl.signal}).finally(() => clearTimeout(to));
      if (r.ok && !dead) { const init = Date.parse((await r.json()).model_init_utc);
        if (isFinite(init)) { const stamp = new Date(init).toISOString().replace(/[-:T]/g, '').slice(0, 12);
          for (let f = 15; f <= 1080 && frames.filter(x => x.fc).length < 12; f += 15) { const ms = init + f * 60e3; if (ms <= Date.now()) continue;
            frames.push({layer: `hrrr::REFD-F${String(f).padStart(4, '0')}-${stamp}`, ms, fc: true}); }
          if (!dead) { sl.max = frames.length - 1; show(cur); } } } } catch (e) { }
  }
  const stopAllRadars = () => Object.values(radarMaps).forEach(r => { try { r.stop(); } catch (e) { } });
  // Olathe & Gardner page
  (() => {
    const box = document.getElementById('rdKC'); if (!box) return;
    const nowWx = {}; ['Olathe', 'Gardner'].forEach(n => { const o = (typeof NOWOBS !== 'undefined' ? NOWOBS : {})[n]; const t = o && o.text || '';
      if (/rain|snow|drizzle|sleet|ice pellets|thunder|showers/i.test(t) && o.time && Date.now() - Date.parse(o.time) < 90 * 60e3) nowWx[n] = t; });
    const go = () => radarWidget(box, {id: 'rdKC', lat: 38.85, lon: -94.87, tz: 'America/Chicago', zoom: 8, nowWx,
      points: [{name: 'Olathe', lat: 38.8814, lon: -94.8191}, {name: 'Gardner', lat: 38.8108, lon: -94.9272}]}).catch(e => { box.innerHTML = `<div class="muted">Couldn't load the radar (${esc(e.message)}).</div>`; });
    if ('IntersectionObserver' in window) { const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { io.disconnect(); go(); } }, {rootMargin: '400px'}); io.observe(box); }
    else go();
  })();

  // ---------- Storm mode ----------
  // Checks live NWS alerts for the place on screen every 2 minutes while the page is open. When a warning or watch
  // covers it, a colored bar sticks to the top of the page, the tab title changes, and the Storm mode section moves
  // to the top with what's happening, what to do, when the storm reaches you, and a live map of warnings and radar.
  const STORM = {
    'Tornado Emergency': {lv: 4, c: '#c2255c', ic: '🌪️', go: 'TAKE COVER NOW. A large, destructive tornado is confirmed. Get to a basement or the most inside room of the lowest floor, cover your head, and stay there.'},
    'Tornado Warning': {lv: 3, c: '#e03131', ic: '🌪️', go: 'Go now to a basement, or a small inside room on the lowest floor (closet, bathroom, hallway) away from windows. Cover your head and neck. Mobile homes and cars are not safe: get to a sturdy building.'},
    'Extreme Wind Warning': {lv: 3, c: '#e03131', ic: '💨', go: 'Winds of 115 mph or more are coming. Shelter as you would for a tornado: an inside room on the lowest floor, away from windows.'},
    'Flash Flood Emergency': {lv: 3, c: '#2b8a3e', ic: '🌊', go: 'Life-threatening flooding. Get to higher ground now. Do not try to drive or walk through water.'},
    'Severe Thunderstorm Warning': {lv: 2, c: '#f76707', ic: '⛈️', go: 'Get indoors and stay away from windows. Bring pets in, and move cars into a garage if you can do it safely before the storm arrives.'},
    'Flash Flood Warning': {lv: 2, c: '#2f9e44', ic: '🌊', go: 'Move away from creeks, low spots and underpasses. Never drive through a flooded road: 6 inches of moving water can knock you down and 12 inches can float a car.'},
    'Blizzard Warning': {lv: 2, c: '#4c6ef5', ic: '🌨️', go: 'Avoid travel: blowing snow can drop visibility to near zero. If you must go, carry a charged phone, blankets, water and a snack.'},
    'Ice Storm Warning': {lv: 2, c: '#7048e8', ic: '🧊', go: 'Roads, sidewalks and power lines will ice up. Stay off the roads if you can, charge your devices, and be ready for power outages.'},
    'Winter Storm Warning': {lv: 2, c: '#4c6ef5', ic: '❄️', go: 'Heavy snow or ice is coming. Plan to stay put or leave extra time, keep a winter kit in the car, and check on neighbors who may need help.'},
    'Tornado Watch': {lv: 1, c: '#fab005', ic: '🔶', go: 'Tornadoes are possible. Know where you would shelter, keep your phone charged with alerts on, and keep shoes and a flashlight handy.'},
    'Severe Thunderstorm Watch': {lv: 1, c: '#fab005', ic: '🔶', go: 'Severe storms are possible. Keep an eye on the sky and this page, and be ready to head indoors quickly.'},
    'Flood Watch': {lv: 1, c: '#40c057', ic: '🔶', go: 'Heavy rain could cause flooding. Know a route that avoids low water crossings.'},
    'Winter Storm Watch': {lv: 1, c: '#748ffc', ic: '🔶', go: 'A winter storm is possible. Get groceries and medicine early and make a plan in case travel gets difficult.'},
  };
  const NEAR_EVENTS = ['Tornado Warning', 'Severe Thunderstorm Warning', 'Flash Flood Warning', 'Extreme Wind Warning'];
  const HAIL = [[4, 'softball'], [3, 'teacup'], [2.75, 'baseball'], [2.5, 'tennis ball'], [2, 'hen egg'], [1.75, 'golf ball'], [1.5, 'ping pong ball'], [1.25, 'half dollar'], [1, 'quarter'], [0.88, 'nickel'], [0.75, 'penny']];
  const hailName = x => { const h = HAIL.find(([s]) => x >= s - 0.01); return h ? `${h[1]}-size (${x}")` : `${x}"`; };
  const kmBetween = (a, b) => { const R = Math.PI / 180, x = (b[1] - a[1]) * R * Math.cos((a[0] + b[0]) / 2 * R), y = (b[0] - a[0]) * R; return 6371 * Math.hypot(x, y); };
  const rings = g => !g ? [] : g.type === 'Polygon' ? g.coordinates : g.type === 'MultiPolygon' ? g.coordinates.flat() : [];
  const inRing = (pt, ring) => { let ins = false; for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) { const [xi, yi] = ring[i], [xj, yj] = ring[j];
    if ((yi > pt[0]) !== (yj > pt[0]) && pt[1] < (xj - xi) * (pt[0] - yi) / (yj - yi) + xi) ins = !ins; } return ins; };
  const kmToShape = (g, pt) => { const rs = rings(g); if (!rs.length) return null; if (rs.some(r => inRing(pt, r))) return 0;
    return Math.min(...rs.flat().map(([lo, la]) => kmBetween(pt, [la, lo]))); };
  // "TIME...MOT...LOC 0340Z 240DEG 35KT 3875 9520": direction is where the storm comes FROM
  const motionOf = a => { const s = ((a.properties.parameters || {}).eventMotionDescription || [])[0]; if (!s) return null;
    const t = Date.parse((s.match(/\d{4}-\d\d-\d\dT[\d:]+[-+Z][\d:]*/) || [])[0]), dir = +(s.match(/(\d+)DEG/) || [])[1], kt = +(s.match(/(\d+)KT/) || [])[1];
    const pts = [...s.replace(/^.*KT\.*/, '').matchAll(/(-?\d+\.\d+),(-?\d+\.\d+)/g)].map(m => [+m[1], +m[2]]);
    return isFinite(dir) && isFinite(kt) && pts.length ? {t: isFinite(t) ? t : Date.now(), dir, mph: Math.round(kt * 1.15078), pts} : null; };
  // when (if ever) the storm's leading points pass within ~6 miles of the place
  const arrival = (mv, pt) => { if (!mv || mv.mph < 3) return null;
    const R = Math.PI / 180, to = (mv.dir + 180) * R, v = mv.mph * 1.609 / 3600e3, vx = Math.sin(to) * v, vy = Math.cos(to) * v; let best = null;
    mv.pts.forEach(([la, lo]) => { const x = (pt[1] - lo) * 111.32 * Math.cos(pt[0] * R), y = (pt[0] - la) * 110.57, tc = (x * vx + y * vy) / (v * v);
      const miss = Math.hypot(x - vx * tc, y - vy * tc), at = mv.t + tc;
      if (tc > -10 * 60e3 && miss < 10 && (!best || at < best.at)) best = {at, miss}; });
    return best; };
  const until = ms => { const m = Math.round((ms - Date.now()) / 60e3); return m <= 0 ? 'now' : m < 60 ? `${m} min` : `${Math.floor(m / 60)} hr ${m % 60} min`; };
  const stormDetails = (a, tz) => { const P = a.properties, q = P.parameters || {}, out = [];
    const hail = parseFloat((q.maxHailSize || [])[0]), gust = parseInt((q.maxWindGust || [])[0]), tor = (q.tornadoDetection || [])[0];
    if (tor) out.push(tor === 'OBSERVED' ? '🌪️ <b>Tornado confirmed</b> (seen by spotters or on radar)' : tor === 'POSSIBLE' ? '🌪️ A tornado is <b>possible</b> with this storm' : '🌪️ Radar shows <b>rotation</b> (a tornado may be forming or on the ground)');
    if ((q.tornadoDamageThreat || [])[0]) out.push(`⚠️ Damage threat: <b>${esc(q.tornadoDamageThreat[0].toLowerCase())}</b>`);
    if (hail > 0) out.push(`🧊 Hail up to <b>${hailName(hail)}</b>`);
    if (gust > 0) out.push(`💨 Wind gusts to <b>${gust} mph</b>`);
    if ((q.thunderstormDamageThreat || [])[0]) out.push(`⚠️ Damage threat: <b>${esc(q.thunderstormDamageThreat[0].toLowerCase())}</b>`);
    if ((q.flashFloodDamageThreat || [])[0]) out.push(`⚠️ Flood damage threat: <b>${esc(q.flashFloodDamageThreat[0].toLowerCase())}</b>`);
    const mv = motionOf(a); if (mv) out.push(mv.mph < 3 ? '🧭 Storm is nearly stationary' : `🧭 Moving <b>${compass((mv.dir + 180) % 360)}</b> at <b>${mv.mph} mph</b>`);
    return out; };
  const eventOf = a => { const P = a.properties, q = P.parameters || {}, t = (q.tornadoDamageThreat || [])[0], f = (q.flashFloodDamageThreat || [])[0];
    if (P.event === 'Tornado Warning' && t === 'CATASTROPHIC') return 'Tornado Emergency';
    if (P.event === 'Flash Flood Warning' && f === 'CATASTROPHIC') return 'Flash Flood Emergency';
    return P.event; };
  let stormCtl = null;
  function stormWatch(box, opt) {
    // opt: {id, tz, name, points: [{name, lat, lon}]}
    if (stormCtl) stormCtl.stop(); if (!box) return;
    const sec = box.closest('section'), home = sec && sec.parentNode, anchor = sec && document.createComment('storm');
    if (sec) home.insertBefore(anchor, sec);
    let timer = null, dead = false, map = null, layers = null, seen = new Set(LS('tw_storm_seen_' + opt.id) || []), lastLv = -1, firstRun = true;
    const T = ms => new Date(ms).toLocaleTimeString('en-US', {timeZone: opt.tz, hour: 'numeric', minute: '2-digit'});
    const bar = () => { let b = document.getElementById('stormBar');
      if (!b) { b = document.createElement('div'); b.id = 'stormBar'; document.body.insertBefore(b, document.body.firstChild); } return b; };
    const clearBar = () => { const b = document.getElementById('stormBar'); if (b) b.remove(); document.title = 'Timberwolf Wx'; };
    const place = lv => { if (!sec) return;   // a warning moves Storm mode to the top; it goes back when things calm down
      if (lv >= 2) { const top = opt.id === 'kc' ? document.getElementById('alertBox') : document.querySelector('#userArea > section');
        if (top && top.nextSibling !== sec && top !== sec) top.parentNode.insertBefore(sec, opt.id === 'kc' ? top.nextSibling : top.nextSibling); }
      else if (anchor.parentNode && anchor.nextSibling !== sec) anchor.parentNode.insertBefore(sec, anchor.nextSibling); };
    const notify = (a, ev) => { try { if (LS('tw_storm_notify') !== 1 || !('Notification' in window) || Notification.permission !== 'granted') return;
      new Notification(`${(STORM[ev] || {}).ic || '⚠️'} ${ev}: ${opt.name}`, {body: `Until ${T(Date.parse(a.properties.ends || a.properties.expires))}. ${(STORM[ev] || {}).go || ''}`, icon: 'icons/icon-192.png', tag: a.properties.id}); } catch (e) { } };
    async function check() {
      if (dead) return;
      const here = new Map();
      await Promise.all(opt.points.map(p => nws(`https://api.weather.gov/alerts/active?point=${(+p.lat).toFixed(4)},${(+p.lon).toFixed(4)}`, 15000)
        .then(j => (j.features || []).forEach(a => { const ev = eventOf(a); if (!STORM[ev]) return;
          const k = a.properties.id, o = here.get(k) || {a, ev, who: []}; o.who.push(p.name); here.set(k, o); })).catch(() => { })));
      let near = [];
      try { const j = await nws(`https://api.weather.gov/alerts/active?status=actual&event=${NEAR_EVENTS.map(encodeURIComponent).join(',')}`, 20000);
        near = (j.features || []).filter(a => !here.has(a.properties.id)).map(a => ({a, ev: eventOf(a),
          km: Math.min(...opt.points.map(p => kmToShape(a.geometry, [+p.lat, +p.lon])).filter(x => x != null))}))
          .filter(x => isFinite(x.km) && x.km < 160).sort((x, y) => x.km - y.km); } catch (e) { near = null; }
      if (dead) return;
      const mine = [...here.values()].sort((x, y) => STORM[y.ev].lv - STORM[x.ev].lv);
      // a warning nearby that's headed this way counts as "be ready"
      const coming = (near || []).map(x => ({...x, eta: Math.min(...opt.points.map(p => { const r = arrival(motionOf(x.a), [+p.lat, +p.lon]); return r ? r.at : Infinity; }))}))
        .filter(x => isFinite(x.eta) && x.eta > Date.now() - 5 * 60e3 && x.eta - Date.now() < 90 * 60e3);
      const lv = Math.max(mine.length ? STORM[mine[0].ev].lv : 0, coming.length ? 1 : 0);
      mine.forEach(o => { const k = o.a.properties.id; if (!seen.has(k)) { seen.add(k); if (!firstRun && STORM[o.ev].lv >= 1) notify(o.a, o.ev); } });
      LS('tw_storm_seen_' + opt.id, [...seen].slice(-40)); firstRun = false;
      draw(mine, near, coming, lv); place(lv); lastLv = lv;
    }
    function draw(mine, near, coming, lv) {
      // sticky bar + tab title
      if (lv > 0) { const top = mine[0], S = top ? STORM[top.ev] : STORM['Severe Thunderstorm Watch'];
        const end = top ? Date.parse(top.a.properties.ends || top.a.properties.expires) : null;
        const txt = top ? `${S.ic} <b>${esc(top.ev.toUpperCase())}</b> for ${esc(top.who.join(' & '))}${end ? ` until ${T(end)} <span style="opacity:.85">(${until(end)} left)</span>` : ''}${mine.length > 1 ? ` · +${mine.length - 1} more` : ''}`
          : `⛈️ <b>STORM HEADED THIS WAY</b>: ${esc(coming[0].ev)} could reach ${esc(opt.name)} around ${T(coming[0].eta)}`;
        const b = bar(); b.style.cssText = `position:sticky;top:0;z-index:2000;background:${S.c};color:${S.lv === 1 ? '#1a1300' : '#fff'};padding:10px 70px 10px 16px;font-size:15px;line-height:1.4;box-shadow:0 2px 10px #0008;cursor:pointer`;
        b.innerHTML = `${txt} <span style="text-decoration:underline;white-space:nowrap;margin-left:6px">What to do →</span>`;
        b.onclick = () => sec && sec.scrollIntoView({behavior: 'smooth', block: 'start'});
        document.title = `${S.ic} ${top ? top.ev : 'Storm nearby'} · Timberwolf Wx`;
        window.twStormNow = top && top.a ? {places: [opt.name, ...top.who], event: top.ev, icon: S.ic, color: S.c === '#fab005' ? '#c99400' : S.c, until: end ? T(end) : ''} : null; }
      else { clearBar(); window.twStormNow = null; }
      const sig = JSON.stringify(window.twStormNow); if (sig !== draw._sig) { draw._sig = sig; window.dispatchEvent(new Event('tw-storm')); }
      const nf = 'Notification' in window, on = LS('tw_storm_notify') === 1 && nf && Notification.permission === 'granted';
      const head = lv > 0 ? '' : `<div style="font-size:17px;margin-bottom:6px">✅ <b>All quiet.</b> No storm warnings or watches for ${esc(opt.name)} right now.</div>
        <div class="muted" style="font-size:13px;margin-bottom:10px">Storm mode turns on by itself when a tornado, severe thunderstorm, flood or winter storm warning or watch covers this spot, or a warned storm is headed this way.</div>`;
      const cards = mine.map(o => { const P = o.a.properties, S = STORM[o.ev], end = Date.parse(P.ends || P.expires), mv = motionOf(o.a);
        const eta = opt.points.map(p => { const r = arrival(mv, [+p.lat, +p.lon]); return r && r.at > Date.now() - 5 * 60e3 ? `<b>${esc(p.name)}</b> around <b>${T(r.at)}</b>${r.at > Date.now() ? ` (in ${until(r.at)})` : ' (now)'}` : null; }).filter(Boolean);
        return `<div style="border:2px solid ${S.c};border-radius:12px;padding:14px 16px;margin-bottom:12px;background:${S.c}1f">
          <div style="font-size:19px;font-weight:800;color:${S.c === '#fab005' ? '#ffd43b' : '#fff'}">${S.ic} ${esc(o.ev)}</div>
          <div class="muted" style="margin:2px 0 8px">For ${esc(o.who.join(' & '))}${isFinite(end) ? ` · until <b style="color:var(--text)">${T(end)}</b> (${until(end)} left)` : ''} ${P.senderName ? ' · from ' + esc(P.senderName) : ''}</div>
          <div style="font-size:16px;line-height:1.5;padding:10px 12px;border-radius:8px;background:#0b1118"><b>What to do:</b> ${S.go}</div>
          ${eta.length ? `<div style="margin-top:8px;font-size:15px">⏱️ Storm arrival: ${eta.join(' · ')} <span class="muted" style="font-size:12px">(from the storm's track; times are estimates)</span></div>` : ''}
          <div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:6px 18px;font-size:14px">${stormDetails(o.a, opt.tz).map(x => `<span>${x}</span>`).join('')}</div>
          <details style="margin-top:8px"><summary class="muted" style="cursor:pointer">Full NWS message</summary>
            <div style="white-space:pre-wrap;font-size:13px;margin-top:6px">${esc((P.description || '').trim())}${P.instruction ? '\n\n' + esc(P.instruction.trim()) : ''}</div></details></div>`; }).join('');
      const comingHtml = coming.length ? `<div style="border:2px solid #fab005;border-radius:12px;padding:12px 16px;margin-bottom:12px;background:#fab0051a">
        <div style="font-size:17px;font-weight:700;color:#ffd43b">⛈️ Headed this way</div>${coming.slice(0, 3).map(x => `<div style="margin-top:6px">${esc(x.ev)} now ${Math.round(x.km * 0.621)} mi away could reach ${esc(opt.name)} around <b>${T(x.eta)}</b> (in ${until(x.eta)}). ${stormDetails(x.a, opt.tz).join(' · ')}</div>`).join('')}
        <div class="muted" style="font-size:12px;margin-top:6px">Estimated from the storm's current track. Storms can turn, speed up or weaken.</div></div>` : '';
      const nearList = near == null ? '<div class="muted" style="font-size:13px">Couldn\'t check for warnings nearby.</div>'
        : near.length ? `<div style="font-size:14px;margin-top:4px"><b>Warnings within 100 miles:</b> ${near.slice(0, 6).map(x => `<span style="white-space:nowrap">${(STORM[x.ev] || {}).ic || '⚠️'} ${esc(x.ev)} ${Math.round(x.km * 0.621)} mi away</span>`).join(' · ')}</div>`
        : `<div class="muted" style="font-size:13px">No tornado, severe thunderstorm or flash flood warnings within 100 miles.</div>`;
      const showMap = mine.some(o => o.a.geometry) || (near && near.length);
      if (!box.querySelector('[data-st]')) box.innerHTML = `<div data-st></div><div data-stmap style="display:none;margin-top:10px">
        <div id="${opt.id}StMap" style="width:100%;max-width:720px;aspect-ratio:4/3;border-radius:10px;border:1px solid var(--line);background:#0b1118"></div>
        <div class="muted" style="font-size:12px;margin-top:6px">Live radar (newest frame) with active warnings: <span style="color:#ff6b6b">■</span> tornado <span style="color:#ff922b">■</span> severe thunderstorm <span style="color:#51cf66">■</span> flash flood. Arrows show where each storm is heading in the next 30 minutes.</div></div>
        <div data-stfoot style="margin-top:10px"></div>`;
      box.querySelector('[data-st]').innerHTML = head + cards + comingHtml + nearList;
      box.querySelector('[data-stfoot]').innerHTML = `<div class="muted" style="font-size:12px;display:flex;flex-wrap:wrap;gap:8px;align-items:center">Checked ${T(Date.now())}. Re-checks every 2 minutes while this page is open. Warnings: National Weather Service.
        ${nf ? `<button class="btn" data-stn style="padding:4px 10px;font-size:12px">${on ? '🔔 Alerts on in this browser' : '🔕 Alert me in this browser'}</button>` : ''}</div>`;
      const nb = box.querySelector('[data-stn]');
      if (nb) nb.onclick = async () => { if (on) { LS('tw_storm_notify', 0); } else { try { const r = await Notification.requestPermission(); LS('tw_storm_notify', r === 'granted' ? 1 : 0); } catch (e) { } }
        draw(mine, near, coming, lv); };
      const mw = box.querySelector('[data-stmap]'); mw.style.display = showMap ? '' : 'none';
      if (showMap && typeof L !== 'undefined') drawMap(mine, near || []);
    }
    function drawMap(mine, near) {
      const el = document.getElementById(opt.id + 'StMap'); if (!el) return;
      if (!map) { map = L.map(el, {zoomControl: true, attributionControl: false, minZoom: 5, maxZoom: 10}).setView([+opt.points[0].lat, +opt.points[0].lon], 8);
        L.tileLayer(TWMAP.base, {maxZoom: 16}).addTo(map);
        map.createPane('labels'); map.getPane('labels').style.zIndex = 650; map.getPane('labels').style.pointerEvents = 'none';
        L.tileLayer(TWMAP.ref, {maxZoom: 16, pane: 'labels'}).addTo(map);
        map.createPane('radar'); map.getPane('radar').style.zIndex = 400; map.getPane('radar').style.filter = 'blur(0.8px) saturate(1.15)';
        opt.points.forEach(p => L.circleMarker([+p.lat, +p.lon], {radius: 6, color: '#fff', weight: 2, fillColor: '#ffb347', fillOpacity: 1, pane: 'labels'}).bindTooltip(esc(p.name), {className: 'simlbl'}).addTo(map));
        radarMaps['st' + opt.id] = {map, stop() { }, destroy: () => api.stop()}; }
      if (layers) layers.forEach(l => map.removeLayer(l)); layers = [];
      const latest = Math.floor((Date.now() - 7 * 60e3) / 300e3) * 300e3, stamp = new Date(latest).toISOString().replace(/[-:T]/g, '').slice(0, 12);
      layers.push(L.tileLayer(`https://mesonet.agron.iastate.edu/c/tile.py/1.0.0/ridge::USCOMP-N0Q-${stamp}/{z}/{x}/{y}.png`, {opacity: 0.75, maxNativeZoom: 10, maxZoom: 10, pane: 'radar'}).addTo(map));
      const col = ev => /Tornado|Extreme Wind/.test(ev) ? '#ff6b6b' : /Flood/.test(ev) ? '#51cf66' : /Severe/.test(ev) ? '#ff922b' : '#74c0fc';
      const all = mine.filter(o => o.a.geometry).concat(near.filter(x => x.km < 160)), bounds = [];
      all.forEach(o => { const g = o.a.geometry; const poly = L.geoJSON(g, {style: {color: col(o.ev), weight: mine.includes(o) ? 3 : 2, fillOpacity: 0.08}}).bindTooltip(esc(o.ev)).addTo(map); layers.push(poly);
        if (mine.includes(o) || o.km < 60) bounds.push(poly.getBounds());
        const mv = motionOf(o.a); if (mv && mv.mph >= 3) { const to = (mv.dir + 180) * Math.PI / 180, d = mv.mph * 0.5 * 1.609;   // 30 minutes of travel
          mv.pts.forEach(([la, lo]) => { const la2 = la + Math.cos(to) * d / 110.57, lo2 = lo + Math.sin(to) * d / (111.32 * Math.cos(la * Math.PI / 180));
            layers.push(L.polyline([[la, lo], [la2, lo2]], {color: '#fff', weight: 2, dashArray: '4 4'}).addTo(map), L.circleMarker([la2, lo2], {radius: 3, color: '#fff', fillOpacity: 1}).addTo(map)); }); } });
      if (bounds.length && !map._stFit) { let b = bounds[0]; bounds.forEach(x => b = b.extend(x)); opt.points.forEach(p => b.extend([+p.lat, +p.lon])); map.fitBounds(b, {padding: [20, 20], maxZoom: 9}); map._stFit = true; }
      setTimeout(() => { try { map.invalidateSize(); } catch (e) { } }, 50);
    }
    const tick = () => { if (!dead && !document.hidden) check().catch(() => { }); };
    const onVis = () => { if (!document.hidden) tick(); };
    document.addEventListener('visibilitychange', onVis);
    const api = {stop() { if (dead) return; dead = true; clearInterval(timer); document.removeEventListener('visibilitychange', onVis); clearBar();
      if (anchor && anchor.parentNode) { if (sec && sec.isConnected) anchor.parentNode.insertBefore(sec, anchor.nextSibling); anchor.remove(); }
      if (map) { try { map.remove(); } catch (e) { } map = null; } delete radarMaps['st' + opt.id]; if (stormCtl === api) stormCtl = null; }};
    stormCtl = api; box.innerHTML = '<div class="muted">Checking for storm warnings…</div>';
    check().catch(() => { box.innerHTML = '<div class="muted">Couldn\'t reach the National Weather Service for warnings. Trying again in 2 minutes.</div>'; });
    timer = setInterval(tick, 120e3);
    return api;
  }
  const stormKC = () => stormWatch(document.getElementById('stKC'), {id: 'kc', tz: 'America/Chicago', name: 'Olathe & Gardner',
    points: [{name: 'Olathe', lat: 38.8814, lon: -94.8191}, {name: 'Gardner', lat: 38.8108, lon: -94.9272}]});

  // ---------- Today vs. normal & records ----------
  // Official daily records from the nearest long-running NOAA station (ACIS). Kansas City uses the "threaded" record
  // (downtown + airport, back to 1888). The station's whole history is downloaded once a week and boiled down to
  // records and 1991-2020 normals for every date; recent days refresh every 3 hours. Forecast: NWS.
  const ACIS = 'https://data.rcc-acis.org/';
  const acis = async (what, params, ms = 45000) => { const r = await tfetch(`${ACIS}${what}?params=${encodeURIComponent(JSON.stringify(params))}`, {}, ms);
    if (!r.ok) throw new Error(`NOAA climate data ${r.status}`); const j = await r.json(); if (j.error) throw new Error(j.error); return j; };
  const av = s => { if (s == null) return null; s = String(s).trim(); if (s === 'T') return 0.001; if (s === 'M' || s === '' || s === 'S') return null; const v = parseFloat(s); return isFinite(v) ? v : null; };
  const CAL = (() => { const out = [], d = new Date(Date.UTC(2024, 0, 1)); while (d.getUTCFullYear() === 2024) { out.push(d.toISOString().slice(5, 10)); d.setUTCDate(d.getUTCDate() + 1); } return out; })();
  const dayAdd = (ds, n) => { const d = new Date(ds + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
  async function climoStation(opt) {
    if (opt.sid) return {sid: opt.sid, name: opt.sidName || ''};
    const ck = `tw_climo_sid_${opt.id}`, c = LS(ck); if (c && Date.now() - c.t < 30 * 864e5) return c.s;
    const box = [opt.lon - 0.8, opt.lat - 0.6, opt.lon + 0.8, opt.lat + 0.6].map(v => v.toFixed(2)).join(',');
    const j = await acis('StnMeta', {bbox: box, elems: 'maxt,mint', meta: 'name,sids,ll,valid_daterange'}, 25000);
    const now = Date.now(), cand = (j.meta || []).map(m => { const vr = (m.valid_daterange || [])[0] || [], end = Date.parse(vr[1]), start = Date.parse(vr[0]);
      if (!m.ll || !isFinite(end) || !isFinite(start) || now - end > 20 * 864e5) return null;
      const km = kmBetween([opt.lat, opt.lon], [m.ll[1], m.ll[0]]), yrs = (end - start) / 3.156e10, thr = (m.sids || []).find(s => / 9$/.test(s));
      if (yrs < 15 || km > 90) return null;
      return {sid: thr || m.sids[0], name: m.name, km, yrs, score: Math.min(yrs, 100) - km * 0.8 + (thr ? 40 : 0)}; }).filter(Boolean).sort((a, b) => b.score - a.score);
    if (!cand.length) throw new Error('no long-running weather station within 55 miles');
    const s = {sid: cand[0].sid, name: cand[0].name, km: cand[0].km}; LS(ck, {t: Date.now(), s}); return s;
  }
  // records and normals for every calendar date, from a station's full history
  function climoBoil(rows) {
    const rec = {}, sum = {}, years = new Set(), allYears = new Set();
    rows.forEach(r => { const y = +r[0].slice(0, 4), k = r[0].slice(5); allYears.add(y); });
    const ys = [...allYears].sort((a, b) => a - b), in9120 = ys.filter(y => y >= 1991 && y <= 2020).length;
    const nFrom = in9120 >= 20 ? 1991 : ys[Math.max(0, ys.length - 31)], nTo = in9120 >= 20 ? 2020 : ys[ys.length - 2] || ys[ys.length - 1];
    rows.forEach(r => { const y = +r[0].slice(0, 4), k = r[0].slice(5), hi = av(r[1]), lo = av(r[2]), p = av(r[3]), sn = av(r[4]);
      const R = rec[k] || (rec[k] = {hi: null, hiY: [], lo: null, loY: []});
      if (hi != null) { if (R.hi == null || hi > R.hi) { R.hi = hi; R.hiY = [y]; } else if (hi === R.hi) R.hiY.push(y); }
      if (lo != null) { if (R.lo == null || lo < R.lo) { R.lo = lo; R.loY = [y]; } else if (lo === R.lo) R.loY.push(y); }
      if (y >= nFrom && y <= nTo) { const S = sum[k] || (sum[k] = [0, 0, 0, 0, 0, 0, 0, 0]); years.add(y);
        if (hi != null) { S[0] += hi; S[1]++; } if (lo != null) { S[2] += lo; S[3]++; } if (p != null) { S[4] += p; S[5]++; } if (sn != null) { S[6] += sn; S[7]++; } } });
    // smooth each date's average over the 15 days around it (like NOAA's smoothed daily normals)
    const N = {}; CAL.forEach((k, i) => { const t = [0, 0, 0, 0, 0, 0, 0, 0];
      for (let o = -7; o <= 7; o++) { const S = sum[CAL[(i + o + 366) % 366]]; if (S) S.forEach((v, j) => t[j] += v); }
      N[k] = {hi: t[1] ? t[0] / t[1] : null, lo: t[3] ? t[2] / t[3] : null, p: t[5] > 100 ? t[4] / t[5] : null, sn: t[7] > 100 ? t[6] / t[7] : null}; });
    // snow seasons (July-June), freeze dates and Christmas snow cover, for the Snow season tracker
    const ss = {}, sOf = y => ss[y] || (ss[y] = {sn: 0, nd: 0, ff: null, lf: null}), xmas = {}, bigDays = [];
    rows.forEach(r => { const y = +r[0].slice(0, 4), mo = +r[0].slice(5, 7), lo = av(r[2]), sn = av(r[4]), sd = av(r[5]), S = sOf(mo >= 7 ? y : y - 1);
      if (sn != null) { S.sn += sn; S.nd++; if (sn >= 4) bigDays.push([r[0], sn]); }
      if (lo != null && lo <= 32) { if (mo >= 7) { if (!S.ff) S.ff = r[0]; } else sOf(y - 1).lf = r[0]; }
      if (r[0].slice(5) === '12-25' && (sd != null || sn != null)) xmas[y] = (sd != null ? sd : 0) >= 1 || (sn != null && sn >= 1); });
    const lastY = ys[ys.length - 1], full = Object.entries(ss).filter(([y, S]) => +y < (new Date().getMonth() >= 6 ? lastY : lastY - 1) && S.nd >= 300);
    const dOff = (ds, y) => Math.round((Date.parse(ds) - Date.UTC(+y, 6, 1)) / 864e5);      // days after July 1
    const med = a => { const s = a.slice().sort((x, y) => x - y); return s.length ? s[Math.floor(s.length / 2)] : null; };
    const nrm = full.filter(([y]) => +y >= nFrom && +y < nTo), snows = full.map(([y, S]) => [+y, S.sn]).sort((a, b) => b[1] - a[1]);
    const ffs = full.filter(([, S]) => S.ff).map(([y, S]) => [+y, dOff(S.ff, y)]), lfs = full.filter(([, S]) => S.lf).map(([y, S]) => [+y, dOff(S.lf, y)]);
    const xy = Object.entries(xmas), xy91 = xy.filter(([y]) => +y >= nFrom);
    const season = {normal: nrm.length >= 10 ? nrm.reduce((a, [, S]) => a + S.sn, 0) / nrm.length : null, most: snows[0] || null, least: snows[snows.length - 1] || null, n: full.length,
      ff: ffs.length ? {med: med(ffs.map(x => x[1])), early: ffs.reduce((a, x) => x[1] < a[1] ? x : a), late: ffs.reduce((a, x) => x[1] > a[1] ? x : a)} : null,
      lf: lfs.length ? {med: med(lfs.map(x => x[1])), early: lfs.reduce((a, x) => x[1] < a[1] ? x : a), late: lfs.reduce((a, x) => x[1] > a[1] ? x : a)} : null,
      xmas: xy.length >= 20 ? {pct: Math.round(xy.filter(([, v]) => v).length / xy.length * 100), pct91: xy91.length >= 10 ? Math.round(xy91.filter(([, v]) => v).length / xy91.length * 100) : null,
        last: Math.max(...xy.filter(([, v]) => v).map(([y]) => +y), 0) || null, years: xy.length} : null,
      big: bigDays.sort((a, b) => b[1] - a[1]).slice(0, 5)};
    const out = {}; CAL.forEach(k => out[k] = [rec[k] ? rec[k].hi : null, rec[k] ? rec[k].hiY.slice(-3) : [], rec[k] ? rec[k].lo : null, rec[k] ? rec[k].loY.slice(-3) : [],
      N[k].hi, N[k].lo, N[k].p, N[k].sn]);
    return {days: out, from: ys[0], nFrom, nTo, season};
  }
  // one download serves both "Today vs. normal" and "Snow season" (they load at the same time)
  const climoMemo = {};
  function climoData(opt) { const k = opt.sid || `${(+opt.lat).toFixed(2)},${(+opt.lon).toFixed(2)}`, m = climoMemo[k];
    if (m && Date.now() - m.t < 10 * 60e3) return m.p;
    const p = climoData0(opt); climoMemo[k] = {t: Date.now(), p}; p.catch(() => delete climoMemo[k]); return p; }
  try { Object.keys(localStorage).filter(k => /^tw_climo_(?!sid_)/.test(k)).forEach(k => localStorage.removeItem(k)); } catch (e) { }   // old-format copies
  async function climoData0(opt) {
    try { return await climoData1(opt); }
    catch (e) { if (!opt.sid) throw e; return climoData1({...opt, sid: null}); }   // fall back to the nearest long-running station
  }
  async function climoData1(opt) {
    const st = await climoStation(opt), today = new Date().toLocaleDateString('en-CA', {timeZone: opt.tz});
    const kb = `tw_climo2_${st.sid.replace(/\W/g, '_')}`, kr = kb + '_r'; let base = LS(kb), recent = LS(kr);
    if (!base || Date.now() - base.t > 7 * 864e5) {
      const j = await acis('StnData', {sid: st.sid, sdate: 'por', edate: today, elems: 'maxt,mint,pcpn,snow,snwd', meta: 'name'}, 60000);
      if (!(j.data || []).length) throw new Error('the station has no history');
      base = {t: Date.now(), name: (j.meta || {}).name || st.name, ...climoBoil(j.data)}; LS(kb, base);
      recent = {t: Date.now(), rows: j.data.slice(-400)}; LS(kr, recent); }
    else if (!recent || Date.now() - recent.t > 3 * 3600e3) {
      const j = await acis('StnData', {sid: st.sid, sdate: dayAdd(today, -399), edate: today, elems: 'maxt,mint,pcpn,snow,snwd'}, 25000);
      recent = {t: Date.now(), rows: j.data || []}; LS(kr, recent); }
    return {st, base, rows: recent.rows, today};
  }
  const dep = d => { if (d == null) return ''; const r = Math.round(d); return `${r > 0 ? '+' : r < 0 ? '−' : '±'}${Math.abs(r)}°`; };
  const depCol = d => d == null ? '#868e96' : d >= 10 ? '#e03131' : d >= 4 ? '#f76707' : d <= -10 ? '#1c7ed6' : d <= -4 ? '#4dabf7' : '#868e96';
  const chip = d => `<span style="display:inline-block;min-width:44px;text-align:center;padding:1px 7px;border-radius:999px;background:${depCol(d)}33;color:${depCol(d)};border:1px solid ${depCol(d)};font-weight:700;font-size:13px">${dep(d)}</span>`;
  const yrs = a => !a || !a.length ? '' : a.length > 1 ? `${a[a.length - 1]}, tied` : `${a[0]}`;
  const r0 = v => v == null ? '—' : Math.round(v), dg = v => v == null ? '—' : Math.round(v) + '°';
  async function climoWidget(box, opt) {
    // opt: {id, lat, lon, tz, name, periods, sid?, sidName?}
    if (!box) return;
    box.innerHTML = '<div class="muted">Looking up records and normals…</div>';
    let C; try { C = await climoData(opt); }
    catch (e) { box.innerHTML = `<div class="muted">Couldn't get records and normals (${esc(e.message)}). <a href="#" data-retry style="color:#74c0fc">Try again</a></div>`;
      box.querySelector('[data-retry]').onclick = ev => { ev.preventDefault(); climoWidget(box, opt); }; return; }
    const {base, rows, today} = C, D = k => base.days[k] || [], tz = opt.tz;
    const nm = ds => new Date(ds + 'T12:00:00Z').toLocaleDateString('en-US', {timeZone: 'UTC', weekday: 'short', month: 'short', day: 'numeric'});
    // forecast: daytime high for each date, overnight low assigned to the next morning
    const fc = {}; (opt.periods || []).forEach(q => { const ds = new Date(q.start).toLocaleDateString('en-CA', {timeZone: tz});
      if (q.is_day) (fc[ds] = fc[ds] || {}).hi = q.temp_f;
      else { const hr = (+new Date(q.start).toLocaleString('en-US', {timeZone: tz, hour: 'numeric', hour12: false})) % 24, m = dayAdd(ds, hr < 12 ? 0 : 1);
        (fc[m] = fc[m] || {}).lo = q.temp_f; } });
    const obs = {}; rows.forEach(r => obs[r[0]] = {hi: av(r[1]), lo: av(r[2]), p: av(r[3]), sn: av(r[4])});
    // the 7-day comparison
    const dates = [...Array(7)].map((_, i) => dayAdd(today, i));
    const flags = [];
    const tr = dates.map((ds, i) => { const d = D(ds.slice(5)), f = fc[ds] || {}, o = obs[ds] || {};
      const hi = f.hi != null ? f.hi : o.hi, lo = f.lo != null ? f.lo : o.lo, dh = hi != null && d[4] != null ? hi - d[4] : null, dl = lo != null && d[5] != null ? lo - d[5] : null;
      if (hi != null && d[0] != null && hi >= d[0] - 2) flags.push(`🔥 <b>${nm(ds)}</b>: forecast high ${hi}° ${hi > d[0] ? '<b>beats</b>' : hi === d[0] ? '<b>ties</b>' : 'is close to'} the record of ${d[0]}° (${yrs(d[1])}).`);
      if (lo != null && d[2] != null && lo <= d[2] + 2) flags.push(`🥶 <b>${nm(ds)}</b>: forecast low ${lo}° ${lo < d[2] ? '<b>beats</b>' : lo === d[2] ? '<b>ties</b>' : 'is close to'} the record of ${d[2]}° (${yrs(d[3])}).`);
      return `<tr${i ? '' : ' style="background:#ffffff0a"'}><td style="text-align:left;white-space:nowrap"><b>${i ? nm(ds) : 'Today'}</b></td>
        <td><b style="color:#ff8787">${dg(hi)}</b> / <b style="color:#74c0fc">${dg(lo)}</b></td><td class="muted">${dg(d[4])} / ${dg(d[5])}</td>
        <td>${chip(dh)} ${chip(dl)}</td><td class="muted" style="white-space:nowrap">${dg(d[0])} <span style="font-size:11px">(${yrs(d[1])})</span> / ${dg(d[2])} <span style="font-size:11px">(${yrs(d[3])})</span></td></tr>`; }).join('');
    // headline
    const t0 = D(today.slice(5)), f0 = fc[today] || {}, h0 = f0.hi, dh0 = h0 != null && t0[4] != null ? h0 - t0[4] : null;
    const word = d => Math.abs(d) < 2 ? 'right around normal' : `about <b>${Math.round(Math.abs(d))}° ${d > 0 ? 'warmer' : 'colder'}</b> than normal`;
    const head = dh0 != null ? `Today's high of <b>${h0}°</b> would be ${word(dh0)} (normal ${Math.round(t0[4])}°). The record for ${nm(today).replace(/^\w+, /, '')} is <b>${t0[0]}°</b> (${yrs(t0[1])}); the record low is <b>${t0[2]}°</b> (${yrs(t0[3])}).`
      : `Normal for ${nm(today).replace(/^\w+, /, '')}: high ${r0(t0[4])}°, low ${r0(t0[5])}°. Records: ${t0[0]}° (${yrs(t0[1])}) and ${t0[2]}° (${yrs(t0[3])}).`;
    // yesterday, month to date, year to date (observed days only)
    const y = dayAdd(today, -1), oy = obs[y], ny = D(y.slice(5));
    const yLine = oy && oy.hi != null ? `<b>Yesterday:</b> high ${oy.hi}° ${chip(ny[4] != null ? oy.hi - ny[4] : null)}, low ${r0(oy.lo)}° ${chip(oy.lo != null && ny[5] != null ? oy.lo - ny[5] : null)}${oy.p != null ? `, ${oy.p === 0.001 ? 'a trace of' : oy.p.toFixed(2) + '"'} rain/melted snow` : ''}.` : '';
    const span = from => { let n = 0, dsum = 0, p = 0, pn = 0, s = 0, sn = 0, pd = 0, sd = 0, last = null;
      for (let ds = from; ds < today; ds = dayAdd(ds, 1)) { const o = obs[ds], d = D(ds.slice(5)); if (d[6] != null) pn += d[6]; if (d[7] != null) sn += d[7];
        if (!o) continue; if (o.hi != null && o.lo != null && d[4] != null) { dsum += (o.hi + o.lo) / 2 - (d[4] + d[5]) / 2; n++; }
        if (o.p != null) { p += o.p; pd++; } if (o.sn != null) { s += o.sn; sd++; } last = ds; }
      return {dep: n ? dsum / n : null, n, p: pd ? p : null, pn, s: sd ? s : null, sn, last}; };
    const m = span(today.slice(0, 8) + '01'), yr = span(today.slice(0, 5) + '01-01');
    const pct = (a, b) => b > 0.02 ? ` (${Math.round(a / b * 100)}% of normal)` : '';
    const mName = new Date(today + 'T12:00:00Z').toLocaleDateString('en-US', {timeZone: 'UTC', month: 'long'});
    const mLine = m.n ? `<b>${mName} so far:</b> ${chip(m.dep)} ${Math.abs(m.dep) < 1 ? 'right at normal' : m.dep > 0 ? 'warmer than normal' : 'colder than normal'} on average` +
      (m.p != null ? ` · precipitation <b>${m.p.toFixed(2)}"</b> vs. ${m.pn.toFixed(2)}" normal${pct(m.p, m.pn)}` : '') +
      (m.s != null && m.sn > 0.05 ? ` · snow <b>${m.s.toFixed(1)}"</b> vs. ${m.sn.toFixed(1)}" normal` : '') + '.' : '';
    const yLine2 = yr.p != null && today.slice(5) > '01-07' ? `<b>${today.slice(0, 4)} so far:</b> precipitation <b>${yr.p.toFixed(2)}"</b> vs. ${yr.pn.toFixed(2)}" normal${pct(yr.p, yr.pn)}` +
      (yr.dep != null ? `, temperatures ${Math.abs(yr.dep) < 0.5 ? 'right at normal' : chip(yr.dep) + ' on average'}` : '') + '.' : '';
    box.innerHTML = `<div style="font-size:16px;line-height:1.55;margin-bottom:10px">${head}</div>
      ${flags.length ? `<div style="border:1px solid #ff8787;border-radius:10px;padding:8px 12px;margin-bottom:10px;background:#ff878714">${flags.join('<br>')}</div>` : ''}
      <div style="overflow-x:auto"><table style="min-width:520px"><tr><th style="text-align:left">Day</th><th>Forecast high / low</th><th>Normal</th><th>vs. normal</th><th>Records (year)</th></tr>${tr}</table></div>
      <div style="margin-top:12px;line-height:2">${[yLine, mLine, yLine2].filter(Boolean).map(x => `<div>${x}</div>`).join('')}</div>
      <div class="chart" style="height:260px;margin-top:10px"><canvas id="${opt.id}ClCh"></canvas></div>
      <div class="muted" style="font-size:12px;margin-top:6px">Records: ${esc(base.name)}${C.st.km ? ` (${Math.round(C.st.km * 0.621)} mi away)` : ''}, kept since ${base.from}. Normals: the ${base.nFrom}–${base.nTo} average for each date, smoothed over two weeks.
        Lows are the overnight low into that morning. Observations: NOAA via <a href="https://www.rcc-acis.org/" target="_blank" rel="noopener" style="color:#74c0fc">ACIS</a>; forecast: NWS.</div>`;
    // chart: last 30 days observed + next 7 forecast, against the normal band and the records
    const cd = [...Array(37)].map((_, i) => dayAdd(today, i - 30)), cv = document.getElementById(opt.id + 'ClCh'); if (!cv || typeof Chart === 'undefined') return;
    const ser = (f) => cd.map(ds => f(ds, D(ds.slice(5)), obs[ds] || {}, fc[ds] || {}));
    if (twChart[opt.id + 'Cl']) twChart[opt.id + 'Cl'].destroy();
    const past = ds => ds < today;
    twChart[opt.id + 'Cl'] = new Chart(cv, {type: 'line', data: {labels: cd.map(ds => new Date(ds + 'T12:00:00Z').toLocaleDateString('en-US', {timeZone: 'UTC', month: 'short', day: 'numeric'})), datasets: [
      {label: 'Record high', data: ser((ds, d) => d[0]), borderColor: '#ff878766', borderDash: [2, 3], borderWidth: 1, pointRadius: 0},
      {label: 'Normal high', data: ser((ds, d) => d[4]), borderColor: '#adb5bd88', borderWidth: 1, pointRadius: 0},
      {label: 'Normal low', data: ser((ds, d) => d[5]), borderColor: '#adb5bd88', borderWidth: 1, pointRadius: 0, fill: '-1', backgroundColor: '#adb5bd1a'},
      {label: 'Record low', data: ser((ds, d) => d[2]), borderColor: '#74c0fc66', borderDash: [2, 3], borderWidth: 1, pointRadius: 0},
      {label: 'High', data: ser((ds, d, o, f) => past(ds) ? o.hi : (f.hi ?? o.hi)), borderColor: '#ff6b6b', backgroundColor: '#ff6b6b', borderWidth: 2, pointRadius: 2,
        segment: {borderDash: c => cd[c.p1DataIndex] >= today ? [5, 4] : undefined}, spanGaps: true},
      {label: 'Low', data: ser((ds, d, o, f) => past(ds) ? o.lo : (f.lo ?? o.lo)), borderColor: '#4dabf7', backgroundColor: '#4dabf7', borderWidth: 2, pointRadius: 2,
        segment: {borderDash: c => cd[c.p1DataIndex] >= today ? [5, 4] : undefined}, spanGaps: true}]},
      options: {maintainAspectRatio: false, interaction: {mode: 'index', intersect: false},
        plugins: {legend: {position: 'bottom', labels: {boxWidth: 12}}, title: {display: true, text: 'Last 30 days and the next week (dashed = forecast) vs. normal (gray band) and records', color: '#8ea0b4'},
          tooltip: {callbacks: {label: c => c.parsed.y == null ? null : `${c.dataset.label}: ${Math.round(c.parsed.y)}°F`}}},
        scales: {y: {title: {display: true, text: '°F'}}, x: {ticks: {maxTicksLimit: 10}}}}});
  }
  const climoLazy = (box, opt) => { if (!box) return; const go = () => climoWidget(box, opt).catch(e => { box.innerHTML = `<div class="muted">Couldn't build this (${esc(e.message)}).</div>`; });
    if ('IntersectionObserver' in window) { const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { io.disconnect(); go(); } }, {rootMargin: '300px'}); io.observe(box); } else go(); };
  climoLazy(document.getElementById('clKC'), {id: 'clKC', lat: 38.85, lon: -94.87, tz: 'America/Chicago', name: 'Olathe', sid: 'MCIthr 9', sidName: 'Kansas City area',
    periods: (typeof NWS !== 'undefined' && NWS.Olathe && NWS.Olathe.periods) || []});

  // ---------- Storm outlook (SPC days 1-3) ----------
  // spc_outlook.json is downloaded from the Storm Prediction Center by the cloud every hour and published with the site.
  const SPC_CAT = {
    TSTM: {n: 0, name: 'Thunderstorms', c: '#c1e9c1', t: '#163d16', say: 'Thunderstorms are possible, but they are not expected to be severe.'},
    MRGL: {n: 1, name: 'Marginal', c: '#66a366', t: '#fff', say: 'An isolated severe storm or two is possible: limited in how many, how long, or how strong.'},
    SLGT: {n: 2, name: 'Slight', c: '#ffe066', t: '#3d3000', say: 'Scattered severe storms are possible: mostly short-lived and not widespread, but a few could be intense.'},
    ENH: {n: 3, name: 'Enhanced', c: '#ffa366', t: '#3d1d00', say: 'Numerous severe storms are possible: more widespread and longer-lasting, with a few intense ones.'},
    MDT: {n: 4, name: 'Moderate', c: '#e06666', t: '#fff', say: 'Widespread severe storms are likely: long-lived and intense. Have a plan for where you would shelter.'},
    HIGH: {n: 5, name: 'High', c: '#ee99ee', t: '#3d003d', say: 'A major severe weather outbreak is expected: widespread, long-lived and particularly intense storms. Be ready to act on warnings.'},
  };
  const SPC_HAZ = {torn: ['🌪️', 'a tornado', 'Strong tornadoes (EF2+) possible'], hail: ['🧊', 'hail 1" or larger', 'Very large hail (2"+) possible'],
    wind: ['💨', 'damaging winds (58+ mph)', 'Very strong gusts (75+ mph) possible'], prob: ['⚠️', 'severe weather', null], sigprob: ['⚠️', null, 'Significant severe weather possible']};
  let spcCache = null;
  const spcData = async () => { if (spcCache && Date.now() - spcCache.t < 10 * 60e3) return spcCache.j;
    const r = await tfetch(`spc_outlook.json?t=${Math.floor(Date.now() / 300e3)}`, {}, 20000); if (!r.ok) throw new Error(`outlook file ${r.status}`);
    const j = await r.json(); spcCache = {t: Date.now(), j}; return j; };
  const spcAt = (feats, pt) => (feats || []).filter(f => kmToShape(f.g, pt) === 0);
  const spcTime = (s, tz, o) => { if (!s || s.length < 12) return null; const d = new Date(Date.UTC(+s.slice(0, 4), +s.slice(4, 6) - 1, +s.slice(6, 8), +s.slice(8, 10), +s.slice(10, 12)));
    return o ? d.toLocaleString('en-US', {timeZone: tz, ...o}) : d; };
  const spcNear = (g, pt) => { let best = null; const cx = Math.cos(pt[0] * Math.PI / 180);
    rings(g).forEach(r => r.forEach(([lo1, la1], i) => { const [lo2, la2] = r[(i + 1) % r.length];   // closest point on each edge
      const ax = (lo1 - pt[1]) * cx, ay = la1 - pt[0], bx = (lo2 - pt[1]) * cx, by = la2 - pt[0], dx = bx - ax, dy = by - ay, L2 = dx * dx + dy * dy;
      const t = L2 ? Math.max(0, Math.min(1, -(ax * dx + ay * dy) / L2)) : 0, la = la1 + (la2 - la1) * t, lo = lo1 + (lo2 - lo1) * t, km = kmBetween(pt, [la, lo]);
      if (!best || km < best.km) best = {km, la, lo}; }));
    if (!best) return null; const b = (Math.atan2((best.lo - pt[1]) * Math.cos(pt[0] * Math.PI / 180), best.la - pt[0]) * 180 / Math.PI + 360) % 360; return {km: best.km, dir: b}; };
  const dirWord = b => ['north', 'northeast', 'east', 'southeast', 'south', 'southwest', 'west', 'northwest'][Math.round(b / 45) % 8];
  function spcDay(day, pts) {
    // the highest risk and hazard chances that touch any of the points
    const cats = pts.flatMap(pt => spcAt(day.cat, pt)).filter(f => SPC_CAT[f.p.LABEL]).sort((a, b) => SPC_CAT[b.p.LABEL].n - SPC_CAT[a.p.LABEL].n);
    const cat = cats[0] ? cats[0].p.LABEL : null, lvl = cat ? SPC_CAT[cat].n : -1;
    const haz = {}; Object.keys(SPC_HAZ).forEach(k => { if (!day[k]) return; const hit = pts.flatMap(pt => spcAt(day[k], pt));
      const pct = Math.max(0, ...hit.map(f => parseFloat(f.p.LABEL)).filter(v => isFinite(v) && v < 1)) * 100, sig = hit.some(f => /SIGN/i.test(f.p.LABEL || ''));
      if (pct || sig) haz[k] = {pct: Math.round(pct), sig}; });
    // nearest higher category, if it's close
    let near = null; (day.cat || []).filter(f => SPC_CAT[f.p.LABEL] && SPC_CAT[f.p.LABEL].n > Math.max(lvl, 0)).forEach(f => pts.forEach(pt => {
      const n = spcNear(f.g, pt); if (n && n.km > 0 && n.km < 240 && (!near || SPC_CAT[f.p.LABEL].n > SPC_CAT[near.cat].n || (SPC_CAT[f.p.LABEL].n === SPC_CAT[near.cat].n && n.km < near.km)))
        near = {...n, cat: f.p.LABEL}; }));
    const anyF = (day.cat || [])[0] || ((day.prob || [])[0]); return {cat, lvl, haz, near, valid: anyF && anyF.p.VALID, expire: anyF && anyF.p.EXPIRE, issue: anyF && anyF.p.ISSUE};
  }
  async function outlookWidget(box, opt) {
    // opt: {id, tz, name, points: [{name, lat, lon}]}
    if (!box) return;
    box.innerHTML = '<div class="muted">Loading the storm outlook…</div>';
    let J; try { J = await spcData(); }
    catch (e) { box.innerHTML = `<div class="muted">The storm outlook isn't available right now${location.protocol === 'file:' ? ' (it loads on the live website)' : ''}. <a href="#" data-retry style="color:#74c0fc">Try again</a></div>`;
      box.querySelector('[data-retry]').onclick = ev => { ev.preventDefault(); spcCache = null; outlookWidget(box, opt); }; return; }
    const pts = opt.points.map(p => [+p.lat, +p.lon]), tz = opt.tz, today = new Date().toLocaleDateString('en-CA', {timeZone: tz});
    const D = ['1', '2', '3'].map(k => J.days && J.days[k] ? {k, day: J.days[k], r: spcDay(J.days[k], pts)} : null).filter(Boolean);
    if (!D.length) { box.innerHTML = '<div class="muted">No storm outlook has been downloaded yet.</div>'; return; }
    // SPC days run 6 AM to 6 AM Central (12Z to 12Z); name each by the date it starts
    const dayName = r => { const e = spcTime(r.expire, tz); if (!e) return ''; const cd = new Date(e.getTime() - 13 * 3600e3).toISOString().slice(0, 10);
      const diff = Math.round((Date.parse(cd) - Date.parse(today)) / 864e5), hr = +new Date().toLocaleString('en-US', {timeZone: tz, hour: 'numeric', hour12: false}) % 24;
      return diff < 0 ? 'Tonight' : diff === 0 ? (hr >= 18 ? 'Tonight' : 'Today') : diff === 1 ? 'Tomorrow' : new Date(cd + 'T12:00:00Z').toLocaleDateString('en-US', {timeZone: 'UTC', weekday: 'long'}); };
    const badge = (cat, big) => { const S = cat ? SPC_CAT[cat] : null;
      return S ? `<span style="display:inline-block;background:${S.c};color:${S.t};font-weight:800;border-radius:8px;padding:${big ? '6px 12px' : '2px 8px'};font-size:${big ? 18 : 13}px">${S.name}${S.n ? ` · ${S.n} of 5` : ''}</span>`
        : `<span style="display:inline-block;background:#2b3a4a;color:#c9d4df;font-weight:700;border-radius:8px;padding:${big ? '6px 12px' : '2px 8px'};font-size:${big ? 18 : 13}px">No storms expected</span>`; };
    let sel = Math.max(0, D.findIndex(x => x.r.lvl === Math.max(...D.map(y => y.r.lvl))));
    const worst = D.reduce((a, x) => x.r.lvl > a.r.lvl ? x : a, D[0]);
    const head = worst.r.lvl >= 1 ? `⚠️ <b>${dayName(worst.r)}</b> has ${/^[AEIOU]/.test(SPC_CAT[worst.r.cat].name) ? 'an' : 'a'} <b>${SPC_CAT[worst.r.cat].name.toLowerCase()} risk</b> (level ${worst.r.lvl} of 5) of severe storms for ${esc(opt.name)}.`
      : worst.r.lvl === 0 ? `⛈️ Some thunderstorms are possible, but no severe storms are expected for ${esc(opt.name)} in the next 3 days.`
      : `✅ No severe storms are expected for ${esc(opt.name)} in the next 3 days.`;
    const card = (x, i) => { const r = x.r, S = r.cat ? SPC_CAT[r.cat] : null;
      const hz = Object.entries(r.haz).map(([k, h]) => { const H = SPC_HAZ[k]; return [h.pct && H[1] ? `${H[0]} <b>${h.pct}%</b> chance of ${H[1]}` : '', h.sig && H[2] ? `<span style="color:#ff8787">⚫ ${H[2]}</span>` : ''].filter(Boolean).join('<br>'); }).filter(Boolean);
      return `<div data-d="${i}" style="cursor:pointer;border:2px solid ${i === sel ? (S ? S.c : '#74c0fc') : 'var(--line)'};border-radius:12px;padding:12px 14px;background:${S ? S.c + '14' : '#ffffff05'}">
        <div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px"><b style="font-size:17px">${dayName(r)}</b><span class="muted" style="font-size:12px">${spcTime(r.valid, tz, {month: 'short', day: 'numeric'}) || ''}</span></div>
        <div style="margin:8px 0">${badge(r.cat, true)}</div>
        <div style="font-size:14px;line-height:1.45">${S ? S.say : 'No thunderstorms are expected.'}</div>
        ${hz.length ? `<div style="margin-top:8px;font-size:14px;line-height:1.6">${hz.join('<br>')}<div class="muted" style="font-size:11px">within 25 miles of you</div></div>` : ''}
        ${r.near ? `<div class="muted" style="margin-top:8px;font-size:13px">${badge(r.near.cat)} begins about <b style="color:var(--text)">${Math.max(5, Math.round(r.near.km * 0.621 / 5) * 5)} miles ${dirWord(r.near.dir)}</b></div>` : ''}</div>`; };
    const draw = () => {
      const x = D[sel], r = x.r;
      box.innerHTML = `<div style="font-size:16px;line-height:1.5;margin-bottom:10px">${head}</div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:10px">${D.map(card).join('')}</div>
        <div style="display:flex;flex-wrap:wrap;gap:12px;margin-top:12px;align-items:flex-start">
          <div style="flex:1 1 380px;min-width:280px"><div id="${opt.id}OlMap" style="width:100%;aspect-ratio:4/3;border-radius:10px;border:1px solid var(--line);background:#0b1118"></div>
            <div style="margin-top:6px;display:flex;flex-wrap:wrap;gap:4px">${Object.keys(SPC_CAT).map(k => badge(k)).join('')}</div></div>
          <div style="flex:1 1 300px;min-width:260px;font-size:14px;line-height:1.55">
            <div style="font-weight:700;margin-bottom:4px">${dayName(r)}: what forecasters are saying</div>
            <div>${x.day.summary ? esc(x.day.summary === x.day.summary.toUpperCase() ? x.day.summary.charAt(0) + x.day.summary.slice(1).toLowerCase() : x.day.summary) : '<span class="muted">No summary.</span>'}</div>
            <div class="muted" style="font-size:12px;margin-top:8px">Covers ${spcTime(r.valid, tz, {weekday: 'short', hour: 'numeric'}) || '?'} to ${spcTime(r.expire, tz, {weekday: 'short', hour: 'numeric'}) || '?'}. Issued ${spcTime(r.issue, tz, {weekday: 'short', hour: 'numeric', minute: '2-digit'}) || '?'}.</div></div></div>
        <div class="muted" style="font-size:12px;margin-top:8px">From the NOAA <a href="https://www.spc.noaa.gov/products/outlook/" target="_blank" rel="noopener" style="color:#74c0fc">Storm Prediction Center</a>, checked ${J.fetched ? new Date(J.fetched.replace('Z', ':00Z')).toLocaleTimeString('en-US', {timeZone: tz, hour: 'numeric', minute: '2-digit'}) : ''}.
          "Within 25 miles" chances are for anywhere near you, not your exact spot. Tap a day to map it. Outlooks are for severe storms only; winter weather shows in Storm mode and the forecast.</div>`;
      box.querySelectorAll('[data-d]').forEach(el => el.onclick = () => { sel = +el.dataset.d; draw(); });
      const el = document.getElementById(opt.id + 'OlMap'); if (!el || typeof L === 'undefined') return;
      if (radarMaps['ol' + opt.id]) radarMaps['ol' + opt.id].destroy();
      const map = L.map(el, {attributionControl: false, zoomControl: true, minZoom: 3, maxZoom: 9}).setView(pts[0], 5);
      L.tileLayer(TWMAP.base, {maxZoom: 16}).addTo(map);
      map.createPane('labels'); map.getPane('labels').style.zIndex = 650; map.getPane('labels').style.pointerEvents = 'none';
      L.tileLayer(TWMAP.ref, {maxZoom: 16, pane: 'labels'}).addTo(map);
      const fs = (x.day.cat || []).filter(f => SPC_CAT[f.p.LABEL]).sort((a, b) => SPC_CAT[a.p.LABEL].n - SPC_CAT[b.p.LABEL].n);
      fs.forEach(f => L.geoJSON(f.g, {style: {color: SPC_CAT[f.p.LABEL].c, weight: 1.5, fillColor: SPC_CAT[f.p.LABEL].c, fillOpacity: 0.35}}).bindTooltip(SPC_CAT[f.p.LABEL].name).addTo(map));
      opt.points.forEach(p => L.circleMarker([+p.lat, +p.lon], {radius: 6, color: '#fff', weight: 2, fillColor: '#ffb347', fillOpacity: 1, pane: 'labels'}).bindTooltip(esc(p.name), {className: 'simlbl'}).addTo(map));
      const risky = fs.filter(f => SPC_CAT[f.p.LABEL].n >= 1);
      if (risky.length) { let b = L.geoJSON(risky[0].g).getBounds(); risky.forEach(f => b = b.extend(L.geoJSON(f.g).getBounds())); pts.forEach(p => b.extend(p)); map.fitBounds(b, {padding: [12, 12], maxZoom: 7}); }
      radarMaps['ol' + opt.id] = {map, stop() { }, destroy() { try { map.remove(); } catch (e) { } delete radarMaps['ol' + opt.id]; }};
      setTimeout(() => { try { map.invalidateSize(); } catch (e) { } }, 60);
    };
    draw();
  }
  outlookWidget(document.getElementById('olKC'), {id: 'kc', tz: 'America/Chicago', name: 'Olathe & Gardner',
    points: [{name: 'Olathe', lat: 38.8814, lon: -94.8191}, {name: 'Gardner', lat: 38.8108, lon: -94.9272}]});

  // ---------- Storm history ----------
  // storms/<lat>_<lon>.json tiles are built by the cloud from NOAA's severe weather database + daily reports.
  const shTiles = {};
  const shTile = k => shTiles[k] || (shTiles[k] = tfetch(`storms/${k}.json`, {}, 25000).then(r => r.ok ? r.json() : {t: [], h: [], w: []}).catch(() => null));
  const shMeta = () => shTiles.meta || (shTiles.meta = tfetch(`storms/meta.json?t=${Math.floor(Date.now() / 3600e3)}`, {}, 15000).then(r => r.ok ? r.json() : null).catch(() => null));
  const segKm = (pt, la1, lo1, la2, lo2) => { const cx = Math.cos(pt[0] * Math.PI / 180), ax = (lo1 - pt[1]) * cx, ay = la1 - pt[0], bx = (lo2 - pt[1]) * cx, by = la2 - pt[0];
    const dx = bx - ax, dy = by - ay, L2 = dx * dx + dy * dy, t = L2 ? Math.max(0, Math.min(1, -(ax * dx + ay * dy) / L2)) : 0;
    return kmBetween(pt, [la1 + (la2 - la1) * t, lo1 + (lo2 - lo1) * t]); };
  const EFC = ['#74c0fc', '#69db7c', '#ffd43b', '#ff922b', '#f03e3e', '#c2255c'];
  const efName = (m, y) => m < 0 ? 'Tornado (strength unknown)' : `${y >= 2007 ? 'EF' : 'F'}${m} tornado`;
  const ymdDate = n => new Date(Date.UTC(Math.floor(n / 10000), Math.floor(n / 100) % 100 - 1, n % 100, 12));
  const ymdStr = (n, o = {month: 'short', day: 'numeric', year: 'numeric'}) => ymdDate(n).toLocaleDateString('en-US', {timeZone: 'UTC', ...o});
  const agoY = n => { const d = (Date.now() - ymdDate(n)) / 864e5; return d < 45 ? `${Math.max(1, Math.round(d))} days ago` : d < 700 ? `${Math.round(d / 30.4)} months ago` : `${Math.round(d / 365.25)} years ago`; };
  async function historyWidget(box, opt) {
    // opt: {id, name, points: [{name, lat, lon}]}
    if (!box) return;
    box.innerHTML = '<div class="muted">Looking through 70+ years of storm reports…</div>';
    const pts = opt.points.map(p => [+p.lat, +p.lon]), R = 40.23, NEAR = 16.1;      // 25 miles around, 10 miles "near you"
    const keys = new Set(); pts.forEach(([la, lo]) => { for (const a of [la - 0.4, la + 0.4]) for (const b of [lo - 0.5, lo + 0.5]) keys.add(`${Math.floor(a)}_${Math.floor(b)}`); });
    const [meta, ...tiles] = await Promise.all([shMeta(), ...[...keys].map(shTile)]);
    if (tiles.some(t => t === null) || !meta) { box.innerHTML = `<div class="muted">Storm history isn't available right now${location.protocol === 'file:' ? ' (it loads on the live website)' : ''}. <a href="#" data-retry style="color:#74c0fc">Try again</a></div>`;
      box.querySelector('[data-retry]').onclick = ev => { ev.preventDefault(); Object.keys(shTiles).forEach(k => { if (shTiles[k] && typeof shTiles[k].then === 'function') delete shTiles[k]; }); historyWidget(box, opt); }; return; }
    const seen = new Set(), T = [], H = [], W = [];
    tiles.forEach(t => {
      (t.t || []).forEach(r => { const k = r.slice(0, 6).join(); if (seen.has(k)) return; seen.add(k); const km = Math.min(...pts.map(pt => segKm(pt, r[2], r[3], r[4], r[5]))); if (km <= R) T.push({r, km}); });
      (t.h || []).forEach(r => { const km = Math.min(...pts.map(pt => kmBetween(pt, [r[2], r[3]]))); if (km <= R) H.push({r, km}); });
      (t.w || []).forEach(r => { const km = Math.min(...pts.map(pt => kmBetween(pt, [r[2], r[3]]))); if (km <= R) W.push({r, km}); }); });
    [T, H, W].forEach(a => a.sort((x, y) => y.r[0] - x.r[0]));
    const mi = km => km < 1.6 ? 'right here' : `${Math.round(km * 0.621)} mi away`, fmt = n => n.toLocaleString('en-US');
    const prelim = r => meta.db_end && Math.floor(r[0] / 10000) > meta.db_end ? ' <span class="muted" style="font-size:11px">(preliminary)</span>' : '';
    const lastOf = (a, near) => a.find(x => x.km <= near) || null;
    const tLine = x => `${efName(x.r[1], Math.floor(x.r[0] / 10000))}${x.r[6] ? `, ${x.r[6]} mi long` : ''}`, hLine = x => `${hailName(x.r[1])} hail`, wLine = x => x.r[1] >= 58 ? `${x.r[1]} mph wind${x.r[4] ? ' (measured)' : ''}` : 'damaging wind';
    const lastRow = (ic, label, a, line) => { const x = lastOf(a, NEAR) || lastOf(a, R), far = x && x.km > NEAR;
      return `<tr><td style="text-align:left;white-space:nowrap">${ic} <b>${label}</b></td><td style="text-align:left">${x ? `<b>${ymdStr(x.r[0])}</b> <span class="muted">(${agoY(x.r[0])})</span>${prelim(x.r)}<br><span style="font-size:13px">${line(x)}, ${mi(x.km)}${far ? ' <span class="muted">(nothing closer)</span>' : ''}</span>` : '<span class="muted">none reported within 25 miles</span>'}</td></tr>`; };
    const top = (a, score) => a.slice().sort((x, y) => score(y) - score(x) || y.r[0] - x.r[0])[0];
    const bigT = top(T, x => x.r[1]), deadT = top(T.filter(x => x.r[8] > 0), x => x.r[8]), bigH = top(H, x => x.r[1]), bigW = top(W.filter(x => x.r[1] >= 58), x => x.r[1]);
    const big = [bigT && bigT.r[1] >= 0 && `🌪️ Strongest tornado: <b>${tLine(bigT)}</b> on ${ymdStr(bigT.r[0])} (${mi(bigT.km)})${bigT.r[9] ? `, ${bigT.r[9]} injured` : ''}`,
      deadT && `🕯️ Deadliest tornado: ${ymdStr(deadT.r[0])}, <b>${deadT.r[8]} killed</b>${deadT.r[9] ? `, ${deadT.r[9]} injured` : ''} (${tLine(deadT)}, ${mi(deadT.km)})`,
      bigH && `🧊 Largest hail: <b>${hailName(bigH.r[1])}</b> on ${ymdStr(bigH.r[0])} (${mi(bigH.km)})`,
      bigW && `💨 Strongest wind: <b>${bigW.r[1]} mph</b>${bigW.r[4] ? ' (measured)' : ' (estimated)'} on ${ymdStr(bigW.r[0])} (${mi(bigW.km)})`].filter(Boolean);
    // this date in history (today and the 3 days around it)
    const now = new Date(), md = d => (d.getMonth() + 1) * 100 + d.getDate(), win = new Set([-1, 0, 1].map(o => md(new Date(now.getTime() + o * 864e5))));
    const onDate = [...T.map(x => ({...x, k: 't'})), ...H.filter(x => x.r[1] >= 1.75).map(x => ({...x, k: 'h'})), ...W.filter(x => x.r[1] >= 70).map(x => ({...x, k: 'w'}))]
      .filter(x => win.has(x.r[0] % 10000) && Math.floor(x.r[0] / 10000) < now.getFullYear()).sort((a, b) => b.r[0] - a.r[0]).slice(0, 6);
    const odLine = onDate.length ? onDate.map(x => `<div>• <b>${ymdStr(x.r[0])}</b>: ${x.k === 't' ? tLine(x) : x.k === 'h' ? hLine(x) : wLine(x)}, ${mi(x.km)}</div>`).join('')
      : `<div class="muted">No tornadoes, big hail or very strong winds were reported within 25 miles around ${now.toLocaleDateString('en-US', {month: 'long', day: 'numeric'})} in any year on record.</div>`;
    // when storms happen here
    const byMo = k => { const c = Array(12).fill(0); (k === 't' ? T : k === 'h' ? H : W).forEach(x => c[Math.floor(x.r[0] / 100) % 100 - 1]++); return c; };
    const mT = byMo('t'), mH = byMo('h'), mW = byMo('w'), tot = mT.map((v, i) => v + mH[i] + mW[i]);
    const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const pk = tot.map((v, i) => [v, i]).sort((a, b) => b[0] - a[0]), peak = pk.slice(0, pk[1] && pk[1][0] >= pk[0][0] * 0.6 ? 2 : 1).map(([, i]) => i).sort((a, b) => a - b);
    const thisMo = tot[now.getMonth()], share = tot.reduce((a, b) => a + b, 0) ? thisMo / tot.reduce((a, b) => a + b, 0) : 0;
    const from = Math.min(...[...T, ...H, ...W].map(x => Math.floor(x.r[0] / 10000)), 1950);
    box.innerHTML = `<div style="font-size:16px;line-height:1.55;margin-bottom:10px">Within 25 miles of ${esc(opt.name)} since ${from}: <b>${fmt(T.length)}</b> tornadoes, <b>${fmt(H.length)}</b> reports of hail 1" or larger, and <b>${fmt(W.length)}</b> damaging wind reports.
        ${tot.some(v => v) ? `Storms peak in <b>${MON[peak[0]]}${peak[1] != null ? ' and ' + MON[peak[1]] : ''}</b>; ${MON[now.getMonth()]} has ${share < 0.02 ? 'very few' : share < 0.06 ? 'some' : 'a lot'} of them.` : ''}</div>
      <div style="display:flex;flex-wrap:wrap;gap:14px">
        <div style="flex:1 1 340px;min-width:280px"><div style="font-weight:700;margin-bottom:4px">The last time, near you</div>
          <table style="width:100%">${lastRow('🌪️', 'Tornado', T, tLine)}${lastRow('🧊', 'Hail 1"+', H, hLine)}${lastRow('💨', 'Damaging wind', W, wLine)}</table>
          <div class="muted" style="font-size:12px;margin-top:2px">"Near you" is within 10 miles; if nothing was that close, the nearest within 25 miles.</div>
          ${big.length ? `<div style="font-weight:700;margin:12px 0 4px">The biggest on record (within 25 miles)</div><div style="line-height:1.8;font-size:14px">${big.join('<br>')}</div>` : ''}
          <div style="font-weight:700;margin:12px 0 4px">This week in history</div><div style="line-height:1.7;font-size:14px">${odLine}</div></div>
        <div style="flex:1 1 360px;min-width:280px"><div id="${opt.id}ShMap" style="width:100%;aspect-ratio:1/1;max-height:420px;border-radius:10px;border:1px solid var(--line);background:#0b1118"></div>
          <div class="muted" style="font-size:12px;margin-top:6px">Tornado tracks by strength: ${EFC.map((c, i) => `<span style="color:${c}">━ ${i}</span>`).join(' ')} <span style="color:#868e96">━ ?</span> · <span style="color:#fcc419">●</span> hail 2"+ · <span style="color:#da77f2">●</span> wind 75+ mph · circle = 25 miles</div></div></div>
      <div class="chart" style="height:210px;margin-top:12px"><canvas id="${opt.id}ShCh"></canvas></div>
      <div class="muted" style="font-size:12px;margin-top:6px">Source: NOAA Storm Prediction Center severe weather database${meta.db_end ? ` (official through ${meta.db_end}; later reports are preliminary, through ${meta.recent_through ? ymdStr(+meta.recent_through.replace(/-/g, '')) : '?'})` : ''}.
        Reports come from people who saw or measured the storm, so towns and roads have more of them than open country, and older years have fewer.</div>`;
    const cv = document.getElementById(opt.id + 'ShCh');
    if (cv && typeof Chart !== 'undefined') { if (twChart[opt.id + 'Sh']) twChart[opt.id + 'Sh'].destroy();
      twChart[opt.id + 'Sh'] = new Chart(cv, {type: 'bar', data: {labels: MON, datasets: [{label: 'Tornadoes', data: mT, backgroundColor: '#f03e3e'}, {label: 'Hail 1"+', data: mH, backgroundColor: '#fcc419'}, {label: 'Damaging wind', data: mW, backgroundColor: '#9775fa'}]},
        options: {maintainAspectRatio: false, plugins: {legend: {position: 'bottom', labels: {boxWidth: 12}}, title: {display: true, text: 'Reports by month (all years)', color: '#8ea0b4'}},
          scales: {x: {stacked: true}, y: {stacked: true, title: {display: true, text: 'reports'}}}}}); }
    const el = document.getElementById(opt.id + 'ShMap'); if (!el || typeof L === 'undefined') return;
    if (radarMaps['sh' + opt.id]) radarMaps['sh' + opt.id].destroy();
    const map = L.map(el, {attributionControl: false, minZoom: 6, maxZoom: 13}).setView(pts[0], 9);
    L.tileLayer(TWMAP.base, {maxZoom: 16}).addTo(map);
    map.createPane('labels'); map.getPane('labels').style.zIndex = 650; map.getPane('labels').style.pointerEvents = 'none';
    L.tileLayer(TWMAP.ref, {maxZoom: 16, pane: 'labels'}).addTo(map);
    pts.forEach(p => L.circle(p, {radius: R * 1000, color: '#adb5bd', weight: 1, dashArray: '4 4', fill: false, interactive: false}).addTo(map));
    H.filter(x => x.r[1] >= 2).forEach(x => L.circleMarker([x.r[2], x.r[3]], {radius: 2 + x.r[1] * 1.2, color: '#fcc419', weight: 1, fillOpacity: 0.5}).bindTooltip(`${hailName(x.r[1])} hail · ${ymdStr(x.r[0])}`).addTo(map));
    W.filter(x => x.r[1] >= 75).forEach(x => L.circleMarker([x.r[2], x.r[3]], {radius: 4, color: '#da77f2', weight: 1, fillOpacity: 0.6}).bindTooltip(`${x.r[1]} mph wind · ${ymdStr(x.r[0])}`).addTo(map));
    T.slice().sort((a, b) => a.r[1] - b.r[1]).forEach(x => { const c = x.r[1] >= 0 ? EFC[Math.min(5, x.r[1])] : '#868e96', tip = `${tLine(x)} · ${ymdStr(x.r[0])}${x.r[8] ? ` · ${x.r[8]} killed` : ''}`;
      const ll = [[x.r[2], x.r[3]], [x.r[4], x.r[5]]];
      (ll[0][0] === ll[1][0] && ll[0][1] === ll[1][1] ? L.circleMarker(ll[0], {radius: 4, color: c, weight: 2, fillOpacity: 0.9}) : L.polyline(ll, {color: c, weight: 2 + Math.max(0, x.r[1]), opacity: 0.85}))
        .bindTooltip(tip).addTo(map); });
    pts.forEach((p, i) => L.circleMarker(p, {radius: 6, color: '#fff', weight: 2, fillColor: '#ffb347', fillOpacity: 1, pane: 'labels'}).bindTooltip(esc(opt.points[i].name), {className: 'simlbl'}).addTo(map));
    radarMaps['sh' + opt.id] = {map, stop() { }, destroy() { try { map.remove(); } catch (e) { } delete radarMaps['sh' + opt.id]; }};
    setTimeout(() => { try { map.invalidateSize(); } catch (e) { } }, 60);
  }
  const historyLazy = (box, opt) => { if (!box) return; const go = () => historyWidget(box, opt).catch(e => { box.innerHTML = `<div class="muted">Couldn't build storm history (${esc(e.message)}).</div>`; });
    if ('IntersectionObserver' in window) { const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { io.disconnect(); go(); } }, {rootMargin: '300px'}); io.observe(box); } else go(); };
  historyLazy(document.getElementById('shKC'), {id: 'kc', name: 'Olathe & Gardner', points: [{name: 'Olathe', lat: 38.8814, lon: -94.8191}, {name: 'Gardner', lat: 38.8108, lon: -94.9272}]});

  // ---------- Snow season tracker ----------
  // Uses the same NOAA station history as "Today vs. normal & records" (one download serves both).
  const SNOWY = /snow|flurr|sleet|wintry|blizzard|ice pellets/i;
  const snowAmt = txt => { const t = (txt || '').replace(/\s+/g, ' '), W = {one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10};
    let m = t.match(/(?:new )?snow (?:and sleet )?accumulation of (\w+) to (\w+) inch/i); if (m) return `${W[m[1]] || m[1]}–${W[m[2]] || m[2]}"`;
    m = t.match(/(?:new )?snow (?:and sleet )?accumulation of (?:around |up to |near )(\w+) inch/i); if (m) return `around ${W[m[1]] || m[1]}"`;
    if (/accumulation of less than (?:one|half an) inch/i.test(t)) return 'under 1"';
    if (/little or no (?:snow )?accumulation/i.test(t)) return 'little or no accumulation';
    return ''; };
  async function seasonWidget(box, opt) {
    // opt: same as climoWidget
    if (!box) return;
    box.innerHTML = '<div class="muted">Looking up the snow season…</div>';
    let C; try { C = await climoData(opt); }
    catch (e) { box.innerHTML = `<div class="muted">Couldn't get snow history (${esc(e.message)}). <a href="#" data-retry style="color:#74c0fc">Try again</a></div>`;
      box.querySelector('[data-retry]').onclick = ev => { ev.preventDefault(); seasonWidget(box, opt); }; return; }
    const {base, rows, today} = C, Z = base.season;
    if (!Z) { box.innerHTML = '<div class="muted">Snow history is still loading; refresh in a minute.</div>'; return; }
    const tz = opt.tz, y0 = +today.slice(0, 4) - (+today.slice(5, 7) >= 7 ? 0 : 1), sStart = `${y0}-07-01`, D = k => base.days[k] || [];
    const md = (off, y = y0) => new Date(Date.UTC(y, 6, 1 + off, 12)).toLocaleDateString('en-US', {timeZone: 'UTC', month: 'short', day: 'numeric'});
    const obs = {}; rows.forEach(r => obs[r[0]] = {lo: av(r[2]), sn: av(r[4]), sd: av(r[5])});
    // this season so far
    let sn = 0, snN = 0, nrm = 0, ff = null, lf = null, big = null, depth = null; const cum = [], cumN = [], labels = [];
    for (let ds = sStart, i = 0; ds <= dayAdd(sStart, 364); ds = dayAdd(ds, 1), i++) {
      const d = D(ds.slice(5)), o = obs[ds];
      if (d[7] != null) nrm += d[7];
      if (ds < today && o) { if (o.sn != null) { sn += o.sn; snN++; if (o.sn >= 0.1 && (!big || o.sn > big[1])) big = [ds, o.sn]; } if (o.lo != null && o.lo <= 32) { if (!ff && ds.slice(5, 7) >= '07') ff = ds; if (ds.slice(5, 7) < '07') lf = ds; } }
      if (ds >= `${y0}-10-01` && ds <= `${y0 + 1}-05-31`) { labels.push(new Date(ds + 'T12:00:00Z').toLocaleDateString('en-US', {timeZone: 'UTC', month: 'short', day: 'numeric'})); cumN.push(+nrm.toFixed(2)); cum.push(ds < today ? +sn.toFixed(2) : null); }
    }
    for (let i = 1; i <= 4; i++) { const o = obs[dayAdd(today, -i)]; if (o && o.sd != null) { depth = o.sd; break; } }
    let nrmToDate = 0; for (let ds = sStart; ds < today; ds = dayAdd(ds, 1)) { const d = D(ds.slice(5)); if (d[7] != null) nrmToDate += d[7]; }
    const full = Z.normal != null ? Z.normal : nrm, pct = nrmToDate > 0.3 ? Math.round(sn / nrmToDate * 100) : null, f1 = v => v < 0.05 && v > 0 ? 'a trace' : `${v.toFixed(1)}"`;
    // next snow chance in the forecast
    const P = (opt.periods || []).filter(q => Date.parse(q.start) > Date.now() - 11 * 3600e3), nx = P.find(q => SNOWY.test(q.short || '') || (SNOWY.test(q.detail || '') && (q.pop || 0) >= 20 && !/no snow/i.test(q.detail || '')));
    const nxWhen = nx ? (() => { const h = (Date.parse(nx.start) - Date.now()) / 3600e3; return h <= 2 ? 'now' : h < 36 ? `in about ${Math.round(h)} hours` : `in ${Math.round(h / 24)} days`; })() : '';
    const nxLine = nx ? `❄️ <b>Next snow chance: ${esc(nx.name)}</b> (${nxWhen})${nx.pop ? `, ${nx.pop}% chance` : ''}: ${esc(nx.short)}${snowAmt(nx.detail) ? `, <b>${snowAmt(nx.detail)}</b>` : ''}.`
      : '☀️ No snow in the 7-day forecast.';
    // white Christmas
    const mmdd = today.slice(5), xmasSeason = mmdd >= '11-15' && mmdd <= '12-25', xmasP = P.find(q => new Date(q.start).toLocaleDateString('en-CA', {timeZone: tz}).slice(5) === '12-25' && q.is_day);
    const X = Z.xmas, xmasLine = X && xmasSeason ? `<div style="border:1px solid #74c0fc;border-radius:12px;padding:10px 14px;margin:10px 0;background:#74c0fc12">🎄 <b>White Christmas?</b> Historically a <b>${X.pct}%</b> chance of 1" or more of snow on the ground on Christmas morning${X.pct91 != null ? ` (${X.pct91}% since ${base.nFrom})` : ''}. ${X.last ? `The last one was <b>${X.last}</b>.` : ''}
      ${xmasP ? `<br>Christmas Day forecast: <b>${esc(xmasP.short)}</b>, high ${xmasP.temp_f}°${xmasP.pop ? `, ${xmasP.pop}% chance of precipitation` : ''}.` : ''}${depth != null && depth >= 1 ? ` There's <b>${depth}"</b> on the ground now.` : ''}</div>` : '';
    // freeze dates
    const ffLine = Z.ff ? (ff ? `🥶 First freeze this fall: <b>${new Date(ff + 'T12:00:00Z').toLocaleDateString('en-US', {timeZone: 'UTC', month: 'short', day: 'numeric'})}</b> (usually around ${md(Z.ff.med)})`
      : `🥶 First fall freeze hasn't happened yet; it usually comes around <b>${md(Z.ff.med)}</b> (latest on record: ${md(Z.ff.late[1])}, ${Z.ff.late[0]})`) : '';
    const springNow = mmdd >= '01-01' && mmdd < '07-01';
    const lfLine = Z.lf ? `🌱 Last spring freeze usually comes around <b>${md(Z.lf.med)}</b>; the latest on record was ${md(Z.lf.late[1], Z.lf.late[0])}, ${Z.lf.late[0] + 1}.${springNow && lf ? ` This year's latest so far: ${new Date(lf + 'T12:00:00Z').toLocaleDateString('en-US', {timeZone: 'UTC', month: 'short', day: 'numeric'})}.` : ''}` : '';
    const seasonName = `${y0}–${String(y0 + 1).slice(2)}`;
    box.innerHTML = `<div style="font-size:16px;line-height:1.55">❄️ <b>${seasonName} season so far: ${sn > 0 ? f1(sn) + '</b> of snow' : 'no snow yet</b>'}${nrmToDate > 0.05 ? `, vs. ${nrmToDate.toFixed(1)}" normal by now${pct != null ? ` (<b>${pct}%</b>)` : ''}` : ''}. A normal season brings about <b>${full.toFixed(1)}"</b>.
        ${big ? ` Biggest snow so far: ${big[1].toFixed(1)}" on ${new Date(big[0] + 'T12:00:00Z').toLocaleDateString('en-US', {timeZone: 'UTC', month: 'short', day: 'numeric'})}.` : ''}${depth != null && depth >= 1 && !xmasLine ? ` <b>${depth}"</b> on the ground.` : ''}</div>
      <div style="margin:8px 0 2px;height:14px;border-radius:7px;background:#ffffff12;position:relative;overflow:hidden;max-width:720px" title="Season so far vs. a normal full season">
        <div style="position:absolute;left:0;top:0;bottom:0;width:${Math.min(100, sn / Math.max(full, 0.1) * 100)}%;background:linear-gradient(90deg,#74c0fc,#d0ebff)"></div>
        <div style="position:absolute;top:0;bottom:0;left:${Math.min(100, nrmToDate / Math.max(full, 0.1) * 100)}%;width:2px;background:#ffb347"></div></div>
      <div class="muted" style="font-size:12px;max-width:720px">Blue: snow so far · orange line: normal by today · full bar: a normal whole season (${full.toFixed(1)}")</div>
      <div style="font-size:15px;margin-top:12px">${nxLine}</div>${xmasLine}
      <div style="line-height:1.8;margin-top:10px;font-size:14px">${[ffLine, lfLine].filter(Boolean).map(x => `<div>${x}</div>`).join('')}</div>
      <div class="chart" style="height:230px;margin-top:10px"><canvas id="${opt.id}SnCh"></canvas></div>
      <div style="display:flex;flex-wrap:wrap;gap:6px 24px;font-size:14px;margin-top:10px">
        ${Z.most ? `<div>🏔️ Snowiest season: <b>${Z.most[1].toFixed(1)}"</b> (${Z.most[0]}–${String(Z.most[0] + 1).slice(2)})</div>` : ''}
        ${Z.least ? `<div>🍂 Least snowy: <b>${f1(Z.least[1])}</b> (${Z.least[0]}–${String(Z.least[0] + 1).slice(2)})</div>` : ''}
        ${Z.big.length ? `<div>📏 Biggest one-day snows: ${Z.big.map(([d, v]) => `<b>${v.toFixed(1)}"</b> ${new Date(d + 'T12:00:00Z').toLocaleDateString('en-US', {timeZone: 'UTC', month: 'short', day: 'numeric', year: 'numeric'})}`).join(' · ')}</div>` : ''}</div>
      <div class="muted" style="font-size:12px;margin-top:8px">Snow seasons run July through June. ${esc(base.name)} records since ${base.from} (${Z.n} complete seasons). Normals are the ${base.nFrom}–${base.nTo} average. "White Christmas" = 1" or more on the ground Christmas morning. Source: NOAA via ACIS; forecast: NWS.</div>`;
    const cv = document.getElementById(opt.id + 'SnCh');
    if (cv && typeof Chart !== 'undefined') { if (twChart[opt.id + 'Sn']) twChart[opt.id + 'Sn'].destroy();
      twChart[opt.id + 'Sn'] = new Chart(cv, {type: 'line', data: {labels, datasets: [
        {label: `${seasonName} so far`, data: cum, borderColor: '#74c0fc', backgroundColor: '#74c0fc33', fill: true, borderWidth: 2, pointRadius: 0},
        {label: 'Normal season', data: cumN, borderColor: '#ffb347', borderDash: [5, 4], borderWidth: 2, pointRadius: 0}]},
        options: {maintainAspectRatio: false, interaction: {mode: 'index', intersect: false}, plugins: {legend: {position: 'bottom', labels: {boxWidth: 12}},
          title: {display: true, text: 'Snow piling up through the season (inches, October to May)', color: '#8ea0b4'}, tooltip: {callbacks: {label: c => c.parsed.y == null ? null : `${c.dataset.label}: ${c.parsed.y.toFixed(1)}"`}}},
          scales: {x: {ticks: {maxTicksLimit: 9}}, y: {beginAtZero: true, title: {display: true, text: 'inches'}}}}}); }
  }
  const seasonLazy = (box, opt) => { if (!box) return; const go = () => seasonWidget(box, opt).catch(e => { box.innerHTML = `<div class="muted">Couldn't build this (${esc(e.message)}).</div>`; });
    if ('IntersectionObserver' in window) { const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { io.disconnect(); go(); } }, {rootMargin: '300px'}); io.observe(box); } else go(); };
  seasonLazy(document.getElementById('snKC'), {id: 'snKC', lat: 38.85, lon: -94.87, tz: 'America/Chicago', name: 'Olathe', sid: 'MCIthr 9', sidName: 'Kansas City area',
    periods: (typeof NWS !== 'undefined' && NWS.Olathe && NWS.Olathe.periods) || []});

  // ---------- Daily briefing (+ read aloud) ----------
  // A short "here's your day" written from the forecast data already on the page. No AI service: plain rules.
  const climoCached = opt => { try { const sid = opt.sid || ((LS(`tw_climo_sid_${opt.id}`) || {}).s || {}).sid; if (!sid) return null;
    return LS(`tw_climo2_${sid.replace(/\W/g, '_')}`) ? climoData(opt) : null; } catch (e) { return null; } };
  const lower1 = s => (s || '').toLowerCase(), hr12 = (ms, tz) => new Date(ms).toLocaleTimeString('en-US', {timeZone: tz, hour: 'numeric'});
  const sayIt = s => { const es = window.TW_LANG === 'es'; let t = s.replace(/<[^>]+>/g, ''); if (es) t = window.TW_ES.T(t);
    t = t.replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]/gu, '');
    return (es ? t.replace(/(-?\d+)°/g, '$1 grados').replace(/(\d)%/g, '$1 por ciento').replace(/\bmph\b/g, 'millas por hora').replace(/(\d(?:\.\d+)?)"/g, '$1 pulgadas').replace(/–/g, ' a ')
      : t.replace(/(-?\d+)°/g, '$1 degrees').replace(/(\d)%/g, '$1 percent').replace(/\bmph\b/g, 'miles per hour').replace(/(\d(?:\.\d+)?)"/g, '$1 inches').replace(/\b1 inches/g, '1 inch').replace(/–/g, ' to '))
      .replace(/\s+/g, ' ').trim(); };
  async function briefWidget(box, opt) {
    // opt: {id, tz, name, places: [names], now, hourly, periods, alerts: [{title, until}], climo: {...climo opt}, spcPts: [{name, lat, lon}]}
    if (!box) return;
    const tz = opt.tz, nowMs = Date.now(), H = (opt.hourly || []).filter(h => Date.parse(h.time) >= nowMs - 3600e3), P = (opt.periods || []).filter(q => Date.parse(q.start) > nowMs - 11 * 3600e3);
    if (!P.length) { box.innerHTML = '<div class="muted">No forecast available for a briefing yet.</div>'; return; }
    const hrNow = +new Date().toLocaleString('en-US', {timeZone: tz, hour: 'numeric', hour12: false}) % 24, today = new Date().toLocaleDateString('en-CA', {timeZone: tz});
    let C = null, J = null;
    const build = () => {
      const S = [], add = (h, cls) => S.push({h, cls});
      const dD = k => C && C.base.days[k] ? C.base.days[k] : null;
      const vsN = (t, ds, lo) => { const d = dD(ds.slice(5)); if (!d || t == null) return ''; const n = lo ? d[5] : d[4]; if (n == null) return ''; const x = Math.round(t - n);
        return Math.abs(x) <= 2 ? ' (about normal)' : ` (${Math.abs(x)}° ${x > 0 ? 'warmer' : 'colder'} than normal)`; };
      add(`${hrNow < 12 ? 'Good morning' : hrNow < 17 ? 'Good afternoon' : 'Good evening'}! Here's your weather for ${new Date().toLocaleDateString('en-US', {timeZone: tz, weekday: 'long', month: 'long', day: 'numeric'})} in ${esc(opt.name)}.`);
      // warnings first
      const st = window.twStormNow && opt.places.some(n => window.twStormNow.places.includes(n)) ? window.twStormNow : null;
      if (st) add(`${st.icon} <b>A ${esc(st.event.toLowerCase())} is in effect${st.until ? ` until ${st.until}` : ''}.</b> Check Storm mode for what to do right now.`, 'warn');
      (opt.alerts || []).filter(a => !st || !new RegExp(st.event, 'i').test(a.title)).slice(0, 2).forEach(a =>
        add(`⚠️ A <b>${esc(a.title)}</b> is in effect${a.until ? ` until ${new Date(a.until).toLocaleString('en-US', {timeZone: tz, weekday: 'short', hour: 'numeric', minute: '2-digit'})}` : ''}.`, 'warn'));
      // now
      const o = opt.now;
      if (o && o.temp_f != null && nowMs - Date.parse(o.time) < 3 * 3600e3) {
        const fl = o.feels_f != null && Math.abs(o.feels_f - o.temp_f) >= 4 ? `, but it feels like <b>${Math.round(o.feels_f)}°</b>` : '';
        add(`Right now it's <b>${Math.round(o.temp_f)}°</b>${o.text ? ` and ${esc(lower1(o.text))}` : ''}${fl}${o.gust_mph >= 25 ? `, with gusts to ${Math.round(o.gust_mph)} mph` : ''}.`); }
      // the next two periods
      const p0 = P[0], p1 = P[1];
      const pLine = (q, first) => { const ds = new Date(q.start).toLocaleDateString('en-CA', {timeZone: tz}), name = first && q.is_day ? (hrNow >= 12 ? 'This afternoon' : 'Today') : q.name;
        const lds = q.is_day ? ds : dayAdd(ds, 1);
        return `<b>${esc(name)}:</b> ${esc(lower1(q.short))}, ${q.is_day ? 'high' : 'low'} <b>${q.temp_f}°</b>${vsN(q.temp_f, q.is_day ? ds : lds, !q.is_day)}${q.pop >= 30 ? `, ${q.pop}% chance of precipitation` : ''}.`; };
      add(pLine(p0, true)); if (p1) add(pLine(p1, false));
      // precipitation timing, next 18 hours
      const win = H.filter(h => Date.parse(h.time) < nowMs + 18 * 3600e3);
      const wet = win.filter(h => (h.pop || 0) >= 40);
      if (wet.length) { const a = Date.parse(wet[0].time), b = Date.parse(wet[wet.length - 1].time) + 3600e3;
        const snow = wet.reduce((s, h) => s + (h.snow_in || 0), 0), qpf = wet.reduce((s, h) => s + (h.qpf_in || 0), 0), ice = wet.reduce((s, h) => s + (h.ice_in || 0), 0);
        const kind = ice >= 0.01 ? 'Freezing rain' : snow >= 0.1 || wet.some(h => /snow/i.test(h.short)) ? (wet.some(h => /rain/i.test(h.short)) ? 'Rain and snow' : 'Snow') : wet.some(h => /storm/i.test(h.short)) ? 'Storms' : 'Rain';
        const amt = snow >= 0.5 ? `, with around <b>${snow < 1 ? 'half an inch' : Math.round(snow) + '"'}</b> of snow` : ice >= 0.01 ? `, with up to ${ice.toFixed(2)}" of ice` : qpf >= 0.1 ? `, about ${qpf.toFixed(1)}" in all` : '';
        add(`🌧️ <b>${kind}</b> is most likely ${a <= nowMs + 3600e3 ? 'now' : `from about ${hr12(a, tz)}`} until ${hr12(b, tz)}${amt}.`); }
      else { const mx = Math.max(0, ...win.map(h => h.pop || 0)); add(mx >= 20 ? `A stray shower or flurry is possible (up to ${mx}% chance), but most of the next 18 hours look dry.` : `It should stay dry for the next 18 hours.`); }
      const gust = Math.max(0, ...win.map(h => h.gust_mph || 0)); if (gust >= 30) add(`💨 It'll be windy, with gusts up to <b>${Math.round(gust)} mph</b>.`);
      // the week ahead
      const days = P.slice(2).filter(q => q.is_day), nights = P.slice(2).filter(q => !q.is_day);
      if (days.length >= 3) { const warm = days.reduce((a, q) => q.temp_f > a.temp_f ? q : a), cold = days.reduce((a, q) => q.temp_f < a.temp_f ? q : a);
        const wetD = P.slice(2).filter(q => (q.pop || 0) >= 50).sort((a, b) => b.pop - a.pop)[0], snowy = P.slice(2).find(q => /snow|flurr|sleet|wintry/i.test(q.short));
        const bits = [`${esc(warm.name)} looks warmest (${warm.temp_f}°)`]; if (warm.temp_f - cold.temp_f >= 8) bits.push(`${esc(cold.name)} coldest (${cold.temp_f}°)`);
        if (snowy) bits.push(`snow is possible ${esc(snowy.name)}`); else if (wetD) bits.push(`the best chance of rain is ${esc(wetD.name)} (${wetD.pop}%)`); else bits.push('no big rain chances');
        add(`📅 <b>Looking ahead:</b> ${bits.join(', ')}.`); }
      // severe outlook and records
      if (J) { const D3 = ['1', '2', '3'].map(k => J.days && J.days[k] ? spcDay(J.days[k], opt.spcPts.map(p => [+p.lat, +p.lon])) : null).filter(r => r && r.lvl >= 1);
        if (D3.length) { const w = D3.reduce((a, r) => r.lvl > a.lvl ? r : a); const nm = spcTime(w.expire, tz) ? new Date(spcTime(w.expire, tz).getTime() - 13 * 3600e3).toLocaleDateString('en-US', {timeZone: 'UTC', weekday: 'long'}) : 'soon';
          add(`⛈️ Severe storms: ${w.lvl >= 3 ? '<b>' : ''}${nm} has a ${SPC_CAT[w.cat].name.toLowerCase()} risk (level ${w.lvl} of 5)${w.lvl >= 3 ? '</b>' : ''}. See the storm outlook for details.`, w.lvl >= 3 ? 'warn' : ''); } }
      if (C) { const rec = P.filter(q => q.is_day).map(q => { const ds = new Date(q.start).toLocaleDateString('en-CA', {timeZone: tz}), d = dD(ds.slice(5)); return d && d[0] != null && q.temp_f >= d[0] - 2 ? {q, d} : null; }).find(Boolean);
        if (rec) add(`🔥 ${esc(rec.q.name)}'s high of ${rec.q.temp_f}° could challenge the record of ${rec.d[0]}° (${rec.d[1][rec.d[1].length - 1]}).`); }
      // what to bring
      const next12 = H.filter(h => Date.parse(h.time) < nowMs + 12 * 3600e3), tips = [];
      const minFeel = Math.min(...next12.map(h => h.feels_f ?? h.temp_f).filter(v => v != null));
      if (isFinite(minFeel) && minFeel <= 20) tips.push('a heavy coat, hat and gloves'); else if (isFinite(minFeel) && minFeel <= 45) tips.push('a warm jacket');
      if (next12.some(h => (h.pop || 0) >= 50 && !/snow/i.test(h.short))) tips.push('an umbrella');
      if (next12.some(h => ((h.snow_in || 0) > 0.1 || (h.ice_in || 0) > 0) && (h.temp_f ?? 40) <= 33)) tips.push('extra time on the roads');
      if (tips.length) add(`🎒 Bring ${tips.length > 1 ? tips.slice(0, -1).join(', ') + ' and ' + tips[tips.length - 1] : tips[0]}.`);
      add(`That's your briefing from Timberwolf Wx.`, 'end');
      return S;
    };
    const synth = 'speechSynthesis' in window ? window.speechSynthesis : null;
    let speaking = false;
    const stop = () => { speaking = false; if (synth) synth.cancel(); box.querySelectorAll('[data-s]').forEach(e => e.style.background = ''); const b = box.querySelector('[data-say]'); if (b) b.textContent = '🔊 Listen'; };
    const vlang = window.TW_LANG === 'es' ? /^es(-|_|$)/i : /^en(-|_|$)/i, voices = () => (synth ? synth.getVoices() : []).filter(v => vlang.test(v.lang));
    const pickVoice = () => { const vs = voices(), saved = LS('tw_voice'); return vs.find(v => v.name === saved) ||
      vs.find(v => /natural|neural|online/i.test(v.name) && /(en-US|es-MX|es-US)/i.test(v.lang)) || vs.find(v => /Google US English|Samantha|Aria|Jenny|Zira|Google español|Paulina|Sabina|Dalia/i.test(v.name)) || vs.find(v => /(en-US|es-MX|es-US)/i.test(v.lang)) || vs[0]; };
    const render = () => {
      const S = build(), wasSpeaking = speaking;
      box.innerHTML = `<div style="font-size:17px;line-height:1.65;max-width:900px">${S.map((s, i) => `<span data-s="${i}" style="border-radius:4px;transition:background .2s;${s.cls === 'warn' ? 'color:#ffa8a8;' : ''}">${s.h}</span>`).join(' ')}</div>
        <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:12px">
          ${synth ? `<button class="btn" data-say style="font-size:15px;padding:7px 14px">🔊 Listen</button>
          <select data-voice data-noes class="btn" style="max-width:220px;padding:6px" title="Voice"></select>
          <select data-rate class="btn" style="padding:6px" title="Speed"><option value="0.85">Slower</option><option value="1">Normal speed</option><option value="1.15">Faster</option></select>` : ''}
          <button class="btn" data-copy style="padding:7px 12px">📤 Share text</button>
          <span class="muted" style="font-size:12px">Written automatically from the latest forecast${C ? ', normals' : ''}${J ? ' and storm outlook' : ''}.</span></div>`;
      const say = box.querySelector('[data-say]'), vsel = box.querySelector('[data-voice]'), rsel = box.querySelector('[data-rate]');
      if (vsel) { const fill = () => { const vs = voices(), cur = pickVoice(); vsel.innerHTML = vs.map(v => `<option${cur && v.name === cur.name ? ' selected' : ''}>${esc(v.name)}</option>`).join('') || '<option>Default voice</option>'; };
        fill(); if (synth.onvoiceschanged !== undefined) synth.onvoiceschanged = fill; vsel.onchange = () => LS('tw_voice', vsel.value); }
      if (rsel) { rsel.value = String(LS('tw_rate') || 1); rsel.onchange = () => LS('tw_rate', +rsel.value); }
      if (say) say.onclick = () => { if (speaking) return stop(); speaking = true; say.textContent = '⏹ Stop'; synth.cancel();
        const v = pickVoice(), rate = +(LS('tw_rate') || 1);
        S.forEach((s, i) => { const u = new SpeechSynthesisUtterance(sayIt(s.h)); if (v) u.voice = v; u.lang = v ? v.lang : (window.TW_LANG === 'es' ? 'es-MX' : 'en-US'); u.rate = rate;   // one sentence at a time: highlights as it reads, and avoids Chrome's cut-off on long speech
          u.onstart = () => { box.querySelectorAll('[data-s]').forEach(e => e.style.background = ''); const e = box.querySelector(`[data-s="${i}"]`); if (e) e.style.background = '#ffb34733'; };
          u.onend = () => { if (i === S.length - 1) stop(); }; u.onerror = () => { if (i === S.length - 1) stop(); }; synth.speak(u); }); };
      box.querySelector('[data-copy]').onclick = async () => { const txt = S.map(s => s.h.replace(/<[^>]+>/g, '')).join(' ');
        try { if (navigator.share) { await navigator.share({title: `Timberwolf Wx briefing: ${opt.name}`, text: txt}); return; } } catch (e) { if (e.name === 'AbortError') return; }
        try { await navigator.clipboard.writeText(txt); box.querySelector('[data-copy]').textContent = '✅ Copied'; } catch (e) { } };
      if (wasSpeaking) stop();
    };
    render();
    const onStorm = () => { if (!box.isConnected) return window.removeEventListener('tw-storm', onStorm); if (!speaking) render(); };
    window.addEventListener('tw-storm', onStorm);              // a warning issued while the page is open goes to the top of the briefing
    // add normals/records and the storm outlook when they're available (without holding up the briefing)
    const extras = [];
    const cp = opt.climo && climoCached(opt.climo); if (cp) extras.push(cp.then(x => { C = x; }).catch(() => { }));
    extras.push(spcData().then(x => { J = x; }).catch(() => { }));
    await Promise.race([Promise.all(extras), new Promise(r => setTimeout(r, 6000))]);
    if (!speaking && box.isConnected) render();
  }

  briefWidget(document.getElementById('brKC'), {id: 'kc', tz: 'America/Chicago', name: 'Olathe & Gardner', places: ['Olathe & Gardner', 'Olathe', 'Gardner'],
    now: (typeof NOWOBS !== 'undefined' && NOWOBS.Olathe) || null, hourly: (NWS.Olathe || {}).hourly || [], periods: (NWS.Olathe || {}).periods || [],
    alerts: ((ALERTS || {}).alerts || []).filter(a => a.source === 'National Weather Service').map(a => ({title: a.title, until: a.until})),
    climo: {id: 'clKC', sid: 'MCIthr 9', lat: 38.85, lon: -94.87, tz: 'America/Chicago'},
    spcPts: [{name: 'Olathe', lat: 38.8814, lon: -94.8191}, {name: 'Gardner', lat: 38.8108, lon: -94.9272}]}).catch(() => { });

  // ---------- Rain totals (measured by gauges) ----------
  // Daily rain/snow from every gauge near the place (CoCoRaHS volunteers, NWS co-op and airport stations) via NOAA ACIS.
  const RAIN_COL = [[3, '#e64980'], [2, '#f03e3e'], [1, '#fd7e14'], [0.5, '#fcc419'], [0.25, '#2f9e44'], [0.1, '#51cf66'], [0.01, '#a9e34b'], [0.001, '#d8f5a2'], [0, '#495057']];
  const rainCol = v => (RAIN_COL.find(([t]) => v >= t) || RAIN_COL[RAIN_COL.length - 1])[1];
  const inch = v => v == null ? '—' : v === 0 ? '0"' : v < 0.01 ? 'a trace' : `${v.toFixed(2)}"`;
  async function rainData(opt) {
    const k = `tw_rain_${(+opt.lat).toFixed(2)}_${(+opt.lon).toFixed(2)}`, c = LS(k); if (c && Date.now() - c.t < 30 * 60e3) return c.d;
    const today = new Date().toLocaleDateString('en-CA', {timeZone: opt.tz});
    const box = [opt.lon - 0.55, opt.lat - 0.42, opt.lon + 0.55, opt.lat + 0.42].map(v => (+v).toFixed(2)).join(',');
    const j = await acis('MultiStnData', {bbox: box, sdate: dayAdd(today, -30), edate: today, elems: 'pcpn,snow', meta: 'name,ll'}, 30000);
    const d = {today, st: (j.data || []).filter(s => s.meta && s.meta.ll).map(s => ({n: s.meta.name, la: s.meta.ll[1], lo: s.meta.ll[0],
      p: s.data.map(r => { const v = String(r[0]).trim(); return v === 'M' || v === '' ? null : v === 'S' ? 0 : av(v.replace(/[A-Z]$/, '')); }),
      s: s.data.map(r => { const v = String(r[1]).trim(); return v === 'M' || v === '' ? null : v === 'S' ? 0 : av(v.replace(/[A-Z]$/, '')); })}))};
    LS(k, {t: Date.now(), d}); return d;
  }
  async function rainWidget(box, opt) {
    // opt: {id, tz, name, lat, lon, hourly}
    if (!box) return;
    box.innerHTML = '<div class="muted">Collecting rain gauge reports…</div>';
    let R; try { R = await rainData(opt); }
    catch (e) { box.innerHTML = `<div class="muted">Couldn't get rain gauge reports (${esc(e.message)}). <a href="#" data-retry style="color:#74c0fc">Try again</a></div>`;
      box.querySelector('[data-retry]').onclick = ev => { ev.preventDefault(); rainWidget(box, opt); }; return; }
    const pt = [+opt.lat, +opt.lon], N = R.st[0] ? R.st[0].p.length : 0;
    // the newest day most gauges have reported (morning reports cover the 24 hours before ~7 AM)
    const reported = i => R.st.filter(s => s.p[i] != null).length;
    const last = reported(N - 1) >= Math.max(3, reported(N - 2) * 0.4) ? N - 1 : N - 2;
    const lastDate = dayAdd(R.today, last - (N - 1));
    const PER = [['1', 'Last 24 hours', 1], ['3', '3 days', 3], ['7', '7 days', 7], ['30', '30 days', 30]];
    let sel = LS('tw_rain_per') || '7', map = null, layer = null;
    const total = (s, n, key = 'p') => { let t = 0; for (let i = last - n + 1; i <= last; i++) { const v = s[key][i]; if (v == null) return null; t += v; } return t; };
    const draw = () => {
      const n = (PER.find(p => p[0] === sel) || PER[2])[2];
      const G = R.st.map(s => ({...s, km: kmBetween(pt, [s.la, s.lo]), tot: total(s, n), sn: total(s, n, 's')})).filter(s => s.tot != null).sort((a, b) => a.km - b.km);
      const near = G.filter(s => s.km <= 25).slice(0, 8), use = near.length >= 2 ? near : G.slice(0, 4);
      const w = use.map(s => 1 / Math.max(1, s.km) ** 2), est = use.length ? use.reduce((a, s, i) => a + s.tot * w[i], 0) / w.reduce((a, b) => a + b, 0) : null;
      const snEst = use.filter(s => s.sn != null); const sn = snEst.length ? Math.max(...snEst.map(s => s.sn)) : 0;
      const wettest = G.filter(s => s.km <= 40).sort((a, b) => b.tot - a.tot)[0];
      const label = n === 1 ? `in the 24 hours ending about 7 AM ${new Date(lastDate + 'T12:00:00Z').toLocaleDateString('en-US', {timeZone: 'UTC', weekday: 'long'})}` : `in the last ${n} days`;
      // watering advice (lawns need about 1" a week in the growing season)
      const mo = +R.today.slice(5, 7), grow = mo >= 4 && mo <= 10;
      const wk = (() => { const g = R.st.map(s => ({km: kmBetween(pt, [s.la, s.lo]), t: total(s, 7)})).filter(s => s.t != null && s.km <= 25); return g.length ? g.reduce((a, s) => a + s.t, 0) / g.length : null; })();
      const coming = (opt.hourly || []).filter(h => Date.parse(h.time) > Date.now() && Date.parse(h.time) < Date.now() + 48 * 3600e3).reduce((a, h) => a + (h.qpf_in || 0), 0);
      const water = !grow ? `🌱 Lawns are dormant this time of year, so they don't need watering. New trees and evergreens like a drink once a month on a dry day above freezing.`
        : wk == null ? '' : coming >= 0.25 ? `🌱 About <b>${coming.toFixed(2)}"</b> of rain is forecast in the next 2 days, so <b>hold off on watering</b>.`
        : wk >= 1 ? `🌱 About <b>${inch(wk)}</b> fell this week, which covers a lawn's 1" a week. <b>No need to water.</b>`
        : `🌱 About <b>${inch(wk)}</b> fell this week; lawns need about 1". <b>Water about ${(1 - wk - coming).toFixed(1)}"</b>${coming >= 0.05 ? ` (after the ${coming.toFixed(2)}" in the forecast)` : ''}, ideally early in the morning.`;
      // area average by day for the chart
      const byDay = [...Array(30)].map((_, k) => { const i = last - 29 + k, v = G.filter(s => s.km <= 25).map(s => s.p[i]).filter(x => x != null); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; });
      box.innerHTML = `<div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px">${PER.map(([k, t]) => `<button class="btn${k === sel ? ' on' : ''}" data-per="${k}">${t}</button>`).join('')}</div>
        <div style="font-size:16px;line-height:1.55">${est == null ? `No gauges near ${esc(opt.name)} have complete reports for this period.`
          : `💧 Around ${esc(opt.name)}: about <b style="font-size:19px">${inch(est)}</b> ${label}${sn >= 0.1 ? `, including up to <b>${sn.toFixed(1)}"</b> of snow` : ''}.`}
          ${wettest && est != null && wettest.tot > est * 1.3 && wettest.tot >= 0.1 ? ` The highest nearby total: <b>${inch(wettest.tot)}</b> at ${esc(wettest.n)}.` : ''}
          <span class="muted" style="font-size:13px">(${use.length} gauge${use.length === 1 ? '' : 's'} closest to you)</span></div>
        ${water ? `<div style="margin-top:8px;font-size:15px">${water}</div>` : ''}
        <div style="display:flex;flex-wrap:wrap;gap:12px;margin-top:12px">
          <div style="flex:1 1 420px;min-width:280px"><div id="${opt.id}RnMap" style="width:100%;aspect-ratio:4/3;border-radius:10px;border:1px solid var(--line);background:#0b1118"></div>
            <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:6px;font-size:12px">${[['0', '#495057'], ['trace', '#d8f5a2'], ['.01', '#a9e34b'], ['.10', '#51cf66'], ['.25', '#2f9e44'], ['.50', '#fcc419'], ['1"', '#fd7e14'], ['2"', '#f03e3e'], ['3"+', '#e64980']]
              .map(([t, c]) => `<span><span style="display:inline-block;width:11px;height:11px;border-radius:50%;background:${c};vertical-align:-1px"></span> ${t}</span>`).join('')}</div></div>
          <div style="flex:1 1 300px;min-width:260px"><div class="chart" style="height:250px"><canvas id="${opt.id}RnCh"></canvas></div></div></div>
        <div class="muted" style="font-size:12px;margin-top:8px">Measured by rain gauges: CoCoRaHS volunteers, NWS co-op observers and airport stations. Most report once a day around 7 AM for the 24 hours before, so today's rain shows up tomorrow morning.
          Only gauges with a report for every day of the period are counted. Source: NOAA via <a href="https://www.rcc-acis.org/" target="_blank" rel="noopener" style="color:#74c0fc">ACIS</a>; <a href="https://www.cocorahs.org/" target="_blank" rel="noopener" style="color:#74c0fc">join CoCoRaHS</a> to add your own backyard gauge.</div>`;
      box.querySelectorAll('[data-per]').forEach(b => b.onclick = () => { sel = b.dataset.per; LS('tw_rain_per', sel); draw(); });
      const cv = document.getElementById(opt.id + 'RnCh');
      if (cv && typeof Chart !== 'undefined') { if (twChart[opt.id + 'Rn']) twChart[opt.id + 'Rn'].destroy();
        twChart[opt.id + 'Rn'] = new Chart(cv, {type: 'bar', data: {labels: byDay.map((_, k) => new Date(dayAdd(lastDate, k - 29) + 'T12:00:00Z').toLocaleDateString('en-US', {timeZone: 'UTC', month: 'short', day: 'numeric'})),
          datasets: [{label: 'Average of nearby gauges', data: byDay.map(v => v == null ? null : +v.toFixed(2)), backgroundColor: byDay.map((v, k) => k >= 30 - n ? '#4dabf7' : '#4dabf755')}]},
          options: {maintainAspectRatio: false, plugins: {legend: {display: false}, title: {display: true, text: 'Daily rain, last 30 days (highlighted: the period you picked)', color: '#8ea0b4'},
            tooltip: {callbacks: {label: c => c.parsed.y == null ? 'no reports' : `${c.parsed.y.toFixed(2)}" (average of gauges within 15 miles)`}}}, scales: {x: {ticks: {maxTicksLimit: 8}}, y: {beginAtZero: true, title: {display: true, text: 'inches'}}}}}); }
      const el = document.getElementById(opt.id + 'RnMap'); if (!el || typeof L === 'undefined') return;
      if (radarMaps['rn' + opt.id]) radarMaps['rn' + opt.id].destroy();
      map = L.map(el, {attributionControl: false, minZoom: 7, maxZoom: 14}).setView(pt, 9);
      L.tileLayer(TWMAP.base, {maxZoom: 16}).addTo(map);
      map.createPane('labels'); map.getPane('labels').style.zIndex = 450; map.getPane('labels').style.pointerEvents = 'none';
      L.tileLayer(TWMAP.ref, {maxZoom: 16, pane: 'labels'}).addTo(map);
      G.slice().sort((a, b) => a.tot - b.tot).forEach(s => L.circleMarker([s.la, s.lo], {radius: 7, color: '#0b1118', weight: 1, fillColor: rainCol(s.tot), fillOpacity: 0.95})
        .bindTooltip(`<b>${inch(s.tot)}</b>${s.sn >= 0.1 ? ` (${s.sn.toFixed(1)}" snow)` : ''}<br>${esc(s.n)}`, {direction: 'top'}).addTo(map));
      L.circleMarker(pt, {radius: 6, color: '#fff', weight: 2, fillColor: '#ffb347', fillOpacity: 1}).bindTooltip(esc(opt.name), {className: 'simlbl'}).addTo(map);
      radarMaps['rn' + opt.id] = {map, stop() { }, destroy() { try { map.remove(); } catch (e) { } delete radarMaps['rn' + opt.id]; }};
      setTimeout(() => { try { map.invalidateSize(); } catch (e) { } }, 60);
    };
    draw();
  }
  const rainLazy = (box, opt) => { if (!box) return; const go = () => rainWidget(box, opt).catch(e => { box.innerHTML = `<div class="muted">Couldn't build this (${esc(e.message)}).</div>`; });
    if ('IntersectionObserver' in window) { const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { io.disconnect(); go(); } }, {rootMargin: '300px'}); io.observe(box); } else go(); };
  rainLazy(document.getElementById('rnKC'), {id: 'kc', tz: 'America/Chicago', name: 'Olathe & Gardner', lat: 38.85, lon: -94.87, hourly: (NWS.Olathe || {}).hourly || []});

  // ---------- What to wear ----------
  // Clothing by feels-like temperature, wind, rain/snow and UV, in blocks through the day; frostbite / heat safety; dog-walk paw check.
  const OUTFIT = [[95, '🩳', 'shorts and a breathable shirt', 'drink plenty of water'], [85, '🩳', 'shorts and a t-shirt', ''], [75, '👕', 't-shirt, shorts or light pants', ''],
    [65, '👕', 't-shirt or light long sleeves', ''], [55, '🧥', 'long sleeves and a light jacket or hoodie', ''], [45, '🧥', 'a jacket or warm sweater', ''],
    [33, '🧥', 'a warm coat', 'gloves are a good idea'], [20, '🧤', 'a heavy coat, hat and gloves', ''], [5, '🧣', 'a heavy coat, hat, gloves and scarf; layer up', ''],
    [-999, '🥶', 'full winter gear; cover all skin', 'limit time outside']];
  const outfitFor = f => OUTFIT.find(([t]) => f >= t);
  async function wearWidget(box, opt) {
    // opt: {id, tz, name, lat, lon, hourly}
    if (!box) return;
    const tz = opt.tz, now = Date.now(), H = (opt.hourly || []).filter(h => Date.parse(h.time) >= now - 3600e3 && Date.parse(h.time) < now + 24 * 3600e3);
    if (!H.length) { box.innerHTML = '<div class="muted">No hourly forecast yet.</div>'; return; }
    let uv = {}; try { const A = await Promise.race([airData(opt.lat, opt.lon), new Promise((_, no) => setTimeout(() => no(new Error('slow')), 5000))]);
      if (A.wx && A.wx.time) A.wx.time.forEach((t, i) => uv[new Date(t + 'Z').toISOString().slice(0, 13)] = A.wx.uv_index[i]); } catch (e) { }
    const hr = h => +new Date(Date.parse(h.time)).toLocaleString('en-US', {timeZone: tz, hour: 'numeric', hour12: false}) % 24;
    const feel = h => h.feels_f ?? h.temp_f, U = h => uv[new Date(Date.parse(h.time)).toISOString().slice(0, 13)];
    // blocks: the rest of today and tonight, 3 hours each, only waking hours (6 AM - 11 PM)
    const blocks = []; for (let i = 0; i < H.length; i += 3) { const g = H.slice(i, i + 3), h0 = hr(g[0]); if (h0 >= 23 || h0 < 6) continue; blocks.push(g); if (blocks.length >= 6) break; }
    const card = g => { const fl = Math.min(...g.map(feel)), fh = Math.max(...g.map(feel)), o = outfitFor(fl), wind = Math.max(...g.map(h => h.gust_mph || h.wind_mph || 0)),
        pop = Math.max(...g.map(h => h.pop || 0)), snow = g.some(h => /snow|flurr|sleet|wintry/i.test(h.short) || (h.snow_in || 0) > 0.05), ice = g.some(h => (h.ice_in || 0) > 0 || /freezing/i.test(h.short)),
        u = Math.max(0, ...g.map(U).filter(v => v != null)), sunny = g.some(h => h.is_day && (h.sky ?? 50) < 60);
      const add = []; if (pop >= 40 && !snow && !ice) add.push(['☂️', 'umbrella or rain jacket']); if (snow) add.push(['🥾', 'waterproof boots']);
      if (ice) add.push(['🧊', 'shoes with good grip (icy spots)']); if (wind >= 25 && fl < 60) add.push(['💨', 'a wind-proof outer layer']);
      if (u >= 6) add.push(['🧴', 'sunscreen']); if (u >= 3 && sunny) add.push(['🕶️', 'sunglasses']); if (o[3]) add.push(['➕', o[3]]);
      const t0 = Date.parse(g[0].time), tmr = new Date(t0).toLocaleDateString('en-CA', {timeZone: tz}) !== new Date().toLocaleDateString('en-CA', {timeZone: tz}) ? 'Tomorrow ' : '', label = tmr + new Date(t0).toLocaleTimeString('en-US', {timeZone: tz, hour: 'numeric'}) + '–' + new Date(t0 + g.length * 3600e3).toLocaleTimeString('en-US', {timeZone: tz, hour: 'numeric'});
      return {fl, fh, o, add, label, html: `<div style="border:1px solid var(--line);border-radius:12px;padding:10px 12px;background:#ffffff05">
        <div class="muted" style="font-size:12px">${label}</div><div style="font-size:30px;line-height:1.2;margin:2px 0">${o[1]}${add.slice(0, 3).map(a => a[0]).join('')}</div>
        <div style="font-size:14px"><b>${o[2].replace(/^\w/, c => c.toUpperCase())}</b>${add.length ? `<div style="margin-top:3px;font-size:13px">+ ${add.map(a => a[1]).join(', ')}</div>` : ''}</div>
        <div class="muted" style="font-size:12px;margin-top:4px">Feels like ${Math.round(fl)}°${Math.round(fh) !== Math.round(fl) ? `–${Math.round(fh)}°` : ''}${wind >= 20 ? ` · gusts ${Math.round(wind)} mph` : ''}${pop >= 20 ? ` · ${pop}% rain/snow` : ''}${u >= 3 ? ` · UV ${Math.round(u)}` : ''}</div></div>`}; };
    const C = blocks.map(card);
    // headline: the coldest and warmest parts of the day
    const first = C[0], warm = C.reduce((a, c) => c.fh > a.fh ? c : a, C[0] || null), swing = warm && first ? warm.fh - first.fl : 0;
    const head = !C.length ? 'Check back in the morning for today\'s outfit.' : `<b>${first.label}:</b> ${first.o[2]} (feels like ${Math.round(first.fl)}°).` +
      (warm && warm !== first && warm.o[2] !== first.o[2] ? ` <b>${warm.label.split('–')[0].replace(/^(\D*?)(\d)/, '$1around $2')}:</b> ${warm.o[2]} (feels like ${Math.round(warm.fh)}°).` : '') +
      (swing >= 15 ? ` It changes ${Math.round(swing)}° through the day, so <b>dress in layers</b> you can take off.` : '');
    // safety: frostbite (NWS wind chill chart) and heat
    const minF = Math.min(...H.map(feel)), maxF = Math.max(...H.map(feel)), worstT = H.find(h => feel(h) === minF);
    const frost = minF <= -48 ? 5 : minF <= -32 ? 10 : minF <= -18 ? 30 : null;
    const safety = frost ? `<div style="border:2px solid #74c0fc;border-radius:12px;padding:10px 14px;margin-top:12px;background:#74c0fc14">🥶 <b>Frostbite danger:</b> wind chills down to <b>${Math.round(minF)}°</b> around ${new Date(Date.parse(worstT.time)).toLocaleTimeString('en-US', {timeZone: tz, hour: 'numeric'})} can freeze bare skin in about <b>${frost} minutes</b>. Cover ears, fingers and face; bring pets inside.</div>`
      : minF <= 0 ? `<div style="border:1px solid #74c0fc;border-radius:12px;padding:10px 14px;margin-top:12px">🥶 Bitter cold (feels like ${Math.round(minF)}°): cover exposed skin; frostbite is possible with long exposure.</div>`
      : maxF >= 103 ? `<div style="border:2px solid #ff6b6b;border-radius:12px;padding:10px 14px;margin-top:12px;background:#ff6b6b14">🥵 <b>Heat danger:</b> it will feel like <b>${Math.round(maxF)}°</b>. Wear loose, light-colored clothes, drink water often, take breaks in the shade or AC, and never leave kids or pets in a car.</div>`
      : maxF >= 90 ? `<div style="border:1px solid #ffa94d;border-radius:12px;padding:10px 14px;margin-top:12px">🥵 Hot (feels like ${Math.round(maxF)}°): light clothes, a hat, and plenty of water.</div>` : '';
    // dog walks: pavement heats ~ (sun height x clear sky) above the air; ice-melt salt and cold hurt paws too
    const pave = h => { const el = sunEl(Date.parse(h.time), +opt.lat, +opt.lon); return el > 0 ? h.temp_f + 55 * Math.sin(el * Math.PI / 180) * (1 - 0.75 * (h.sky ?? 30) / 100) : h.temp_f; };
    const day = H.filter(h => hr(h) >= 6 && hr(h) <= 21), hot = day.filter(h => pave(h) >= 125), cold = day.every(h => feel(h) <= 20);
    const best = day.slice().sort((a, b) => Math.abs(feel(a) - 60) + (a.pop || 0) / 5 + (pave(a) >= 125 ? 99 : 0) - (Math.abs(feel(b) - 60) + (b.pop || 0) / 5 + (pave(b) >= 125 ? 99 : 0)))[0];
    const dog = !day.length ? '' : `<div style="margin-top:12px;font-size:14px;line-height:1.6">🐕 <b>Dog walks:</b> ${hot.length ? `pavement gets hot enough to burn paws (about ${Math.round(Math.max(...hot.map(pave)))}°) from ${new Date(Date.parse(hot[0].time)).toLocaleTimeString('en-US', {timeZone: tz, hour: 'numeric'})} to ${new Date(Date.parse(hot[hot.length - 1].time) + 3600e3).toLocaleTimeString('en-US', {timeZone: tz, hour: 'numeric'})}. Walk on grass, or go early or late. If you can't hold the back of your hand on the pavement for 7 seconds, it's too hot. `
      : cold ? 'keep walks short today. Wipe paws after walks on salted sidewalks, and small or short-haired dogs will be happier in a sweater. '
      : 'pavement temperatures are paw-safe today. '}${best ? `Nicest time for a walk: <b>around ${new Date(Date.parse(best.time)).toLocaleTimeString('en-US', {timeZone: tz, hour: 'numeric'})}</b> (feels like ${Math.round(feel(best))}°${best.pop >= 20 ? `, ${best.pop}% rain` : ''}).` : ''}</div>`;
    box.innerHTML = `<div style="font-size:16px;line-height:1.55;margin-bottom:10px">${head}</div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:10px">${C.map(c => c.html).join('')}</div>${safety}${dog}
      <div class="muted" style="font-size:12px;margin-top:8px">Based on the NWS hourly "feels like" temperature (wind chill or heat index), wind, rain/snow chances${Object.keys(uv).length ? ' and the UV index' : ''}. Frostbite times follow the NWS wind chill chart. Kids and older adults usually want one more layer than this.</div>`;
  }
  const wearLazy = (box, opt) => { if (!box) return; const go = () => wearWidget(box, opt).catch(e => { box.innerHTML = `<div class="muted">Couldn't build this (${esc(e.message)}).</div>`; });
    if ('IntersectionObserver' in window) { const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { io.disconnect(); go(); } }, {rootMargin: '300px'}); io.observe(box); } else go(); };
  wearLazy(document.getElementById('wrKC'), {id: 'kc', tz: 'America/Chicago', name: 'Olathe', lat: 38.8814, lon: -94.8191, hourly: (NWS.Olathe || {}).hourly || []});

  // ---------- Garden & lawn ----------
  // Freeze alerts for plants (NWS lows), soil temperature + evaporation (Open-Meteo), average frost dates (NOAA records), and the best days for lawn jobs.
  const LAWN_MONTH = {1: 'Stay off frozen or frosty grass (it breaks and browns). Sharpen mower blades and service the mower for spring.',
    2: 'Plan spring projects. Late in the month, pick up crabgrass preventer so it\'s ready when the soil warms.',
    3: 'Put down crabgrass preventer when the soil reaches about 55° (about when forsythia and redbuds bloom). Rake out matted spots.',
    4: 'Start mowing at 3 to 3½ inches, never cutting more than a third of the blade. A light feeding is fine; save the big feeding for fall.',
    5: 'Keep mowing tall. Spot-spray broadleaf weeds on calm, dry days. Plant tomatoes and peppers once nights stay above 50°.',
    6: 'Water deeply and less often (about 1" a week) early in the morning. Raise the mower if it turns hot and dry.',
    7: 'Heat stress season: mow high, don\'t fertilize cool-season grass, and water early. Letting fescue go dormant in a drought is OK.',
    8: 'Late August starts the best time of year to seed or overseed fescue and bluegrass (soil 60° to 70°). Core aerate before seeding.',
    9: 'Prime time: seed, aerate, and give the biggest feeding of the year. Keep new seed moist with light daily watering.',
    10: 'Second fall feeding. Mulch leaves with the mower instead of bagging. Keep mowing as long as the grass grows.',
    11: 'Last feeding (winterizer) after the final mowing while grass is still green. Drain hoses and blow out sprinkler lines before hard freezes.',
    12: 'Keep heavy leaf piles off the lawn. Water new trees once a month if the ground isn\'t frozen and it\'s been dry.'};
  async function gardenData(lat, lon) {
    const k = `tw_gdn2_${(+lat).toFixed(2)},${(+lon).toFixed(2)}`, c = LS(k); if (c && Date.now() - c.t < 60 * 60e3) return c.d;
    const r = await tfetch(`https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}&hourly=soil_temperature_6cm&daily=et0_fao_evapotranspiration,precipitation_sum,temperature_2m_min,temperature_2m_max,wind_speed_10m_max&past_days=7&forecast_days=8&temperature_unit=fahrenheit&precipitation_unit=inch&wind_speed_unit=mph&timezone=auto`, {}, 20000);
    if (!r.ok) throw new Error(`forecast service ${r.status}`); const j = await r.json(); const d = {hourly: j.hourly, daily: j.daily, etIn: /inch/i.test((j.daily_units || {}).et0_fao_evapotranspiration || '')}; LS(k, {t: Date.now(), d}); return d;
  }
  async function gardenWidget(box, opt) {
    // opt: {id, tz, name, lat, lon, periods, climo}
    if (!box) return;
    box.innerHTML = '<div class="muted">Checking soil and frost conditions…</div>';
    const [G, C] = await Promise.all([gardenData(opt.lat, opt.lon).catch(() => null), climoData(opt.climo).catch(() => null)]);
    const tz = opt.tz, today = new Date().toLocaleDateString('en-CA', {timeZone: tz}), mo = +today.slice(5, 7), Z = C && C.base.season;
    const md = (off, y) => new Date(Date.UTC(y || +today.slice(0, 4), 6, 1 + off, 12)).toLocaleDateString('en-US', {timeZone: 'UTC', month: 'short', day: 'numeric'});
    const doy = ds => Math.round((Date.parse(ds) - Date.UTC(+ds.slice(0, 4), 6, 1)) / 864e5);     // days after July 1 (negative = spring)
    // growing season: from about the average last spring freeze to the average first fall freeze
    const lf = Z && Z.lf ? Z.lf.med - 365 : -82, ff = Z && Z.ff ? Z.ff.med : 115, t0 = doy(today);
    const growing = t0 >= lf - 14 && t0 <= ff + 14, deep = !growing && (mo === 12 || mo <= 2);
    // soil temperature (2.5 inches down), daily average
    const soil = {}; if (G && G.hourly) G.hourly.time.forEach((t, i) => { const v = G.hourly.soil_temperature_6cm[i]; if (v == null) return; const d = t.slice(0, 10); (soil[d] = soil[d] || []).push(v); });
    const sAvg = d => soil[d] && soil[d].length ? soil[d].reduce((a, b) => a + b, 0) / soil[d].length : null;
    const sNow = sAvg(today), sWeek = sAvg(dayAdd(today, 7)) ?? sAvg(dayAdd(today, 6));
    const milestones = [];
    if (sNow != null) { if (mo >= 2 && mo <= 5) { if (sNow < 55 && sWeek >= 52) milestones.push('🌱 Soil is warming toward 55°: <b>put down crabgrass preventer this week</b> if you use it.'); else if (sNow >= 55 && mo <= 4) milestones.push('🌱 Soil is past 55°: crabgrass is starting to sprout, so preventer needs to be down now.'); }
      if (mo >= 3 && mo <= 5 && sNow >= 40 && sNow < 60) milestones.push('🥬 Soil is right for cool-season vegetables (peas, lettuce, spinach, onions).');
      if (mo >= 4 && mo <= 6 && sNow >= 60) milestones.push('🍅 Soil is warm enough (60°+) for tomatoes, peppers and squash, once frost is done.');
      if (mo >= 8 && mo <= 10 && sNow >= 55 && sNow <= 72) milestones.push('🌾 Soil is in the sweet spot (55°–70°) for <b>seeding fescue or bluegrass</b>.'); }
    // freezes in the next 7 nights (NWS)
    const nights = (opt.periods || []).filter(q => !q.is_day && Date.parse(q.start) > Date.now() - 11 * 3600e3);
    const cold = nights.filter(q => q.temp_f <= (growing ? 36 : 24)), worst = cold.reduce((a, q) => !a || q.temp_f < a.temp_f ? q : a, null);
    let alert = '';
    if (worst && growing) { const lv = worst.temp_f <= 28 ? ['hard freeze', '#4dabf7', 'It will kill most tender plants and vegetables. Harvest what you can, cover what you can\'t, and bring potted plants inside.']
        : worst.temp_f <= 32 ? ['freeze', '#74c0fc', 'Cover tender plants with sheets or buckets (not plastic touching leaves) and bring potted plants inside.']
        : ['frost', '#a5d8ff', 'Frost can form on clear, calm nights even above freezing. Cover tender plants and seedlings.'];
      alert = `<div style="border:2px solid ${lv[1]};border-radius:12px;padding:10px 14px;margin-bottom:10px;background:${lv[1]}14">🥶 <b>${lv[0][0].toUpperCase() + lv[0].slice(1)} possible ${esc(worst.name)}</b> (low ${worst.temp_f}°)${cold.length > 1 ? `, and ${cold.length - 1} more cold night${cold.length > 2 ? 's' : ''} this week` : ''}. ${lv[2]}</div>`; }
    else if (worst && worst.temp_f <= 20) alert = `<div style="border:1px solid #74c0fc;border-radius:12px;padding:10px 14px;margin-bottom:10px">🧊 Hard freeze ${esc(worst.name)} (low ${worst.temp_f}°): plants are dormant, but disconnect garden hoses and make sure outdoor faucets and sprinkler lines are drained.</div>`;
    // frost dates
    const frost = Z && Z.lf && Z.ff ? (() => { const spring = md(Z.lf.med), fall = md(Z.ff.med), len = Z.ff.med - (Z.lf.med - 365);
      let note = ''; if (t0 < lf && t0 > lf - 120) note = ` · last frost usually in about <b>${lf - t0} days</b>; plant tomatoes about 2 weeks after that`;
      else if (t0 > 0 && t0 < ff && ff - t0 < 90) note = ` · first frost usually in about <b>${ff - t0} days</b>`;
      return `📆 Average last spring frost: <b>${spring}</b> · first fall frost: <b>${fall}</b> · growing season about ${len} days${note}.`; })() : '';
    // best days for lawn jobs, next 7 days (Open-Meteo daily)
    let jobs = '';
    if (G && G.daily && growing) { const D = G.daily, i0 = D.time.indexOf(today); const rows = [];
      for (let i = Math.max(0, i0); i < Math.min(D.time.length, i0 + 7); i++) {
        const rain = D.precipitation_sum[i] || 0, prev = i > 0 ? D.precipitation_sum[i - 1] || 0 : 0, next2 = (D.precipitation_sum[i + 1] || 0) + (D.precipitation_sum[i + 2] || 0);
        const hi = D.temperature_2m_max[i], lo = D.temperature_2m_min[i], wind = D.wind_speed_10m_max[i];
        const mow = rain < 0.05 && prev < 0.25 && hi >= 50 && hi <= 92, feed = rain < 0.1 && next2 >= 0.1 && next2 <= 0.75 && hi < 88 && lo > 35, spray = rain < 0.02 && (D.precipitation_sum[i + 1] || 0) < 0.05 && wind < 12 && hi >= 60 && hi <= 85;
        rows.push({ds: D.time[i], mow, feed, spray, rain, hi}); }
      const dn = ds => ds === today ? 'Today' : new Date(ds + 'T12:00:00Z').toLocaleDateString('en-US', {timeZone: 'UTC', weekday: 'short'});
      const ck = v => v ? '<span style="color:#51cf66;font-weight:800">✓</span>' : '<span class="muted">·</span>';
      jobs = `<div style="overflow-x:auto;margin-top:10px"><table style="min-width:480px"><tr><th style="text-align:left">Best days for…</th>${rows.map(r => `<th>${dn(r.ds)}</th>`).join('')}</tr>
        <tr><td style="text-align:left">✂️ Mowing <span class="muted" style="font-size:11px">(dry grass)</span></td>${rows.map(r => `<td>${ck(r.mow)}</td>`).join('')}</tr>
        <tr><td style="text-align:left">🌾 Fertilizing <span class="muted" style="font-size:11px">(light rain after to soak it in)</span></td>${rows.map(r => `<td>${ck(r.feed)}</td>`).join('')}</tr>
        <tr><td style="text-align:left">🧪 Weed spray <span class="muted" style="font-size:11px">(calm, dry, 60°–85°)</span></td>${rows.map(r => `<td>${ck(r.spray)}</td>`).join('')}</tr>
        <tr><td style="text-align:left" class="muted">Rain · high</td>${rows.map(r => `<td class="muted" style="font-size:12px">${r.rain >= 0.01 ? r.rain.toFixed(2) + '"' : '–'} · ${Math.round(r.hi)}°</td>`).join('')}</tr></table></div>`; }
    // water balance (growing season): evaporation from grass vs rain, last 7 days
    let water = '';
    if (G && G.daily && growing) { const D = G.daily, i0 = D.time.indexOf(today); let et = 0, pr = 0; for (let i = Math.max(0, i0 - 7); i < i0; i++) { et += (D.et0_fao_evapotranspiration[i] || 0) / (G.etIn ? 1 : 25.4); pr += D.precipitation_sum[i] || 0; }
      const gap = et - pr; water = `<div style="margin-top:10px">💧 <b>Water balance, last 7 days:</b> lawns lost about ${et.toFixed(2)}" to heat and wind and got about ${pr.toFixed(2)}" of rain${gap > 0.4 ? `, a shortfall of <b>${gap.toFixed(1)}"</b>. Water deeply (about ${Math.min(1, gap).toFixed(1)}") early in the morning.` : gap > 0 ? '. Close to even; no extra water needed yet.' : '. Plenty of moisture; no need to water.'}</div>`; }
    box.innerHTML = `${alert}
      <div style="font-size:16px;line-height:1.55">${growing ? '🌿 <b>Growing season.</b>' : deep ? '😴 <b>Plants and lawns are dormant</b> for the winter.' : t0 < 0 ? `🌱 <b>Early spring:</b> lawns are waking up, but frost is still likely until about ${md(Z && Z.lf ? Z.lf.med : 290)}.` : '🍂 <b>Late fall:</b> lawns are slowing down for the winter.'}
        ${sNow != null ? ` Soil 2½" down is about <b>${Math.round(sNow)}°</b>${sWeek != null ? `, heading to ${Math.round(sWeek)}° in a week` : ''}.` : ''}</div>
      ${milestones.length ? `<div style="margin-top:8px;line-height:1.7">${milestones.join('<br>')}</div>` : ''}
      ${frost ? `<div style="margin-top:8px;font-size:14px">${frost}</div>` : ''}
      ${jobs}${water}
      <div style="margin-top:12px;font-size:14px;line-height:1.55"><b>This month for fescue and bluegrass lawns:</b> ${LAWN_MONTH[mo]}</div>
      <div class="muted" style="font-size:12px;margin-top:8px">Freeze lows: NWS forecast. Soil temperature, evaporation and the 7-day job planner: Open-Meteo forecast model. Frost dates: the median from ${C ? esc(C.base.name) + ' records' : 'NOAA records'}. Monthly tips are typical for cool-season lawns in the central U.S.; warm-season grasses (zoysia, Bermuda) green up later and are fed in summer instead.</div>`;
  }
  const gardenLazy = (box, opt) => { if (!box) return; const go = () => gardenWidget(box, opt).catch(e => { box.innerHTML = `<div class="muted">Couldn't build this (${esc(e.message)}).</div>`; });
    if ('IntersectionObserver' in window) { const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { io.disconnect(); go(); } }, {rootMargin: '300px'}); io.observe(box); } else go(); };
  gardenLazy(document.getElementById('gdKC'), {id: 'kc', tz: 'America/Chicago', name: 'Olathe', lat: 38.8814, lon: -94.8191, periods: (NWS.Olathe || {}).periods || [],
    climo: {id: 'clKC', sid: 'MCIthr 9', lat: 38.85, lon: -94.87, tz: 'America/Chicago'}});

  // ---------- Sky tonight ----------
  // Sun, moon, planets and eclipses: Astronomy Engine. Space station passes: satellite.js with the orbit the cloud saves
  // hourly (sky_data.json, which also has NOAA's Kp aurora forecast). Clouds: NWS hourly sky cover. Libraries load only when needed.
  const SKY_LIBS = ['https://cdn.jsdelivr.net/npm/astronomy-engine@2.1.19/astronomy.browser.min.js', 'https://cdn.jsdelivr.net/npm/satellite.js@5.0.0/dist/satellite.min.js'];
  const loadJs = src => new Promise((ok, no) => { if (document.querySelector(`script[src="${src}"]`)) { const t = setInterval(() => { if (src.includes('astronomy') ? window.Astronomy : window.satellite) { clearInterval(t); ok(); } }, 50); setTimeout(() => { clearInterval(t); ok(); }, 15000); return; }
    const s = document.createElement('script'); s.src = src; s.async = true; s.onload = ok; s.onerror = () => no(new Error('couldn\'t load ' + src.split('/')[4])); document.head.appendChild(s); });
  const SHOWERS = [['Quadrantids', '01-03', 110, 6], ['Lyrids', '04-22', 18, 5], ['Eta Aquariids', '05-06', 20, 8], ['Perseids', '08-12', 100, 12], ['Draconids', '10-08', 10, 2],
    ['Orionids', '10-21', 20, 7], ['Leonids', '11-17', 15, 6], ['Geminids', '12-14', 150, 6], ['Ursids', '12-22', 10, 3]];
  const MOON_NAMES = ['Wolf', 'Snow', 'Worm', 'Pink', 'Flower', 'Strawberry', 'Buck', 'Sturgeon', 'Harvest', 'Hunter\'s', 'Beaver', 'Cold'];
  const CMP = d => ['north', 'north-northeast', 'northeast', 'east-northeast', 'east', 'east-southeast', 'southeast', 'south-southeast', 'south', 'south-southwest', 'southwest', 'west-southwest', 'west', 'west-northwest', 'northwest', 'north-northwest'][Math.round(((d % 360) + 360) % 360 / 22.5) % 16];
  const CMP8 = d => ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'][Math.round(((d % 360) + 360) % 360 / 45) % 8];
  const phaseOf = deg => deg < 6 || deg >= 354 ? ['🌑', 'New moon'] : deg < 84 ? ['🌒', 'Waxing crescent'] : deg < 96 ? ['🌓', 'First quarter'] : deg < 174 ? ['🌔', 'Waxing gibbous'] : deg < 186 ? ['🌕', 'Full moon']
    : deg < 264 ? ['🌖', 'Waning gibbous'] : deg < 276 ? ['🌗', 'Last quarter'] : ['🌘', 'Waning crescent'];
  let skyJson = null;
  const skyData = () => skyJson || (skyJson = tfetch(`sky_data.json?t=${Math.floor(Date.now() / 1800e3)}`, {}, 15000).then(r => r.ok ? r.json() : null).catch(() => null));
  // where the station is, whether it's in sunlight, and the sun's height for the observer
  function issPasses(tle, lat, lon, days = 5) {
    const S = window.satellite, A = window.Astronomy; if (!S || !tle) return [];
    const rec = S.twoline2satrec(tle.l1, tle.l2), gd = {latitude: lat * Math.PI / 180, longitude: lon * Math.PI / 180, height: 0.3}, obs = new A.Observer(lat, lon, 300);
    const look = t => { const p = S.propagate(rec, t); if (!p || !p.position) return null; const la = S.ecfToLookAngles(gd, S.eciToEcf(p.position, S.gstime(t)));
      return {el: la.elevation * 180 / Math.PI, az: la.azimuth * 180 / Math.PI, pos: p.position}; };
    const sunlit = (t, pos) => { const v = A.GeoVector('Sun', t, true), n = Math.hypot(v.x, v.y, v.z), s = [v.x / n, v.y / n, v.z / n], r = [pos.x, pos.y, pos.z], pr = r[0] * s[0] + r[1] * s[1] + r[2] * s[2];
      return pr > 0 || Math.hypot(r[0] - pr * s[0], r[1] - pr * s[1], r[2] - pr * s[2]) > 6371; };
    const sunAlt = t => { const e = A.Equator('Sun', t, obs, true, true); return A.Horizon(t, obs, e.ra, e.dec, 'normal').altitude; };
    const out = []; let cur = null; const t0 = Date.now(), step = 20e3;
    for (let ms = t0; ms < t0 + days * 864e5; ms += step) {
      const t = new Date(ms), L = look(t); if (!L) continue;
      if (L.el >= 10) { const vis = sunlit(t, L.pos) && sunAlt(t) < -6;
        if (!cur) cur = {start: ms, az0: L.az, max: L.el, tMax: ms, azMax: L.az, vis: false, visStart: null, visEnd: null};
        if (L.el > cur.max) { cur.max = L.el; cur.tMax = ms; cur.azMax = L.az; }
        if (vis) { cur.vis = true; if (!cur.visStart) { cur.visStart = ms; cur.azVis0 = L.az; } cur.visEnd = ms; cur.azVis1 = L.az; }
        cur.end = ms; cur.az1 = L.az; }
      else if (cur) { if (cur.vis) out.push(cur); cur = null; if (out.length >= 6) break; } }
    return out;
  }
  async function skyWidget(box, opt) {
    // opt: {id, tz, name, lat, lon, hourly}
    if (!box) return;
    box.innerHTML = '<div class="muted">Working out tonight\'s sky…</div>';
    try { await Promise.all(SKY_LIBS.map(loadJs)); } catch (e) { if (!window.Astronomy) { box.innerHTML = `<div class="muted">Couldn't load the astronomy tools (${esc(e.message)}). <a href="#" data-retry style="color:#74c0fc">Try again</a></div>`;
      box.querySelector('[data-retry]').onclick = ev => { ev.preventDefault(); skyWidget(box, opt); }; return; } }
    const A = window.Astronomy, tz = opt.tz, lat = +opt.lat, lon = +opt.lon, obs = new A.Observer(lat, lon, 300), now = new Date();
    const T = d => d ? d.toLocaleTimeString('en-US', {timeZone: tz, hour: 'numeric', minute: '2-digit'}) : '—';
    const DT = d => d ? d.toLocaleString('en-US', {timeZone: tz, weekday: 'short', month: 'short', day: 'numeric', ...(d.getFullYear() !== new Date().getFullYear() ? {year: 'numeric'} : {}), hour: 'numeric', minute: '2-digit'}) : '—';
    const yNow = new Date().getFullYear(), DD = d => d ? d.toLocaleDateString('en-US', {timeZone: tz, weekday: 'short', month: 'short', day: 'numeric', ...(d.getFullYear() !== yNow ? {year: 'numeric'} : {})}) : '—';
    const ev = (fn, ...a) => { try { const r = fn(...a); return r ? (r.date || r) : null; } catch (e) { return null; } };
    // today's local midnight -> sun and twilight times
    const midnight = new Date(now.getTime() - ((+now.toLocaleString('en-US', {timeZone: tz, hour: 'numeric', hour12: false}) % 24) * 3600e3 + now.getMinutes() * 60e3));
    const sunrise = ev(A.SearchRiseSet, 'Sun', obs, +1, midnight, 1), sunset = ev(A.SearchRiseSet, 'Sun', obs, -1, midnight, 1);
    const goldAm = sunrise && ev(A.SearchAltitude, 'Sun', obs, +1, sunrise, 1, 6), goldPm = sunset && ev(A.SearchAltitude, 'Sun', obs, -1, new Date(sunset.getTime() - 4 * 3600e3), 1, 6);
    const civil = sunset && ev(A.SearchAltitude, 'Sun', obs, -1, sunset, 1, -6), dark = sunset && ev(A.SearchAltitude, 'Sun', obs, -1, sunset, 1, -18), dawn = dark && ev(A.SearchAltitude, 'Sun', obs, +1, dark, 1, -18);
    const prevSet = ev(A.SearchRiseSet, 'Sun', obs, -1, new Date(midnight.getTime() - 864e5), 1), prevRise = ev(A.SearchRiseSet, 'Sun', obs, +1, new Date(midnight.getTime() - 864e5), 1);
    const dayLen = sunrise && sunset ? (sunset - sunrise) / 60e3 : null, dayDiff = dayLen != null && prevSet && prevRise ? dayLen - (prevSet - prevRise) / 60e3 : null;
    // moon
    const ph = A.MoonPhase(now), illum = Math.round(A.Illumination('Moon', now).phase_fraction * 100), [mIc, mName] = phaseOf(ph);
    const mRise = ev(A.SearchRiseSet, 'Moon', obs, +1, new Date(now.getTime() - 6 * 3600e3), 1.5), mSet = ev(A.SearchRiseSet, 'Moon', obs, -1, new Date(now.getTime() - 6 * 3600e3), 1.5);
    let q = A.SearchMoonQuarter(now), nextFull = null, nextNew = null; for (let i = 0; i < 4; i++) { if (q.quarter === 2 && !nextFull) nextFull = q.time.date; if (q.quarter === 0 && !nextNew) nextNew = q.time.date; q = A.NextMoonQuarter(q); }
    const fullName = nextFull ? MOON_NAMES[+nextFull.toLocaleDateString('en-US', {timeZone: tz, month: 'numeric'}) - 1] : '';
    // the night: sunset (or now) to sunrise
    const nStart = new Date(Math.max(now.getTime(), (civil || sunset || now).getTime())), nEnd = ev(A.SearchRiseSet, 'Sun', obs, +1, nStart, 1) || new Date(nStart.getTime() + 12 * 3600e3);
    const altOf = (body, t) => { const e = A.Equator(body, t, obs, true, true); return A.Horizon(t, obs, e.ra, e.dec, 'normal'); };
    const moonUpDark = []; for (let t = nStart.getTime(); t < nEnd.getTime(); t += 1800e3) moonUpDark.push(altOf('Moon', new Date(t)).altitude > 0);
    // planets visible tonight
    const planets = ['Venus', 'Jupiter', 'Mars', 'Saturn', 'Mercury'].map(b => { let best = null, first = null, last = null;
      for (let t = nStart.getTime(); t <= nEnd.getTime(); t += 1800e3) { const d = new Date(t), h = altOf(b, d), sa = altOf('Sun', d).altitude;
        if (h.altitude >= 10 && sa < -6) { if (!first) first = d; last = d; if (!best || h.altitude > best.alt) best = {alt: h.altitude, az: h.azimuth, t: d}; } }
      const mag = A.Illumination(b, now).mag; return best && mag < 2 ? {b, best, first, last, mag} : null; }).filter(Boolean).sort((a, b) => a.mag - b.mag);
    const brightW = m => m < -3 ? 'brilliant, brighter than anything but the moon' : m < -1.5 ? 'very bright' : m < 0.5 ? 'bright' : 'easy to see';
    // clouds tonight (NWS hourly sky cover)
    const nightH = (opt.hourly || []).filter(h => { const t = Date.parse(h.time); return t >= nStart.getTime() - 1800e3 && t <= nEnd.getTime() && h.sky != null; });
    const avgSky = nightH.length ? nightH.reduce((a, h) => a + h.sky, 0) / nightH.length : null;
    const skyWord = v => v == null ? '' : v < 20 ? 'clear' : v < 40 ? 'mostly clear' : v < 65 ? 'partly cloudy' : v < 85 ? 'mostly cloudy' : 'cloudy';
    const clearH = nightH.filter(h => h.sky < 35), clouds = avgSky == null ? 'No cloud forecast for tonight.' : clearH.length === nightH.length ? `Skies look <b>${skyWord(avgSky)}</b> all night.`
      : clearH.length === 0 ? `It looks <b>${skyWord(avgSky)}</b> tonight, not great for stargazing.`
      : `<b>Clearest around ${T(new Date(Date.parse(clearH[0].time)))}${clearH.length > 1 ? `–${T(new Date(Date.parse(clearH[clearH.length - 1].time) + 3600e3))}` : ''}</b>; ${skyWord(avgSky)} on average.`;
    const cloudBar = nightH.length ? `<div style="display:flex;gap:2px;margin-top:6px;max-width:720px">${nightH.map(h => `<div title="${T(new Date(Date.parse(h.time)))}: ${h.sky}% cloud" style="flex:1;height:18px;border-radius:3px;background:rgba(173,181,189,${0.08 + h.sky / 115})"></div>`).join('')}</div>
      <div class="muted" style="display:flex;justify-content:space-between;font-size:11px;max-width:720px"><span>${T(new Date(Date.parse(nightH[0].time)))}</span><span>clouds through the night (darker = cloudier)</span><span>${T(new Date(Date.parse(nightH[nightH.length - 1].time)))}</span></div>` : '';
    // meteor showers
    const yr = +now.toLocaleDateString('en-US', {timeZone: tz, year: 'numeric'}), todayKey = now.toLocaleDateString('en-CA', {timeZone: tz});
    const shower = SHOWERS.map(([n, md, zhr, w]) => [n, md, zhr, w, `${yr}-${md}`]).concat(SHOWERS.map(([n, md, zhr, w]) => [n, md, zhr, w, `${yr + 1}-${md}`]))
      .map(([n, md, zhr, w, ds]) => ({n, zhr, w, ds, dd: Math.round((Date.parse(ds) - Date.parse(todayKey)) / 864e5)})).filter(s => s.dd >= -2).sort((a, b) => a.dd - b.dd)
      .find(s => s.dd <= 45 || s.zhr >= 50) || null;
    const shLine = shower ? (() => { const pk = new Date(shower.ds + 'T09:00:00Z'), mf = Math.round(A.Illumination('Moon', pk).phase_fraction * 100), rate = Math.round(shower.zhr * 0.6);
      const when = shower.dd < 0 ? 'peaked ' + (shower.dd === -1 ? 'last night' : '2 nights ago') + ' (still worth a look)' : shower.dd === 0 ? '<b>peak tonight</b>' : shower.dd === 1 ? '<b>peak tomorrow night</b>' : `peak the night of ${new Date(Date.parse(shower.ds) - 864e5 + 12 * 3600e3).toLocaleDateString('en-US', {timeZone: 'UTC', month: 'short', day: 'numeric'})} (in ${shower.dd} days)`;
      return `☄️ The <b>${shower.n}</b> ${when}: up to about ${rate} meteors an hour from a dark spot, best after midnight. The moon will be ${mf}% full${mf > 65 ? ', washing out the fainter ones' : mf > 30 ? ', which hides some fainter ones' : ', so dark skies help'}.`; })() : '';
    // space station + aurora (from the cloud's sky_data.json)
    const SD = await skyData();
    let iss = []; try { if (SD && SD.tle && window.satellite) iss = issPasses(SD.tle, lat, lon); } catch (e) { iss = []; }
    const issRows = iss.slice(0, 5).map(p => { const dur = Math.max(1, Math.round((p.visEnd - p.visStart) / 60e3)), br = p.max >= 50 ? 'very bright' : p.max >= 30 ? 'bright' : 'low, fainter';
      return `<tr><td style="text-align:left;white-space:nowrap"><b>${DD(new Date(p.visStart))}</b></td><td><b>${T(new Date(p.visStart))}</b></td><td>${dur} min</td><td>${Math.round(p.max)}° up (${br})</td><td style="white-space:nowrap">${CMP8(p.azVis0)} → ${CMP8(p.azVis1)}</td></tr>`; }).join('');
    const issSoon = iss.find(p => p.visStart - Date.now() < 24 * 3600e3);
    const gm = Math.asin(Math.sin(lat * Math.PI / 180) * Math.sin(80.8 * Math.PI / 180) + Math.cos(lat * Math.PI / 180) * Math.cos(80.8 * Math.PI / 180) * Math.cos((lon + 72.8) * Math.PI / 180)) * 180 / Math.PI;
    const needEye = Math.max(1, Math.min(9, (66 - gm) / 2)), needCam = Math.max(1, Math.min(9, (62 - gm) / 2));
    const K = SD && SD.kp ? SD.kp.rows : [], kObs = K.filter(r => r.obs), kNow = kObs.length ? kObs[kObs.length - 1] : null, kNext = K.filter(r => !r.obs && Date.parse(r.t) > Date.now() - 3 * 3600e3 && Date.parse(r.t) < Date.now() + 72 * 3600e3);
    const kMax = kNext.reduce((a, r) => !a || r.kp > a.kp ? r : a, null);
    const aur = !K.length ? '' : (() => { const k = Math.max(kNow ? kNow.kp : 0, kMax ? kMax.kp : 0), when = kMax && kMax.kp >= (kNow ? kNow.kp : 0) ? ` around ${DT(new Date(kMax.t))}` : ' right now';
      const lvl = k >= needEye ? `<b style="color:#69db7c">Good chance</b> of seeing the northern lights${when}: look low to the north from a dark spot.`
        : k >= needCam ? `<b style="color:#ffd43b">Possible with a phone camera</b>${when}: aim north in night mode with a 3+ second exposure; it may be too faint for your eyes.`
        : `Not expected. ${esc(opt.name)} usually needs a Kp of about ${needCam.toFixed(0)} or higher (a strong geomagnetic storm).`;
      return `🌌 <b>Northern lights:</b> ${lvl} <span class="muted" style="font-size:12px">Kp now ${kNow ? kNow.kp.toFixed(1) : '?'}, highest forecast ${kMax ? kMax.kp.toFixed(1) : '?'} (NOAA scale 0–9).</span>`; })();
    // eclipses
    let lun = null; try { let e = A.SearchLunarEclipse(now); for (let i = 0; i < 8 && e; i++) { if (altOf('Moon', e.peak.date).altitude > 0) { lun = e; break; } e = A.NextLunarEclipse(e.peak); } } catch (x) { }
    let sol = null; try { let e = A.SearchLocalSolarEclipse(now, obs); for (let i = 0; i < 12 && e; i++) { if (e.peak && e.peak.altitude > 0 && e.peak.time.date - now < 12 * 365 * 864e5) { sol = e; break; } e = A.NextLocalSolarEclipse(e.peak.time, obs); } } catch (x) { }
    const ecl = [lun && `🌘 Next lunar eclipse you can see: <b>${esc(lun.kind)}</b>, ${DT(lun.peak.date)}`, sol && `🌞 Next solar eclipse here: <b>${esc(sol.kind)}</b>, ${DD(sol.peak.time.date)}${sol.kind === 'partial' && sol.obscuration ? ` (${Math.round(sol.obscuration * 100)}% of the sun covered)` : ''}. Never look at the sun without eclipse glasses.`].filter(Boolean);
    // headline
    const moonDown = moonUpDark.length && moonUpDark.every(x => !x), moonDownAt = mSet && mSet > nStart && mSet < nEnd ? mSet : null;
    const issDay = issSoon ? (new Date(issSoon.visStart).toLocaleDateString('en-CA', {timeZone: tz}) === todayKey ? (new Date(issSoon.visStart).getTime() < (sunset || now).getTime() ? 'this morning' : 'tonight') : new Date(issSoon.visStart).getTime() < nEnd.getTime() ? 'early tomorrow' : 'tomorrow') : '';
    const highlight = issSoon ? `🛰️ <b>The space station flies over ${issDay} at ${T(new Date(issSoon.visStart))}</b>, moving from the ${CMP(issSoon.azVis0)} to the ${CMP(issSoon.azVis1)}.`
      : shower && shower.dd >= -1 && shower.dd <= 1 ? `☄️ <b>${shower.n} meteor shower ${shower.dd === 0 ? 'peaks tonight' : shower.dd === 1 ? 'peaks tomorrow night' : 'peaked last night'}.</b>` : planets[0] ? `🪐 <b>${planets[0].b}</b> is the brightest planet tonight.` : '';
    const darkLine = dark ? `Fully dark from ${T(dark)} to ${T(dawn)}.` : '';
    const stargaze = avgSky != null && avgSky < 40 ? (illum < 30 || moonDown ? ' <b>Great stargazing night.</b>' : moonDownAt ? ` Best stargazing after the moon sets at ${T(moonDownAt)}.` : ` The ${illum}% moon will brighten the sky.`) : '';
    box.innerHTML = `<div style="font-size:16px;line-height:1.6">${highlight ? highlight + '<br>' : ''}🌙 ${clouds}${stargaze} ${darkLine}</div>${cloudBar}
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:10px;margin-top:12px">
        <div style="border:1px solid var(--line);border-radius:12px;padding:12px 14px"><div style="font-weight:700;margin-bottom:4px">☀️ Sun</div>
          <div style="line-height:1.8;font-size:14px">Sunrise <b>${T(sunrise)}</b> · Sunset <b>${T(sunset)}</b><br>Golden hour: until ${T(goldAm)} and from ${T(goldPm)}<br>
          Daylight: ${dayLen ? `${Math.floor(dayLen / 60)} hr ${Math.round(dayLen % 60)} min` : '—'}${dayDiff != null ? ` <span class="muted">(${dayDiff >= 0 ? '+' : '−'}${Math.abs(dayDiff) < 1 ? Math.round(Math.abs(dayDiff) * 60) + ' sec' : Math.abs(dayDiff).toFixed(1) + ' min'} vs. yesterday)</span>` : ''}<br>Dark (stars out): ${T(civil)}</div></div>
        <div style="border:1px solid var(--line);border-radius:12px;padding:12px 14px"><div style="font-weight:700;margin-bottom:4px">${mIc} Moon: ${mName}, ${illum}% lit</div>
          <div style="line-height:1.8;font-size:14px">Rises ${T(mRise)} · Sets ${T(mSet)}<br>Next full moon (${esc(fullName)} Moon): <b>${DD(nextFull)}</b><br>Next new moon (darkest skies): ${DD(nextNew)}</div></div>
        <div style="border:1px solid var(--line);border-radius:12px;padding:12px 14px"><div style="font-weight:700;margin-bottom:4px">🪐 Planets tonight</div>
          <div style="line-height:1.6;font-size:14px">${planets.length ? planets.map(p => `<b>${p.b}</b> (${brightW(p.mag)}): visible ${T(p.first)}–${T(p.last)}, highest around ${T(p.best.t)} in the ${CMP(p.best.az)}`).join('<br>') : '<span class="muted">No bright planets well placed tonight.</span>'}</div></div></div>
      ${iss.length ? `<div style="margin-top:12px"><div style="font-weight:700;margin-bottom:4px">🛰️ International Space Station passes you can see</div>
        <div style="overflow-x:auto"><table style="min-width:440px"><tr><th style="text-align:left">Day</th><th>Starts</th><th>Visible</th><th>Highest</th><th>Moves</th></tr>${issRows}</table></div>
        <div class="muted" style="font-size:12px">It looks like a bright, steady star moving quickly across the sky (no blinking). "45° up" is halfway between the horizon and straight overhead.</div></div>`
        : SD && SD.tle ? '<div class="muted" style="margin-top:12px">🛰️ No visible space station passes in the next 5 days (it has to be dark here while the station is still in sunlight).</div>' : ''}
      <div style="margin-top:12px;line-height:1.7;font-size:14px">${[shLine, aur, ...ecl].filter(Boolean).map(x => `<div>${x}</div>`).join('')}</div>
      <div class="muted" style="font-size:12px;margin-top:8px">Sun, moon, planets and eclipses: <a href="https://github.com/cosinekitty/astronomy" target="_blank" rel="noopener" style="color:#74c0fc">Astronomy Engine</a>. Station orbit: CelesTrak, updated hourly. Aurora: NOAA Space Weather Prediction Center Kp forecast. Clouds: NWS.</div>`;
  }
  const skyLazy = (box, opt) => { if (!box) return; const go = () => skyWidget(box, opt).catch(e => { box.innerHTML = `<div class="muted">Couldn't build this (${esc(e.message)}).</div>`; });
    if ('IntersectionObserver' in window) { const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { io.disconnect(); go(); } }, {rootMargin: '300px'}); io.observe(box); } else go(); };
  skyLazy(document.getElementById('skKC'), {id: 'kc', tz: 'America/Chicago', name: 'Olathe', lat: 38.8814, lon: -94.8191, hourly: (NWS.Olathe || {}).hourly || []});

  // ---------- Phone alerts (web push) ----------
  const PUSHCFG = __PUSHCFG__;
  const PUSH_TOPICS = [['warnings', '🌪️ Warnings', 'tornado, severe storm, flash flood, winter storm, blizzard, ice'], ['watches', '🔶 Watches & advisories', 'tornado/severe watches, winter weather, wind chill, heat'],
    ['morning', '☀️ Morning briefing', 'one message around 6–7 AM'], ['outlook', '⛈️ Storm outlook heads-up', 'when severe storms are a level 2+ risk today or tomorrow'],
    ['banner', '📊 Current conditions banner', 'temperature, wind and humidity for your primary location, quietly updated every hour']];
  // Olathe & Gardner plus up to 5 saved cities, as 'Name|lat,lon'
  const pushKey = p => `${String(p.name).split(',')[0].replace(/[^\p{L}\p{N} .'’-]/gu, ' ').replace(/\s+/g, ' ').trim().slice(0, 24) || 'City'}|${(+p.lat).toFixed(3)},${(+p.lon).toFixed(3)}`;
  const pushPlaces = () => ['kc', ...places.slice(0, 5).map(pushKey)];
  // the banner's primary location: Olathe, Gardner, or one of the saved cities (falls back to Olathe if that city was removed)
  const pushIco = () => (LS('tw_push') || {}).ico === 'black' ? 'black' : 'white';
  const pushPri = () => { const v = (LS('tw_push') || {}).pri || 'olathe'; return v === 'olathe' || v === 'gardner' || pushPlaces().includes(v) ? v : 'olathe'; };
  const b64u = s => { const p = '='.repeat((4 - s.length % 4) % 4), b = atob((s + p).replace(/-/g, '+').replace(/_/g, '/')); return Uint8Array.from(b, c => c.charCodeAt(0)); };
  async function pushWidget(box) {
    if (!box) return;
    const web = location.protocol === 'https:' || location.hostname === 'localhost';
    const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone;
    const say = h => { box.innerHTML = h; };
    if (!PUSHCFG.public_key || !PUSHCFG.worker_url) return say('<div class="muted">🔔 Phone alerts are coming soon.</div>');
    if (!web) return say('<div class="muted">🔔 Phone alerts work on the live website.</div>');
    if (ios && !standalone) return say(`<div style="font-size:15px;line-height:1.6">🔔 <b>On iPhone, alerts need the app on your Home Screen.</b> In Safari tap <b>Share</b> → <b>Add to Home Screen</b>, open Timberwolf Wx from the new icon, and turn alerts on here.</div>`);
    if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) return say('<div class="muted">🔔 This browser can\'t receive phone alerts. Try Chrome, Edge, Firefox, or Safari on an iPhone with the app added to the Home Screen.</div>');
    const reg = await navigator.serviceWorker.ready;
    let sub = await reg.pushManager.getSubscription(), saved = LS('tw_push') || {}, msg = '';
    const chosen = saved.topics || ['warnings', 'watches', 'morning', 'outlook'];
    const post = (path, obj) => fetch(PUSHCFG.worker_url.replace(/\/$/, '') + path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(obj)})
      .then(r => r.json().then(j => { if (!r.ok) throw new Error(j.error || r.status); return j; }));
    const draw = () => { const on = !!sub && Notification.permission === 'granted', denied = Notification.permission === 'denied';
      say(`<div style="font-size:15px;line-height:1.55;margin-bottom:8px">${on ? '✅ <b>Alerts are on for this device.</b> Pick what you want and tap Save.' : '🔔 Get alerts on this device, even when the app is closed.'}
          <div style="font-size:14px;margin-top:4px">📍 Covers <b>Olathe &amp; Gardner</b>${places.length ? ` and your saved ${places.length > 1 ? 'cities' : 'city'}: <b>${places.slice(0, 5).map(p => esc(String(p.name).split(',')[0])).join(', ')}</b>${places.length > 5 ? ` <span class="muted">(the first 5 of your ${places.length})</span>` : ''}` : '. Add cities with "+ Add a location" and they\'re covered too (up to 5)'}.</div></div>
        <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:6px 14px;margin-bottom:10px">${PUSH_TOPICS.map(([k, t, d]) => `<label style="display:flex;gap:8px;align-items:flex-start;cursor:pointer"><input type="checkbox" data-t="${k}" ${chosen.includes(k) ? 'checked' : ''} style="margin-top:4px;width:18px;height:18px"><span><b>${t}</b><br><span class="muted" style="font-size:12px">${d}</span></span></label>`).join('')}</div>
        <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:-2px 0 10px 26px;font-size:14px">📍 <b>Banner location:</b>
          <select data-pri class="btn" style="padding:5px 8px">${[['olathe', 'Olathe'], ['gardner', 'Gardner'], ...places.slice(0, 5).map(p => [pushKey(p), String(p.name).split(',')[0]])]
            .map(([v, t]) => `<option value="${esc(v)}" ${v === pushPri() ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select>
          ${ios ? '<span class="muted" style="font-size:12px">On iPhone each hourly update may make a sound (Apple doesn\'t allow silent updates).</span>' : '<span class="muted" style="font-size:12px">Swipe it away anytime; it comes back with the next hourly update.</span>'}</div>
        <div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:0 0 12px;font-size:14px"><b>Notification icon:</b>
          ${['white', 'black'].map(v => `<label style="display:flex;gap:6px;align-items:center;cursor:pointer;padding:4px 10px 4px 4px;border-radius:999px;border:1px solid ${v === pushIco() ? '#ffb347' : 'var(--line)'}">
            <input type="radio" name="tw_ico" data-ico="${v}" ${v === pushIco() ? 'checked' : ''} style="display:none"><img src="icons/wolf-orange-${v}.png" alt="" style="width:34px;height:34px">${v === 'white' ? 'White wolf' : 'Black wolf'}</label>`).join('')}</div>
        ${denied ? '<div style="color:#ffa8a8;margin-bottom:8px">Notifications are blocked for this site. Allow them in your browser or phone settings (site settings → Notifications), then reload.</div>' : ''}
        <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center"><button class="btn" data-go style="font-size:15px;padding:7px 14px" ${denied ? 'disabled' : ''}>${on ? '💾 Save choices' : '🔔 Turn on alerts'}</button>
          ${on ? '<button class="btn" data-test>Show a test alert</button><button class="btn" data-off>Turn off</button>' : ''}<span data-msg style="font-size:13px">${msg}</span></div>
        <div class="muted" style="font-size:12px;margin-top:8px">Warnings are checked every minute and usually arrive 1–2 minutes after NWS issues them; keep your phone's built-in <b>Emergency Alerts</b> on for instant tornado warnings. Only an anonymous push address from your browser and the places above are stored (no name or email). Adding or removing a city updates your alerts automatically.</div>`);
      const m = t => { msg = t; const e = box.querySelector('[data-msg]'); if (e) e.innerHTML = t; };
      const topics = () => [...box.querySelectorAll('[data-t]')].filter(c => c.checked).map(c => c.dataset.t);
      box.querySelector('[data-go]').onclick = async () => {
        const t = topics(); if (!t.length) return m('Pick at least one, or tap Turn off.');
        try { m('Working…'); if (Notification.permission !== 'granted' && await Notification.requestPermission() !== 'granted') { m(''); return draw(); }
          if (!sub) sub = await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: b64u(PUSHCFG.public_key)});
          const pl = pushPlaces(), pri = box.querySelector('[data-pri]').value || 'olathe', ico = (box.querySelector('[data-ico]:checked') || {}).dataset?.ico || 'white';
          await post('/subscribe', {sub: sub.toJSON(), topics: t, places: pl, pri, ico}); saved = {topics: t, on: true, ep: sub.endpoint, pl: pl.join(';'), pri, ico, icoSent: ico}; LS('tw_push', saved);
          msg = '✅ Saved.'; chosen.splice(0, chosen.length, ...t); draw(); window.dispatchEvent(new Event('tw-push-changed')); }
        catch (e) { m(`Couldn't turn on alerts (${esc(e.message)}). Try again in a minute.`); } };
      const tb = box.querySelector('[data-test]'); if (tb) tb.onclick = () => { reg.showNotification('✅ Timberwolf Wx test alert', {body: 'This is what an alert looks like on this device.', icon: `icons/wolf-orange-${(box.querySelector('[data-ico]:checked') || {}).dataset?.ico || pushIco()}.png`, badge: 'icons/badge-96.png', tag: 'test'}); m('Sent: check your notifications.'); };
      const ps = box.querySelector('[data-pri]'); if (ps) ps.onchange = () => { if (on) m('Tap Save to switch the banner location.'); };
      box.querySelectorAll('[data-ico]').forEach(r => r.onchange = () => { box.querySelectorAll('[data-ico]').forEach(x => x.parentElement.style.borderColor = x.checked ? '#ffb347' : 'var(--line)'); if (on) m('Tap Save to use this icon.'); });
      const ob = box.querySelector('[data-off]'); if (ob) ob.onclick = async () => { try { const ep = sub.endpoint; await sub.unsubscribe(); sub = null; LS('tw_push', {topics: chosen, on: false}); await post('/unsubscribe', {endpoint: ep}).catch(() => { }); msg = 'Alerts are off.'; draw(); window.dispatchEvent(new Event('tw-push-changed')); } catch (e) { m(esc(e.message)); } };
    };
    draw();
    // keep the mailbox in sync if the browser renewed this device's push address
    // keep the mailbox in sync: the browser may renew this device's push address, and saved cities change
    const resync = async () => { const s2 = LS('tw_push') || {}; sub = await reg.pushManager.getSubscription(); if (!sub || !s2.on || Notification.permission !== 'granted') return;
      const pl = pushPlaces(), pri = pushPri(), ico = pushIco(); if (s2.ep === sub.endpoint && s2.pl === pl.join(';') && (s2.pri || 'olathe') === pri && s2.icoSent === ico) return;
      await post('/subscribe', {sub: sub.toJSON(), topics: s2.topics || chosen, places: pl, pri, ico}); LS('tw_push', {...s2, ep: sub.endpoint, pl: pl.join(';'), pri, ico, icoSent: ico}); };
    window.twPushResync = () => resync().then(() => { if (box.isConnected) draw(); window.dispatchEvent(new Event('tw-push-changed')); }).catch(() => { });
    resync().catch(() => { });
  }
  // the small card on each location page: alerts on/off for this place, and a way into Settings
  async function pushCard(box, opt) {
    if (!box) return;
    const go = l => `<button class="btn" data-set style="${l ? 'background:#ffb347;color:#0f1720;font-weight:700;border-color:#ffb347;' : ''}padding:6px 14px">${l || '⚙️ Settings'}</button>`;
    const render = async () => {
      if (!box.isConnected) return window.removeEventListener('tw-push-changed', render);
      const s = LS('tw_push') || {}, covered = opt.key === 'kc' || pushPlaces().includes(opt.key); let on = false;
      if (PUSHCFG.public_key && s.on && 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window && Notification.permission === 'granted') {
        try { const reg = await navigator.serviceWorker.getRegistration(); on = !!(reg && await reg.pushManager.getSubscription()); } catch (e) { } }
      const names = (s.topics || []).map(t => (PUSH_TOPICS.find(x => x[0] === t) || [, ''])[1].replace(/^\S+\s/, '').toLowerCase()).filter(Boolean);
      box.innerHTML = `<div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center;font-size:15px;line-height:1.5">${
        !PUSHCFG.public_key || !PUSHCFG.worker_url ? '<span class="muted">🔔 Phone alerts are coming soon.</span>'
        : on && covered ? `<span>✅ <b>Phone alerts are on</b> for ${esc(opt.name)}${names.length ? ` <span class="muted">(${esc(names.join(', '))})</span>` : ''}.</span>${go()}`
        : on ? `<span>🔕 <b>${esc(opt.name)} isn't covered.</b> Alerts include Olathe &amp; Gardner plus your first 5 saved cities.</span>${go()}`
        : `<span>🔔 Get warnings, watches and a morning briefing for <b>${esc(opt.name)}</b> on this phone, even when the app is closed.</span>${go('Turn on alerts')}`}</div>`;
      const b = box.querySelector('[data-set]'); if (b) b.onclick = () => window.twSettings.open('alerts'); };
    window.addEventListener('tw-push-changed', render); render();
  }
  pushWidget(document.getElementById('puSet')).catch(e => { const b = document.getElementById('puSet'); if (b) b.innerHTML = `<div class="muted">Phone alerts couldn't start (${esc(e.message)}).</div>`; });
  pushCard(document.getElementById('puKC'), {name: 'Olathe & Gardner', key: 'kc'});

  // ---------- "Best time to..." planner ----------
  // Scores every hour of the week for an activity from the Timberwolf forecast (temps, dew point, wind, rain,
  // clouds) plus the NWS hourly rain chances, then finds the best windows. Also lists commute and frost/heat heads-ups.
  const sunEl = (ms, lat, lon) => { const R = Math.PI / 180, d = ms / 864e5 + 2440587.5 - 2451545, gq = (357.529 + 0.98560028 * d) * R, q = 280.459 + 0.98564736 * d;
    const L = (q + 1.915 * Math.sin(gq) + 0.02 * Math.sin(2 * gq)) * R, e = (23.439 - 3.6e-7 * d) * R, ra = Math.atan2(Math.cos(e) * Math.sin(L), Math.cos(L)), dec = Math.asin(Math.sin(e) * Math.sin(L));
    const gmst = ((18.697374558 + 24.06570982441908 * d) % 24 + 24) % 24, H = (gmst * 15 + lon) * R - ra, la = lat * R;
    return Math.asin(Math.sin(la) * Math.sin(dec) + Math.cos(la) * Math.cos(dec) * Math.cos(H)) / R; };
  const tri = (v, a, b, c, d) => v == null || !isFinite(v) ? 1 : v <= a || v >= d ? 0 : v < b ? (v - a) / (b - a) : v > c ? (d - v) / (d - c) : 1;
  const rhOf = (t, td) => { if (t == null || td == null) return null; const c = (t - 32) / 1.8, dc = (td - 32) / 1.8; return 100 * Math.exp(17.625 * dc / (243.04 + dc)) / Math.exp(17.625 * c / (243.04 + c)); };
  const ACTS = {
    run: {icon: '🏃', name: 'Run', hrs: 1, from: 5, to: 21, f: h => tri(h.feels, 15, 40, 62, 85) * tri(h.td, -99, -98, 60, 74) * tri(h.wind, -1, 0, 12, 28) * h.dry * (h.dark ? 0.6 : 1)},
    walk: {icon: '🐕', name: 'Dog walk', hrs: 1, from: 5, to: 22, f: h => tri(h.feels, 10, 45, 75, 95) * tri(h.wind, -1, 0, 15, 32) * Math.pow(h.dry, 1.3) * (h.dark ? 0.75 : 1)},
    bike: {icon: '🚴', name: 'Bike ride', hrs: 2, from: 6, to: 19, f: h => tri(h.feels, 30, 52, 78, 95) * tri(h.wind, -1, 0, 10, 22) * Math.pow(h.dry, 1.4) * (h.dark ? 0.25 : 1)},
    mow: {icon: '🌱', name: 'Mowing / yard work', hrs: 2, from: 7, to: 19, f: h => tri(h.t, 38, 55, 82, 98) * tri(h.wind, -1, 0, 18, 35) * Math.pow(h.dry, 1.5) * (h.dark ? 0 : 1) * (h.wetBefore ? 0.35 : 1)},
    event: {icon: '🎉', name: 'Outdoor event (3 h)', hrs: 3, from: 8, to: 20, f: h => tri(h.feels, 35, 60, 82, 98) * tri(h.wind, -1, 0, 14, 30) * Math.pow(h.dry, 2) * (h.dark ? 0.8 : 1)},
    wash: {icon: '🚗', name: 'Wash the car', hrs: 1, from: 8, to: 18, f: h => tri(h.t, 33, 50, 90, 105) * h.dry * (h.dark ? 0 : 1) * (h.dryAfter ? 1 : 0.15)},
    stars: {icon: '🔭', name: 'Stargazing', hrs: 2, from: 17, to: 29, f: h => (h.sun < -15 ? 1 : h.sun < -10 ? 0.5 : 0) * Math.pow(1 - Math.min(1, (h.cc ?? 50) / 100), 1.5) * tri(h.feels, -10, 25, 80, 95) * h.dry}
  };
  function planHours(H, nwsHourly, lat, lon) {
    const nws = {}; (nwsHourly || []).forEach(q => { nws[new Date(q.time).toISOString().slice(0, 13)] = q; });
    const rows = H.map(r => { const n = nws[new Date(r.ms).toISOString().slice(0, 13)] || {}, rh = rhOf(r.t, r.td);
      const pop = n.pop != null ? 0.6 * n.pop + 40 * (r.wet ?? 0) : 100 * (r.wet ?? 0), sun = sunEl(r.ms, lat, lon);
      const wetNow = (r.p ?? 0) >= 0.01 || pop >= 50;
      return {ms: r.ms, t: r.t, td: r.td, wind: r.wind ?? n.wind_mph, gust: n.gust_mph, cc: r.cc, p: r.p ?? 0, pop, short: n.short || '', sun, dark: sun < -4,
        feels: feelsLike(r.t, r.wind ?? n.wind_mph, rh), dry: wetNow ? 0.08 : Math.max(0.15, 1 - Math.pow(pop / 100, 1.2) * 1.1), wetNow}; });
    rows.forEach((h, i) => { h.wetBefore = rows.slice(Math.max(0, i - 12), i).reduce((a, q) => a + q.p, 0) >= 0.08;
      const nx = rows.slice(i + 1, i + 25); h.dryAfter = nx.length >= 12 && nx.every(q => !q.wetNow && q.pop < 35); });
    return rows;
  }
  function planWindows(rows, act, tz) {
    const A = ACTS[act], hr = ms => +new Date(ms).toLocaleString('en-US', {timeZone: tz, hour: 'numeric', hour12: false}) % 24, out = [];
    rows.forEach((h, i) => { if (h.ms < Date.now() - 30 * 60e3) return; const H0 = hr(h.ms), H1 = H0 < 12 && A.to > 24 ? H0 + 24 : H0;
      if (H1 < A.from || H1 > A.to) return; const w = rows.slice(i, i + A.hrs); if (w.length < A.hrs || w[w.length - 1].ms - h.ms > (A.hrs - 1) * 3600e3 + 60e3) return;
      const sc = w.map(A.f), score = Math.round(100 * (0.7 * sc.reduce((a, b) => a + b, 0) / sc.length + 0.3 * Math.min(...sc)));
      out.push({i, ms: h.ms, end: h.ms + A.hrs * 3600e3, score, w}); });
    return out;
  }
  function planWhy(win, act) {
    const w = win.w, avg = k => { const v = w.map(q => q[k]).filter(x => x != null && isFinite(x)); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; };
    const f = Math.round(avg('feels') ?? avg('t')), t = Math.round(avg('t')), wind = avg('wind') == null ? null : Math.round(avg('wind')), pop = Math.round(Math.max(...w.map(q => q.pop || 0)));
    const bits = [`${t}°F` + (Math.abs(f - t) >= 3 ? ` (feels ${f}°)` : '')];
    bits.push(w.some(q => q.wetNow) ? 'rain or snow likely' : pop >= 25 ? `${pop}% chance of rain` : 'dry');
    if (wind != null) bits.push(wind <= 6 ? 'light wind' : wind <= 14 ? `breezy (${wind} mph)` : `windy (${wind} mph)`);
    if (act === 'stars') bits.push((avg('cc') || 0) < 25 ? 'clear skies' : `${Math.round(avg('cc'))}% clouds`);
    else if (w.every(q => q.dark)) bits.push('after dark');
    if (act === 'mow' && w[0].wetBefore) bits.push('grass may still be wet');
    if (act === 'wash') bits.push(w[0].dryAfter ? 'dry for the next day' : 'rain within a day');
    return bits.join(' · ');
  }
  function planHeadsUp(rows, days, tz) {
    const out = [], fmt = o => new Date(o).toLocaleString('en-US', {timeZone: tz, ...{weekday: 'short'}}), part = ms => { const s = new Date(ms).toLocaleString('en-US', {timeZone: tz, weekday: 'short', hour: 'numeric', hour12: false}); return s; };
    const hr = ms => +new Date(ms).toLocaleString('en-US', {timeZone: tz, hour: 'numeric', hour12: false}) % 24, wd = ms => new Date(ms).toLocaleString('en-US', {timeZone: tz, weekday: 'short'});
    const seen = new Set();
    rows.forEach(h => { if (h.ms < Date.now()) return; const H0 = hr(h.ms), day = wd(h.ms); if (['Sat', 'Sun'].includes(day)) return;
      const slot = H0 >= 6 && H0 <= 8 ? 'morning' : H0 >= 16 && H0 <= 18 ? 'evening' : null; if (!slot) return;
      const key = day + slot; if (seen.has(key)) return; let msg = null;
      if ((h.wetNow || h.pop >= 45) && h.t <= 33) msg = /snow/i.test(h.short) || h.t <= 28 ? `snow or ice on the roads (${Math.round(h.t)}°F)` : `possible freezing rain or icy spots (${Math.round(h.t)}°F)`;
      else if (/fog/i.test(h.short)) msg = 'fog could cut visibility';
      else if (h.p >= 0.15) msg = `heavy rain (${h.p.toFixed(2)}" in an hour)`;
      else if ((h.gust ?? 0) >= 40) msg = `strong gusts near ${Math.round(h.gust)} mph`;
      if (msg) { seen.add(key); out.push(['🚗', `${day} ${slot} commute: ${msg}. Allow extra time.`]); } });
    const m = new Date().getMonth() + 1;
    days.forEach(d => { const lbl = new Date(d.key + 'T12:00:00Z').toLocaleDateString('en-US', {weekday: 'short', timeZone: 'UTC'});
      if (d.lo != null && ((m >= 3 && m <= 5) || (m >= 9 && m <= 11)) && d.lo <= 33) out.push(['🌱', `${lbl} night: ${d.lo <= 28 ? 'hard freeze' : 'frost'} likely (low ${Math.round(d.lo)}°F). Cover or bring in tender plants.`]);
      if (d.lo != null && (m <= 2 || m === 12) && d.lo <= 15) out.push(['🧊', `${lbl} night: hard freeze (low ${Math.round(d.lo)}°F). Bring pets in and let faucets drip.`]); });
    const hot = {}; rows.forEach(h => { if (h.feels >= 100) { const k = wd(h.ms); hot[k] = Math.max(hot[k] || 0, h.feels); } });
    Object.entries(hot).forEach(([k, v]) => out.push(['🥵', `${k}: dangerous heat, feeling like ${Math.round(v)}°F. Limit time outdoors in the afternoon.`]));
    return out.slice(0, 6);
  }
  function renderPlanner(box, H, opt) {
    if (!box) return;
    const rows = planHours(H, opt.nwsHourly, opt.lat, opt.lon), tz = opt.tz, days = twDaily(H, tz);
    let act = LS('tw_activity'); if (!ACTS[act]) act = 'run';
    const T = ms => new Date(ms).toLocaleString('en-US', {timeZone: tz, weekday: 'short', hour: 'numeric'}), Th = ms => new Date(ms).toLocaleString('en-US', {timeZone: tz, hour: 'numeric'});
    const col = s => s == null ? '#1b2633' : s >= 80 ? '#2f9e44' : s >= 60 ? '#74b816' : s >= 40 ? '#e8a317' : s >= 20 ? '#d9480f' : '#a61e1e';
    const draw = () => {
      const wins = planWindows(rows, act, tz), picks = [];
      wins.slice().sort((a, b) => b.score - a.score || a.ms - b.ms).forEach(w => { if (picks.length < 3 && w.score >= 30 && picks.every(p => w.end + 3 * 3600e3 <= p.ms || w.ms >= p.end + 3 * 3600e3)) picks.push(w); });
      const by = {}; wins.forEach(w => { const k = new Date(w.ms).toLocaleDateString('en-CA', {timeZone: tz}); (by[k] = by[k] || {})[+new Date(w.ms).toLocaleString('en-US', {timeZone: tz, hour: 'numeric', hour12: false}) % 24] = w; });
      const dkeys = Object.keys(by).sort().slice(0, 7), heads = planHeadsUp(rows, days, tz);
      const lbl = s => s >= 80 ? 'Great' : s >= 60 ? 'Good' : s >= 40 ? 'Fair' : 'Poor';
      box.innerHTML = `<div class="simbar" style="margin-bottom:12px">${Object.entries(ACTS).map(([k, a]) => `<button class="btn${k === act ? ' on' : ''}" data-act="${k}">${a.icon} ${a.name}</button>`).join('')}</div>
        ${picks.length ? `<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px">${picks.map((p, i) => `<div class="stat" style="${i ? '' : 'border-color:#51cf66'}">
            <div class="muted" style="font-size:12px">${i ? (p.score >= 60 ? 'Also good' : 'Next best') : 'Best time this week'}</div>
            <div style="font-size:${i ? 17 : 20}px;font-weight:700;margin:3px 0">${ACTS[act].icon} ${T(p.ms)}–${Th(p.end)}</div>
            <div style="font-size:14px">${planWhy(p, act)}</div>
            <div style="font-size:12px;margin-top:4px;color:${col(p.score)}"><b style="color:${p.score >= 60 ? '#51cf66' : p.score >= 40 ? '#ffd43b' : '#ff6b6b'}">${lbl(p.score)}</b> · ${p.score}/100</div></div>`).join('')}</div>`
          : `<div class="stat">No good window for ${ACTS[act].name.toLowerCase()} in the next week, according to the forecast.</div>`}
        <h2 style="margin-top:18px">The week at a glance</h2>
        <div style="overflow-x:auto"><table style="border-collapse:separate;border-spacing:2px;width:auto;font-size:11px"><tr><th></th>${Array.from({length: 24}, (_, h) => `<th style="text-align:center;padding:2px;font-weight:400">${h % 3 ? '' : h === 0 ? '12a' : h === 12 ? '12p' : h > 12 ? h - 12 + 'p' : h + 'a'}</th>`).join('')}</tr>
          ${dkeys.map(k => `<tr><td style="padding:2px 6px 2px 0;white-space:nowrap">${new Date(k + 'T12:00:00Z').toLocaleDateString('en-US', {weekday: 'short', timeZone: 'UTC'})}</td>${Array.from({length: 24}, (_, h) => { const w = by[k][h];
            return `<td title="${w ? `${T(w.ms)}: ${lbl(w.score)} (${w.score}) · ${planWhy(w, act).replace(/"/g, '')}` : ''}" style="width:18px;height:16px;padding:0;border:none;border-radius:3px;background:${col(w ? w.score : null)}"></td>`; }).join('')}</tr>`).join('')}</table></div>
        <div class="muted" style="font-size:12px;margin-top:4px">Each square is a ${ACTS[act].hrs === 1 ? 'one-hour' : ACTS[act].hrs + '-hour'} window starting at that hour: dark green = great, light green = good, amber = fair, red = poor, dark = outside sensible hours. Hover or tap for details.</div>
        <h2 style="margin-top:18px">Heads-up</h2>
        ${heads.length ? heads.map(([i, t]) => `<div style="margin-bottom:5px">${i} ${esc(t)}</div>`).join('') : '<div class="muted">No commute hazards, frost or dangerous heat in the forecast this week.</div>'}`;
      box.querySelectorAll('[data-act]').forEach(b => b.onclick = () => { act = b.dataset.act; LS('tw_activity', act); draw(); });
    };
    draw();
  }

  // ---------- School-morning impact ----------
  // What the weather will be like at bus time (6-8 AM) on each school day: snow overnight and on the roads,
  // snow falling during bus routes, ice, black ice after rain, fog, heavy rain and wind chill.
  // It rates conditions only; it doesn't guess what a district will decide.
  const dateRange = (a, b) => { const out = []; for (let t = new Date(a + 'T12:00:00Z'); t <= new Date(b + 'T12:00:00Z'); t.setUTCDate(t.getUTCDate() + 1)) out.push(t.toISOString().slice(0, 10)); return out; };
  // 2026-27 calendars (from the districts' published calendars; check them for changes)
  const DISTRICTS = [
    {name: 'Olathe Public Schools (USD 233)', short: 'Olathe', year: ['2026-08-14', '2027-05-21'], url: 'https://www.olatheschools.org/Page/2',
      off: new Set([...dateRange('2026-11-23', '2026-11-27'), ...dateRange('2026-12-21', '2027-01-01'), '2027-01-04', '2027-01-05', '2027-01-18', '2027-02-05', ...dateRange('2027-03-15', '2027-03-19')]),
      notes: {'2026-12-18': 'half day (morning) for K–12'}},
    {name: 'Gardner Edgerton (USD 231)', short: 'Gardner', year: ['2026-08-13', '2027-05-21'], url: 'https://www.usd231.com',
      off: new Set([...dateRange('2026-11-25', '2026-11-27'), ...dateRange('2026-12-21', '2027-01-01'), '2027-01-04', ...dateRange('2027-03-15', '2027-03-19')]),
      notes: {'2026-12-18': 'no school for grades PK–4'}}
  ];
  const isWeekend = k => [0, 6].includes(new Date(k + 'T12:00:00Z').getUTCDay());
  const schoolDay = (dist, k) => !isWeekend(k) && (!dist || (k >= dist.year[0] && k <= dist.year[1] && !dist.off.has(k)));
  const nextSchoolDay = (dist, from) => { let t = new Date(from + 'T12:00:00Z'); for (let i = 0; i < 300; i++) { t.setUTCDate(t.getUTCDate() + 1); const k = t.toISOString().slice(0, 10); if (schoolDay(dist, k)) return k; } return null; };
  const IMPACT = [['Minimal', '#868e96'], ['Low', '#51cf66'], ['Moderate', '#ffd43b'], ['High', '#ff922b'], ['Extreme', '#ff6b6b']];
  const COMMUTE = {
    school: {h0: 6, h1: 8, when: 'at bus time', where: 'at the bus stop', span: '6–8 AM', label: 'bus time'},
    work: {h0: 6, h1: 9, when: 'during the drive', where: 'while you scrape the car', span: '6–9 AM', label: 'the morning drive'}};
  const HOLIDAYS = {'2026-12-24': 'Christmas Eve', '2026-12-25': 'Christmas', '2026-12-31': "New Year's Eve", '2027-01-01': "New Year's Day", '2027-01-18': 'MLK Day',
    '2027-02-15': "Presidents' Day", '2027-05-31': 'Memorial Day', '2027-07-05': 'Independence Day (observed)', '2027-09-06': 'Labor Day', '2026-11-26': 'Thanksgiving', '2026-11-27': 'day after Thanksgiving'};
  function schoolImpact(H, nwsHourly, tz, W = COMMUTE.school) {
    const nws = {}; (nwsHourly || []).forEach(q => { nws[new Date(q.time).toISOString().slice(0, 13)] = q; });
    const loc = ms => { const s = new Date(ms).toLocaleString('en-CA', {timeZone: tz, hour12: false}); return {d: s.slice(0, 10), h: +s.slice(12, 14) % 24}; };
    const rows = H.map(r => { const q = loc(r.ms), n = nws[new Date(r.ms).toISOString().slice(0, 13)] || {};
      const snowM = r.sn ?? 0, snowN = n.snow_in, snow = snowN != null ? (snowM + snowN) / 2 : snowM;
      const iceN = n.ice_in, iceM = (r.p ?? 0) >= 0.01 && r.t <= 32 && snowM < (r.p ?? 0) * 3 ? (r.p ?? 0) * 0.7 : 0;
      return {...r, ...q, snow, ice: iceN != null ? Math.max(iceN, iceM * 0.5) : iceM, short: n.short || '', rh: rhOf(r.t, r.td)}; });
    const prevDay = k => { const t = new Date(k + 'T12:00:00Z'); t.setUTCDate(t.getUTCDate() - 1); return t.toISOString().slice(0, 10); };
    const out = [];
    [...new Set(rows.map(r => r.d))].forEach(k => {
      const pk = prevDay(k), bus = rows.filter(r => r.d === k && r.h >= W.h0 && r.h <= W.h1);
      if (bus.length < 2 || bus[bus.length - 1].ms < Date.now()) return;
      const night = rows.filter(r => (r.d === pk && r.h >= 18) || (r.d === k && r.h < W.h0 + 2)), before = rows.filter(r => r.d === pk && r.h >= 6 && r.h < 18);
      const sum = (a, f) => a.reduce((s, r) => s + (f(r) || 0), 0);
      const snowNight = sum(night, r => r.snow), snowBefore = sum(before, r => r.snow), coldNight = night.length && Math.max(...night.map(r => r.t)) <= 32;
      const road = snowNight + snowBefore * (coldNight ? 0.4 : 0.15), busRate = Math.max(...bus.map(r => r.snow)), ice = sum(night.concat(bus), r => r.ice);
      const rainBefore = sum(rows.filter(r => (r.d === pk && r.h >= 12) || (r.d === k && r.h < 6)), r => r.snow < (r.p ?? 0) * 2 ? r.p : 0);
      const busT = Math.min(...bus.map(r => r.t)), wc = Math.min(...bus.map(r => feelsLike(r.t, r.wind, r.rh) ?? r.t));
      const fog = bus.some(r => /fog/i.test(r.short)), rainBus = Math.max(...bus.map(r => r.snow < (r.p ?? 0) * 2 ? (r.p ?? 0) : 0));
      const parts = [];   // [level, reason]
      const left = road - snowNight;
      if (road >= 0.1) parts.push([road >= 6 ? 4 : road >= 3 ? 3 : road >= 1 ? 2 : 1,
        snowNight >= 0.1 && left >= 0.3 ? `${snowNight.toFixed(1)}" of new snow overnight, on top of snow left from the day before`
        : snowNight >= 0.1 ? `${snowNight < 1 ? 'a dusting to ' + snowNight.toFixed(1) + '"' : snowNight.toFixed(1) + '"'} of snow overnight`
        : `snow from the day before may still be on untreated roads`]);
      if (busRate >= 0.25) parts.push([busRate >= 1 ? 4 : busRate >= 0.5 ? 3 : 2, `still snowing ${busRate >= 0.5 ? 'hard' : 'steadily'} ${W.when} (about ${busRate.toFixed(1)}" an hour)`]);
      else if (busRate >= 0.05) parts.push([1, `light snow falling ${W.when}`]);
      if (ice >= 0.01) parts.push([ice >= 0.15 ? 4 : ice >= 0.05 ? 3 : 2, `freezing rain: about ${ice.toFixed(2)}" of ice`]);
      if (rainBefore >= 0.05 && busT <= 31 && ice < 0.01) parts.push([2, `rain earlier, then ${Math.round(busT)}°F by morning: watch for black ice`]);
      if (wc <= 10) parts.push([wc <= -25 ? 4 : wc <= -15 ? 3 : wc <= -5 ? 2 : 1, `wind chill ${Math.round(wc)}°F ${W.where}`]);
      if (fog) parts.push([2, 'dense fog could cut visibility']);
      if (rainBus >= 0.25) parts.push([rainBus >= 0.4 ? 2 : 1, `heavy rain ${W.when} (${rainBus.toFixed(2)}" an hour)`]);
      let lvl = parts.length ? Math.max(...parts.map(p => p[0])) : 0;
      if (parts.filter(p => p[0] >= 2).length >= 2 && lvl < 4) lvl++;
      const per = TW_MODELS.map(m => [m, night.reduce((s, r) => s + ((r.msn || {})[m] || 0), 0)]).filter(x => night.some(r => r.msn && r.msn[x[0]] != null));
      const lo = per.length ? Math.min(...per.map(x => x[1])) : null, hi = per.length ? Math.max(...per.map(x => x[1])) : null;
      out.push({key: k, lvl, reasons: parts.sort((a, b) => b[0] - a[0]).map(p => p[1]), spread: hi != null && hi - lo >= 1 ? [lo, hi] : null, busT: Math.round(busT), wc: Math.round(wc)});
    });
    return out;
  }
  function renderSchool(box, H, opt) {
    if (!box) return;
    let mode = LS('tw_commute'); if (!COMMUTE[mode]) mode = 'school';
    const draw = () => { box.innerHTML = `<div class="simbar" style="margin-bottom:10px"><button class="btn${mode === 'school' ? ' on' : ''}" data-cm="school">🏫 School</button>
        <button class="btn${mode === 'work' ? ' on' : ''}" data-cm="work">💼 Work</button></div><div data-cmbody></div>`;
      const body = box.querySelector('[data-cmbody]');
      if (mode === 'school') renderSchoolBody(body, H, opt); else renderWorkBody(body, H, opt);
      box.querySelectorAll('[data-cm]').forEach(b => b.onclick = () => { mode = b.dataset.cm; LS('tw_commute', mode); draw(); }); };
    draw();
  }
  function renderWorkBody(box, H, opt) {
    const all = schoolImpact(H, opt.nwsHourly, opt.tz, COMMUTE.work).filter(x => !isWeekend(x.key)).slice(0, 5);
    const dl = k => new Date(k + 'T12:00:00Z').toLocaleDateString('en-US', {weekday: 'long', month: 'short', day: 'numeric', timeZone: 'UTC'});
    const worst = all.reduce((a, x) => x.lvl > (a ? a.lvl : -1) ? x : a, null);
    box.innerHTML = `<div class="muted" style="margin-bottom:10px">How rough the drive to work will be (6–9 AM) each weekday${opt.districts ? ' around Olathe and Gardner' : ''}: snow, ice, fog, heavy rain and cold.</div>
      ${worst && worst.lvl >= 2 ? `<div style="font-size:16px;margin-bottom:10px"><b style="color:${IMPACT[worst.lvl][1]}">${IMPACT[worst.lvl][0]} impact ${dl(worst.key).split(',')[0]}</b>: ${esc(worst.reasons.slice(0, 2).join(', '))}. Allow extra time.</div>` : ''}
      ${all.length ? `<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:10px">${all.map(x => { const [nm, col] = IMPACT[x.lvl];
        return `<div class="stat" style="border-left:4px solid ${col}"><div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;align-items:baseline">
            <b style="font-size:16px">${dl(x.key)}${HOLIDAYS[x.key] ? ` <span class="tag">${esc(HOLIDAYS[x.key])}: holiday for many</span>` : ''}</b><span style="font-weight:700;color:${col}">${nm} impact</span></div>
          <div style="margin-top:6px;font-size:14px;line-height:1.5">${x.reasons.length ? x.reasons.map(r => `• ${esc(r[0].toUpperCase() + r.slice(1))}`).join('<br>') : `• Smooth drive: about ${x.busT}°F${x.wc < x.busT - 3 ? ` (wind chill ${x.wc}°F)` : ''}, no snow or ice.`}
          ${x.spread ? `<br><span class="muted">• The models disagree on overnight snow: ${x.spread[0].toFixed(1)}" to ${x.spread[1].toFixed(1)}".</span>` : ''}</div></div>`; }).join('')}</div>`
        : '<div class="stat">No weekday mornings in the forecast window.</div>'}
      <div class="muted" style="font-size:12px;margin-top:8px">Levels: Minimal = no weather trouble, Low = minor (cold or a dusting), Moderate = slick spots, fog or heavy rain, High = snow-covered or icy roads, Extreme = heavy snow, significant ice or dangerous cold.</div>`;
  }
  function renderSchoolBody(box, H, opt) {
    const all = schoolImpact(H, opt.nwsHourly, opt.tz, COMMUTE.school), dists = opt.districts || null, today = new Date().toLocaleDateString('en-CA', {timeZone: opt.tz});
    const dl = k => new Date(k + 'T12:00:00Z').toLocaleDateString('en-US', {weekday: 'long', month: 'short', day: 'numeric', timeZone: 'UTC'});
    const shown = all.filter(x => dists ? dists.some(d => schoolDay(d, x.key)) : !isWeekend(x.key)).slice(0, 5);
    const cards = shown.map(x => { const [nm, col] = IMPACT[x.lvl], wd = dl(x.key).split(',')[0];
      const who = dists ? dists.map(d => schoolDay(d, x.key) ? `${d.short}: school day${d.notes[x.key] ? ` (${d.notes[x.key]})` : ''}` : `${d.short}: no school`).join(' · ') : '';
      return `<div class="stat" style="border-left:4px solid ${col}">
        <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;align-items:baseline"><b style="font-size:16px">${dl(x.key)}</b>
          <span style="font-weight:700;color:${col}">${nm} impact</span></div>
        <div style="margin-top:6px;font-size:14px;line-height:1.5">${x.reasons.length ? x.reasons.map(r => `• ${esc(r[0].toUpperCase() + r.slice(1))}`).join('<br>') : `• Bus-time weather looks fine: about ${x.busT}°F${x.wc < x.busT - 3 ? ` (wind chill ${x.wc}°F)` : ''}, no snow or ice.`}
          ${x.spread ? `<br><span class="muted">• The models disagree on overnight snow: ${x.spread[0].toFixed(1)}" to ${x.spread[1].toFixed(1)}".</span>` : ''}</div>
        ${who ? `<div class="muted" style="font-size:12px;margin-top:6px">${esc(who)}</div>` : ''}</div>`; }).join('');
    let breakNote = '';
    if (dists) { const md = k => new Date(k + 'T12:00:00Z').toLocaleDateString('en-US', {month: 'short', day: 'numeric', timeZone: 'UTC'});
      const notes = dists.map(d => { if (today < d.year[0] || today > d.year[1]) return `${d.short}: school's out until ${md(d.year[0])}.`;
        // the next break of 4+ days starting within the next 10 days
        for (let i = 0, t = new Date(today + 'T12:00:00Z'); i < 10; i++) { t.setUTCDate(t.getUTCDate() + 1); const k = t.toISOString().slice(0, 10);
          if (isWeekend(k) || schoolDay(d, k)) continue; const back = nextSchoolDay(d, k), gap = (new Date(back) - new Date(k)) / 864e5;
          if (gap >= 4) return `${d.short}: no school ${md(k)}–${md(new Date(new Date(back + 'T12:00:00Z') - 864e5).toISOString().slice(0, 10))}, back ${dl(back)}.`; }
        return ''; }).filter(Boolean);
      if (notes.length) breakNote = `<div class="stat muted" style="margin-top:10px">🗓️ ${notes.map(esc).join(' ')}</div>`; }
    const worst = shown.reduce((a, x) => x.lvl > (a ? a.lvl : -1) ? x : a, null);
    box.innerHTML = `<div class="muted" style="margin-bottom:10px">How rough the weather will be at bus time (6–8 AM) on each school day${dists ? ' for Olathe and Gardner Edgerton' : ''}: snow, ice, fog and cold.
        This rates conditions only. Whether school opens is always the district's call.</div>
      ${worst && worst.lvl >= 2 ? `<div style="font-size:16px;margin-bottom:10px"><b style="color:${IMPACT[worst.lvl][1]}">${IMPACT[worst.lvl][0]} impact ${dl(worst.key).split(',')[0]}</b>: ${esc(worst.reasons.slice(0, 2).join(', '))}.</div>` : ''}
      ${shown.length ? `<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:10px">${cards}</div>`
        : `<div class="stat">No school days in the forecast window${dists ? '' : ' (weekdays)'}.</div>`}
      ${breakNote}
      <div class="muted" style="font-size:12px;margin-top:8px">${dists ? `School days follow the 2026–27 calendars from <a href="${DISTRICTS[0].url}" target="_blank" rel="noopener" style="color:#74c0fc">Olathe</a> and <a href="${DISTRICTS[1].url}" target="_blank" rel="noopener" style="color:#74c0fc">Gardner Edgerton</a>; check them for changes.` : `We don't know this area's school calendar, so all weekdays are shown.`}
        Levels: Minimal = no weather trouble, Low = minor (cold or a dusting), Moderate = slick spots or fog, High = snow-covered or icy roads, Extreme = heavy snow, significant ice or dangerous cold.</div>`;
  }

  // ---------- Air quality, UV and pollen ----------
  // AQI: Open-Meteo air-quality API (CAMS model, US AQI). UV: Open-Meteo weather forecast (clouds included).
  // Pollen: no free US pollen forecast exists, so the Olathe page shows a labelled seasonal estimate for the KC area.
  const AQI_CAT = [[50, 'Good', '#00e400', 'Air quality is fine for everyone.'], [100, 'Moderate', '#ffd43b', 'Unusually sensitive people may want to take it easier outdoors.'],
    [150, 'Unhealthy for sensitive groups', '#ff7e00', 'People with asthma, heart or lung conditions, kids and older adults should limit long outdoor exertion.'],
    [200, 'Unhealthy', '#ff3b3b', 'Everyone should cut back on long or heavy outdoor exertion.'], [300, 'Very unhealthy', '#b04fd1', 'Avoid long outdoor exertion; sensitive groups should stay indoors.'],
    [9999, 'Hazardous', '#a0244a', 'Stay indoors and keep activity low.']];
  const aqiCat = v => AQI_CAT.find(c => v <= c[0]) || AQI_CAT[AQI_CAT.length - 1];
  const UV_CAT = [[2, 'Low', '#51cf66'], [5, 'Moderate', '#ffd43b'], [7, 'High', '#ff922b'], [10, 'Very high', '#ff6b6b'], [99, 'Extreme', '#b04fd1']];
  const uvCat = v => UV_CAT.find(c => v <= c[0] + 0.49) || UV_CAT[UV_CAT.length - 1];
  const POLL = {aqi_ozone: 'ozone', aqi_pm2_5: 'fine particles (PM2.5)', aqi_pm10: 'coarse particles (PM10)', aqi_nitrogen_dioxide: 'nitrogen dioxide'};
  // typical Kansas City pollen seasons by day of year: [start, peak start, peak end, end]
  const KC_POLLEN = [['🌳 Trees', [35, 70, 115, 150]], ['🌾 Grass', [120, 145, 185, 260]], ['🌼 Ragweed', [220, 245, 265, 300]]];
  const LV = [['None', '#495057'], ['Low', '#51cf66'], ['Moderate', '#ffd43b'], ['High', '#ff922b'], ['Very high', '#ff6b6b']];
  async function airData(lat, lon) {
    const ck = `tw_air_${(+lat).toFixed(2)},${(+lon).toFixed(2)}`, c = LS(ck);
    if (c && Date.now() - c.t < 30 * 60e3) return c.d;
    const [aq, wx] = await Promise.all([
      tfetch(`https://air-quality-api.open-meteo.com/v1/air-quality?latitude=${lat}&longitude=${lon}&hourly=us_aqi,us_aqi_pm2_5,us_aqi_pm10,us_aqi_ozone,us_aqi_nitrogen_dioxide&timezone=GMT&forecast_days=5`).then(r => r.ok ? r.json() : null).catch(() => null),
      tfetch(`https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}&hourly=uv_index,precipitation,wind_speed_10m,temperature_2m&daily=uv_index_max&wind_speed_unit=mph&precipitation_unit=inch&temperature_unit=fahrenheit&timezone=GMT&forecast_days=6`).then(r => r.ok ? r.json() : null).catch(() => null)]);
    if (!aq && !wx) throw new Error('the air-quality service did not answer');
    const d = {aq: aq && aq.hourly, wx: wx && wx.hourly}; LS(ck, {t: Date.now(), d}); return d;
  }
  async function airWidget(box, opt) {
    if (!box) return;
    box.innerHTML = '<div class="muted">Loading air quality and UV…</div>';
    let D; try { D = await airData(opt.lat, opt.lon); } catch (e) { box.innerHTML = `<div class="muted">Couldn't load air quality (${esc(e.message)}).</div>`; return; }
    const tz = opt.tz, dkey = ms => new Date(ms).toLocaleDateString('en-CA', {timeZone: tz}), hr = ms => +new Date(ms).toLocaleString('en-US', {timeZone: tz, hour: 'numeric', hour12: false}) % 24;
    const T = ms => new Date(ms).toLocaleTimeString('en-US', {timeZone: tz, hour: 'numeric'}), dl = k => new Date(k + 'T12:00:00Z').toLocaleDateString('en-US', {weekday: 'short', timeZone: 'UTC'});
    const now = Date.now(), today = dkey(now);
    // ----- AQI
    let aqHtml = '<div class="muted">Air-quality forecast unavailable right now.</div>', aqDays = [];
    if (D.aq && D.aq.time) {
      const pts = D.aq.time.map((t, i) => ({ms: Date.parse(t + 'Z'), v: D.aq.us_aqi[i], subs: Object.keys(POLL).map(k => [k, (D.aq['us_' + k] || [])[i]])})).filter(p => p.v != null);
      const cur = pts.filter(p => p.ms <= now).pop() || pts[0];
      const by = {}; pts.forEach(p => { const k = dkey(p.ms); if (!by[k] || p.v > by[k].v) by[k] = p; }); aqDays = Object.keys(by).filter(k => k >= today).sort().slice(0, 5).map(k => [k, by[k]]);
      if (cur) { const c = aqiCat(cur.v), main = cur.subs.filter(s => s[1] != null).sort((a, b) => b[1] - a[1])[0];
        aqHtml = `<div style="display:flex;gap:14px;align-items:center"><div style="width:76px;height:76px;border-radius:50%;border:6px solid ${c[2]};display:flex;align-items:center;justify-content:center;font-size:26px;font-weight:700">${Math.round(cur.v)}</div>
          <div><div style="font-size:18px;font-weight:700;color:${c[2]}">${c[1]}</div><div style="font-size:14px">${c[3]}</div>
          ${main && cur.v > 50 ? `<div class="muted" style="font-size:12px;margin-top:2px">Main pollutant: ${POLL[main[0]]}</div>` : ''}</div></div>
          <div style="display:flex;gap:6px;margin-top:12px;flex-wrap:wrap">${aqDays.map(([k, p]) => { const cc = aqiCat(p.v); return `<div class="stat" style="padding:6px 10px;text-align:center;min-width:64px"><div class="muted" style="font-size:12px">${k === today ? 'Today' : dl(k)}</div><div style="font-weight:700;color:${cc[2]}">${Math.round(p.v)}</div></div>`; }).join('')}</div>
          <div class="muted" style="font-size:12px;margin-top:6px">Daily worst AQI from a computer model (~45 km detail). Official readings: <a href="https://www.airnow.gov/?city=${encodeURIComponent(opt.name)}" target="_blank" rel="noopener" style="color:#74c0fc">AirNow</a>.</div>`; } }
    // ----- UV
    let uvHtml = '<div class="muted">UV forecast unavailable right now.</div>';
    if (D.wx && D.wx.time) {
      const pts = D.wx.time.map((t, i) => ({ms: Date.parse(t + 'Z'), uv: D.wx.uv_index[i], p: (D.wx.precipitation || [])[i] || 0, w: (D.wx.wind_speed_10m || [])[i], t: (D.wx.temperature_2m || [])[i]})).filter(p => p.uv != null);
      const days = {}; pts.forEach(p => { (days[dkey(p.ms)] = days[dkey(p.ms)] || []).push(p); });
      const dk = Object.keys(days).filter(k => k >= today).sort().slice(0, 5);
      // once today's sun is basically done, look ahead to tomorrow
      const rest = (days[today] || []).filter(p => p.ms >= now - 3600e3), useTom = !rest.some(p => p.uv >= 1) && dk.length > 1;
      const dayK = useTom ? dk[1] : today, td = days[dayK] || [], when = useTom ? 'tomorrow' : 'today';
      const peak = td.length ? td.reduce((a, p) => p.uv > a.uv ? p : a, td[0]) : null, sun = td.filter(p => p.uv >= 3);
      if (peak) { const c = uvCat(peak.uv);
        uvHtml = `<div style="display:flex;gap:14px;align-items:center"><div style="width:76px;height:76px;border-radius:50%;border:6px solid ${c[2]};display:flex;align-items:center;justify-content:center;font-size:26px;font-weight:700">${Math.round(peak.uv)}</div>
          <div><div style="font-size:18px;font-weight:700;color:${c[2]}">${c[1]} UV ${when}</div>
          <div style="font-size:14px">${peak.uv < 2.5 ? `No sun protection needed ${when}.` : `Peaks around ${T(peak.ms)}. ${sun.length ? `Sunscreen and shade from about ${T(sun[0].ms)} to ${T(sun[sun.length - 1].ms + 3600e3)}.` : ''}`}
          ${peak.uv >= 8 ? ' Unprotected skin can burn in 15 minutes or less.' : peak.uv >= 6 ? ' Unprotected skin can burn in about 20–30 minutes.' : ''}</div></div></div>
          <div style="display:flex;gap:6px;margin-top:12px;flex-wrap:wrap">${dk.map(k => { const m = Math.max(...days[k].map(p => p.uv)), cc = uvCat(m); return `<div class="stat" style="padding:6px 10px;text-align:center;min-width:64px"><div class="muted" style="font-size:12px">${k === today ? 'Today' : dl(k)}</div><div style="font-weight:700;color:${cc[2]}">${Math.round(m)}</div></div>`; }).join('')}</div>
          <div class="muted" style="font-size:12px;margin-top:6px">Daily peak UV index, with clouds taken into account.</div>`; }
      // ----- pollen (Olathe page only): typical KC seasons, nudged by each day's weather
      if (opt.kcPollen) {
        const doy = k => Math.floor((new Date(k + 'T12:00:00Z') - new Date(k.slice(0, 4) + '-01-01T00:00:00Z')) / 864e5) + 1;
        const base = (d, s) => d < s[0] || d > s[3] ? 0 : d < s[1] ? 1 + 2 * (d - s[0]) / (s[1] - s[0]) : d <= s[2] ? 3 : 3 - 2 * (d - s[2]) / (s[3] - s[2]);
        const rows = dk.map(k => { const ps = days[k], rain = ps.reduce((a, p) => a + p.p, 0), wind = Math.max(...ps.map(p => p.w ?? 0)), tmax = Math.max(...ps.map(p => p.t ?? 50)), tmin = Math.min(...ps.map(p => p.t ?? 50));
          const adj = (rain >= 0.25 ? -1.2 : rain >= 0.05 ? -0.6 : 0) + (rain < 0.02 && wind >= 15 ? 0.6 : 0) + (tmax >= 70 && rain < 0.02 ? 0.3 : 0) - (tmax < 45 ? 1 : 0);
          return [k, KC_POLLEN.map(([n, s]) => { let b = base(doy(k), s); if (n.includes('Ragweed') && tmin <= 28 && doy(k) > 270) b = 0; return b > 0 ? Math.max(0, Math.min(4, Math.round(b + adj))) : 0; })]; });
        const inSeason = rows.some(r => r[1].some(v => v > 0));
        uvHtml += `<h2 style="margin-top:18px">Pollen (estimate)</h2>
          ${inSeason ? `<div style="overflow-x:auto"><table style="width:auto"><tr><th></th>${rows.map(r => `<th style="text-align:center">${r[0] === today ? 'Today' : dl(r[0])}</th>`).join('')}</tr>
            ${KC_POLLEN.map(([n], j) => `<tr><td>${n}</td>${rows.map(r => `<td style="text-align:center;color:${LV[r[1][j]][1]};font-weight:700">${LV[r[1][j]][0]}</td>`).join('')}</tr>`).join('')}</table></div>`
            : '<div class="stat">🌨️ Pollen season is over for now around Kansas City. Trees usually start up again in February.</div>'}
          <div class="muted" style="font-size:12px;margin-top:6px">There's no free pollen forecast for the US, so this is an estimate from Kansas City's typical tree, grass and ragweed seasons, nudged by each day's weather (rain washes pollen out; dry, windy, warm days spread more). Measured counts: <a href="https://www.aaaai.org/tools-for-the-public/allergy-pollen-count" target="_blank" rel="noopener" style="color:#74c0fc">National Allergy Bureau</a>.</div>`;
      } else uvHtml += `<div class="muted" style="font-size:12px;margin-top:14px">🌼 Pollen: there's no free pollen forecast covering the US, and typical seasons vary too much by region to guess here. Measured counts: <a href="https://www.aaaai.org/tools-for-the-public/allergy-pollen-count" target="_blank" rel="noopener" style="color:#74c0fc">National Allergy Bureau</a>.</div>`;
    }
    box.innerHTML = `<div class="acgrid" style="display:grid;grid-template-columns:1fr 1fr;gap:22px"><div><h2>Air quality</h2>${aqHtml}</div><div><h2>UV index</h2>${uvHtml}</div></div>
      <div class="muted" style="font-size:12px;margin-top:10px">Data: <a href="https://open-meteo.com/" target="_blank" rel="noopener" style="color:#74c0fc">Open-Meteo</a> (air quality from Copernicus CAMS).</div>`;
  }
  (() => { const box = document.getElementById('aqKC'); if (!box) return;
    const go = () => airWidget(box, {lat: 38.8814, lon: -94.8191, tz: 'America/Chicago', name: 'Olathe, KS', kcPollen: true});
    if ('IntersectionObserver' in window) { const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { io.disconnect(); go(); } }, {rootMargin: '600px'}); io.observe(box); } else go(); })();

  // ---------- location bar ----------
  const kcSections = () => [...document.querySelectorAll('main > section')].filter(s => !['locBar', 'userArea'].includes(s.id));
  let showGen = 0;
  const lbCity = (p, d, acc) => { try { if (acc) renderLeaderboard($('uLb'), cityLbDays(acc, d.tz), {place: p.name, station: d.now.station, weekOnly: true,
      note: 'Rebuilt from the last week of archived model forecasts.'}); else { const b = $('uLb'); if (b) b.innerHTML = '<div class="muted">The leaderboard needs the accuracy check above.</div>'; } }
    catch (e) { const b = $('uLb'); if (b) b.innerHTML = `<div class="muted">Couldn't build the leaderboard (${esc(e.message)}).</div>`; } };
  const twCity = (p, d, acc) => { lbCity(p, d, acc); try { renderTimberwolf($('uTw'), {name: p.name, station: d.now ? d.now.station : null, tz: d.tz, models: d.models, acc, nws: d.periods, chartId: 'twChartU', confBox: $('uCf'), planBox: $('uPl'), nwsHourly: d.hourly, lat: +p.lat, lon: +p.lon, schoolBox: $('uSc')}); }
    catch (e) { const b = $('uTw'); if (b) b.innerHTML = `<div class="muted">Couldn't build the Timberwolf forecast (${esc(e.message)}).</div>`; } };
  const retryLink = (box, msg, fn) => { const b = $(box); if (!b) return;
    b.innerHTML = `<div class="muted">${msg} <a href="#" style="color:#74c0fc">Try again</a></div>`; b.querySelector('a').onclick = e => { e.preventDefault(); fn(); }; };
  function runAccuracy(p, d, force, gen) {
    const b = $('uAcc'); if (b) b.innerHTML = `<div class="muted">Checking the last 7 days of forecasts against ${d.now.station}…</div>`;
    const slow = setTimeout(() => { const x = $('uAcc'); if (gen === showGen && x && !x.querySelector('table'))
      x.innerHTML = `<div class="muted">Still working: the weather service is slow right now. This usually finishes within a minute.</div>`; }, 12000);
    loadAccuracy(p, d.now.station, force).then(a => { if (gen !== showGen) return; renderAccuracy(p, a, d.tz); twCity(p, d, a); })
      .catch(e => { if (gen === showGen) { retryLink('uAcc', `Couldn't load the accuracy check (${e.message}).`, () => runAccuracy(p, d, true, gen)); twCity(p, d, null); } })
      .finally(() => clearTimeout(slow));
  }
  function runSoundings(p, d, force, gen) {
    loadSoundings(p, force).then(x => { if (gen === showGen) renderSoundings(p, x, d.tz); })
      .catch(e => { if (gen === showGen) retryLink('uSnd', `Couldn't load soundings (${e.message}).`, () => { const b = $('uSnd'); if (b) b.innerHTML = '<div class="muted">Loading…</div>'; runSoundings(p, d, true, gen); }); });
  }
  async function show(p, force) {
    const gen = ++showGen, area = $('userArea');
    if (window.twLoading) window.twLoading.show(`Loading ${p.name}…`);
    const done = () => { if (window.twLoading) window.twLoading.hide(); };
    area.style.display = 'block'; kcSections().forEach(s => s.style.display = 'none');
    area.innerHTML = `<section class="card c12"><h2>${p.name}</h2><div class="muted">Loading forecast, airport report and models…</div></section>`;
    try { const d = await loadPlace(p, force); done(); if (gen !== showGen) return; render(p, d);
      const wx = d.now && /rain|snow|drizzle|sleet|ice pellets|thunder|showers/i.test(d.now.text || '') && Date.now() - Date.parse(d.now.time) < 90 * 60e3 ? {[p.name]: d.now.text} : {};
      airWidget($('uAq'), {lat: +p.lat, lon: +p.lon, tz: d.tz, name: p.name});
      pushCard($('uPu'), {name: String(p.name).split(',')[0], key: pushKey(p)});
      briefWidget($('uBr'), {id: 'u' + p.id.replace(/[^0-9a-z]/gi, '_'), tz: d.tz, name: p.name, places: [p.name], now: d.now, hourly: d.hourly, periods: d.periods,
        alerts: (d.alerts || []).map(a => ({title: a.event, until: a.ends})), climo: {id: 'uCl', lat: +p.lat, lon: +p.lon, tz: d.tz},
        spcPts: [{name: p.name, lat: +p.lat, lon: +p.lon}]}).catch(() => { });
      wearLazy($('uWr'), {id: 'u' + p.id.replace(/[^0-9a-z]/gi, '_'), tz: d.tz, name: p.name, lat: +p.lat, lon: +p.lon, hourly: d.hourly});
      skyLazy($('uSk'), {id: 'u' + p.id.replace(/[^0-9a-z]/gi, '_'), tz: d.tz, name: p.name, lat: +p.lat, lon: +p.lon, hourly: d.hourly});
      gardenLazy($('uGd'), {id: 'u' + p.id.replace(/[^0-9a-z]/gi, '_'), tz: d.tz, name: p.name, lat: +p.lat, lon: +p.lon, periods: d.periods, climo: {id: 'uCl', lat: +p.lat, lon: +p.lon, tz: d.tz}});
      rainLazy($('uRn'), {id: 'u' + p.id.replace(/[^0-9a-z]/gi, '_'), tz: d.tz, name: p.name, lat: +p.lat, lon: +p.lon, hourly: d.hourly});
      historyLazy($('uSh'), {id: 'u' + p.id.replace(/[^0-9a-z]/gi, '_'), name: p.name, points: [{name: p.name, lat: +p.lat, lon: +p.lon}]});
      outlookWidget($('uOl'), {id: 'u' + p.id.replace(/[^0-9a-z]/gi, '_'), tz: d.tz, name: p.name, points: [{name: p.name, lat: +p.lat, lon: +p.lon}]});
      if ($('uShare')) $('uShare').onclick = () => shareCard({place: p.name, periods: d.periods, tz: d.tz});
      climoLazy($('uCl'), {id: 'uCl', lat: +p.lat, lon: +p.lon, tz: d.tz, name: p.name, periods: d.periods});
      seasonLazy($('uSn'), {id: 'uSn', lat: +p.lat, lon: +p.lon, tz: d.tz, name: p.name, periods: d.periods});
      stormWatch($('uSt'), {id: 'u' + p.id.replace(/[^0-9a-z]/gi, '_'), tz: d.tz, name: p.name, points: [{name: p.name, lat: +p.lat, lon: +p.lon}]});
      radarWidget($('uRd'), {id: 'rdU', lat: +p.lat, lon: +p.lon, tz: d.tz, zoom: 8, nowWx: wx, points: [{name: p.name, lat: +p.lat, lon: +p.lon}]})
        .catch(e => { const b = $('uRd'); if (b) b.innerHTML = `<div class="muted">Couldn't load the radar (${esc(e.message)}).</div>`; });
      if (d.now) runAccuracy(p, d, force, gen); else twCity(p, d, null);
      runSoundings(p, d, force, gen); }
    catch (e) { done(); if (gen !== showGen) return; area.innerHTML = `<section class="card c12"><h2>${p.name}</h2><div class="muted">Couldn't load weather for this spot (${e.message}). The National Weather Service only covers the United States. <a href="#" id="uRetry" style="color:#74c0fc">Try again</a></div></section>`;
      $('uRetry').onclick = ev => { ev.preventDefault(); show(p, true); }; }
  }
  function chips() {
    $('locChips').innerHTML = `<button class="btn${active === 'kc' ? ' on' : ''}" data-id="kc">⭐ Olathe &amp; Gardner</button>` +
      places.map(p => `<span class="btn${active === p.id ? ' on' : ''}" data-id="${esc(p.id)}" style="display:inline-flex;gap:8px;align-items:center">${esc(p.name)}<span data-del="${esc(p.id)}" title="Remove" style="opacity:.6">✕</span></span>`).join('');
    $('locChips').querySelectorAll('[data-id]').forEach(b => b.onclick = ev => { if (ev.target.dataset.del) return; select(b.dataset.id); });
    $('locChips').querySelectorAll('[data-del]').forEach(x => x.onclick = () => { const id = x.dataset.del; places = places.filter(p => p.id !== id); savePlaces();
      try { Object.keys(localStorage).filter(k => k.endsWith('_' + id)).forEach(k => localStorage.removeItem(k)); } catch (e) { } if (active === id) select('kc'); else chips(); });
  }
  function select(id) {
    stopAllRadars(); if (radarMaps.rdU) radarMaps.rdU.destroy(); if (stormCtl) stormCtl.stop();
    Object.keys(radarMaps).filter(k => k.startsWith('olu') || k.startsWith('shu') || k.startsWith('rnu')).forEach(k => radarMaps[k].destroy());
    try { if (window.speechSynthesis) speechSynthesis.cancel(); } catch (e) { }
    active = id; LS('tw_active', id); chips();
    if (id === 'kc') { $('userArea').style.display = 'none'; kcSections().forEach(s => s.style.display = ''); stormKC(); window.dispatchEvent(new Event('resize')); return; }
    const p = places.find(q => q.id === id); if (p) show(p);
  }
  function addPlace(p) {
    if (!validPlace(p)) { $('locResults').innerHTML = '<span class="muted">That spot is outside the United States, which the National Weather Service doesn\'t cover.</span>'; return; }
    p = {name: cleanName(p.name), lat: +(+p.lat).toFixed(4), lon: +(+p.lon).toFixed(4), sub: cleanName(p.sub || '')};
    p.id = `${p.lat.toFixed(3)},${p.lon.toFixed(3)}`;
    if (!places.some(q => q.id === p.id)) {
      if (places.length >= MAX_PLACES) { $('locResults').innerHTML = `<span class="muted">You can save up to ${MAX_PLACES} places. Remove one (✕) to add another.</span>`; return; }
      places.push(p);
      if (!savePlaces()) { places.pop(); $('locResults').innerHTML = '<span class="muted">This browser isn\'t letting the site save anything (private browsing?), so the place can\'t be kept.</span>'; return; }
      keepStorage(); }
    $('locPanel').style.display = 'none'; $('locResults').innerHTML = ''; $('locQ').value = ''; select(p.id);
  }
  const searchLog = []; let searching = false;
  async function search() {
    const q = $('locQ').value.replace(/[^\p{L}\p{N} .,'’-]/gu, ' ').replace(/\s+/g, ' ').trim().slice(0, 60); if (!q || searching) return;
    const now = Date.now(); while (searchLog.length && now - searchLog[0] > 60e3) searchLog.shift();
    if (searchLog.length && now - searchLog[searchLog.length - 1] < 2000) return;
    if (searchLog.length >= 10) { $('locResults').innerHTML = '<span class="muted">That\'s a lot of searches. Give it a minute and try again.</span>'; return; }
    searchLog.push(now); searching = true; $('locGo').disabled = true;
    $('locResults').innerHTML = '<span class="muted">Searching…</span>';
    try {
      let res = [];
      if (/^\d{5}$/.test(q)) { const r = await tfetch(`https://api.zippopotam.us/us/${q}`); if (r.ok) { const j = await r.json();
        res = j.places.map(z => ({name: `${z['place name']}, ${z['state abbreviation']}`, lat: +z.latitude, lon: +z.longitude, sub: `ZIP ${q}`})); } }
      if (!res.length) { const r = await tfetch(`https://geocoding-api.open-meteo.com/v1/search?name=${encodeURIComponent(q)}&count=8&language=en&format=json&countryCode=US`);
        const j = await r.json(); res = (j.results || []).map(x => ({name: `${x.name}, ${x.admin1 || ''}`.replace(/, $/, ''), lat: x.latitude, lon: x.longitude, sub: x.admin2 ? `${x.admin2} County` : ''})); }
      res = res.filter(validPlace).slice(0, 8);
      $('locResults').innerHTML = res.length ? res.map((x, i) => `<button class="btn" data-i="${i}" style="margin:4px 6px 0 0">${esc(x.name)} <span class="muted" style="font-size:12px">${esc(x.sub)}</span></button>`).join('')
        : '<span class="muted">No US places found. Try "City, ST" or a 5-digit ZIP.</span>';
      $('locResults').querySelectorAll('[data-i]').forEach(b => b.onclick = () => addPlace({...res[b.dataset.i]}));
    } catch (e) { $('locResults').innerHTML = '<span class="muted">Search failed. Check your internet connection.</span>'; }
    finally { searching = false; setTimeout(() => { $('locGo').disabled = false; }, 2000); }
  }
  $('locAdd').onclick = () => { const pn = $('locPanel'); pn.style.display = pn.style.display === 'none' ? 'block' : 'none'; if (pn.style.display === 'block') $('locQ').focus(); };
  $('locGo').onclick = search; $('locQ').onkeydown = e => { if (e.key === 'Enter') search(); };
  let locating = false;
  $('locGeo').onclick = () => {
    if (locating) return;
    if (!navigator.geolocation) { $('locResults').innerHTML = '<span class="muted">This browser can\'t share its location.</span>'; return; }
    $('locResults').innerHTML = '<span class="muted">Finding you…</span>'; locating = true; setTimeout(() => locating = false, 15000);
    navigator.geolocation.getCurrentPosition(async pos => { locating = false;
      const lat = pos.coords.latitude, lon = pos.coords.longitude; let name = 'My location';
      try { const rl = (await nws(`https://api.weather.gov/points/${lat.toFixed(4)},${lon.toFixed(4)}`)).properties.relativeLocation.properties; name = `Near ${rl.city}, ${rl.state}`; } catch (e) { }
      addPlace({name, lat, lon});
    }, () => { locating = false; $('locResults').innerHTML = '<span class="muted">Location permission was denied (it also needs the https:// website, not a local file).</span>'; }, {timeout: 15000});
  };
  chips();
  if (active !== 'kc' && places.some(p => p.id === active)) select(active); else if (active !== 'kc') select('kc'); else stormKC();
  const firstDone = () => window.twLoading && window.twLoading.hide();
  if (document.readyState === 'complete') setTimeout(firstDone, 50); else window.addEventListener('load', () => setTimeout(firstDone, 50));
})();

// ---- skew-T picker
const pick = document.getElementById('pick');
STAMPS.slice().reverse().forEach(o => pick.add(new Option(o.label, o.stamp)));
const view = document.getElementById('view');
const show = () => document.getElementById('skewt').src = `charts/skewt_${view.value}${pick.value}.png?v=${Date.now()}`;
pick.onchange = show; view.onchange = show; if (STAMPS.length) show();
if (isF) document.getElementById('skewt').insertAdjacentHTML('afterend', '<div class="muted" style="font-size:12px;margin-top:4px">This chart image is drawn in °C (32°F = 0°C). The tables and charts below follow your °F setting.</div>');

// ---- pair balloon vs HRRR at Topeka
const byTime = {};
SUMMARY.forEach(r => { const k = r.valid_utc; byTime[k] = byTime[k] || {label: r.label};
  if (r.source === 'observed') byTime[k].obs = r;
  else if (r.source === 'HRRR' && r.point === 'KTOP' && Number(r.fxx) === 0) byTime[k].hk = r;
  else if (r.source === 'HRRR' && r.point === 'Olathe' && Number(r.fxx) === 0) byTime[k].ho = r; });
const times = Object.keys(byTime).sort();
const pairs = times.map(t => byTime[t]).filter(x => x.obs && x.hk);
const vars = [['t850_c','850 mb temp',UT,1],['td850_c','850 mb dew pt',UT,1],['t500_c','500 mb temp',UT,1],
              ['z500_m','500 mb height','m',0],['precipitable_water_in','Precip. water','in',2],
              ['wspd250_kt','250 mb wind','kt',0],['freezing_level_m_agl','Freezing level','m',0]];
const mean = a => a.length ? a.reduce((x,y)=>x+y,0)/a.length : NaN;
let rows = '<tr><th>Field</th><th>Avg error</th><th>Avg |error|</th><th>Latest</th></tr>';
vars.forEach(([k,n,u,d]) => {
  const e = pairs.map(p => p.hk[k] - p.obs[k]).filter(v => !Number.isNaN(v) && v !== null);
  const last = e[e.length-1], m = mean(e);
  rows += `<tr><td>${n}</td><td class="${m>0?'pos':'neg'}">${m>0?'+':''}${f(m,d)} ${u}</td><td>${f(mean(e.map(Math.abs)),d)} ${u}</td><td>${last>0?'+':''}${f(last,d)} ${u}</td></tr>`;
});
document.getElementById('bias').innerHTML = rows + `<tr><td colspan="4" class="muted">${pairs.length} soundings compared</td></tr>`;

new Chart(document.getElementById('errChart'), {type:'line',
  data:{labels:pairs.map(p=>p.label), datasets:[
    {label:`850 mb temp error (${UT})`, data:pairs.map(p=>p.hk.t850_c-p.obs.t850_c), borderColor:css('--hrrr'), tension:.3},
    {label:`500 mb temp error (${UT})`, data:pairs.map(p=>p.hk.t500_c-p.obs.t500_c), borderColor:css('--ola'), tension:.3},
    {label:`850 mb dew pt error (${UT})`, data:pairs.map(p=>p.hk.td850_c-p.obs.td850_c), borderColor:'#74c0fc', tension:.3}]},
  options:{maintainAspectRatio:false, plugins:{legend:{position:'bottom'}}, scales:{y:{grid:{color:c=>c.tick.value===0?'#8ea0b4':'#263445'}}}}});

new Chart(document.getElementById('upperChart'), {type:'line',
  data:{labels:times.map(t=>byTime[t].label), datasets:[
    {label:'850 balloon', data:times.map(t=>byTime[t].obs?.t850_c ?? null), borderColor:css('--obs'), tension:.3},
    {label:'850 HRRR', data:times.map(t=>byTime[t].hk?.t850_c ?? null), borderColor:css('--hrrr'), borderDash:[6,4], tension:.3},
    {label:'500 balloon', data:times.map(t=>byTime[t].obs?.t500_c ?? null), borderColor:'#e64980', tension:.3},
    {label:'500 HRRR', data:times.map(t=>byTime[t].hk?.t500_c ?? null), borderColor:'#ffd43b', borderDash:[6,4], tension:.3}]},
  options:{maintainAspectRatio:false, spanGaps:true, plugins:{legend:{position:'bottom'}}, scales:{y:{title:{display:true,text:`${UT}`}}}}});

const sf = SFC_H;
new Chart(document.getElementById('sfcChart'), {type:'line',
  data:{labels:sf.map(r=>r.label), datasets:[
    {label:'Temp (°F)', data:sf.map(r=>r.temp_2m_f), borderColor:css('--obs'), tension:.3},
    {label:'Dew point (°F)', data:sf.map(r=>r.dewpoint_2m_f), borderColor:css('--good'), tension:.3},
    {label:'Feels like (°F)', data:sf.map(r=>r.feels_like_f), borderColor:'#74c0fc', borderDash:[6,4], tension:.3},
    {label:'Gust (mph)', data:sf.map(r=>r.wind_gust_mph), borderColor:'#adb5bd', borderDash:[2,3], tension:.3, yAxisID:'y2'}]},
  options:{maintainAspectRatio:false, plugins:{legend:{position:'bottom'}},
    scales:{y:{title:{display:true,text:'°F'}}, y2:{position:'right', grid:{display:false}, title:{display:true,text:'mph'}}}}});

// ---- accuracy by lead time
const obsBy = {}; SUMMARY.filter(r => r.source === 'observed').forEach(r => obsBy[r.valid_utc] = r);
const leads = [...new Set(SUMMARY.filter(r => r.source === 'HRRR' && r.point === 'KTOP').map(r => Number(r.fxx)))].sort((a,b)=>a-b);
const leadVars = [['t850_c','850 T',UT,1],['td850_c','850 Td',UT,1],['t500_c','500 T',UT,1],
                  ['z500_m','500 hgt','m',0],['precipitable_water_in','PW','in',2],['wspd250_kt','250 wind','kt',0]];
const leadStats = leads.map(L => {
  const rs = SUMMARY.filter(r => r.source === 'HRRR' && r.point === 'KTOP' && Number(r.fxx) === L && obsBy[r.valid_utc]);
  const o = {lead: L, n: rs.length};
  leadVars.forEach(([k]) => { const e = rs.map(r => r[k] - obsBy[r.valid_utc][k]).filter(v => v !== null && !Number.isNaN(v));
    o[k] = mean(e.map(Math.abs)); o[k + '_bias'] = mean(e); });
  return o; }).filter(o => o.n > 0);
document.getElementById('lead').innerHTML = '<tr><th>Lead</th><th>n</th>' + leadVars.map(v => `<th>${v[1]} (${v[2]})</th>`).join('') + '</tr>' +
  leadStats.map(o => `<tr><td>${o.lead} h</td><td>${o.n}</td>` + leadVars.map(([k,,,d]) => `<td title="avg bias ${f(o[k+'_bias'],d)}">${f(o[k],d)}</td>`).join('') + '</tr>').join('');
new Chart(document.getElementById('leadChart'), {type:'line',
  data:{labels:leadStats.map(o => o.lead + ' h'), datasets:[
    {label:`850 T miss (${UT})`, data:leadStats.map(o=>o.t850_c), borderColor:css('--hrrr'), tension:.3},
    {label:`850 Td miss (${UT})`, data:leadStats.map(o=>o.td850_c), borderColor:'#74c0fc', tension:.3},
    {label:`500 T miss (${UT})`, data:leadStats.map(o=>o.t500_c), borderColor:css('--ola'), tension:.3},
    {label:'500 hgt miss (dam)', data:leadStats.map(o=>o.z500_m/10), borderColor:css('--good'), borderDash:[6,4], tension:.3}]},
  options:{maintainAspectRatio:false, plugins:{legend:{position:'bottom'}}, scales:{y:{beginAtZero:true}, x:{title:{display:true,text:'Hours before balloon launch'}}}}});

// ---- surface forecasts vs airports
(() => {
  if (!SURFVER.length) { document.getElementById('sfcLead').innerHTML = '<tr><td class="muted">No airport comparisons yet.</td></tr>'; return; }
  const sv = [['temp_f','Temp','°F',1],['dewpoint_f','Dew pt','°F',1],['rh_pct','RH','%',0],['wind_mph','Wind','mph',1],
              ['gust_mph','Gust','mph',1],['wind_dir','Wind dir','°',0],['mslp_hpa','MSLP','mb',1],['vis_mi','Vis','mi',1]];
  const SV = SURFVER.filter(isH);
  const Ls = [...new Set(SV.map(r => r.fxx))].sort((a,b)=>a-b);
  const st = Ls.map(L => { const rs = SV.filter(r => r.fxx === L); const o = {L, n: rs.length};
    sv.forEach(([k]) => { const e = rs.map(r => r['err_'+k]).filter(v => v !== null && !Number.isNaN(v));
      o[k] = mean(e.map(Math.abs)); o[k+'_b'] = mean(e); });
    const pm = rs.map(r => r.ptype_match).filter(v => v !== null); o.ptype = pm.length ? 100*mean(pm) : NaN;
    const q = rs.filter(r => r.obs_qpf_in !== null && r.obs_qpf_in !== undefined && r.fcst_qpf_in !== null);
    o.qf = q.length ? mean(q.map(r=>r.fcst_qpf_in)) : NaN; o.qo = q.length ? mean(q.map(r=>r.obs_qpf_in)) : NaN;
    return o; });
  const sgn = v => (v>0?'+':'');
  document.getElementById('sfcLead').innerHTML = '<tr><th>Lead</th><th>n</th>' + sv.map(v=>`<th>${v[1]} (${v[2]})</th>`).join('') +
    '<th>Precip type match</th><th>QPF fcst / obs (in)</th></tr>' +
    st.map(o => `<tr><td>${o.L} h</td><td>${o.n}</td>` + sv.map(([k,,,d]) => `<td title="avg bias ${sgn(o[k+'_b'])}${f(o[k+'_b'],d)}">${f(o[k],d)} <span class="${o[k+'_b']>0?'pos':'neg'}" style="font-size:11px">(${sgn(o[k+'_b'])}${f(o[k+'_b'],d)})</span></td>`).join('') +
      `<td>${f(o.ptype)}%</td><td>${o.L ? f(o.qf,2)+' / '+f(o.qo,2) : '–'}</td></tr>`).join('');
  new Chart(document.getElementById('sfcLeadChart'), {type:'line',
    data:{labels: st.map(o => o.L+' h'), datasets:[
      {label:'Temp miss (°F)', data:st.map(o=>o.temp_f), borderColor:css('--obs'), tension:.3},
      {label:'Dew pt miss (°F)', data:st.map(o=>o.dewpoint_f), borderColor:css('--good'), tension:.3},
      {label:'Wind miss (mph)', data:st.map(o=>o.wind_mph), borderColor:'#74c0fc', tension:.3},
      {label:'Gust miss (mph)', data:st.map(o=>o.gust_mph), borderColor:'#adb5bd', borderDash:[4,4], tension:.3}]},
    options:{maintainAspectRatio:false, plugins:{legend:{position:'bottom'}}, scales:{y:{beginAtZero:true}, x:{title:{display:true,text:'Hours before valid time'}}}}});
  const lastT = SV.map(r=>r.valid_utc).sort().pop();
  const lt = SV.filter(r => r.valid_utc === lastT && r.fxx === 0);
  const fields = [['temp_f','Temp °F',0],['dewpoint_f','Dew pt °F',0],['wind_mph','Wind mph',0],['gust_mph','Gust mph',0],['mslp_hpa','MSLP mb',1],['vis_mi','Vis mi',1]];
  document.getElementById('sfcLatest').innerHTML = '<tr><th></th>' + lt.map(r=>`<th colspan="2">${r.station}</th>`).join('') + '</tr>' +
    '<tr><th></th>' + lt.map(()=>'<th>HRRR</th><th>Obs</th>').join('') + '</tr>' +
    fields.map(([k,n,d]) => `<tr><td>${n}</td>` + lt.map(r => `<td>${f(r['fcst_'+k],d)}</td><td>${f(r['obs_'+k],d)}</td>`).join('') + '</tr>').join('') +
    `<tr><td>Precip type</td>` + lt.map(r => `<td>${r.fcst_ptype}</td><td>${r.obs_ptype}${r.obs_wx ? ' ('+r.obs_wx+')' : ''}</td>`).join('') + '</tr>' +
    `<tr><td colspan="${1+2*lt.length}" class="muted">${lt.length ? (SURFVER.find(r=>r.valid_utc===lastT)||{}).label || '' : ''}</td></tr>`;
})();

// ---- 48-hour outlook
(() => {
  const sel = document.getElementById('olModel');
  const names = Object.keys(OUTLOOK);
  if (!names.length) { document.getElementById('olRun').textContent = 'No outlook yet. Run: python outlook.py'; return; }
  names.forEach(n => sel.add(new Option(n, n)));
  const lt = iso => { const d = new Date(iso); return d.toLocaleString('en-US', {timeZone:'America/Chicago', weekday:'short', hour:'numeric'}); };
  let chart;
  const render = () => {
    const o = OUTLOOK[sel.value], rs = o.rows;
    document.getElementById('olRun').textContent = `run ${o.run_label}`;
    const last = rs[rs.length - 1];
    const ms = rs.map(r => r.model_snow_total_in).filter(v => v !== null && !Number.isNaN(v));
    const tiles = [[f(last.qpf_total_in, 2) + '"', '48 h QPF'], [f(last.snow10_total_in, 1) + '"', 'Snow 10:1'],
      [f(last.snowk_total_in, 1) + '"', 'Snow Kuchera'], [ms.length ? f(ms[ms.length-1], 1) + '"' : '–', 'Model snowfall (HRRR)'],
      [f(Math.min(...rs.map(r => r.temp_f))) + '° / ' + f(Math.max(...rs.map(r => r.temp_f))) + '°', 'Low / high (°F)'],
      [f(Math.max(...rs.map(r => r.gust_mph ?? 0))), 'Max gust (mph)']];
    document.getElementById('olTotals').innerHTML = tiles.map(([v, l]) => `<div class="stat"><div class="v">${v}</div><div class="l">${l}</div></div>`).join('');
    if (chart) chart.destroy();
    chart = new Chart(document.getElementById('olChart'), {data:{labels: rs.map(r => lt(r.valid_utc)), datasets:[
      {type:'line', label:'Temp (°F)', data: rs.map(r => r.temp_f), borderColor: css('--obs'), tension:.3, yAxisID:'y'},
      {type:'line', label:'Dew point (°F)', data: rs.map(r => r.dewpoint_f), borderColor: css('--good'), tension:.3, yAxisID:'y'},
      {type:'bar', label:'6 h QPF (in)', data: rs.map(r => r.qpf_step_in), backgroundColor:'rgba(116,192,252,.5)', yAxisID:'y2'},
      {type:'line', label:'Snow total, Kuchera (in)', data: rs.map(r => r.snowk_total_in), borderColor:'#e9ecef', borderDash:[5,4], tension:.2, yAxisID:'y3'}]},
      options:{maintainAspectRatio:false, plugins:{legend:{position:'bottom'}},
        scales:{y:{title:{display:true,text:'°F'}}, y2:{position:'right', beginAtZero:true, grid:{display:false}, title:{display:true,text:'QPF (in)'}},
                y3:{position:'right', beginAtZero:true, grid:{display:false}, title:{display:true,text:'Snow (in)'}}}}});
    const pc = v => !v || v === 'none' ? '<span class="muted">none</span>' : `<span style="font-weight:700;color:${v.includes('freezing') ? '#ff6b9e' : v.includes('sleet') ? '#e599f7' : v === 'snow' ? '#74c0fc' : v.includes('snow') ? '#ffd43b' : '#51cf66'}">${v}</span>`;
    document.getElementById('olTable').innerHTML = '<tr><th>Time</th><th>Temp</th><th>Dew pt</th><th>Feels like</th><th>Wind</th><th>Gust</th><th>Clouds</th><th>Model precip type</th><th>Sounding type</th><th>6 h QPF</th><th>Kuchera ratio</th><th>6 h snow (10:1 / Kuchera)</th><th>Total snow (10:1 / Kuchera)</th></tr>' +
      rs.map(r => `<tr><td>${lt(r.valid_utc)} <span class="muted">(+${r.fxx} h)</span></td><td>${f(r.temp_f)}°</td><td>${f(r.dewpoint_f)}°</td><td>${f(r.feels_like_f)}°</td>` +
        `<td>${f(r.wind_dir)}° ${f(r.wind_mph)}</td><td>${f(r.gust_mph)}</td><td>${f(r.cloud_pct)}%</td><td>${pc(r.model_ptype)}</td><td>${pc(r.sounding_ptype)}</td>` +
        `<td>${f(r.qpf_step_in, 2)}"</td><td>${f(r.kuchera_ratio, 1)}</td><td>${f(r.snow10_step_in, 1)} / ${f(r.snowk_step_in, 1)}"</td><td>${f(r.snow10_total_in, 1)} / ${f(r.snowk_total_in, 1)}"</td></tr>`).join('');
  };
  sel.onchange = render; render();
})();

// ---- model scoreboard
(() => {
  const modelsHere = Object.keys(MODELS).filter(mn => SUMMARY.some(r => r.source === mn) || SURFVER.some(r => r.model === mn));
  const upLeads = SUMMARY.filter(r => r.source !== 'observed').map(r => Number(r.fxx));
  const allLeads = [...new Set(upLeads.concat(SURFVER.map(r => r.fxx)))].sort((a,b)=>a-b);
  const sel = document.getElementById('sbLead');
  allLeads.forEach(L => sel.add(new Option(L + ' h', L)));
  const upV = [['t850_c','850 T',UT,1],['td850_c','850 Td',UT,1],['t500_c','500 T',UT,1],['z500_m','500 hgt','m',0],['precipitable_water_in','PW','in',2]];
  const sfV = [['temp_f','2 m temp','°F',1],['dewpoint_f','2 m dew pt','°F',1],['wind_mph','10 m wind','mph',1],['mslp_hpa','MSLP','mb',1]];
  const up = (mn, L, k) => { const e = SUMMARY.filter(r => r.source === mn && r.point === 'KTOP' && Number(r.fxx) === L && obsBy[r.valid_utc])
      .map(r => r[k] - obsBy[r.valid_utc][k]).filter(v => v !== null && !Number.isNaN(v)); return {mae: mean(e.map(Math.abs)), n: e.length}; };
  const sf_ = (mn, L, k) => { const e = SURFVER.filter(r => (r.model ?? 'HRRR') === mn && r.fxx === L).map(r => r['err_'+k])
      .filter(v => v !== null && !Number.isNaN(v)); return {mae: mean(e.map(Math.abs)), n: e.length}; };
  const ptm = (mn, L) => { const v = SURFVER.filter(r => (r.model ?? 'HRRR') === mn && r.fxx === L).map(r => r.ptype_match).filter(v => v !== null); return v.length ? 100*mean(v) : NaN; };
  const render = () => {
    const L = Number(sel.value);
    const rows = modelsHere.map(mn => ({mn, up: upV.map(([k]) => up(mn, L, k)), sf: sfV.map(([k]) => sf_(mn, L, k)), pt: ptm(mn, L)}));
    const best = (arr, i) => Math.min(...arr.map(r => r[i]).filter(v => !Number.isNaN(v)));
    const bU = upV.map((_, i) => best(rows.map(r => r.up.map(x => x.mae)), i));
    const bS = sfV.map((_, i) => best(rows.map(r => r.sf.map(x => x.mae)), i));
    const cell = (v, b, d) => `<td${!Number.isNaN(v) && v === b ? ' style="color:#51cf66;font-weight:700"' : ''}>${f(v, d)}</td>`;
    document.getElementById('board').innerHTML = '<tr><th>Model</th><th>n (upper / sfc)</th>' + upV.map(v => `<th>${v[1]} (${v[2]})</th>`).join('') +
      sfV.map(v => `<th>${v[1]} (${v[2]})</th>`).join('') + '<th>Precip type match</th></tr>' +
      rows.map(r => `<tr><td style="color:${MODELS[r.mn]};font-weight:700">${r.mn}</td><td>${r.up[0].n} / ${r.sf[0].n}</td>` +
        r.up.map((x, i) => cell(x.mae, bU[i], upV[i][3])).join('') + r.sf.map((x, i) => cell(x.mae, bS[i], sfV[i][3])).join('') +
        `<td>${f(r.pt)}%</td></tr>`).join('');
  };
  sel.onchange = render; if (allLeads.length) { sel.value = allLeads.includes(24) ? 24 : allLeads[allLeads.length-1]; render(); }
  const line = (id, title, fn) => new Chart(document.getElementById(id), {type:'line',
    data:{labels: allLeads.map(L => L + ' h'), datasets: modelsHere.map(mn => ({label: mn, data: allLeads.map(L => { const x = fn(mn, L); return x.n ? x.mae : null; }),
      borderColor: MODELS[mn], backgroundColor: MODELS[mn], tension:.3, spanGaps:true}))},
    options:{maintainAspectRatio:false, plugins:{legend:{position:'bottom'}, title:{display:true, text:title, color:'#8ea0b4'}},
      scales:{y:{beginAtZero:true}, x:{title:{display:true,text:'Lead time'}}}}});
  line('sb850', `850 mb temp miss vs. balloon (${UT})`, (mn, L) => up(mn, L, 't850_c'));
  line('sbT2', '2 m temp miss vs. airports (°F)', (mn, L) => sf_(mn, L, 'temp_f'));
})();

// ---- severe-weather parameters
(() => {
  const sel = document.getElementById('svSrc');
  const opts = [...new Set(SUMMARY.filter(r => r.source !== 'observed' && r.point === 'KTOP').map(r => r.source + '|' + Number(r.fxx)))]
    .sort((a, b) => { const [ma, la] = a.split('|'), [mb, lb] = b.split('|');
      return (ma === 'HRRR' ? 0 : 1) - (mb === 'HRRR' ? 0 : 1) || ma.localeCompare(mb) || la - lb; });
  opts.forEach(o => { const [mn, L] = o.split('|'); sel.add(new Option(`${mn} ${L} h` + (L === '0' ? ' (analysis)' : ' forecast'), o)); });
  const cols = [['label','Time'],['mlcape','MLCAPE',0,[250,1000]],['mucape','MUCAPE',0,[500,2000]],['mlcin','MLCIN',0],
    ['lr_700_500',`700–500 LR (${UL})`,1,[cL(7),cL(8)]],['lr_0_3km',`0–3 km LR (${UL})`,1,[cL(7.5),cL(8.5)]],['shear_0_1km','0–1 shear (kt)',0,[15,25]],
    ['shear_0_6km','0–6 shear (kt)',0,[35,50]],['srh_0_1km','0–1 SRH',0,[100,200]],['srh_0_3km','0–3 SRH',0,[150,300]],
    ['bunkers','Bunkers RM'],['ml_lcl_m','ML LCL (m)',0],['stp','STP',1,[0.5,1]],['scp','SCP',1,[1,4]]];
  const shade = (v, t) => !t || v === null || Number.isNaN(v) ? '' : v >= t[1] ? ' style="background:#5c1f24"' : v >= t[0] ? ' style="background:#4a3f12"' : '';
  const render = () => {
    const [src, L] = sel.value === 'observed' ? ['observed', null] : sel.value.split('|');
    const rs = SUMMARY.filter(r => r.point === 'KTOP' && r.source === src && (L === null || Number(r.fxx) === Number(L)))
      .sort((a, b) => b.valid_utc.localeCompare(a.valid_utc));
    document.getElementById('severe').innerHTML = '<tr>' + cols.map(c => `<th>${c[1]}</th>`).join('') + '</tr>' +
      (rs.length ? rs.map(r => '<tr>' + cols.map(([k,,d,t]) => k === 'label' ? `<td>${r.label}</td>` :
        k === 'bunkers' ? `<td>${r.bunkers_rm_dir == null ? '–' : f(r.bunkers_rm_dir) + '° @ ' + f(r.bunkers_rm_kt) + ' kt'}</td>` :
        `<td${shade(r[k], t)}>${f(r[k], d)}</td>`).join('') + '</tr>').join('')
      : `<tr><td colspan="${cols.length}" class="muted">No data yet. Run: python sounding_collector.py --resummarize</td></tr>`);
  };
  sel.onchange = render; render();
})();

// ---- winter diagnosis
(() => {
  const sel = document.getElementById('wxSrc');
  const opts = [...new Set(SUMMARY.filter(r => r.source !== 'observed' && r.point === 'KTOP').map(r => r.source + '|' + Number(r.fxx)))]
    .sort((a, b) => { const [ma, la] = a.split('|'), [mb, lb] = b.split('|');
      return (ma === 'HRRR' ? 0 : 1) - (mb === 'HRRR' ? 0 : 1) || ma.localeCompare(mb) || la - lb; });
  opts.forEach(o => { const [mn, L] = o.split('|'); sel.add(new Option(`${mn} ${L} h` + (L === '0' ? ' (analysis)' : ' forecast'), o)); });
  const pcolor = {snow:'#74c0fc', rain:'#51cf66', 'freezing rain':'#ff6b9e', sleet:'#e599f7'};
  const pc = v => { if (!v) return '–'; const c = pcolor[v] || (v.includes('freezing') ? '#ff6b9e' : v.includes('sleet') ? '#e599f7' : '#ffd43b');
    return `<span style="color:${c};font-weight:700">${v}</span>`; };
  const cols = [['label','Time'],['ptype_sounding','Sounding precip type'],['obs','KOJC observed'],['saturated_layer','Moist layer?'],
    ['warm_area_aloft','Warm aloft (J/kg)',0],['refreeze_area','Refreeze (J/kg)',0],['sfc_warm_area','Sfc warm (J/kg)',0],
    ['wbz_ft','Wet-bulb 0 (ft)',0],['max_tw_aloft_c',`Max Tw aloft (${UT})`,1],['max_temp_aloft_c',`Max T aloft (${UT})`,1],
    ['dgz_depth_m','DGZ depth (m)',0],['dgz_rh','DGZ RH (%)',0],['kuchera_ratio','Kuchera ratio',1]];
  const render = () => {
    const [src, L] = sel.value === 'observed' ? ['observed', null] : sel.value.split('|');
    const rs = SUMMARY.filter(r => r.point === 'KTOP' && r.source === src && (L === null || Number(r.fxx) === Number(L)))
      .sort((a, b) => b.valid_utc.localeCompare(a.valid_utc));
    document.getElementById('winter').innerHTML = '<tr>' + cols.map(c => `<th>${c[1]}</th>`).join('') + '</tr>' +
      (rs.length ? rs.map(r => '<tr>' + cols.map(([k,,d]) => {
        if (k === 'label') return `<td>${r.label}</td>`;
        if (k === 'ptype_sounding') return `<td>${pc(r[k])}</td>`;
        if (k === 'obs') { const o = OBSWX[r.valid_utc]; return `<td>${o ? (o.ptype === 'none' ? '<span class="muted">none</span>' : pc(o.ptype)) + (o.wx ? ' <span class="muted">(' + o.wx + ')</span>' : '') : '–'}</td>`; }
        if (k === 'saturated_layer') return `<td>${r[k] === 1 ? 'yes' : r[k] === 0 ? '<span class="muted">no</span>' : '–'}</td>`;
        if (k === 'wbz_ft') return `<td>${r.wbz_m == null ? '–' : f(r.wbz_m * 3.281)}</td>`;
        return `<td>${f(r[k], d)}</td>`; }).join('') + '</tr>').join('')
      : `<tr><td colspan="${cols.length}" class="muted">No data yet. Run: python sounding_collector.py --resummarize</td></tr>`);
  };
  sel.onchange = render; render();
})();

// ---- all soundings table
const cols = [['label','Time'],['source','Source'],['fxx','Lead (h)',0],['point','Where'],['sbcape_jkg','SBCAPE',0],['precipitable_water_in','PW (in)',2],
  ['freezing_level_m_agl','Frz lvl (m)',0],['max_temp_aloft_c',`Max T aloft (${UT})`,1],['t850_c',`850 T (${UT})`,1],['td850_c',`850 Td (${UT})`,1],
  ['t500_c',`500 T (${UT})`,1],['z500_m','500 hgt (m)',0],['shear_0_6km_kt','0–6 shear (kt)',0]];
const all = SUMMARY.slice().sort((a,b)=> b.valid_utc.localeCompare(a.valid_utc) || b.source.localeCompare(a.source) || (Number(a.fxx)||0)-(Number(b.fxx)||0) || a.point.localeCompare(b.point));
document.getElementById('all').innerHTML = '<tr>' + cols.map(c=>`<th>${c[1]}</th>`).join('') + '</tr>' +
  all.map(r => '<tr>' + cols.map(([k,,d]) => `<td>${typeof r[k]==='number' ? f(r[k], d ?? 0) : (r[k] === 'observed' ? 'Balloon' : (r[k] ?? '–'))}</td>`).join('') + '</tr>').join('');
</script>
<script>__SKYJS__</script>
<script>__APPSHELL__</script>
<script>if (window.TW_LANG === "es") window.TW_ES.start();</script></body></html>
"""


def label_for(valid_iso: str) -> str:
    t = pd.Timestamp(valid_iso)
    if t.tzinfo is None:
        t = t.tz_localize("UTC")
    lt = t.tz_convert(LOCAL_TZ)
    hour = lt.hour % 12 or 12
    ampm = "AM" if lt.hour < 12 else "PM"
    return f"{lt:%b} {lt.day} {hour} {ampm} ({t:%H}Z)"


def obs_wx_by_time(data: Path, summ: pd.DataFrame, station="KOJC") -> dict:
    """KOJC weather (routine report nearest each sounding time)."""
    path = data / "asos_obs.csv"
    if not path.exists() or summ.empty:
        return {}
    from surface_verify import obs_ptype
    ob = pd.read_csv(path, dtype={"wxcodes": str})
    ob = ob[ob["station"] == station].copy()
    ob["t"] = pd.to_datetime(ob["valid"], utc=True)
    out = {}
    for v in summ["valid_utc"].unique():
        t = pd.Timestamp(v)
        near = ob[(ob["t"] >= t - pd.Timedelta(minutes=35)) & (ob["t"] <= t + pd.Timedelta(minutes=10))]
        if len(near):
            o = near.loc[(near["t"] - t).abs().idxmin()]
            wx = o["wxcodes"] if isinstance(o["wxcodes"], str) else ""
            out[v] = {"ptype": obs_ptype(wx), "wx": wx}
    return out


def sim_legend() -> dict:
    try:
        import simulate as S
        cm = S._temp_cmap()
        return {"radar": S.RADAR_COLORS, "radar_levels": S.RADAR_LEVELS, "ptype": {
                    "Rain": S.PTYPE_SCALES["rain"], "Snow": S.PTYPE_SCALES["snow"],
                    "Sleet/mix": S.PTYPE_SCALES["mix"], "Freezing rain": S.PTYPE_SCALES["frz"]},
                "temp": [matplotlib.colors.to_hex(cm(k)) for k in range(cm.N)], "temp_levels": S.TEMP_LEVELS,
                "wind": ["#2b3a4a", "#2f5d73", "#2f8a8a", "#3aa76d", "#9ac53b", "#e0c431", "#f08b2d", "#e5512b", "#c22a52", "#8e2a8f"],
                "wind_levels": [10, 15, 20, 25, 30, 35, 40, 45, 50, 60]}
    except Exception:
        return {}


def load_twrec(data: Path) -> list:
    """Saved Timberwolf vs NWS forecasts for Olathe (see tw_forecast.py), newest 120 scored rows."""
    path = data / "tw_forecasts.csv"
    if not path.exists():
        return []
    try:
        df = pd.read_csv(path)
        df = df[df["lead"] == 1].sort_values(["target", "kind"])
        df = df.replace({np.nan: None})
        return df.tail(1200).to_dict("records")
    except Exception:
        return []


def load_outlook(data: Path) -> dict:
    """Newest outlook file per model."""
    out = {}
    for mn in MODEL_COLORS:
        files = sorted((data / "outlook").glob(f"{mn}_*.csv"))
        if files:
            df = pd.read_csv(files[-1])
            out[mn] = {"run_label": label_for(df["run_utc"].iloc[0]), "rows": records(df)}
    return out


def records(df: pd.DataFrame) -> list[dict]:
    df = df.replace({np.nan: None})
    return df.to_dict(orient="records")


def build_dashboard(data: Path, stamps: list[str]):
    try:
        layman.update(data)  # latest NWS forecast + airport observations
    except Exception as exc:
        print(f"Plain-language forecast update failed: {exc}")
    summ = pd.read_csv(data / "sounding_summary.csv") if (data / "sounding_summary.csv").exists() else pd.DataFrame()
    sfc = pd.read_csv(data / "surface_olathe.csv") if (data / "surface_olathe.csv").exists() else pd.DataFrame()
    sv = pd.read_csv(data / "surface_verification.csv") if (data / "surface_verification.csv").exists() else pd.DataFrame()
    if len(sv):
        sv["label"] = sv["valid_utc"].map(label_for)
    if len(summ):
        summ["label"] = summ["valid_utc"].map(label_for)
    if len(sfc):
        sfc = sfc.sort_values(["valid_utc", "fxx"])
        sfc["label"] = sfc["valid_utc"].map(label_for)
    st = [{"stamp": s, "label": label_for(pd.Timestamp(pd.to_datetime(s, format="%Y%m%d%H"), tz="UTC").isoformat())}
          for s in stamps]
    now = pd.Timestamp.now(tz=LOCAL_TZ)
    hour = now.hour % 12 or 12
    sky = Path(__file__).resolve().parent / "sky2d.js"
    here = Path(__file__).resolve().parent
    ver = load_version()
    shell = (here / "app_shell.js").read_text(encoding="utf-8") if (here / "app_shell.js").exists() else ""
    html = (DASH_TEMPLATE.replace("__SKYJS__", sky.read_text(encoding="utf-8") if sky.exists() else "")
            .replace("__APPSHELL__", shell)
            .replace("__I18NJS__", (here / "i18n_es.js").read_text(encoding="utf-8") if (here / "i18n_es.js").exists() else "window.TW_ES = {T: s => s, start() { }};")
            .replace("__PUSHCFG__", json.dumps(load_push_config()))
            .replace("__APPV__", str(ver["version"])).replace("__APPNOTES__", json.dumps(ver.get("notes", [])[:10]).replace("</", "<\\/"))
            .replace("__SUMMARY__", json.dumps(records(summ)))
            .replace("__SURFACE__", json.dumps(records(sfc)))
            .replace("__STAMPS__", json.dumps(st))
            .replace("__MODELS__", json.dumps(MODEL_COLORS))
            .replace("__OBSWX__", json.dumps(obs_wx_by_time(data, summ)))
            .replace("__OUTLOOK__", json.dumps(load_outlook(data)))
            .replace("__NWS__", json.dumps(layman.load(data, "nws_forecast.json")))
            .replace("__NOWOBS__", json.dumps(layman.load(data, "now_obs.json")))
            .replace("__ALERTS__", json.dumps(layman.load(data, "alerts_active.json")))
            .replace("__SIM__", json.dumps(layman.load(data / "sim", "index.json")))
            .replace("__SIMLEG__", json.dumps(sim_legend()))
            .replace("__SURFVER__", json.dumps(records(sv)))
            .replace("__TWREC__", json.dumps(load_twrec(data)))
            .replace("__UPDATED__", f"{now:%b} {now.day}, {hour}:{now:%M} {'AM' if now.hour < 12 else 'PM'}"))
    (data / "dashboard.html").write_text(html, encoding="utf-8")
    (data / "index.html").write_text(html, encoding="utf-8")  # so http://<laptop>:8000/ opens it directly
    # App icons + manifest (browser tab icon, phone home-screen icon)
    src = Path(__file__).resolve().parent / "icons"
    if src.exists():
        import shutil
        shutil.copytree(src, data / "icons", dirs_exist_ok=True)
    # installable app: version number (forces open copies to update) + the offline service worker
    (data / "version.json").write_text(json.dumps({"version": ver["version"]}), encoding="utf-8")
    swt = here / "sw_template.js"
    if swt.exists():
        (data / "sw.js").write_text(swt.read_text(encoding="utf-8").replace("__APPV__", str(ver["version"])), encoding="utf-8")
    (data / "manifest.webmanifest").write_text(json.dumps({
        "id": "./", "scope": "./", "lang": "en-US", "orientation": "portrait-primary",
        "name": "Timberwolf Wx", "short_name": "Timberwolf Wx",
        "description": "Five models, graded against real weather balloons and airport observations.", "start_url": "./", "display": "standalone",
        "background_color": "#0f1720", "theme_color": "#0f1720",
        "icons": [{"src": "icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
                  {"src": "icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
                  {"src": "icons/icon.svg", "sizes": "any", "type": "image/svg+xml"}]}, indent=1), encoding="utf-8")


def load_push_config() -> dict:
    """push_config.json (made by push_keys.py): the public push key + the Cloudflare mailbox address. No secrets."""
    try:
        c = json.loads((Path(__file__).resolve().parent / "push_config.json").read_text())
        return {"public_key": str(c.get("public_key", "")), "worker_url": str(c.get("worker_url", ""))}
    except Exception:
        return {"public_key": "", "worker_url": ""}


def load_version() -> dict:
    """version.json (bumped by push_update.bat): the number the site shows and uses to force updates."""
    try:
        v = json.loads((Path(__file__).resolve().parent / "version.json").read_text())
        return {"version": int(v.get("version", 0)), "notes": v.get("notes", [])}
    except Exception:
        return {"version": 0, "notes": []}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=Path(__file__).resolve().parent / "data")
    ap.add_argument("--station", default="KTOP")
    ap.add_argument("--force", action="store_true", help="Redraw every skew-T")
    args = ap.parse_args(argv)

    sdir = args.data / "soundings"
    cdir = args.data / "charts"
    cdir.mkdir(parents=True, exist_ok=True)
    summary = pd.read_csv(args.data / "sounding_summary.csv") if (args.data / "sounding_summary.csv").exists() else pd.DataFrame(
        columns=["valid_utc", "source", "point", "fxx"])

    stamps = sorted({p.stem.split("_")[2] for p in sdir.glob("HRRR_*_f00.csv")} |
                    {p.stem.split("_")[2] for p in sdir.glob(f"{args.station}_observed_*.csv")})
    made = []
    # Only draw/keep skew-Ts from the last 35 days (older soundings stay in the CSVs)
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    cutoff = (_dt.now(_tz.utc) - _td(days=35)).strftime("%Y%m%d%H")
    for old in cdir.glob("skewt_*.png"):
        if old.stem.split("_")[-1] < cutoff:
            old.unlink()
    stamps = [st for st in stamps if st >= cutoff]
    for st in stamps:
        out = cdir / f"skewt_{st}.png"
        # Redraw if forced, missing, or the balloon data arrived after the chart was drawn
        srcs = list(sdir.glob(f"*_{st}*.csv"))
        stale = out.exists() and any(q.stat().st_mtime > out.stat().st_mtime for q in srcs)
        if args.force or not out.exists() or stale:
            if draw_skewt(st, sdir, summary, out, args.station):
                made.append(st)
        mout = cdir / f"skewt_models_{st}.png"
        mstale = mout.exists() and any(q.stat().st_mtime > mout.stat().st_mtime for q in srcs)
        if args.force or not mout.exists() or mstale:
            draw_models_skewt(st, sdir, mout, args.station)
    build_dashboard(args.data, [s for s in stamps if (cdir / f"skewt_{s}.png").exists()])
    print(f"Drew {len(made)} skew-T chart(s); dashboard: {args.data / 'dashboard.html'}")


if __name__ == "__main__":
    main()
