#!/usr/bin/env python3
"""
Send Timberwolf Wx phone alerts (web push to the installed app) for Olathe & Gardner.

    python push_send.py alerts            NWS warnings / watches / advisories (every 5 minutes + every hourly run)
    python push_send.py morning           the morning briefing (first run after 6 AM Central)
    python push_send.py outlook           SPC slight risk (level 2) or higher today/tomorrow
    python push_send.py test              a test message to everyone subscribed (use while setting up)

Needs the GitHub secrets VAPID_PRIVATE and PUSH_TOKEN, and push_config.json (public key + mailbox address).
Without them it does nothing, so pushing this code before setup is safe. The mailbox (Cloudflare Worker) remembers
which alerts were already sent, so each one goes out once.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

log = logging.getLogger("push_send")
HERE = Path(__file__).resolve().parent
TZ = ZoneInfo("America/Chicago")
UA = {"User-Agent": "TimberwolfWx (github.com/Emmithan/timberwolf-wx)", "Accept": "application/geo+json"}
POINTS = [("Olathe", 38.8814, -94.8191), ("Gardner", 38.8108, -94.9272)]
SITE = "https://emmithan.github.io/timberwolf-wx/"
ICON = {"Tornado": "🌪️", "Severe Thunderstorm": "⛈️", "Flash Flood": "🌊", "Flood": "🌊", "Winter Storm": "❄️", "Blizzard": "🌨️", "Ice Storm": "🧊",
        "Winter Weather": "🌨️", "Wind Chill": "🥶", "Extreme Cold": "🥶", "Cold Weather": "🥶", "Heat": "🥵", "Wind": "💨", "Fire": "🔥", "Fog": "🌫️", "Snow Squall": "🌨️"}
DO_NOW = {"Tornado Warning": "Go to a basement or small inside room on the lowest floor now.",
          "Tornado Emergency": "TAKE COVER NOW in a basement or the most inside room.",
          "Severe Thunderstorm Warning": "Get indoors and away from windows.",
          "Flash Flood Warning": "Move away from low spots; never drive through flooded roads.",
          "Extreme Wind Warning": "Shelter now as you would for a tornado.",
          "Blizzard Warning": "Avoid travel; visibility near zero.",
          "Ice Storm Warning": "Stay off the roads; expect power outages.",
          "Winter Storm Warning": "Heavy snow or ice: plan to stay put or allow lots of extra time.",
          "Snow Squall Warning": "Sudden whiteout ahead: slow down or delay travel."}
SPC = {"MRGL": (1, "Marginal"), "SLGT": (2, "Slight"), "ENH": (3, "Enhanced"), "MDT": (4, "Moderate"), "HIGH": (5, "High")}
SPC_SAY = {2: "Scattered severe storms are possible.", 3: "Numerous severe storms are possible.", 4: "Widespread severe storms are likely; have a shelter plan.",
           5: "A major severe weather outbreak is expected; be ready to act on warnings."}


class Mailbox:
    def __init__(self, url: str, token: str):
        self.url, self.h = url.rstrip("/"), {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        self._subs = None

    def subs(self):
        if self._subs is None:
            r = requests.get(f"{self.url}/list", headers=self.h, timeout=30)
            r.raise_for_status()
            self._subs = r.json().get("subs", [])
        return self._subs

    def remove(self, endpoints):
        if endpoints:
            requests.post(f"{self.url}/remove", headers=self.h, data=json.dumps({"endpoints": endpoints}), timeout=30)

    def state(self) -> dict:
        r = requests.get(f"{self.url}/state", headers=self.h, timeout=30)
        r.raise_for_status()
        return r.json()

    def save(self, st: dict):
        requests.put(f"{self.url}/state", headers=self.h, data=json.dumps(st, separators=(",", ":")), timeout=30).raise_for_status()


def send(box: Mailbox, vapid, topic: str, title: str, body: str, tag: str, ttl=3600, urgency="normal", url=SITE) -> int:
    from pywebpush import WebPushException, webpush
    payload = json.dumps({"title": title, "body": body, "tag": tag, "url": url, "urgent": urgency == "high"})
    dead, n = [], 0
    for s in box.subs():
        if topic != "test" and topic not in s.get("t", []):
            continue
        try:
            webpush(subscription_info=s["s"], data=payload, vapid_private_key=vapid, vapid_claims={"sub": "https://emmithan.github.io"},
                    ttl=ttl, headers={"Urgency": urgency}, timeout=15)
            n += 1
        except WebPushException as e:
            code = getattr(e.response, "status_code", None)
            if code in (404, 410):
                dead.append(s["s"]["endpoint"])
            else:
                log.warning("push failed (%s): %s", code, str(e)[:200])
        except Exception as e:
            log.warning("push failed: %s", e)
    box.remove(dead)
    log.info("sent %r to %d device(s)%s", title, n, f", removed {len(dead)} expired" if dead else "")
    return n


def icon_for(event: str) -> str:
    return next((v for k, v in ICON.items() if k in event), "⚠️")


def fmt(t: str | None) -> str:
    if not t:
        return ""
    d = datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(TZ)
    today = datetime.now(TZ).date()
    day = "" if d.date() == today else ("tomorrow " if d.date() == today + timedelta(days=1) else d.strftime("%a "))
    return day + d.strftime("%-I:%M %p")


def do_alerts(box, vapid, st) -> bool:
    found: dict[str, dict] = {}
    for name, la, lo in POINTS:
        try:
            r = requests.get(f"https://api.weather.gov/alerts/active?point={la},{lo}", headers=UA, timeout=20)
            r.raise_for_status()
            for f in r.json().get("features", []):
                p = f["properties"]
                found.setdefault(p["id"], {"p": p, "who": []})["who"].append(name)
        except Exception as e:
            log.warning("NWS alerts for %s: %s", name, e)
    changed = False
    for aid, x in found.items():
        p, ev = x["p"], x["p"].get("event", "")
        if p.get("messageType") == "Cancel" or p.get("status") != "Actual":
            continue
        if f"a:{aid}" in st or any(f"a:{r.get('identifier')}" in st for r in p.get("references", [])):
            st[f"a:{aid}"] = int(time.time())        # an update/extension of something already sent: remember quietly
            continue
        q = p.get("parameters", {})
        if ev == "Tornado Warning" and "CATASTROPHIC" in (q.get("tornadoDamageThreat") or [""])[0]:
            ev = "Tornado Emergency"
        warn = ev.endswith("Warning") or ev.endswith("Emergency")
        topic = "warnings" if warn else "watches" if re.search(r"Watch|Advisory", ev) else None
        st[f"a:{aid}"] = int(time.time())
        changed = True
        if not topic:
            continue
        who = " & ".join(sorted(set(x["who"]), key=["Olathe", "Gardner"].index))
        until = fmt(p.get("ends") or p.get("expires"))
        body = (f"Until {until}. " if until else "") + DO_NOW.get(ev, (p.get("headline") or "")[:140])
        urgent = ev in ("Tornado Warning", "Tornado Emergency", "Extreme Wind Warning", "Flash Flood Warning", "Severe Thunderstorm Warning")
        send(box, vapid, topic, f"{icon_for(ev)} {ev}: {who}", body, tag=re.sub(r"\W+", "-", ev.lower()), ttl=3600 if warn else 4 * 3600, urgency="high" if urgent else "normal")
    return changed


def nws_periods():
    pts = requests.get(f"https://api.weather.gov/points/{POINTS[0][1]},{POINTS[0][2]}", headers=UA, timeout=20).json()
    fc = requests.get(pts["properties"]["forecast"], headers=UA, timeout=20).json()
    return fc["properties"]["periods"]


def do_morning(box, vapid, st) -> bool:
    now = datetime.now(TZ)
    if not (6 <= now.hour < 10) or st.get("morning") == now.date().isoformat():
        return False
    try:
        P = nws_periods()
    except Exception as e:
        log.warning("morning: forecast unavailable: %s", e)
        return False
    def line(q):
        pop = (q.get("probabilityOfPrecipitation") or {}).get("value")
        return f"{q['name']}: {q['shortForecast'].lower()}, {'high' if q['isDaytime'] else 'low'} {q['temperature']}°" + (f" ({pop}% rain/snow)" if pop and pop >= 30 else "")
    parts = [line(q) for q in P[:3]]
    temps = [q["temperature"] for q in P[:2]]
    tip = " Bundle up!" if min(temps) <= 25 else " Grab an umbrella." if any(((q.get("probabilityOfPrecipitation") or {}).get("value") or 0) >= 50 for q in P[:2]) else ""
    send(box, vapid, "morning", "☀️ Good morning, Olathe & Gardner", ". ".join(parts) + "." + tip, tag="morning", ttl=4 * 3600)
    st["morning"] = now.date().isoformat()
    return True


def in_poly(lat, lon, geom) -> bool:
    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"] if geom["type"] == "MultiPolygon" else []
    for poly in polys:
        ring, ins = poly[0], False
        for i in range(len(ring)):
            (x1, y1), (x2, y2) = ring[i], ring[i - 1]
            if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
                ins = not ins
        if ins:
            return True
    return False


def do_outlook(box, vapid, st) -> bool:
    f = HERE / "data" / "spc_outlook.json"
    try:
        days = json.loads(f.read_text())["days"] if f.exists() else {}
    except Exception:
        days = {}
    changed = False
    for d in ("1", "2"):
        best = 0
        for feat in days.get(d, {}).get("cat", []):
            lvl = SPC.get(feat["p"].get("LABEL"), (0, ""))[0]
            if lvl > best and any(in_poly(la, lo, feat["g"]) for _, la, lo in POINTS):
                best = lvl
        if best < 2:
            continue
        exp = next((x["p"].get("EXPIRE") for x in days[d].get("cat", []) if x["p"].get("EXPIRE")), "")
        try:
            cday = (datetime.strptime(exp, "%Y%m%d%H%M") - timedelta(hours=13)).date()
        except ValueError:
            continue
        key = f"o:{cday.isoformat()}"
        if st.get(key, 0) >= best:
            continue
        today = datetime.now(TZ).date()
        when = "today" if cday <= today else "tomorrow" if cday == today + timedelta(days=1) else cday.strftime("%A")
        name = [v[1] for v in SPC.values() if v[0] == best][0]
        send(box, vapid, "outlook", f"⛈️ {name} risk of severe storms {when}", f"Level {best} of 5 for Olathe & Gardner. {SPC_SAY.get(best, '')} Open Timberwolf Wx for timing and details.",
             tag=f"outlook-{cday}", ttl=12 * 3600)
        st[key] = best
        changed = True
    return changed


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    modes = (argv if argv is not None else sys.argv[1:]) or ["alerts"]
    cfg = {}
    try:
        cfg = json.loads((HERE / "push_config.json").read_text())
    except Exception:
        pass
    key, token, url = os.environ.get("VAPID_PRIVATE", "").strip(), os.environ.get("PUSH_TOKEN", "").strip(), (cfg.get("worker_url") or "").strip()
    if not (key and token and url):
        log.info("phone alerts aren't set up yet (need VAPID_PRIVATE, PUSH_TOKEN and push_config.json worker_url); skipping")
        return 0
    from py_vapid import Vapid
    vapid = Vapid.from_string(private_key=key)
    box = Mailbox(url, token)
    try:
        st = box.state()
    except Exception as e:
        log.warning("couldn't reach the push mailbox: %s", e)
        return 0
    changed = False
    for m in modes:
        try:
            if m == "alerts":
                changed |= do_alerts(box, vapid, st)
            elif m == "morning":
                changed |= do_morning(box, vapid, st)
            elif m == "outlook":
                changed |= do_outlook(box, vapid, st)
            elif m == "test":
                send(box, vapid, "test", "✅ Timberwolf Wx alerts are working", "You'll get the alerts you picked on this device.", tag="test", ttl=600)
        except Exception as e:
            log.exception("%s failed: %s", m, e)
    if changed:
        week = time.time() - 7 * 86400
        st = {k: v for k, v in st.items() if not (k.startswith("a:") and isinstance(v, int) and v < week)}
        st = {k: v for k, v in st.items() if not k.startswith("o:") or k[2:] >= (datetime.now(TZ).date() - timedelta(days=3)).isoformat()}
        try:
            box.save(st)
        except Exception as e:
            log.warning("couldn't save sent-alert list: %s", e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
