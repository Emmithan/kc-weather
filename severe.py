"""
Severe-weather parameters from a sounding (balloon or model), using MetPy.

All parameters are "fixed layer" versions (the same idea as SPC's fixed-layer
STP and SCP), computed from the surface up:

  sbcape/sbcin   surface-based CAPE/CIN (J/kg)
  mlcape/mlcin   100 mb mixed-layer CAPE/CIN (J/kg)
  mucape         most-unstable CAPE (J/kg)
  ml_lcl_m       mixed-layer LCL height (m above ground)
  lr_700_500     700-500 mb lapse rate (C/km)
  lr_0_3km       0-3 km lapse rate (C/km)
  shear_0_1km / shear_0_6km   bulk shear (kt)
  srh_0_1km / srh_0_3km       storm-relative helicity for a Bunkers right mover (m2/s2)
  bunkers_rm_dir / bunkers_rm_kt  right-mover storm motion
  stp            Significant Tornado Parameter (fixed layer)
  scp            Supercell Composite Parameter (fixed layer, 0-3 km SRH)
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

KT = 1.943844  # m/s -> kt


def wind_components_kt(df: pd.DataFrame):
    rad = np.radians(df["wind_dir_deg"].values)
    spd = df["wind_speed_kt"].values
    return -spd * np.sin(rad), -spd * np.cos(rad)


def _interp_height(h, values, target):
    if target < h[0] or target > h[-1]:
        return np.nan
    return float(np.interp(target, h, values))


def severe_params(df: pd.DataFrame) -> dict:
    import metpy.calc as mpcalc
    from metpy.units import units

    out = {}
    d = df.dropna(subset=["pressure_hpa", "temp_c", "dewpoint_c", "height_m"])
    d = d.sort_values("pressure_hpa", ascending=False).drop_duplicates("pressure_hpa")
    if len(d) < 8:
        return out
    p = units.Quantity(d["pressure_hpa"].values, "hPa")
    T = units.Quantity(d["temp_c"].values, "degC")
    Td = units.Quantity(d["dewpoint_c"].values, "degC")
    z = d["height_m"].values
    h = z - z[0]

    def safe(name, fn):
        try:
            fn()
        except Exception:
            out.setdefault(name, np.nan)

    def _sb():
        cape, cin = mpcalc.surface_based_cape_cin(p, T, Td)
        out["sbcape"], out["sbcin"] = round(float(cape.m)), round(float(cin.m))

    def _ml():
        cape, cin = mpcalc.mixed_layer_cape_cin(p, T, Td, depth=units.Quantity(100, "hPa"))
        out["mlcape"], out["mlcin"] = round(float(cape.m)), round(float(cin.m))

    def _mu():
        cape, _ = mpcalc.most_unstable_cape_cin(p, T, Td)
        out["mucape"] = round(float(cape.m))

    def _mllcl():
        pm, tm, tdm = mpcalc.mixed_parcel(p, T, Td, depth=units.Quantity(100, "hPa"))
        lcl_p, _ = mpcalc.lcl(pm, tm, tdm)
        out["ml_lcl_m"] = round(float(np.interp(-lcl_p.m, -d["pressure_hpa"].values, h)))

    def _sblcl():
        lcl_p, _ = mpcalc.lcl(p[0], T[0], Td[0])
        out["sb_lcl_m"] = round(float(np.interp(-lcl_p.m, -d["pressure_hpa"].values, h)))

    for name, fn in (("sbcape", _sb), ("mlcape", _ml), ("mucape", _mu), ("ml_lcl_m", _mllcl), ("sb_lcl_m", _sblcl)):
        safe(name, fn)

    # Lapse rates
    lp = np.log(d["pressure_hpa"].values)
    t_c, zz = d["temp_c"].values, z
    if d["pressure_hpa"].max() >= 700 and d["pressure_hpa"].min() <= 500:
        t7, t5 = np.interp(-math.log(700), -lp, t_c), np.interp(-math.log(500), -lp, t_c)
        z7, z5 = np.interp(-math.log(700), -lp, zz), np.interp(-math.log(500), -lp, zz)
        out["lr_700_500"] = round(float((t7 - t5) / ((z5 - z7) / 1000)), 1)
    t3 = _interp_height(h, t_c, 3000)
    if not math.isnan(t3):
        out["lr_0_3km"] = round(float((t_c[0] - t3) / 3.0), 1)

    # Winds
    w = d.dropna(subset=["wind_dir_deg", "wind_speed_kt"])
    if len(w) >= 6:
        hw = w["height_m"].values - z[0]
        if hw.max() >= 6000:
            u, v = wind_components_kt(w)
            pu = units.Quantity(w["pressure_hpa"].values, "hPa")
            uq, vq = units.Quantity(u, "knot"), units.Quantity(v, "knot")
            hq = units.Quantity(hw, "m")
            for depth in (1000, 6000):
                us, vs = _interp_height(hw, u, depth) - u[0], _interp_height(hw, v, depth) - v[0]
                out[f"shear_0_{depth // 1000}km"] = round(float(math.hypot(us, vs)), 1)
            try:
                rm, lm, mean = mpcalc.bunkers_storm_motion(pu, uq, vq, hq)
                rmu, rmv = rm[0].to("knot").m, rm[1].to("knot").m
                out["bunkers_rm_u"], out["bunkers_rm_v"] = round(float(rmu), 1), round(float(rmv), 1)
                out["bunkers_rm_kt"] = round(float(math.hypot(rmu, rmv)), 1)
                out["bunkers_rm_dir"] = round(float((math.degrees(math.atan2(-rmu, -rmv)) + 360) % 360))
                for depth in (1000, 3000):
                    _, _, tot = mpcalc.storm_relative_helicity(hq, uq, vq, units.Quantity(depth, "m"),
                                                               storm_u=rm[0], storm_v=rm[1])
                    out[f"srh_0_{depth // 1000}km"] = round(float(tot.to("m**2/s**2").m))
            except Exception:
                pass

    # Composites (fixed layer)
    try:
        if all(k in out and not math.isnan(out[k]) for k in ("sbcape", "srh_0_1km", "shear_0_6km")):
            lcl = out.get("sb_lcl_m", np.nan)
            stp = mpcalc.significant_tornado(units.Quantity(out["sbcape"], "J/kg"), units.Quantity(lcl, "m"),
                                             units.Quantity(out["srh_0_1km"], "m**2/s**2"),
                                             units.Quantity(out["shear_0_6km"], "knot").to("m/s"))
            out["stp"] = round(float(np.ravel(stp.m)[0]), 2) + 0.0
        if all(k in out and not math.isnan(out[k]) for k in ("mucape", "srh_0_3km", "shear_0_6km")):
            scp = mpcalc.supercell_composite(units.Quantity(out["mucape"], "J/kg"),
                                             units.Quantity(out["srh_0_3km"], "m**2/s**2"),
                                             units.Quantity(out["shear_0_6km"], "knot").to("m/s"))
            out["scp"] = round(float(np.ravel(scp.m)[0]), 2) + 0.0
    except Exception:
        pass
    return out
