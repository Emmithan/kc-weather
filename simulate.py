#!/usr/bin/env python3
"""
Model "simulation window": hour-by-hour map frames for the KC region.

For the newest run of each model it downloads, every hour (ECMWF every 3 h) for 24 h:
  simulated radar (composite reflectivity), precipitation type, 2 m temperature,
  10 m wind and gusts
then crops to the KC region, puts it on a Web-Mercator grid (so it lines up with
the street map) and saves transparent PNG frames plus an index for the dashboard:

  data/sim/<MODEL>/<layer>_fNN.png      layer = radar, ptype, temp, wind
  data/sim/index.json

Usage:
  python simulate.py                       # HRRR RRFS RAP GFS ECMWF, next 24 h
  python simulate.py --models HRRR --hours 18
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import shutil
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore")

import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import BoundaryNorm, ListedColormap  # noqa: E402
from scipy.ndimage import gaussian_filter, zoom  # noqa: E402
from scipy.spatial import cKDTree  # noqa: E402

from models import MODELS, _as_list, _herbie  # noqa: E402
from outlook import find_latest_run  # noqa: E402

log = logging.getLogger("sounding_collector")
HERE = Path(__file__).resolve().parent

# KC region (south, west, north, east)
BOUNDS = (37.0, -97.2, 40.8, -92.4)
NX = 200                     # output width in grid cells (~2.4 km)
SCALE = 3                    # PNG pixels per grid cell (smooth, crisp lines)
OLATHE = (38.8814, -94.8191)
GARDNER = (38.8108, -94.9272)

_NCEP_SIM = "|".join([":REFC:entire atmosphere", ":TMP:2 m above ground", ":UGRD:10 m above ground",
                      ":VGRD:10 m above ground", ":GUST:surface", ":CRAIN:surface", ":CSNOW:surface",
                      ":CFRZR:surface", ":CICEP:surface", ":PRATE:surface"])
SIM_SEARCH = {"ECMWF": r"^:(?:2t|10u|10v|10fg|ptype|tprate|tp):sfc:"}
STEP = {"ECMWF": 3}
# Extra smoothing for coarser models (grid spacing vs. our ~2.4 km map grid)
SMOOTH = {"HRRR": 1.0, "RRFS": 1.0, "RAP": 1.6, "GFS": 2.6, "ECMWF": 2.6}
_smooth = 1.0


# --------------------------------------------------------------------------
# Web-Mercator target grid
# --------------------------------------------------------------------------
def _merc_y(lat):
    return np.log(np.tan(np.pi / 4 + np.radians(lat) / 2))


def target_grid():
    s, w, n, e = BOUNDS
    lons = np.linspace(w, e, NX)
    ys = np.linspace(_merc_y(n), _merc_y(s), int(round(NX * (_merc_y(n) - _merc_y(s)) / np.radians(e - w))))
    lats = np.degrees(2 * np.arctan(np.exp(ys)) - np.pi / 2)
    return np.meshgrid(lons, lats)  # rows go north -> south (image order)


class Regridder:
    """Nearest-neighbour from a model grid (Lambert or lat/lon) onto the target grid."""

    def __init__(self, ds, tlon, tlat):
        la, lo = ds["latitude"].values, ds["longitude"].values
        lo = np.where(lo > 180, lo - 360, lo)
        if la.ndim == 1:
            lo, la = np.meshgrid(lo, la)
        s, w, n, e = BOUNDS
        m = (la > s - 1) & (la < n + 1) & (lo > w - 1) & (lo < e + 1)
        self.idx_src = np.flatnonzero(m.ravel())
        c = math.cos(math.radians((s + n) / 2))
        tree = cKDTree(np.c_[la.ravel()[self.idx_src], lo.ravel()[self.idx_src] * c])
        d, nn = tree.query(np.c_[tlat.ravel(), tlon.ravel() * c], k=4)
        w = 1.0 / np.maximum(d, 1e-6) ** 2
        self.w = w / w.sum(axis=1, keepdims=True)
        self.take4 = self.idx_src[nn]
        self.take = self.take4[:, 0]
        self.shape = tlat.shape
        self.lon_src = lo.ravel()[self.take].reshape(self.shape)

    def __call__(self, arr):
        """Smooth blend of the 4 nearest model points (inverse-distance weighted)."""
        a = np.asarray(arr, dtype=float).ravel()
        vals = a[self.take4]
        ok = np.isfinite(vals)
        w = np.where(ok, self.w, 0)
        out = (np.where(ok, vals, 0) * w).sum(axis=1) / np.maximum(w.sum(axis=1), 1e-9)
        out[w.sum(axis=1) == 0] = np.nan
        return out.reshape(self.shape)


# --------------------------------------------------------------------------
# Colors
# --------------------------------------------------------------------------
RADAR_LEVELS = [5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75]
RADAR_COLORS = ["#04e9e7", "#019ff4", "#0300f4", "#02fd02", "#01c501", "#008e00", "#fdf802", "#e5bc00",
                "#fd9500", "#fd0000", "#d40000", "#bc0000", "#f800fd", "#9854c6"]
PTYPE_SCALES = {  # light -> heavy, by reflectivity 10..50 dBZ
    "rain": ["#b7f0b1", "#6fd36a", "#2ea52c", "#16761a", "#0b4f10"],
    "snow": ["#c6e3ff", "#8ec5ff", "#4c97f0", "#2463c9", "#123f8f"],
    "mix": ["#f7c6f2", "#ec93e3", "#d45ccb", "#a8329f", "#741e6c"],      # sleet / snow-sleet
    "frz": ["#ffc6c6", "#ff8f9e", "#f2556c", "#c92a44", "#8f1027"],      # freezing rain
}
TEMP_LEVELS = list(range(-20, 105, 5))


def _temp_cmap():
    base = matplotlib.colormaps["turbo"].resampled(len(TEMP_LEVELS) - 1)
    return ListedColormap([base(i) for i in range(base.N)])


def up(field, sigma=0.9, fill=None):
    """Lightly smooth, then upsample to the PNG's pixel grid so color edges come out rounded."""
    sigma = sigma * _smooth
    f = np.asarray(field, dtype=float)
    if fill is not None:
        f = np.where(np.isfinite(f), f, fill)
    return zoom(gaussian_filter(f, sigma), SCALE, order=1)


