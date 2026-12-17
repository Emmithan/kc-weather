#!/usr/bin/env python3
"""
Self-healing for the cloud schedule. GitHub sometimes delays, skips or cancels a scheduled run
(with one run at a time, a newer queued run replaces an older waiting one). Each hourly run calls
this first; it prints the kind of run that's actually needed:

  balloon  - the latest 00Z/12Z Topeka balloon (and its model soundings) isn't saved yet
  models   - the 48-hour outlook / simulation haven't been refreshed in over 15 hours
  hourly   - nothing missed

Each missed item is retried at most twice, so a balloon that never launched doesn't cause
a heavy run every hour.
"""
from __future__ import annotations

import csv
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
STATE = DATA / "catchup_state.json"


def latest_balloon_due(now: datetime) -> datetime:
    """Newest 00Z/12Z launch that should be available by now (data posts ~1.5-2 h after launch)."""
    t = now - timedelta(hours=2)
    return t.replace(hour=0 if t.hour < 12 else 12, minute=0, second=0, microsecond=0)


def have_balloon(when: datetime) -> bool:
    path = DATA / "sounding_summary.csv"
    if not path.exists():
        return False
    key = when.strftime("%Y-%m-%dT%H:%M")
    with path.open(newline="") as f:
        for row in csv.DictReader(f):
            if row.get("source") == "observed" and (row.get("valid_utc") or "").startswith(key):
                return True
    return False


def newest_outlook(now: datetime) -> datetime | None:
    runs = []
    for p in (DATA / "outlook").glob("*_*.csv"):
        m = re.search(r"_(\d{10})\.csv$", p.name)
        if m:
            runs.append(datetime.strptime(m.group(1), "%Y%m%d%H").replace(tzinfo=timezone.utc))
    return max(runs) if runs else None


def main() -> str:
    now = datetime.now(timezone.utc)
    try:
        state = json.loads(STATE.read_text())
    except Exception:
        state = {}

    def allowed(kind: str, target: str) -> bool:
        s = state.get(kind) or {}
        tries = s.get("tries", 0) if s.get("target") == target else 0
        if tries >= 2:
            return False
        state[kind] = {"target": target, "tries": tries + 1, "at": now.isoformat()}
        return True

    need = "hourly"
    due = latest_balloon_due(now)
    if not have_balloon(due) and allowed("balloon", due.isoformat()):
        need = "balloon"
    else:
        last = newest_outlook(now)
        if (last is None or now - last > timedelta(hours=15)) and allowed("models", (last or now).isoformat()):
            need = "models"
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(state, indent=1))
    except Exception:
        pass
    print(f"catch-up check: latest balloon due {due:%m/%d %HZ} -> {'saved' if have_balloon(due) else 'missing'}; running: {need}", file=sys.stderr)
    return need


if __name__ == "__main__":
    print(main())
