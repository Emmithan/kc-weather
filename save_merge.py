#!/usr/bin/env python3
"""
Lets the hourly run and the balloon/model runs work at the same time without overwriting each other's data.

  python save_merge.py pull          before building the site in an hourly run: bring in the newest balloon/model
                                     data a heavy run may have saved since this run started
  python save_merge.py push LANE     save this run's data: fetch the newest saved data, lay this run's results
                                     over it, merge shared logs line by line, and push (retries if another run
                                     saved in between). LANE is "light" (hourly) or "heavy" (balloon/models).

Light runs only own the hourly files (current conditions, NWS forecast, alerts, the Timberwolf record);
heavy runs own everything else (soundings, model data, charts, outlook, simulation).
"""
from __future__ import annotations

import csv
import io
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
LATEST = ROOT / ".latest_data"
LIGHT = {"nws_forecast.json", "now_obs.json", "alerts_active.json", "alerts_state.json", "tw_forecasts.csv", "catchup_state.json", "spc_outlook.json", "sky_data.json"}
MERGE = {"alerts_state.json", "tw_forecasts.csv"}


def sh(*args, cwd=ROOT, check=True):
    return subprocess.run(args, cwd=cwd, check=check, capture_output=True, text=True)


def fetch_latest() -> str | None:
    sh("git", "worktree", "remove", "--force", str(LATEST), check=False)
    shutil.rmtree(LATEST, ignore_errors=True)
    sh("git", "worktree", "prune", check=False)
    if sh("git", "fetch", "-q", "--depth", "1", "origin", "data", check=False).returncode != 0:
        return None
    sha = sh("git", "rev-parse", "FETCH_HEAD").stdout.strip()
    sh("git", "worktree", "add", "-q", "--detach", str(LATEST), sha)
    return sha


def files(d: Path) -> dict[str, Path]:
    return {p.relative_to(d).as_posix(): p for p in d.rglob("*") if p.is_file() and ".git" not in p.relative_to(d).parts}


def merge_alerts(mine: Path, theirs: Path, out: Path):
    try:
        a = json.loads(mine.read_text())
        b = json.loads(theirs.read_text())
    except Exception:
        shutil.copy2(mine, out)
        return
    if isinstance(a, list) and isinstance(b, list):
        seen, merged = set(), []
        for x in b + a:
            k = json.dumps(x, sort_keys=True)
            if k not in seen:
                seen.add(k)
                merged.append(x)
        out.write_text(json.dumps(merged, indent=1))
    elif isinstance(a, dict) and isinstance(b, dict):
        out.write_text(json.dumps({**b, **a}, indent=1))
    else:
        shutil.copy2(mine, out)


def merge_tw(mine: Path, theirs: Path, out: Path):
    rows, cols = {}, None
    for path in (theirs, mine):              # mine second: newer values win, but a filled-in "obs" is never lost
        try:
            r = csv.DictReader(io.StringIO(path.read_text()))
        except Exception:
            continue
        cols = cols or r.fieldnames
        for row in r:
            k = (row.get("issued"), row.get("target"), row.get("kind"))
            old = rows.get(k)
            if old and old.get("obs") and not row.get("obs"):
                row["obs"] = old["obs"]
            rows[k] = row
    if not cols:
        shutil.copy2(mine, out)
        return
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for k in sorted(rows, key=lambda k: tuple(x or "" for x in k)):
        w.writerow(rows[k])
    out.write_text(buf.getvalue())


def pull():
    if not fetch_latest():
        print("save_merge pull: no saved data yet")
        return
    n = 0
    for rel, p in files(LATEST).items():
        if rel in LIGHT:
            continue
        dst = DATA / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dst)
        n += 1
    print(f"save_merge pull: refreshed {n} balloon/model files from the newest save")


def push(lane: str, run_id: str, label: str):
    # the save this run started from; if someone saved since, their hourly files are newer than ours
    start = sh("git", "rev-parse", "HEAD", cwd=DATA, check=False).stdout.strip()
    for attempt in range(4):
        sha = fetch_latest()
        keep_theirs_light = lane == "heavy" and sha and start and sha != start
        target = LATEST if sha else DATA
        if sha:
            mine, theirs = files(DATA), files(LATEST)
            for rel, p in mine.items():
                if lane != "heavy" and rel not in LIGHT:
                    continue
                if keep_theirs_light and rel in LIGHT and rel not in MERGE and rel in theirs:
                    continue
                dst = LATEST / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                if rel in MERGE and rel in theirs:
                    (merge_alerts if rel.endswith(".json") else merge_tw)(p, theirs[rel], dst)
                else:
                    shutil.copy2(p, dst)
            if lane == "heavy":                # heavy runs also prune old charts and soundings
                for rel, p in theirs.items():
                    if rel not in mine and rel not in LIGHT:
                        p.unlink()
        sh("git", "checkout", "-q", "--orphan", f"save-{run_id}-{attempt}", cwd=target)
        sh("git", "add", "-A", cwd=target)
        msg = f"Data {datetime.now(timezone.utc):%Y-%m-%dT%H:%MZ} ({label})"
        sh("git", "-c", "user.name=Timberwolf Wx bot", "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
           "commit", "-qm", msg, cwd=target, check=False)
        lease = [f"--force-with-lease=refs/heads/data:{sha}"] if sha else ["-f"]
        r = sh("git", "push", "-q", *lease, "origin", "HEAD:refs/heads/data", cwd=target, check=False)
        if r.returncode == 0:
            print(f"save_merge push: saved ({lane} lane, attempt {attempt + 1})")
            return
        print(f"save_merge push: another run saved first, merging again ({r.stderr.strip()[:200]})")
        time.sleep(8)
    sys.exit("save_merge push: could not save after 4 tries")


if __name__ == "__main__":
    if sys.argv[1:2] == ["pull"]:
        pull()
    elif sys.argv[1:2] == ["push"]:
        lane = sys.argv[2] if len(sys.argv) > 2 else "light"
        push(lane, sys.argv[3] if len(sys.argv) > 3 else "local", sys.argv[4] if len(sys.argv) > 4 else lane)
    else:
        sys.exit(__doc__)
