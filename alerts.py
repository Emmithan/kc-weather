#!/usr/bin/env python3
"""
Weather alerts for Olathe / Gardner.

Checks:
  1. NWS watches, warnings and advisories (api.weather.gov) for Olathe and Gardner
  2. Winter weather in the 48-hour model outlook (freezing rain, sleet, snow >= threshold)
  3. Severe-weather ingredients in the newest balloon / HRRR soundings (MLCAPE, STP, SCP)
  4. Big model misses against the balloon (850 mb temp) or the airports (2 m temp)

Sends each NEW alert once by:
  - Windows pop-up notification
  - phone push through ntfy (set "ntfy_topic" in alerts_config.json and subscribe to it in the ntfy app)
and saves data/alerts_active.json so the dashboard can show a banner.

Settings: alerts_config.json (created with defaults on first run).

Usage:
  python alerts.py            # check and notify
  python alerts.py --test     # send one test notification to every enabled channel
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

log = logging.getLogger("sounding_collector")
HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
CONFIG = HERE / "alerts_config.json"

DEFAULTS = {
    "windows_popup": True,
    "ntfy_topic": "",                  # e.g. "olathe-wx-<something-random>"; empty = phone push off
    "ntfy_server": "https://ntfy.sh",
    "nws_alerts": True,
    "winter_outlook": True,
    "snow_threshold_in": 1.0,          # Kuchera snow total in the 48 h outlook
    "severe": True,
    "mlcape_threshold": 1000,
    "stp_threshold": 1.0,
    "scp_threshold": 4.0,
    "model_miss": True,
    "miss_850_temp_c": 3.0,
    "miss_sfc_temp_f": 8.0,
    "places": {"Olathe": [38.8814, -94.8191], "Gardner": [38.8108, -94.9272]},
}
HEADERS = {"User-Agent": "(KC sounding collector, personal weather project)", "Accept": "application/geo+json"}


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG.exists():
        cfg.update(json.loads(CONFIG.read_text()))
    else:
        CONFIG.write_text(json.dumps(DEFAULTS, indent=2))
        log.info("Created %s with default settings", CONFIG.name)
    # In the cloud (GitHub Actions) the private settings come from secrets / environment
    if os.environ.get("TW_NTFY_TOPIC"):
        cfg["ntfy_topic"] = os.environ["TW_NTFY_TOPIC"]
    if os.environ.get("TW_DASHBOARD_URL"):
        cfg["dashboard_url"] = os.environ["TW_DASHBOARD_URL"]
    return cfg


def in_cloud() -> bool:
    return os.environ.get("GITHUB_ACTIONS") == "true"


def pc_stands_down() -> bool:
    """After cloud_setup.py, the cloud sends pushes and publishes; the PC copy stays quiet."""
    return (HERE / ".cloud_enabled").exists() and not in_cloud()


def _now():
    return datetime.now(timezone.utc)


def _lt(t) -> str:
    """'Wed 3 PM' in Central time (works on Windows too)."""
    t = pd.Timestamp(t)
    t = (t.tz_localize("UTC") if t.tzinfo is None else t).tz_convert("America/Chicago")
    return f"{t:%a} {t.hour % 12 or 12} {'AM' if t.hour < 12 else 'PM'}"


# --------------------------------------------------------------------------
# Checks. Each returns a list of dicts: id, level (warning/watch/advisory/info), title, message, until
# --------------------------------------------------------------------------
def check_nws(cfg) -> list[dict]:
    found = {}
    for place, (lat, lon) in cfg["places"].items():
        r = requests.get(f"https://api.weather.gov/alerts/active?point={lat},{lon}", headers=HEADERS, timeout=30)
        r.raise_for_status()
        for f in r.json().get("features", []):
            p = f["properties"]
            aid = "nws-" + p["id"].split("/")[-1]
            ev = p.get("event", "")
            level = "warning" if "Warning" in ev else "watch" if "Watch" in ev else "advisory"
            if aid in found:
                found[aid]["places"].append(place)
                continue
            found[aid] = {"id": aid, "level": level, "title": ev, "places": [place],
                          "message": p.get("headline") or p.get("description", "")[:300],
                          "until": p.get("ends") or p.get("expires"), "source": "National Weather Service"}
    for a in found.values():
        a["title"] = f'{a["title"]} ({" & ".join(a.pop("places"))})'
    return list(found.values())


def check_winter(cfg) -> list[dict]:
    """One alert per precip type per day, listing the models that show it."""
    hits = {}  # (kind, date) -> list of (model, text, until)
    for model in sorted({f.stem.split("_")[0] for f in (DATA / "outlook").glob("*.csv")}):
        df = pd.read_csv(sorted((DATA / "outlook").glob(f"{model}_*.csv"))[-1])
        if df.empty:
            continue
        run, until = df["run_utc"].iloc[0], df["valid_utc"].iloc[-1]
        wet = df[df["qpf_step_in"].fillna(0) >= 0.01]
        for kind in ("freezing rain", "sleet"):
            h = wet[wet["model_ptype"].fillna("").str.contains(kind)]
            if len(h):
                t = h["valid_utc"].iloc[0]
                hits.setdefault((kind, _ldate(t)), []).append(
                    (model, f"{model}: from {_lt(t)}, {h['qpf_step_in'].sum():.2f}\" liquid", until))
        snow = df["snowk_total_in"].iloc[-1]
        if snow >= cfg["snow_threshold_in"]:
            first = df[df["snowk_step_in"].fillna(0) > 0]
            t = first["valid_utc"].iloc[0] if len(first) else df["valid_utc"].iloc[-1]
            hits.setdefault(("snow", _ldate(t)), []).append(
                (model, f"{model}: {snow:.1f}\" Kuchera ({df['snow10_total_in'].iloc[-1]:.1f}\" at 10:1)", until))
    out = []
    for (kind, day), lst in hits.items():
        models = ", ".join(m for m, _, _ in lst)
        title = (f"{kind.capitalize()} possible at Olathe ({day})" if kind != "snow"
                 else f"Snow ≥ {cfg['snow_threshold_in']:g}\" possible at Olathe ({day})")
        out.append({"id": f"winter-{kind}-{day}", "level": "watch", "title": f"{title}: {models}",
                    "message": "; ".join(t for _, t, _ in lst) + ".", "until": max(u for _, _, u in lst),
                    "source": "Model outlook"})
    return out


def _ldate(t) -> str:
    t = pd.Timestamp(t)
    t = (t.tz_localize("UTC") if t.tzinfo is None else t).tz_convert("America/Chicago")
    return f"{t:%a %b} {t.day}"


def _runlbl(iso):
    t = pd.Timestamp(iso)
    return f"{t:%HZ} {t:%b} {t.day} run"


def check_severe(cfg) -> list[dict]:
    path = DATA / "sounding_summary.csv"
    if not path.exists():
        return []
    s = pd.read_csv(path)
    s["t"] = pd.to_datetime(s["valid_utc"], utc=True)
    recent = s[(s["t"] >= _now() - timedelta(hours=24)) & (s["point"] == "KTOP")]
    recent = recent[(recent["source"] == "observed") | ((recent["source"] == "HRRR") & (recent["fxx"].fillna(0) == 0))]
    out = []
    for valid, grp in recent.groupby("valid_utc"):
        parts, worst = [], []
        for _, r in grp.iterrows():
            hits = []
            if r.get("mlcape", 0) >= cfg["mlcape_threshold"]:
                hits.append(f"MLCAPE {r['mlcape']:.0f}")
            if r.get("stp", 0) >= cfg["stp_threshold"]:
                hits.append(f"STP {r['stp']:.1f}")
            if r.get("scp", 0) >= cfg["scp_threshold"]:
                hits.append(f"SCP {r['scp']:.1f}")
            if hits:
                who = "Balloon" if r["source"] == "observed" else "HRRR"
                parts.append(f"{who}: {', '.join(hits)}, 0-6 km shear {r.get('shear_0_6km', float('nan')):.0f} kt, "
                             f"0-1 km SRH {r.get('srh_0_1km', float('nan')):.0f}")
                worst += hits
        if parts:
            t = grp["t"].iloc[0]
            out.append({"id": f"severe-{valid}", "level": "watch",
                        "title": f"Severe ingredients near KC ({_lt(t)}): {', '.join(dict.fromkeys(worst))}",
                        "message": "; ".join(parts) + ".", "until": (t + timedelta(hours=12)).isoformat(),
                        "source": "Topeka sounding"})
    return out


def check_misses(cfg) -> list[dict]:
    out = []
    path = DATA / "sounding_summary.csv"
    if path.exists():
        s = pd.read_csv(path)
        s["t"] = pd.to_datetime(s["valid_utc"], utc=True)
        s = s[(s["t"] >= _now() - timedelta(hours=24)) & (s["point"] == "KTOP")]
        obs = s[s["source"] == "observed"].set_index("valid_utc")
        for valid, grp in s[s["source"] != "observed"].groupby("valid_utc"):
            if valid not in obs.index:
                continue
            o = obs.loc[valid, "t850_c"]
            grp = grp.assign(err=grp["t850_c"] - o)
            bad = grp[grp["err"].abs() >= cfg["miss_850_temp_c"]].sort_values("err", key=abs, ascending=False)
            if len(bad):
                t = grp["t"].iloc[0]
                lst = [f"{r['source']} {int(r['fxx'])} h {r['err']:+.1f}" for _, r in bad.head(5).iterrows()]
                out.append({"id": f"miss850-{valid}", "level": "info",
                            "title": f"{len(bad)} forecast(s) missed Topeka's 850 mb temp by ≥ {cfg['miss_850_temp_c']:g} °C",
                            "message": f"Balloon {o:.1f} °C at {_lt(t)}. Worst: {', '.join(lst)} °C.",
                            "until": (t + timedelta(hours=24)).isoformat(), "source": "Verification"})
    path = DATA / "surface_verification.csv"
    if path.exists():
        v = pd.read_csv(path)
        v["t"] = pd.to_datetime(v["valid_utc"], utc=True)
        v = v[(v["t"] >= _now() - timedelta(hours=24)) & v["err_temp_f"].notna()]
        for valid, grp in v.groupby("valid_utc"):
            bad = grp[grp["err_temp_f"].abs() >= cfg["miss_sfc_temp_f"]].sort_values("err_temp_f", key=abs, ascending=False)
            if len(bad):
                t = grp["t"].iloc[0]
                lst = [f"{r['model']} {r['fxx']} h at {r['station']} {r['err_temp_f']:+.0f}" for _, r in bad.head(5).iterrows()]
                out.append({"id": f"misssfc-{valid}", "level": "info",
                            "title": f"{len(bad)} forecast(s) missed airport temps by ≥ {cfg['miss_sfc_temp_f']:g} °F",
                            "message": f"At {_lt(t)}. Worst: {', '.join(lst)} °F.",
                            "until": (t + timedelta(hours=24)).isoformat(), "source": "Verification"})
    return out


# --------------------------------------------------------------------------
# Delivery
# --------------------------------------------------------------------------
def _ps_escape(s: str) -> str:
    return s.replace("'", "''").replace("\n", " ")


def windows_popup(title: str, message: str) -> None:
    if not sys.platform.startswith("win"):
        log.info("[popup] %s: %s", title, message)
        return
    script = f"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$x = $t.GetElementsByTagName('text')
$x.Item(0).AppendChild($t.CreateTextNode('{_ps_escape(title)}')) | Out-Null
$x.Item(1).AppendChild($t.CreateTextNode('{_ps_escape(message)}')) | Out-Null
$app = '{{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($t))
"""
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                   capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def ntfy(cfg, title: str, message: str, level: str, click: str = "") -> None:
    topic = (cfg.get("ntfy_topic") or "").strip()
    if not topic:
        return
    prio = {"warning": "5", "watch": "4", "advisory": "3"}.get(level, "3")
    tags = {"warning": "rotating_light", "watch": "warning", "advisory": "cloud_with_rain"}.get(level, "bar_chart")
    payload = {"topic": topic, "title": title, "message": message, "priority": int(prio), "tags": [tags]}
    url = click or cfg.get("dashboard_url") or ""
    if url:
        payload["click"] = url  # tapping the push opens the dashboard
    r = requests.post(cfg["ntfy_server"].rstrip("/"), timeout=20, json=payload)
    r.raise_for_status()


