"""
Weather model settings and point extraction for the sounding collector.

Each model is downloaded with Herbie from NOAA / ECMWF open data. Only the
fields we need are downloaded (Herbie grabs them field by field), then the
values at each point are pulled out.

Models:
  HRRR   3 km,  hourly runs (48 h at 00/06/12/18Z, else 18 h)
  RAP    13 km, hourly runs (51 h at 03/09/15/21Z, else 21 h)
  RRFS   3 km,  hourly runs (84 h at 00/06/12/18Z, else 18 h); replaced the NAM in Nov 2026
  GFS    0.25 deg global, 00/06/12/18Z runs, 384 h
  ECMWF  IFS open data on the 0.25 deg grid, 00/12Z to 240 h, 06/18Z to 90 h
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

log = logging.getLogger("sounding_collector")

KT_PER_MS = 1.943844
MPH_PER_MS = 2.23694

# Pressure levels from 100 to 1000 mb (skips the stratosphere levels GFS has)
_NCEP_LEVELS = r"(?:[1-9]\d{2}|1000) mb"


def _ncep_sfc(mslp_names: str, extra: tuple = ()) -> str:
    return "|".join([*extra,
        ":TMP:2 m above ground", ":DPT:2 m above ground", ":RH:2 m above ground",
        ":UGRD:10 m above ground", ":VGRD:10 m above ground", ":GUST:surface",
        f":(?:{mslp_names}):mean sea level", ":PRES:surface", ":PRATE:surface",
        r":APCP:surface:0-\d+ (?:hour|day) acc",
        ":CRAIN:surface", ":CSNOW:surface", ":CFRZR:surface", ":CICEP:surface",
        ":TCDC:entire atmosphere", ":LCDC:low cloud layer", ":MCDC:middle cloud layer",
        ":HCDC:high cloud layer", ":PWAT:entire atmosphere", ":CAPE:surface", ":CIN:surface",
        ":REFC:entire atmosphere", ":VIS:surface",
    ])


@dataclass(frozen=True)
class Model:
    name: str          # name used in file names and the dashboard
    herbie: str        # Herbie model id
    prs_product: str
    sfc_product: str
    prs_search: str
    sfc_search: str
    color: str
    herbie_kw: dict = field(default_factory=dict)

    def max_lead(self, run: datetime) -> int:
        h = run.hour
        if self.name == "HRRR":
            return 48 if h % 6 == 0 else 18
        if self.name == "RAP":
            return 51 if h in (3, 9, 15, 21) else 21
        if self.name == "RRFS":
            return 84 if h % 6 == 0 else 18
        if self.name == "GFS":
            return 384 if h % 6 == 0 else -1
        if self.name == "ECMWF":
            return 240 if h in (0, 12) else (90 if h in (6, 18) else -1)
        return -1

    def has_lead(self, run: datetime, fxx: int) -> bool:
        if self.name == "ECMWF" and fxx > 144 and fxx % 6:
            return False
        if self.name == "ECMWF" and fxx % 3:
            return False
        return 0 <= fxx <= self.max_lead(run)


MODELS: dict[str, Model] = {
    "HRRR": Model("HRRR", "hrrr", "prs", "sfc",
                  rf":(?:HGT|TMP|DPT|RH|UGRD|VGRD|VVEL):{_NCEP_LEVELS}:",
                  _ncep_sfc("MSLMA", (r":ASNOW:surface:0-\d+ (?:hour|day) acc",)), "#ff9f1c"),
    "RAP": Model("RAP", "rap", "awp130pgrb", "awp130pgrb",
                 rf":(?:HGT|TMP|DPT|RH|UGRD|VGRD|VVEL):{_NCEP_LEVELS}:",
                 _ncep_sfc("MSLMA|PRMSL"), "#e377c2"),
    "RRFS": Model("RRFS", "rrfs", "prslev", "2dfld",
                  rf":(?:HGT|TMP|DPT|RH|UGRD|VGRD|VVEL):{_NCEP_LEVELS}:",
                  _ncep_sfc("MSLMA|PRMSL|MSLET"), "#1f77b4", {"domain": "conus"}),
    "GFS": Model("GFS", "gfs", "pgrb2.0p25", "pgrb2.0p25",
                 rf":(?:HGT|TMP|RH|UGRD|VGRD|VVEL):{_NCEP_LEVELS}:",
                 _ncep_sfc("PRMSL"), "#2ca02c"),
    "ECMWF": Model("ECMWF", "ifs", "oper", "oper",
                   r"^:(?:gh|t|r|u|v|w):\d+:pl:",
                   r"^:(?:2t|2d|10u|10v|msl|sp|tp|tcwv|10fg|ptype|mucape|tcc|lcc|mcc|hcc):sfc:",
                   "#9467bd", {"resolution": "0p25"}),
}

# ECMWF precipitation-type codes
_ECMWF_PTYPE = {1: "rain", 3: "freezing rain", 4: "freezing rain", 5: "snow", 6: "snow",
                7: "rain", 8: "sleet", 12: "freezing rain"}


# --------------------------------------------------------------------------
def _herbie(model: Model, run: datetime, product: str, fxx: int):
    from herbie import Herbie
    kw = dict(model=model.herbie, product=product, fxx=fxx, verbose=False, **model.herbie_kw)
    if model.name in ("HRRR", "RAP"):
        kw["priority"] = ["aws", "google", "nomads", "azure"]
    elif model.name in ("RRFS", "GFS"):
        kw["priority"] = ["aws", "nomads", "google", "azure"]
    return Herbie(run.replace(tzinfo=None), **kw)


def _as_list(obj):
    return obj if isinstance(obj, list) else [obj]


def _fix_lon(lon):
    return np.where(lon > 180, lon - 360, lon)


def select_point(ds, lat: float, lon: float):
    """Nearest grid point to (lat, lon), for 2-D (Lambert) or 1-D (lat/lon) grids."""
    la, lo = ds["latitude"], ds["longitude"]
    if la.ndim == 2:
        lat2, lon2 = la.values, _fix_lon(lo.values)
        d2 = (lat2 - lat) ** 2 + ((lon2 - lon) * math.cos(math.radians(lat))) ** 2
        iy, ix = np.unravel_index(np.argmin(d2), d2.shape)
        return ds.isel({la.dims[0]: int(iy), la.dims[1]: int(ix)})
    iy = int(np.abs(la.values - lat).argmin())
    ix = int(np.abs(_fix_lon(lo.values) - lon).argmin())
    return ds.isel({la.dims[0]: iy, lo.dims[0]: ix})


def _point_lon(col) -> float:
    return float(_fix_lon(np.asarray(float(col["longitude"]))))


def rotate_to_earth(u, v, lon: float, attrs: dict):
    """Turn grid-relative winds on a Lambert grid into true east/north winds."""
    if attrs.get("GRIB_gridType") != "lambert" or not attrs.get("GRIB_uvRelativeToGrid", 1):
        return u, v
    lov = float(attrs.get("GRIB_LoVInDegrees", 262.5))
    lov = lov - 360 if lov > 180 else lov
    lat1 = math.radians(float(attrs.get("GRIB_Latin1InDegrees", 38.5)))
    lat2 = math.radians(float(attrs.get("GRIB_Latin2InDegrees", math.degrees(lat1))))
    if abs(lat1 - lat2) < 1e-6:
        cone = math.sin(lat1)
    else:
        cone = (math.log(math.cos(lat1)) - math.log(math.cos(lat2))) / (
            math.log(math.tan(math.pi / 4 + lat2 / 2)) - math.log(math.tan(math.pi / 4 + lat1 / 2)))
    a = math.radians(cone * (lon - lov))
    return math.cos(a) * u + math.sin(a) * v, -math.sin(a) * u + math.cos(a) * v


def uv_to_dir_speed(u, v):
    return (np.degrees(np.arctan2(-u, -v)) + 360) % 360, np.hypot(u, v)


# --------------------------------------------------------------------------
# Soundings
# --------------------------------------------------------------------------
def fetch_sounding(model: Model, run: datetime, fxx: int, points) -> dict:
    import pandas as pd
    H = _herbie(model, run, model.prs_product, fxx)
    dsets = _as_list(H.xarray(model.prs_search, remove_grib=True))
    ds = next(d for d in dsets if "isobaricInhPa" in d.dims or "isobaricInhPa" in d.coords)
    log.debug("%s grid: %s", model.name, ds["u"].attrs.get("GRIB_gridType"))
    names = {"gh": "height_m", "t": "temp_c", "dpt": "dewpoint_c", "r": "rh_pct",
             "u": "u", "v": "v", "w": "omega_pa_s"}
    out = {}
    for pt in points:
        col = select_point(ds, pt.lat, pt.lon)
        lev = np.atleast_1d(col["isobaricInhPa"].values).astype(float)
        df = pd.DataFrame({"pressure_hpa": lev})
        for var, name in names.items():
            if var in col:
                df[name] = np.atleast_1d(col[var].values).astype(float)
        for c in ("temp_c", "dewpoint_c"):
            if c in df:
                df[c] = df[c] - 273.15
        if "dewpoint_c" not in df and "rh_pct" in df:
            import metpy.calc as mpcalc
            from metpy.units import units
            rh = np.clip(df["rh_pct"].values, 1, 100)
            df["dewpoint_c"] = mpcalc.dewpoint_from_relative_humidity(
                units.Quantity(df["temp_c"].values, "degC"), units.Quantity(rh, "percent")).m
        ue, ve = rotate_to_earth(df.pop("u").values, df.pop("v").values, _point_lon(col), ds["u"].attrs)
        d, s = uv_to_dir_speed(ue, ve)
        df["wind_dir_deg"] = d.round(0)
        df["wind_speed_kt"] = (s * KT_PER_MS).round(1)
        out[pt.name] = df[df["pressure_hpa"] >= 100].sort_values("pressure_hpa", ascending=False).reset_index(drop=True)
    return out


# --------------------------------------------------------------------------
# Surface
# --------------------------------------------------------------------------
def fetch_surface(model: Model, run: datetime, fxx: int, points) -> dict:
    H = _herbie(model, run, model.sfc_product, fxx)
    dsets = _as_list(H.xarray(model.sfc_search, remove_grib=True))
    return {pt.name: _surface_at_point(dsets, pt) for pt in points}


def _surface_at_point(datasets, pt) -> dict:
    raw, units_, attrs_uv, plon = {}, {}, {}, None
    for ds in datasets:
        col = select_point(ds, pt.lat, pt.lon)
        if plon is None:
            plon = _point_lon(col)
        for var in col.data_vars:
            key = var if var not in raw else f"{var}_{col[var].attrs.get('GRIB_stepType', 'x')}"
            try:
                raw[key] = float(np.ravel(col[var].values)[0])
            except (TypeError, ValueError):
                continue
            units_[key] = col[var].attrs.get("units", col[var].attrs.get("GRIB_units", ""))
            if var in ("u10", "v10"):
                attrs_uv = col[var].attrs

    def get(*keys):
        for k in keys:
            if k in raw and not math.isnan(raw[k]):
                return raw[k]
        return np.nan

    s = {}
    t2, d2 = get("t2m"), get("d2m")
    s["temp_2m_f"] = (t2 - 273.15) * 9 / 5 + 32
    s["dewpoint_2m_f"] = (d2 - 273.15) * 9 / 5 + 32
    rh = get("r2")
    if math.isnan(rh) and not (math.isnan(t2) or math.isnan(d2)):
        es = lambda T: 6.112 * math.exp(17.67 * (T - 273.15) / (T - 29.65))
        rh = 100 * es(d2) / es(t2)
    s["rh_2m_pct"] = rh
    u, v = get("u10"), get("v10")
    if not (math.isnan(u) or math.isnan(v)):
        ue, ve = rotate_to_earth(u, v, plon, attrs_uv)
        d, spd = uv_to_dir_speed(ue, ve)
        s["wind_dir_10m_deg"] = round(float(d))
        s["wind_speed_10m_mph"] = float(spd) * MPH_PER_MS
    s["wind_gust_mph"] = get("gust", "fg10", "i10fg", "gust_max") * MPH_PER_MS
    s["mslp_hpa"] = get("mslma", "prmsl", "mslet", "msl") / 100
    s["surface_pressure_hpa"] = get("sp") / 100
    s["precip_rate_in_hr"] = get("prate") * 3600 / 25.4
    tp = get("tp")
    s["qpf_in"] = tp * 1000 / 25.4 if units_.get("tp") == "m" else tp / 25.4
    if "ptype" in raw:
        pt_ = _ECMWF_PTYPE.get(int(round(raw["ptype"])), "none") if not math.isnan(raw["ptype"]) else "none"
        for name, key in (("rain", "ptype_rain"), ("snow", "ptype_snow"),
                          ("freezing rain", "ptype_freezing_rain"), ("sleet", "ptype_sleet")):
            s[key] = 1.0 if pt_ == name else 0.0
    else:
        s["ptype_rain"], s["ptype_snow"] = get("crain"), get("csnow")
        s["ptype_freezing_rain"], s["ptype_sleet"] = get("cfrzr"), get("cicep")
    for key, src in (("cloud_total_pct", "tcc"), ("cloud_low_pct", "lcc"),
                     ("cloud_mid_pct", "mcc"), ("cloud_high_pct", "hcc")):
        val = get(src)
        s[key] = val * 100 if units_.get(src) in ("(0 - 1)", "0-1", "1") or (not math.isnan(val) and val <= 1.0 and val > 0 and units_.get(src) != "%") else val
    s["precipitable_water_in"] = get("pwat", "tcwv") / 25.4
    s["asnow_in"] = get("asnow") * 39.37  # model's own accumulated snowfall (HRRR)
    s["sbcape_jkg"] = get("cape", "mucape")
    s["sbcin_jkg"] = get("cin")
    s["composite_reflectivity_dbz"] = get("refc")
    s["visibility_mi"] = get("vis") / 1609.34

    try:
        import metpy.calc as mpcalc
        from metpy.units import units
        T, Td = units.Quantity(t2, "K"), units.Quantity(d2, "K")
        p = units.Quantity(get("sp"), "Pa")
        s["theta_e_2m_k"] = float(np.ravel(mpcalc.equivalent_potential_temperature(p, T, Td).m)[0])
        wind = units.Quantity(s.get("wind_speed_10m_mph", np.nan), "mph")
        app = mpcalc.apparent_temperature(T, units.Quantity(rh, "percent"), wind, mask_undefined=False)
        s["feels_like_f"] = float(np.ravel(app.to("degF").m)[0])
    except Exception as exc:
        log.debug("Derived surface calc failed: %s", exc)

    return {k: (round(v, 2) if isinstance(v, float) and not math.isnan(v) else v) for k, v in s.items()}
