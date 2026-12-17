"""
Winter-weather diagnostics from a sounding (balloon or model).

  wet_bulb()        fast wet-bulb temperature (psychrometric equation, solved with Newton steps)
  winter_params()   dict of:
      ptype_sounding      precipitation type the profile supports, IF precipitation falls
                          (Bourgouin 2000 energy-area method, applied to the wet-bulb profile)
      warm_area_aloft     melting energy of the biggest warm layer aloft (J/kg)
      refreeze_area       refreezing energy of the cold layer below it (J/kg, positive number)
      sfc_warm_area       melting energy of a warm layer touching the ground (J/kg)
      wbz_m               wet-bulb zero height (m above ground; 0 = wet bulb below freezing at the ground)
      max_tw_aloft_c      warmest wet-bulb temperature above the ground (below 500 mb)
      dgz_bottom_m / dgz_top_m / dgz_depth_m   dendritic growth zone (-12 to -18 C), m above ground
      dgz_rh              average relative humidity in the DGZ (%)
      kuchera_ratio       snow-to-liquid ratio from the warmest wet-bulb temperature below 500 mb
      saturated_layer     1 if any layer below 500 mb is within 2 C of saturation
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

CP = 1004.0  # J/kg/K


def _es(t_c):
    return 6.112 * np.exp(17.67 * t_c / (t_c + 243.5))


def wet_bulb(p_hpa, t_c, td_c, iters=12):
    """Wet-bulb temperature (C) from pressure, temperature and dew point (vectorized)."""
    p, t, td = (np.asarray(a, dtype=float) for a in (p_hpa, t_c, td_c))
    e = _es(td)
    tw = (t + td) / 2
    for _ in range(iters):
        gamma = 0.00066 * (1 + 0.00115 * tw) * p
        f = _es(tw) - gamma * (t - tw) - e
        des = _es(tw) * 17.67 * 243.5 / (tw + 243.5) ** 2
        tw = tw - f / (des + gamma)
    return np.minimum(tw, t)


def _segments(t_c, theta_k, h):
    """Split the profile at 0 C crossings; energy area of each layer: Cp * integral (T - 0C) dln(theta)."""
    segs = []
    sign = t_c[0] > 0
    area, bottom = 0.0, h[0]
    for i in range(1, len(t_c)):
        t0, t1 = t_c[i - 1], t_c[i]
        lth0, lth1 = math.log(theta_k[i - 1]), math.log(theta_k[i])
        if (t1 > 0) == sign or t0 == t1:
            area += CP * 0.5 * (t0 + t1) * (lth1 - lth0)
            continue
        f = t0 / (t0 - t1)  # crossing point
        lth_x, h_x = lth0 + f * (lth1 - lth0), h[i - 1] + f * (h[i] - h[i - 1])
        area += CP * 0.5 * t0 * (lth_x - lth0)
        segs.append({"warm": sign, "area": abs(area), "bottom": bottom, "top": h_x})
        sign, area, bottom = t1 > 0, CP * 0.5 * t1 * (lth1 - lth_x), h_x
    segs.append({"warm": sign, "area": abs(area), "bottom": bottom, "top": h[-1]})
    return segs


def classify(sfc_t, sfc_warm, warm_aloft, refreeze):
    """Bourgouin (2000) decision rules."""
    if warm_aloft < 2:  # snow falls through without melting aloft
        if sfc_t > 0 and sfc_warm > 13.2:
            return "rain"
        if sfc_t > 0 and sfc_warm > 5.6:
            return "rain/snow"
        return "snow"
    if sfc_t > 0:
        return "rain/sleet" if refreeze > 66 + 0.66 * warm_aloft else "rain"
    if warm_aloft < 5.6:
        return "snow/sleet"
    if refreeze > 66 + 0.66 * warm_aloft:
        return "sleet"
    if refreeze < 46 + 0.66 * warm_aloft:
        return "freezing rain"
    return "freezing rain/sleet"


def kuchera(tmax_k):
    if math.isnan(tmax_k):
        return np.nan
    r = 12 + 2 * (271.16 - tmax_k) if tmax_k > 271.16 else 12 + (271.16 - tmax_k)
    return round(float(min(max(r, 0), 30)), 1)


def winter_params(df: pd.DataFrame) -> dict:
    d = df.dropna(subset=["pressure_hpa", "temp_c", "dewpoint_c", "height_m"])
    d = d.sort_values("pressure_hpa", ascending=False).drop_duplicates("pressure_hpa")
    d = d[d["pressure_hpa"] >= 450]
    if len(d) < 5:
        return {}
    p, t, td = d["pressure_hpa"].values, d["temp_c"].values, d["dewpoint_c"].values
    h = d["height_m"].values - d["height_m"].values[0]
    tw = wet_bulb(p, t, td)
    out = {}

    # Bourgouin areas, computed on the wet-bulb profile: falling precipitation cools
    # dry air toward the wet-bulb temperature by evaporation
    theta_w = (tw + 273.15) * (1000 / p) ** 0.2857
    segs = _segments(tw, theta_w, h)
    sfc_t = tw[0]
    sfc_warm = segs[0]["area"] if segs[0]["warm"] else 0.0
    aloft = [s for s in segs if s["warm"] and s["bottom"] > 0]
    warm_aloft = refreeze = 0.0
    if aloft:
        big = max(aloft, key=lambda s: s["area"])
        warm_aloft = big["area"]
        refreeze = sum(s["area"] for s in segs if not s["warm"] and s["top"] <= big["bottom"] + 1)
    out["warm_area_aloft"] = round(warm_aloft, 1)
    out["refreeze_area"] = round(refreeze, 1)
    out["sfc_warm_area"] = round(float(sfc_warm), 1)
    out["ptype_sounding"] = classify(sfc_t, sfc_warm, warm_aloft, refreeze)

    # Wet-bulb zero and warmest wet bulb aloft
    if tw[0] <= 0:
        out["wbz_m"] = 0
    else:
        for i in range(1, len(tw)):
            if tw[i - 1] > 0 >= tw[i]:
                f = tw[i - 1] / (tw[i - 1] - tw[i])
                out["wbz_m"] = round(float(h[i - 1] + f * (h[i] - h[i - 1])))
                break
    above = tw[h > 0]
    out["max_tw_aloft_c"] = round(float(above.max()), 1) if len(above) else np.nan

    # Dendritic growth zone (-12 to -18 C)
    full = df.dropna(subset=["pressure_hpa", "temp_c", "dewpoint_c", "height_m"]).sort_values("pressure_hpa", ascending=False)
    hf = full["height_m"].values - full["height_m"].values[0]
    tf, tdf = full["temp_c"].values, full["dewpoint_c"].values
    m = (tf <= -12) & (tf >= -18)
    if m.any():
        out["dgz_bottom_m"], out["dgz_top_m"] = round(float(hf[m].min())), round(float(hf[m].max()))
        out["dgz_depth_m"] = out["dgz_top_m"] - out["dgz_bottom_m"]
        out["dgz_rh"] = round(float(np.mean(100 * _es(tdf[m]) / _es(tf[m]))), 0)

    # Kuchera uses the warmest temperature below 500 mb; we use the wet bulb so dry, evaporatively
    # cooled columns get a ratio consistent with the precip-type call above
    out["kuchera_ratio"] = kuchera(float(tw.max()) + 273.15)
    out["saturated_layer"] = int(bool(np.any((t - td) <= 2.0)))
    return out
