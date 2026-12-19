#!/usr/bin/env python3
"""
Data for the "Sky tonight" section, saved as data/sky_data.json every hour:
  * the International Space Station's orbit (TLE from CelesTrak), so the page can work out visible passes anywhere
  * NOAA Space Weather Prediction Center Kp index: the last day observed + the 3-day forecast (aurora chances)
Anything that can't be downloaded keeps its previous value.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import requests

log = logging.getLogger("sky_data")
OUT = Path(__file__).resolve().parent / "data" / "sky_data.json"
UA = {"User-Agent": "TimberwolfWx (github.com/Emmithan/timberwolf-wx)"}
TLE_URLS = ["https://celestrak.org/NORAD/elements/gp.php?CATNR=25544&FORMAT=TLE",
            "https://celestrak.com/NORAD/elements/gp.php?CATNR=25544&FORMAT=TLE"]
KP_URL = "https://services.swpc.noaa.gov/products/noaa-planetary-k-index-forecast.json"


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def tle():
    for url in TLE_URLS:
        try:
            r = requests.get(url, headers=UA, timeout=30)
            r.raise_for_status()
            lines = [l.strip() for l in r.text.splitlines() if l.strip()]
            l1 = next(l for l in lines if l.startswith("1 "))
            l2 = next(l for l in lines if l.startswith("2 "))
            return {"name": "ISS", "l1": l1, "l2": l2, "fetched": now()}
        except Exception as e:
            log.warning("TLE %s: %s", url, e)
    return None


def kp():
    """Rows come as lists (with a header row) or as objects, depending on the SWPC product version."""
    try:
        r = requests.get(KP_URL, headers=UA, timeout=30)
        r.raise_for_status()
        rows, out = r.json(), []
        if rows and isinstance(rows[0], list):
            head = [str(h).lower() for h in rows[0]]
            rows = [dict(zip(head, x)) for x in rows[1:]]
        for x in rows:
            t, v = x.get("time_tag"), x.get("kp")
            try:
                v = float(v)
            except (TypeError, ValueError):
                continue
            kind = str(x.get("observed", "")).lower()
            out.append({"t": str(t).replace(" ", "T")[:16] + "Z", "kp": round(v, 2), "obs": kind in ("observed", "estimated")})
        return {"rows": out, "fetched": now()} if out else None
    except Exception as e:
        log.warning("Kp: %s", e)
        return None


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    old = {}
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text())
        except Exception:
            old = {}
    d = {"tle": tle() or old.get("tle"), "kp": kp() or old.get("kp")}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(d, separators=(",", ":")))
    log.info("sky data: TLE %s, Kp rows %s", "ok" if d["tle"] else "missing", len((d["kp"] or {}).get("rows", [])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
