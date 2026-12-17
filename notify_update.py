#!/usr/bin/env python3
"""
Push a short plain-language summary after a scheduled update (phone via ntfy, plus a Windows pop-up
if turned on). Settings live in alerts_config.json:

  "update_pushes": true            pushes after the 8:30 balloon runs and 1:30 model refreshes
  "update_pushes_hourly": false    also push after every hourly refresh
  "update_popups": false           also show a Windows pop-up for these summaries
  "dashboard_url": ""              link opened when you tap the push (auto-detected from GitHub)

Usage (the run files call this):
  python notify_update.py --kind balloon --log collector.log
  python notify_update.py --kind models  --log models.log
  python notify_update.py --kind hourly  --log alerts.log
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

import alerts as A

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"


def _load(path: Path):
    try:
        return json.loads(path.read_text())
    except Exception:
        return {}


def _local(t=None) -> str:
    t = pd.Timestamp(t) if t is not None else pd.Timestamp.now(tz="UTC")
    t = (t.tz_localize("UTC") if t.tzinfo is None else t).tz_convert("America/Chicago")
    return f"{t.hour % 12 or 12}:{t:%M} {'AM' if t.hour < 12 else 'PM'}"


def _runlbl(iso) -> str:
    return f"{pd.Timestamp(iso):%H}Z"


def dashboard_url(cfg) -> str:
    if cfg.get("dashboard_url"):
        return cfg["dashboard_url"]
    try:
        url = subprocess.run(["git", "-C", str(HERE / "site"), "remote", "get-url", "origin"],
                             capture_output=True, text=True, timeout=10).stdout.strip()
        # https://github.com/<user>/<repo>.git -> https://<user>.github.io/<repo>/
        parts = url.rstrip("/").removesuffix(".git").split("/")
        if "github.com" in url and len(parts) >= 2:
            return f"https://{parts[-2].lower()}.github.io/{parts[-1]}/"
    except Exception:
        pass
    return ""


# --------------------------------------------------------------------------
# Pieces of the message
# --------------------------------------------------------------------------
def line_now() -> str | None:
    now = _load(DATA / "now_obs.json").get("Olathe")
    if not now or now.get("temp_f") is None:
        return None
    feels = f", feels {now['feels_f']}°" if now.get("feels_f") not in (None, now.get("temp_f")) else ""
    return f"Now: Olathe {now['temp_f']}°F, {now.get('text', '').lower() or 'n/a'}{feels}"


def line_today() -> str | None:
    p = (_load(DATA / "nws_forecast.json").get("Olathe") or {}).get("periods") or []
    if not p:
        return None
    a = p[0]
    kind = "high" if a.get("is_day") else "low"
    pop = f", {a['pop']}% chance of precip" if a.get("pop") else ""
    return f"{a['name']}: {a['short'].lower()}, {kind} {a['temp_f']}°{pop} (NWS)"


def line_alerts() -> str:
    al = _load(DATA / "alerts_active.json").get("alerts", [])
    if not al:
        return "Alerts: none"
    return f"Alerts ({len(al)}): " + "; ".join(a["title"] for a in al[:3])


def lines_balloon() -> list[str]:
    out = []
    path = DATA / "sounding_summary.csv"
    if not path.exists():
        return out
    s = pd.read_csv(path)
    obs = s[s["source"] == "observed"].sort_values("valid_utc")
    if obs.empty:
        return ["Balloon: no sounding yet"]
    o = obs.iloc[-1]
    t = pd.Timestamp(o["valid_utc"])
    if t < pd.Timestamp.now(tz="UTC") - timedelta(hours=14):
        out.append(f"Balloon: newest is {t:%HZ %b %d}; this time's isn't posted yet (will retry)")
    else:
        lvl = ""
        f = DATA / "soundings" / f"{o['point']}_observed_{t:%Y%m%d%H}.csv"
        if f.exists():
            lvl = f" · {len(pd.read_csv(f))} levels"
        bits = [f"Balloon {t:%HZ}{lvl}"]
        pt = o.get("ptype_sounding")
        if isinstance(pt, str) and pt:
            bits.append(f"profile supports {pt} if anything falls" + ("" if o.get("saturated_layer") == 1 else " (column dry)"))
        sev = [x for x, k, th in (("MLCAPE", "mlcape", 1000), ("STP", "stp", 1), ("SCP", "scp", 4))
               if pd.notna(o.get(k)) and o.get(k) >= th]
        bits.append(f"severe ingredients: {', '.join(sev)}" if sev else "no severe ingredients")
        out.append(" · ".join(bits))
        h = s[(s["source"] == "HRRR") & (s["point"] == o["point"]) & (s["valid_utc"] == o["valid_utc"]) & (s["fxx"] == 0)]
        if len(h) and pd.notna(o.get("t850_c")):
            out.append(f"HRRR vs balloon at 850 mb: {h.iloc[0]['t850_c'] - o['t850_c']:+.1f} °C, "
                       f"500 mb: {h.iloc[0]['t500_c'] - o['t500_c']:+.1f} °C")
    return out


def lines_outlook(fresh_hours: float | None = None) -> list[str]:
    parts = []
    odir = DATA / "outlook"
    for m in ("HRRR", "GFS", "ECMWF", "RRFS", "RAP"):
        files = sorted(odir.glob(f"{m}_*.csv"))
        if not files:
            continue
        f = files[-1]
        new = fresh_hours is None or (datetime.now().timestamp() - f.stat().st_mtime) < fresh_hours * 3600
        if not new:
            continue
        d = pd.read_csv(f)
        q, sn = d["qpf_total_in"].iloc[-1], d["snowk_total_in"].iloc[-1]
        txt = "dry" if q < 0.01 else f'{q:.2f}" precip' + (f', {sn:.1f}" snow' if sn >= 0.1 else "")
        parts.append(f"{m} {_runlbl(d['run_utc'].iloc[0])}: {txt}")
    if not parts:
        return ["No new model runs since the last update"] if fresh_hours else []
    return ["Next 48 h at Olathe: " + " · ".join(parts)]


def line_sim(fresh_hours: float | None = None) -> str | None:
    idx = _load(DATA / "sim" / "index.json").get("models", {})
    if not idx:
        return None
    if fresh_hours is not None:
        built = _load(DATA / "sim" / "index.json").get("built")
        if not built or pd.Timestamp(built) < pd.Timestamp.now(tz="UTC") - timedelta(hours=fresh_hours):
            return None
    return "Simulation: " + ", ".join(f"{m} {_runlbl(v['run'])}" for m, v in idx.items())


def line_errors(log: Path | None, hours: float) -> str | None:
    if not log or not log.exists():
        return None
    cutoff = datetime.now() - timedelta(hours=hours)
    n = 0
    for ln in log.read_text(errors="ignore").splitlines()[-600:]:
        if " ERROR " in ln:
            try:
                if datetime.strptime(ln[:19], "%Y-%m-%d %H:%M:%S") >= cutoff:
                    n += 1
            except ValueError:
                pass
    return f"⚠ {n} error(s) this run, see {log.name}" if n else None


# --------------------------------------------------------------------------
def build(kind: str, log: Path | None) -> tuple[str, str, str]:
    when = _local()
    if kind == "balloon":
        title = f"Timberwolf Wx · {when} update: balloon + models"
        body = [line_now(), line_today(), *lines_balloon(), *lines_outlook(), line_sim(), line_alerts(),
                line_errors(log, 4)]
        level = "advisory"
    elif kind == "models":
        title = f"Timberwolf Wx · {when} update: fresh model runs"
        body = [*lines_outlook(fresh_hours=2), line_sim(fresh_hours=2), line_now(), line_alerts(),
                line_errors(log, 2)]
        level = "info"
    else:
        title = f"Timberwolf Wx · {when} hourly update"
        body = [line_now(), line_today(), line_alerts(), line_errors(log, 1)]
        level = "info"
    return title, "\n".join(b for b in body if b), level


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kind", choices=["balloon", "models", "hourly"], required=True)
    ap.add_argument("--log", type=Path)
    ap.add_argument("--dry-run", action="store_true", help="Print the message instead of sending it")
    args = ap.parse_args(argv)
    cfg = A.load_config()
    for k, v in (("update_pushes", True), ("update_pushes_hourly", False), ("update_popups", False), ("dashboard_url", "")):
        if k not in cfg:  # add new settings to the user's file once
            cfg[k] = v
            conf = json.loads(A.CONFIG.read_text()) if A.CONFIG.exists() else {}
            conf[k] = v
            A.CONFIG.write_text(json.dumps(conf, indent=2))
    if not cfg.get("update_pushes") or (args.kind == "hourly" and not cfg.get("update_pushes_hourly")):
        return 0
    if A.pc_stands_down() and not args.dry_run:
        print("notify_update: cloud is on, the cloud sends update pushes (skipping on this PC)")
        return 0
    log = HERE / args.log if args.log and not args.log.is_absolute() else args.log
    title, body, level = build(args.kind, log)
    url = dashboard_url(cfg)
    if args.dry_run:
        print(title, "\n" + body, "\nlink:", url)
        return 0
    try:
        A.ntfy(cfg, title, body, level, click=url)
    except Exception as exc:
        print(f"notify_update: push failed: {exc}")
    if cfg.get("update_popups"):
        try:
            A.windows_popup(title, body.split("\n")[0] if body else "")
        except Exception:
            pass
    print(f"notify_update: sent '{title}'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