def _px(shape):
    """Pixel-centre coordinates (in grid-cell units) for an upsampled field."""
    h, w = shape
    return np.meshgrid((np.arange(w) + 0.5) / SCALE, (np.arange(h) + 0.5) / SCALE)


def _figure(shape):
    h, w = shape
    fig = plt.figure(figsize=(w * SCALE / 100, h * SCALE / 100), dpi=100)
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, w)
    ax.set_ylim(h, 0)
    ax.axis("off")
    fig.patch.set_alpha(0)
    return fig, ax


def _save(fig, path):
    fig.savefig(path, transparent=True)
    plt.close(fig)


def draw_radar(dbz, path):
    fig, ax = _figure(dbz.shape)
    z = np.ma.masked_less(up(dbz, fill=-10), 5)
    cmap = ListedColormap(RADAR_COLORS)
    ax.imshow(z, cmap=cmap, norm=BoundaryNorm(RADAR_LEVELS, cmap.N), interpolation="nearest",
              extent=(0, dbz.shape[1], dbz.shape[0], 0), alpha=0.85)
    _save(fig, path)


def draw_ptype(dbz, ind, path):
    """ind: {1 rain, 2 snow, 3 sleet/mix, 4 freezing rain: fraction field 0..1 on the target grid}."""
    fig, ax = _figure(dbz.shape)
    z = up(dbz, fill=-10)
    codes = sorted(ind)
    stack = np.stack([up(ind[c], sigma=1.2, fill=0) for c in codes])
    kind = np.array(codes)[np.argmax(stack, axis=0)]
    rgba = np.zeros(z.shape + (4,))
    bins = np.clip(((z - 10) / 10).astype(int), 0, 4)
    for code, name in ((1, "rain"), (2, "snow"), (3, "mix"), (4, "frz")):
        cols = np.array([matplotlib.colors.to_rgba(c) for c in PTYPE_SCALES[name]])
        m = (kind == code) & (z >= 8)
        rgba[m] = cols[bins[m]]
    rgba[..., 3] *= 0.9
    ax.imshow(rgba, interpolation="nearest", extent=(0, dbz.shape[1], dbz.shape[0], 0))
    _save(fig, path)