def notify(cfg, a: dict) -> None:
    if pc_stands_down():
        log.info("(cloud is on: not sending '%s' from this PC)", a["title"])
        return
    if cfg.get("windows_popup"):
        try:
            windows_popup(a["title"], a["message"])
        except Exception as exc:
            log.warning("Windows pop-up failed: %s", exc)
    try:
        ntfy(cfg, a["title"], a["message"], a["level"])
    except Exception as exc:
        log.warning("ntfy push failed: %s", exc)


# --------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--test", action="store_true", help="Send a test notification")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config()

    if args.test:
        notify(cfg, {"title": "Timberwolf Wx test", "message": "Alerts are working on your Nitro.", "level": "info"})
        log.info("Test sent (Windows pop-up%s)", f" + ntfy topic '{cfg['ntfy_topic']}'" if cfg.get("ntfy_topic") else "")
        return 0

    alerts = []
    for flag, fn in (("nws_alerts", check_nws), ("winter_outlook", check_winter),
                     ("severe", check_severe), ("model_miss", check_misses)):
        if cfg.get(flag):
            try:
                alerts += fn(cfg)
            except Exception as exc:
                log.warning("Alert check %s failed: %s", fn.__name__, exc)

    # keep alerts that haven't expired
    def live(a):
        try:
            return pd.Timestamp(a["until"]) >= pd.Timestamp(_now()) if a.get("until") else True
        except Exception:
            return True
    alerts = [a for a in alerts if live(a)]

    state_path = DATA / "alerts_state.json"
    sent = set(json.loads(state_path.read_text())) if state_path.exists() else set()
    new = [a for a in alerts if a["id"] not in sent]
    for a in new:
        log.info("ALERT: %s — %s", a["title"], a["message"])
    if len(new) > 3:
        order_ = {"warning": 0, "watch": 1, "advisory": 2, "info": 3}
        top = min(new, key=lambda a: order_.get(a["level"], 9))
        notify(cfg, {"title": f"Timberwolf Wx: {len(new)} new weather alerts", "level": top["level"],
                     "message": " • ".join(a["title"] for a in sorted(new, key=lambda a: order_.get(a["level"], 9))[:6])})
    else:
        for a in new:
            notify(cfg, a)
    sent |= {a["id"] for a in new}
    DATA.mkdir(exist_ok=True)
    state_path.write_text(json.dumps(sorted(sent)[-500:]))
    order = {"warning": 0, "watch": 1, "advisory": 2, "info": 3}
    (DATA / "alerts_active.json").write_text(json.dumps(
        {"checked": _now().isoformat(),
         "alerts": sorted(alerts, key=lambda a: (a.get("source") != "National Weather Service", order.get(a["level"], 9)))},
        indent=1))
    log.info("Alerts: %d active, %d new", len(alerts), len(new))
    return 0


if __name__ == "__main__":
    sys.exit(main())
