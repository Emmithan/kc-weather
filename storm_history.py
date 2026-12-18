#!/usr/bin/env python3
"""
Storm history: every tornado, hail (1"+) and damaging wind report in the U.S. since the 1950s, cut into small
1-degree map tiles (data/storms/<lat>_<lon>.json) so the website only loads the few tiles around a location.

Sources (NOAA Storm Prediction Center):
  * the official severe weather database (tornado tracks since 1950, hail/wind since 1955), released each spring
    for the year before; checked for a newer release once a month
  * the daily storm report files for everything since the database ends (preliminary), filled in a few
    hundred days per run until caught up, then one new day per run

Runs in the twice-daily balloon/model runs. Working files go in data/storms_src/ (not published).
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import logging
import re
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

log = logging.getLogger("storm_history")
HERE = Path(__file__).resolve().parent
TILES, SRC = HERE / "data" / "storms", HERE / "data" / "storms_src"
WCM = "https://www.spc.noaa.gov/wcm/"
DAILY = "https://www.spc.noaa.gov/climo/reports/{:%y%m%d}_rpts_filtered.csv"
UA = {"User-Agent": "TimberwolfWx (github.com/Emmithan/timberwolf-wx)"}
DAYS_PER_RUN = 300


def get(url: str, timeout=120) -> bytes | None:
    try:
        r = requests.get(url, headers=UA, timeout=timeout)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.content
    except Exception as e:
        log.warning("%s: %s", url, e)
        return None


def as_text(blob: bytes) -> str:
    if blob[:2] == b"PK":
        z = zipfile.ZipFile(io.BytesIO(blob))
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        blob = z.read(name)
    return blob.decode("latin-1")


def find_db_files() -> dict[str, tuple[int, str]]:
    """The newest tornado / hail / wind database files linked from the SPC data page (or guessed by name)."""
    found: dict[str, tuple[int, str]] = {}
    page = get(WCM, 60)
    links = re.findall(r'href="([^"]+\.(?:csv|zip))"', page.decode("latin-1")) if page else []
    for kind, pat in (("torn", r"(\d{4})-(\d{4})_(?:actual|all)_tornadoes\.csv(?:\.zip)?$"), ("hail", r"(\d{4})-(\d{4})_hail\.csv(?:\.zip)?$"),
                      ("wind", r"(\d{4})-(\d{4})_wind\.csv(?:\.zip)?$")):
        for href in links:
            m = re.search(pat, href)
            if m and (kind not in found or int(m.group(2)) > found[kind][0]):
                found[kind] = (int(m.group(2)), requests.compat.urljoin(WCM, href))
    yr = date.today().year
    for kind, names in (("torn", ["1950-{y}_actual_tornadoes.csv", "1950-{y}_all_tornadoes.csv"]), ("hail", ["1955-{y}_hail.csv.zip", "1955-{y}_hail.csv"]),
                        ("wind", ["1955-{y}_wind.csv.zip", "1955-{y}_wind.csv"])):
        if kind in found:
            continue
        for y in range(yr - 1, yr - 5, -1):                  # page layout changed? try the usual names
            for n in names:
                url = WCM + "data/" + n.format(y=y)
                try:
                    if requests.head(url, headers=UA, timeout=30).status_code == 200:
                        found[kind] = (y, url)
                        break
                except Exception:
                    pass
            if kind in found:
                break
    return found


def f(row, k, default=None):
    try:
        v = float(row.get(k, ""))
        return default if v == -9 else v
    except ValueError:
        return default


def load_db(files) -> tuple[dict, int]:
    ev = {"t": [], "h": [], "w": []}
    end = min(y for y, _ in files.values())
    seen = set()
    for kind, (y, url) in files.items():
        blob = get(url, 300)
        if not blob:
            raise RuntimeError(f"couldn't download {url}")
        for row in csv.DictReader(io.StringIO(as_text(blob))):
            yr = int(f(row, "yr", 0))
            if yr > end:                                       # keep all three hazards on the same last year
                continue
            ymd = int(f(row, "yr")) * 10000 + int(f(row, "mo")) * 100 + int(f(row, "dy"))
            la, lo = f(row, "slat"), f(row, "slon")
            if not la or not lo or not (17 < la < 72) or not (-180 < lo < -60):
                continue
            if kind == "torn":
                if str(row.get("sg", "1")).strip() == "2":   # per-state pieces of a long track; the whole track is in its own row
                    continue
                key = (row.get("om"), yr)
                if key in seen:
                    continue
                seen.add(key)
                el, eo = f(row, "elat") or la, f(row, "elon") or lo
                if not el or not eo or abs(el - la) > 5:
                    el, eo = la, lo
                ev["t"].append([ymd, int(f(row, "mag", -1) if f(row, "mag") is not None else -1), round(la, 3), round(lo, 3), round(el, 3), round(eo, 3),
                                round(f(row, "len", 0) or 0, 1), int(f(row, "wid", 0) or 0), int(f(row, "fat", 0) or 0), int(f(row, "inj", 0) or 0)])
            elif kind == "hail":
                s = f(row, "mag")
                if s and s >= 1:
                    ev["h"].append([ymd, round(s, 2), round(la, 3), round(lo, 3)])
            else:
                kt = f(row, "mag")
                mt = str(row.get("mt", "")).strip().upper()
                ev["w"].append([ymd, round(kt * 1.15078) if kt else 0, round(la, 3), round(lo, 3), 1 if mt.startswith("M") else 0])
    log.info("database through %d: %d tornadoes, %d hail, %d wind", end, len(ev["t"]), len(ev["h"]), len(ev["w"]))
    return ev, end


def daily(day: date) -> dict | None:
    blob = get(DAILY.format(day), 40)
    if blob is None:
        return None
    ev, kind = {"t": [], "h": [], "w": []}, None
    for row in csv.reader(io.StringIO(blob.decode("latin-1"))):
        if not row:
            continue
        if row[0] == "Time":
            kind = {"F_Scale": "t", "Size": "h", "Speed": "w"}.get(row[1])
            continue
        if not kind or len(row) < 7:
            continue
        try:
            la, lo = float(row[5]), float(row[6])
        except ValueError:
            continue
        lo = -abs(lo) if lo > 0 and lo > 60 else lo
        ymd = day.year * 10000 + day.month * 100 + day.day
        if kind == "t":
            ev["t"].append([ymd, -1, la, lo, la, lo, 0, 0, 0, 0])
        elif kind == "h":
            try:
                s = float(row[1]) / 100
            except ValueError:
                continue
            if s >= 1:
                ev["h"].append([ymd, round(s, 2), la, lo])
        else:
            try:
                mph = int(float(row[1]))
            except ValueError:
                mph = 0
            ev["w"].append([ymd, mph, la, lo, 0])
    return ev


def tiles_for(rec, kind):
    if kind != "t":
        yield (int(rec[2] // 1), int(rec[3] // 1))
        return
    la, lo, el, eo = rec[2:6]
    n = max(1, int(max(abs(el - la), abs(eo - lo)) / 0.25))
    seen = set()
    for i in range(n + 1):
        t = (int((la + (el - la) * i / n) // 1), int((lo + (eo - lo) * i / n) // 1))
        if t not in seen:
            seen.add(t)
            yield t


def write_tiles(db, recent):
    out = defaultdict(lambda: {"t": [], "h": [], "w": []})
    for src, flag in ((db, 0), (recent, 1)):
        for kind in ("t", "h", "w"):
            for rec in src.get(kind, []):
                for t in tiles_for(rec, kind):
                    out[t][kind].append(rec + [flag] if kind == "t" else rec)
    TILES.mkdir(parents=True, exist_ok=True)
    for old in TILES.glob("*.json"):
        old.unlink()
    for (la, lo), d in out.items():
        (TILES / f"{la}_{lo}.json").write_text(json.dumps(d, separators=(",", ":")))
    log.info("wrote %d storm tiles", len(out))


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    SRC.mkdir(parents=True, exist_ok=True)
    st_path, db_path, rc_path = SRC / "state.json", SRC / "db.json.gz", SRC / "recent.json.gz"
    state = json.loads(st_path.read_text()) if st_path.exists() else {}
    db = json.loads(gzip.decompress(db_path.read_bytes())) if db_path.exists() else None
    recent = json.loads(gzip.decompress(rc_path.read_bytes())) if rc_path.exists() else {"t": [], "h": [], "w": [], "days": []}
    changed = False
    today = datetime.now(timezone.utc).date()

    # 1. the official database: on first run, then look for a newer release once a month
    if db is None or (today - date.fromisoformat(state.get("db_checked", "2000-01-01"))).days >= 30:
        files = find_db_files()
        state["db_checked"] = today.isoformat()
        newest = min((y for y, _ in files.values()), default=0) if len(files) == 3 else 0
        if newest and (db is None or newest > state.get("db_end", 0)):
            try:
                db, end = load_db(files)
                state["db_end"] = end
                db_path.write_bytes(gzip.compress(json.dumps(db, separators=(",", ":")).encode()))
                recent = {k: [r for r in v if r[0] // 10000 > end] for k, v in recent.items() if k != "days"}
                recent["days"] = []                                # rebuilt below from the days after the new database
                changed = True
            except Exception as e:
                log.exception("database download failed: %s", e)
        elif len(files) < 3:
            log.warning("couldn't find all three SPC database files: %s", files)
    if db is None:
        log.warning("no storm database yet; skipping")
        st_path.write_text(json.dumps(state))
        return 0

    # 2. daily reports since the database ends
    done = set(recent.get("days", []))
    start = date(state["db_end"] + 1, 1, 1)
    todo = [start + timedelta(days=i) for i in range((today - start).days) if (start + timedelta(days=i)).isoformat() not in done]
    todo = sorted(todo, reverse=True)[:DAYS_PER_RUN]               # newest first, so "the last time" is right from the start
    for day in todo:
        ev = daily(day)
        if ev is None and (today - day).days < 3:
            continue                                               # yesterday's file may not be final yet
        if ev:
            for k in ("t", "h", "w"):
                recent[k].extend(ev[k])
        done.add(day.isoformat())
        changed = True
    # re-check the last 3 days every run (reports keep coming in for a day or two)
    for i in (1, 2, 3):
        day = today - timedelta(days=i)
        if day < start:
            continue
        ev = daily(day)
        if ev is not None:
            ymd = day.year * 10000 + day.month * 100 + day.day
            for k in ("t", "h", "w"):
                recent[k] = [r for r in recent[k] if r[0] != ymd] + ev[k]
            done.add(day.isoformat())
            changed = True
    recent["days"] = sorted(done)
    rc_path.write_bytes(gzip.compress(json.dumps(recent, separators=(",", ":")).encode()))
    left = (today - start).days - len(done)
    log.info("daily reports since %s: %d days saved, %d still to fetch", start, len(done), max(0, left))
    state["recent_through"] = max(done) if done else None
    st_path.write_text(json.dumps(state))
    if changed or not any(TILES.glob("*.json")):
        write_tiles(db, recent)
        (TILES / "meta.json").write_text(json.dumps({"db_end": state["db_end"], "recent_through": state.get("recent_through"),
                                                     "built": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