def draw_temp(tf, path):
    fig, ax = _figure(tf.shape)
    cmap = _temp_cmap()
    t = up(tf, sigma=1.2)
    xx, yy = _px(t.shape)
    ax.contourf(xx, yy, t, levels=TEMP_LEVELS, cmap=cmap, norm=BoundaryNorm(TEMP_LEVELS, cmap.N),
                extend="both", alpha=0.55)
    cs = ax.contour(xx, yy, t, levels=[32], colors="#ffffff", linewidths=2.2)
    try:
        ax.clabel(cs, fmt="32°F", fontsize=9, colors="#ffffff")
    except Exception:
        pass
    _save(fig, path)


def draw_wind(u_mph, v_mph, gust_mph, path):
    fig, ax = _figure(gust_mph.shape)
    g = up(gust_mph, sigma=1.2)
    gx, gy = _px(g.shape)
    yy, xx = np.mgrid[0:gust_mph.shape[0], 0:gust_mph.shape[1]] + 0.5
    lv = [10, 15, 20, 25, 30, 35, 40, 45, 50, 60, 70]
    cmap = ListedColormap(["#2b3a4a", "#2f5d73", "#2f8a8a", "#3aa76d", "#9ac53b", "#e0c431",
                           "#f08b2d", "#e5512b", "#c22a52", "#8e2a8f"])
    ax.contourf(gx, gy, g, levels=lv, cmap=cmap, norm=BoundaryNorm(lv, cmap.N), extend="max", alpha=0.55)
    k = max(1, gust_mph.shape[1] // 18)
    sl = (slice(k // 2, None, k), slice(k // 2, None, k))
    spd = np.hypot(u_mph, v_mph)
    # quiver's default angles="uv" draws in screen space (+v = up), so north-pointing v stays positive
    ax.quiver(xx[sl], yy[sl], u_mph[sl] / np.maximum(spd[sl], 1), v_mph[sl] / np.maximum(spd[sl], 1),
              color="white", scale=26, width=0.0035, headwidth=4, alpha=0.9, pivot="middle")
    _save(fig, path)


# --------------------------------------------------------------------------
# Download one frame
# --------------------------------------------------------------------------
def _pick(dsets, *names, prefer_instant=True):
    found = []
    for ds in dsets:
        for n in names:
            if n in ds.data_vars:
                found.append(ds[n])
    if not found:
        return None
    if prefer_instant:
        inst = [f for f in found if f.attrs.get("GRIB_stepType") == "instant"]
        if inst:
            return inst[0]
    return found[0]


ECMWF_PTYPE = {1: 1, 3: 4, 4: 4, 5: 2, 6: 2, 7: 3, 8: 3, 12: 4}


def frame(model, run, fxx, grid, rg_holder):
    H = _herbie(model, run, model.sfc_product, fxx)
    dsets = _as_list(H.xarray(SIM_SEARCH.get(model.name, _NCEP_SIM), remove_grib=True))
    if rg_holder.get("rg") is None:
        rg_holder["rg"] = Regridder(dsets[0], *grid)
    rg = rg_holder["rg"]
    out = {}

    t = _pick(dsets, "t2m")
    if t is not None:
        out["temp_f"] = (rg(t.values) - 273.15) * 9 / 5 + 32
    u, v = _pick(dsets, "u10"), _pick(dsets, "v10")
    if u is not None and v is not None:
        uu, vv = rg(u.values), rg(v.values)
        if u.attrs.get("GRIB_gridType") == "lambert" and u.attrs.get("GRIB_uvRelativeToGrid", 1):
            uu, vv = _rotate_field(uu, vv, rg.lon_src, u.attrs)  # grid-relative -> true north
        out["u_mph"], out["v_mph"] = uu * 2.23694, vv * 2.23694
    g = _pick(dsets, "gust", "fg10", "i10fg")
    if g is not None:
        out["gust_mph"] = rg(g.values) * 2.23694

    refc = _pick(dsets, "refc")
    if refc is not None:
        out["dbz"] = rg(refc.values)
        out["radar_estimated"] = False
    else:  # ECMWF: estimate reflectivity from precipitation rate (Marshall-Palmer Z = 200 R^1.6)
        pr = _pick(dsets, "tprate")
        if pr is not None:
            r_mmh = np.clip(rg(pr.values) * 3600, 0, None)
            with np.errstate(divide="ignore"):
                out["dbz"] = np.where(r_mmh > 0.05, 10 * np.log10(200 * r_mmh ** 1.6), -10)
            out["radar_estimated"] = True

    ind = None
    pt = _pick(dsets, "ptype")
    if pt is not None:  # ECMWF codes -> one 0/1 field per type on the model grid, then blend
        codes = np.nan_to_num(pt.values).round().astype(int)
        mapped = np.vectorize(lambda c: ECMWF_PTYPE.get(int(c), 0))(codes)
        ind = {k: rg((mapped == k).astype(float)) for k in (1, 2, 3, 4)}
    else:
        cr, cs = _pick(dsets, "crain"), _pick(dsets, "csnow")
        cf, ci = _pick(dsets, "cfrzr"), _pick(dsets, "cicep")
        if cr is not None and cs is not None:
            r_, s_ = (cr.values >= 1).astype(float), (cs.values >= 1).astype(float)
            i_ = (ci.values >= 1).astype(float) if ci is not None else np.zeros_like(r_)
            f_ = (cf.values >= 1).astype(float) if cf is not None else np.zeros_like(r_)
            mix = np.maximum(i_, r_ * s_)                     # sleet, or rain+snow together
            ind = {1: rg(r_ * (1 - s_) * (1 - f_)), 2: rg(s_ * (1 - r_) * (1 - i_)), 3: rg(mix), 4: rg(f_)}
    if ind is not None:
        out["ptype_ind"] = ind
    return out


def _rotate_field(u, v, lon, attrs):
    lov = float(attrs.get("GRIB_LoVInDegrees", 262.5))
    lov = lov - 360 if lov > 180 else lov
    lat1 = math.radians(float(attrs.get("GRIB_Latin1InDegrees", 38.5)))
    cone = math.sin(lat1)
    a = np.radians(cone * (lon - lov))
    return np.cos(a) * u + np.sin(a) * v, -np.sin(a) * u + np.cos(a) * v


def _cell(grid, lat, lon):
    tlon, tlat = grid
    d = (tlat - lat) ** 2 + ((tlon - lon) * math.cos(math.radians(lat))) ** 2
    return np.unravel_index(np.argmin(d), d.shape)


def _val(arr, ij, nd=0):
    if arr is None:
        return None
    v = float(arr[ij])
    return None if math.isnan(v) else round(v, nd)


PTYPE_NAMES = {0: "none", 1: "rain", 2: "snow", 3: "sleet/mix", 4: "freezing rain"}


# --------------------------------------------------------------------------
def build_model(model, run, hours, outdir, grid):
    global _smooth
    _smooth = SMOOTH.get(model.name, 1.0)
    mdir = outdir / model.name
    tmp = outdir / f".{model.name}_new"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    step = STEP.get(model.name, 1)
    rg_holder, frames = {}, []
    ij_o, ij_g = _cell(grid, *OLATHE), _cell(grid, *GARDNER)
    est = False
    for fxx in range(0, hours + 1, step):
        if not model.has_lead(run, fxx):
            continue
        try:
            f = frame(model, run, fxx, grid, rg_holder)
        except Exception as exc:
            log.warning("Sim %s f%02d failed: %s", model.name, fxx, exc)
            continue
        layers = []
        if "dbz" in f:
            draw_radar(f["dbz"], tmp / f"radar_f{fxx:02d}.png")
            layers.append("radar")
            est = est or f.get("radar_estimated", False)
            if "ptype_ind" in f:
                draw_ptype(f["dbz"], f["ptype_ind"], tmp / f"ptype_f{fxx:02d}.png")
                layers.append("ptype")
        if "temp_f" in f:
            draw_temp(f["temp_f"], tmp / f"temp_f{fxx:02d}.png")
            layers.append("temp")
        if "gust_mph" in f and "u_mph" in f:
            draw_wind(f["u_mph"], f["v_mph"], f["gust_mph"], tmp / f"wind_f{fxx:02d}.png")
            layers.append("wind")

        def spot(ij):
            wind = None
            if "u_mph" in f:
                u, v = float(f["u_mph"][ij]), float(f["v_mph"][ij])
                wind = {"dir": round((math.degrees(math.atan2(-u, -v)) + 360) % 360), "mph": round(math.hypot(u, v))}
            return {"temp_f": _val(f.get("temp_f"), ij), "dbz": _val(f.get("dbz"), ij),
                    "ptype": (PTYPE_NAMES.get(max(f["ptype_ind"], key=lambda k: f["ptype_ind"][k][ij]), "none")
                              if "dbz" in f and float(f["dbz"][ij]) >= 8 else "none") if "ptype_ind" in f else None,
                    "gust_mph": _val(f.get("gust_mph"), ij), "wind": wind}

        frames.append({"fxx": fxx, "valid": (run + timedelta(hours=fxx)).isoformat(), "layers": layers,
                       "olathe": spot(ij_o), "gardner": spot(ij_g)})
        log.info("Sim %s %s f%02d: %s", model.name, run.strftime("%m/%d %HZ"), fxx, ", ".join(layers))
    if not frames:
        shutil.rmtree(tmp, ignore_errors=True)
        return None
    shutil.rmtree(mdir, ignore_errors=True)
    tmp.rename(mdir)
    return {"run": run.isoformat(), "step": step, "frames": frames, "radar_estimated": est}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", nargs="*", default=["HRRR", "RRFS", "RAP", "GFS", "ECMWF"], type=str.upper,
                    choices=list(MODELS))
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--force", action="store_true", help="Rebuild even if this run is already built")
    ap.add_argument("--outdir", type=Path, default=HERE / "data")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    sdir = args.outdir / "sim"
    sdir.mkdir(parents=True, exist_ok=True)
    ipath = sdir / "index.json"
    index = json.loads(ipath.read_text()) if ipath.exists() else {}
    index["bounds"] = BOUNDS
    index.setdefault("models", {})
    grid = target_grid()
    now = datetime.now(timezone.utc)
    for mname in args.models:
        model = MODELS[mname]
        run = find_latest_run(model, args.hours, now)
        if run is None:
            log.error("Sim: no %s run found reaching %d h", mname, args.hours)
            continue
        if not args.force and index["models"].get(mname, {}).get("run") == run.isoformat() and (sdir / mname).exists():
            log.info("Sim %s %s already built", mname, run.strftime("%m/%d %HZ"))
            continue
        res = build_model(model, run, args.hours, sdir, grid)
        if res:
            index["models"][mname] = res
            index["built"] = datetime.now(timezone.utc).isoformat()
            ipath.write_text(json.dumps(index))
    log.info("Simulation index: %s", ", ".join(f"{m} {len(v['frames'])} frames" for m, v in index["models"].items()))


if __name__ == "__main__":
    main()
