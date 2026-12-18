#!/usr/bin/env python3
"""
Download the Storm Prediction Center's severe weather outlooks for days 1-3 (risk categories, tornado / hail /
wind chances, and the "significant" hatched areas) plus each day's plain-English summary, and save them as
data/spc_outlook.json. The website reads that file to show the risk for Olathe/Gardner and any added city.

Runs every hour in the cloud (SPC updates day 1 five times a day, days 2-3 twice). If SPC can't be reached,
the previous file is kept.
"""
from __future__ import annotations

import html
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

import requests

log = logging.getLogger("spc_outlook")
HERE = Path(__file__).resolve().parent
OUT = HERE / "data" / "spc_outlook.json"
BASE = "https://www.spc.noaa.gov/products/outlook/"
UA = {"User-Agent": "TimberwolfWx (github.com/Emmithan/timberwolf-wx)"}
LAYERS = {1: ["cat", "torn", "hail", "wind"], 2: ["cat", "torn", "hail", "wind", "prob", "sigprob"], 3: ["cat", "prob", "sigprob"]}
KEEP = ("LABEL", "LABEL2", "fill", "stroke", "VALID", "EXPIRE", "ISSUE", "DN")


def rnd(c):
    return [rnd(x) for x in c] if isinstance(c, list) and c and isinstance(c[0], list) else [round(c[0], 3), round(c[1], 3)]


def layer(day: int, kind: str) -> list | None:
    try:
        r = requests.get(f"{BASE}day{day}otlk_{kind}.nolyr.geojson", headers=UA, timeout=30)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        feats = []
        for f in r.json().get("features", []):
            g = f.get("geometry")
            if not g or g.get("type") not in ("Polygon", "MultiPolygon"):
                continue
            p = f.get("properties", {})
            feats.append({"p": {k: p[k] for k in KEEP if k in p}, "g": {"type": g["type"], "coordinates": rnd(g["coordinates"])}})
        return feats
    except Exception as e:
        log.warning("day %d %s: %s", day, kind, e)
        return None


def summary(day: int) -> str:
    """The '...SUMMARY...' paragraph from the outlook text."""
    try:
        r = requests.get(f"{BASE}day{day}otlk.html", headers=UA, timeout=30)
        r.raise_for_status()
        text = html.unescape(re.sub(r"<[^>]+>", "", r.text))
        m = re.search(r"\.\.\.SUMMARY\.\.\.\s*(.+?)(?:\n\s*\n|\n\.\.\.)", text, re.S)
        return re.sub(r"\s+", " ", m.group(1)).strip()[:900] if m else ""
    except Exception as e:
        log.warning("day %d summary: %s", day, e)
        return ""


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    old = {}
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text())
        except Exception:
            old = {}
    days, got = {}, 0
    for d, kinds in LAYERS.items():
        day = {"summary": summary(d)}
        for k in kinds:
            f = layer(d, k)
            if f is not None:
                day[k] = f
                got += 1
        if "cat" not in day and str(d) in old.get("days", {}):      # keep the last good copy of a day we couldn't get
            day = old["days"][str(d)]
        days[str(d)] = day
    if not got and old:
        log.warning("SPC unreachable; keeping the previous outlook file")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"fetched": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "days": days}, separators=(",", ":")))
    log.info("saved SPC outlooks (%d layers, %.0f KB)", got, OUT.stat().st_size / 1024)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
