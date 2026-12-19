#!/usr/bin/env python3
"""
Send Timberwolf Wx phone alerts (web push to the installed app) for Olathe & Gardner.

    python push_send.py alerts            NWS warnings / watches / advisories (every 5 minutes + every hourly run)
    python push_send.py morning           the morning briefing (first run after 6 AM Central)
    python push_send.py outlook           SPC slight risk (level 2) or higher today/tomorrow
    python push_send.py banner            the hourly current-conditions banner (replaces itself silently)
    python push_send.py test              a test message to everyone subscribed (use while setting up)

Needs the GitHub secrets VAPID_PRIVATE and PUSH_TOKEN, and push_config.json (public key + mailbox address).
Without them it does nothing, so pushing this code before setup is safe. The mailbox (Cloudflare Worker) remembers
which alerts were already sent, so each one goes out once.
"""
from __future__ import annotations

import json
import logging
import math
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


def place_points(place: str):
    """'kc' = Olathe & Gardner; anything else is 'Name|lat,lon' (a city saved in the app)."""
    if place == "kc":
        return POINTS
    try:
        name, ll = place.split("|", 1)
        la, lo = (float(x) for x in ll.split(","))
        return [(name.split(",")[0].strip()[:24] or "your city", la, lo)]
    except ValueError:
        return []


def place_label(place: str) -> str:
    return "Olathe & Gardner" if place == "kc" else (place_points(place) or [("your city",)])[0][0]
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


def send(box: Mailbox, vapid, topic: str, title, body: str, tag: str, ttl=3600, urgency="normal", url=SITE, places=None, who=None, extra=None) -> int:
    """title may be a function of the device's matching places (to name them); places limits who gets it."""
    from pywebpush import WebPushException, webpush
    dead, n, shown = [], 0, ""
    for s in box.subs():
        if topic != "test" and topic not in s.get("t", []):
            continue
        mine = [p for p in (s.get("p") or ["kc"]) if places is None or p in places]
        if (places is not None and not mine) or (who and not who(s)):
            continue
        shown = title(mine) if callable(title) else title
        icon = f"icons/wolf-orange-{'black' if s.get('ico') == 'black' else 'white'}.png"     # the wolf each person picked
        payload = json.dumps({"title": shown, "body": body, "tag": tag, "url": url, "urgent": urgency == "high", "icon": icon, **(extra or {})})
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
    log.info("sent %r to %d device(s)%s", shown or (title if not callable(title) else tag), n, f", removed {len(dead)} expired" if dead else "")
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


def all_places(box) -> list[str]:
    try:
        ps = {p for s in box.subs() for p in (s.get("p") or ["kc"])}
    except Exception:
        ps = set()
    return sorted(ps | {"kc"}, key=lambda p: (p != "kc", p))


def do_alerts(box, vapid, st) -> bool:
    found: dict[str, dict] = {}
    for place in all_places(box):
        for name, la, lo in place_points(place):
            try:
                r = requests.get(f"https://api.weather.gov/alerts/active?point={la},{lo}", headers=UA, timeout=20)
                r.raise_for_status()
                for f in r.json().get("features", []):
                    p = f["properties"]
                    x = found.setdefault(p["id"], {"p": p, "who": [], "places": set()})
                    x["who"].append(name)
                    x["places"].add(place)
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
        kc_who = " & ".join(n for n in ("Olathe", "Gardner") if n in x["who"])
        def title(mine, ev=ev, kc_who=kc_who):
            names = [kc_who if m == "kc" else place_label(m) for m in mine]
            return f"{icon_for(ev)} {ev}: {' & '.join(n for n in names if n)}"
        until = fmt(p.get("ends") or p.get("expires"))
        body = (f"Until {until}. " if until else "") + DO_NOW.get(ev, (p.get("headline") or "")[:140])
        urgent = ev in ("Tornado Warning", "Tornado Emergency", "Extreme Wind Warning", "Flash Flood Warning", "Severe Thunderstorm Warning")
        send(box, vapid, topic, title, body, tag=re.sub(r"\W+", "-", ev.lower()), ttl=3600 if warn else 4 * 3600, urgency="high" if urgent else "normal", places=x["places"])
    return changed


_points_cache: dict = {}


def nws_point(la, lo) -> dict:
    k = (round(la, 3), round(lo, 3))
    if k not in _points_cache:
        _points_cache[k] = requests.get(f"https://api.weather.gov/points/{la:.4f},{lo:.4f}", headers=UA, timeout=20).json()["properties"]
    return _points_cache[k]


def nws_periods(la=POINTS[0][1], lo=POINTS[0][2]):
    fc = requests.get(nws_point(la, lo)["forecast"], headers=UA, timeout=20).json()
    return fc["properties"]["periods"]


def do_morning(box, vapid, st) -> bool:
    changed = False
    for place in all_places(box):
        pts = place_points(place)
        if not pts:
            continue
        _, la, lo = pts[0]
        try:
            tz = TZ if place == "kc" else ZoneInfo(nws_point(la, lo).get("timeZone") or "America/Chicago")
        except Exception:
            tz = TZ
        now = datetime.now(tz)
        key = "morning" if place == "kc" else f"m:{place}"
        if not (6 <= now.hour < 10) or st.get(key) == now.date().isoformat():
            continue
        if morning_one(box, vapid, place, la, lo):
            st[key] = now.date().isoformat()
            changed = True
    return changed


def morning_one(box, vapid, place, la, lo) -> bool:
    try:
        P = nws_periods(la, lo)
    except Exception as e:
        log.warning("morning: forecast unavailable for %s: %s", place_label(place), e)
        return False
    def line(q):
        pop = (q.get("probabilityOfPrecipitation") or {}).get("value")
        return f"{q['name']}: {q['shortForecast'].lower()}, {'high' if q['isDaytime'] else 'low'} {q['temperature']}°" + (f" ({pop}% rain/snow)" if pop and pop >= 30 else "")
    parts = [line(q) for q in P[:3]]
    temps = [q["temperature"] for q in P[:2]]
    tip = " Bundle up!" if min(temps) <= 25 else " Grab an umbrella." if any(((q.get("probabilityOfPrecipitation") or {}).get("value") or 0) >= 50 for q in P[:2]) else ""
    send(box, vapid, "morning", f"☀️ Good morning, {place_label(place)}", ". ".join(parts) + "." + tip, tag=f"morning-{place_label(place)}", ttl=4 * 3600, places={place})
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
    for place in all_places(box):
        changed |= outlook_one(box, vapid, st, days, place)
    return changed


def outlook_one(box, vapid, st, days, place) -> bool:
    changed, pts = False, place_points(place)
    for d in ("1", "2"):
        best = 0
        for feat in days.get(d, {}).get("cat", []):
            lvl = SPC.get(feat["p"].get("LABEL"), (0, ""))[0]
            if lvl > best and any(in_poly(la, lo, feat["g"]) for _, la, lo in pts):
                best = lvl
        if best < 2:
            continue
        exp = next((x["p"].get("EXPIRE") for x in days[d].get("cat", []) if x["p"].get("EXPIRE")), "")
        try:
            cday = (datetime.strptime(exp, "%Y%m%d%H%M") - timedelta(hours=13)).date()
        except ValueError:
            continue
        key = f"o:{cday.isoformat()}" + ("" if place == "kc" else f":{place}")
        if st.get(key, 0) >= best:
            continue
        today = datetime.now(TZ).date()
        when = "today" if cday <= today else "tomorrow" if cday == today + timedelta(days=1) else cday.strftime("%A")
        name = [v[1] for v in SPC.values() if v[0] == best][0]
        send(box, vapid, "outlook", f"⛈️ {name} risk of severe storms {when}: {place_label(place)}", f"Level {best} of 5. {SPC_SAY.get(best, '')} Open Timberwolf Wx for timing and details.",
             tag=f"outlook-{cday}-{place_label(place)}", ttl=12 * 3600, places={place})
        st[key] = best
        changed = True
    return changed


# ---------- hourly current-conditions banner ----------
KC_STATIONS = {"olathe": ("Olathe", "KOJC"), "gardner": ("Gardner", "KIXD")}


def sun_elev(lat, lon, t: datetime) -> float:
    d = t.timestamp() / 86400 + 2440587.5 - 2451545
    g = math.radians(357.529 + 0.98560028 * d)
    q = 280.459 + 0.98564736 * d
    L = math.radians(q + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g))
    e = math.radians(23.439 - 3.6e-7 * d)
    ra, dec = math.atan2(math.cos(e) * math.sin(L), math.cos(L)), math.asin(math.sin(e) * math.sin(L))
    gmst = (18.697374558 + 24.06570982441908 * d) % 24
    H, la = math.radians(gmst * 15 + lon) - ra, math.radians(lat)
    return math.degrees(math.asin(math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(H)))


def wx_icon(text: str, day: bool) -> str:
    t = (text or "").lower()
    if "thunder" in t or "storm" in t:
        return "storm"
    if "sleet" in t or "ice pellet" in t or "freezing" in t or ("rain" in t and "snow" in t):
        return "sleet"
    if "snow" in t or "flurr" in t or "blizzard" in t:
        return "snow"
    if "rain" in t or "drizzle" in t or "shower" in t:
        return "rain"
    if any(w in t for w in ("fog", "mist", "haze", "smoke", "dust")):
        return "fog"
    if "overcast" in t or ("cloudy" in t and "partly" not in t):
        return "cloudy"
    if "partly" in t or "few clouds" in t or "mostly sunny" in t or "mostly clear" in t:
        return "partly-day" if day else "partly-night"
    if ("wind" in t or "breez" in t) and "clear" not in t and "fair" not in t and "sunny" not in t:
        return "wind"
    return "clear-day" if day else "clear-night"


WX_EMOJI = {"clear-day": "☀️", "clear-night": "🌙", "partly-day": "⛅", "partly-night": "☁️", "cloudy": "☁️", "rain": "🌧️", "snow": "🌨️",
            "sleet": "🌨️", "storm": "⛈️", "fog": "🌫️", "wind": "💨"}


def compass16(deg) -> str:
    return ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"][round((deg % 360) / 22.5) % 16]


def nws_latest(station: str) -> dict | None:
    """Latest observation from an NWS station, in the same shape as data/now_obs.json."""
    p = requests.get(f"https://api.weather.gov/stations/{station}/observations/latest", headers=UA, timeout=20).json().get("properties", {})
    v = lambda k: (p.get(k) or {}).get("value")
    c2f = lambda c: None if c is None else round(c * 9 / 5 + 32)
    kmh = lambda x: None if x is None else round(x / 1.609)
    t = c2f(v("temperature"))
    if t is None:
        return None
    feels = c2f(v("windChill")) if v("windChill") is not None else c2f(v("heatIndex")) if v("heatIndex") is not None else t
    return {"time": p.get("timestamp"), "text": p.get("textDescription") or "", "temp_f": t, "dewpoint_f": c2f(v("dewpoint")), "feels_f": feels,
            "rh": None if v("relativeHumidity") is None else round(v("relativeHumidity")), "wind_dir": v("windDirection"), "wind_mph": kmh(v("windSpeed")),
            "gust_mph": kmh(v("windGust")), "station": station}


def banner_obs(pri: str):
    """(place name, lat, lon, observation) for a banner location: 'olathe', 'gardner' or a saved city 'Name|lat,lon'."""
    if pri in KC_STATIONS:
        name, stn = KC_STATIONS[pri]
        la, lo = next((p[1], p[2]) for p in POINTS if p[0] == name)
        try:                                                    # the hourly run already fetched these
            o = json.loads((HERE / "data" / "now_obs.json").read_text()).get(name)
            if o and o.get("temp_f") is not None and time.time() - datetime.fromisoformat(o["time"]).timestamp() < 2 * 3600:
                return name, la, lo, o
        except Exception:
            pass
        return name, la, lo, nws_latest(stn)
    pts = place_points(pri)
    if not pts:
        return None
    name, la, lo = pts[0]
    st = requests.get(nws_point(la, lo)["observationStations"], headers=UA, timeout=20).json()
    for f in st.get("features", [])[:3]:                       # nearest station that has a temperature
        o = nws_latest(f["properties"]["stationIdentifier"])
        if o:
            return name, la, lo, o
    return None


def do_banner(box, vapid, st) -> bool:
    groups: dict[str, int] = {}
    for s in box.subs():
        if "banner" in s.get("t", []):
            groups[s.get("pri") or "olathe"] = groups.get(s.get("pri") or "olathe", 0) + 1
    for pri in groups:
        try:
            got = banner_obs(pri)
        except Exception as e:
            log.warning("banner %s: %s", pri, e)
            continue
        if not got or not got[3]:
            continue
        name, la, lo, o = got
        when = datetime.fromisoformat(o["time"].replace("Z", "+00:00")) if o.get("time") else datetime.now(timezone.utc)
        icon = wx_icon(o.get("text"), sun_elev(la, lo, when) > -0.83)
        t, f = o["temp_f"], o.get("feels_f")
        title = f"{WX_EMOJI.get(icon, '')} {t}° {o.get('text') or ''}".strip() + (f" · feels like {f}°" if f is not None and abs(f - t) >= 3 else "")
        bits = [name]
        if o.get("wind_mph") is not None:
            bits.append("Calm" if o["wind_mph"] < 2 else f"Wind {compass16(o['wind_dir']) + ' ' if o.get('wind_dir') is not None else ''}{o['wind_mph']} mph" + (f", gusts {o['gust_mph']}" if o.get("gust_mph") else ""))
        if o.get("rh") is not None:
            bits.append(f"Humidity {o['rh']}%")
        if o.get("dewpoint_f") is not None:
            bits.append(f"Dew pt {o['dewpoint_f']}°")
        send(box, vapid, "banner", title, " · ".join(bits), tag="conditions", ttl=3600, urgency="low",
             who=lambda s, pri=pri: (s.get("pri") or "olathe") == pri,
             extra={"silent": True, "ts": int(when.timestamp() * 1000)})
    return False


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
            elif m == "banner":
                do_banner(box, vapid, st)
            elif m == "test":
                send(box, vapid, "test", "✅ Timberwolf Wx alerts are working", "You'll get the alerts you picked on this device.", tag="test", ttl=600)
        except Exception as e:
            log.exception("%s failed: %s", m, e)
    if changed:
        week = time.time() - 7 * 86400
        st = {k: v for k, v in st.items() if not (k.startswith("a:") and isinstance(v, int) and v < week)}
        st = {k: v for k, v in st.items() if not k.startswith("o:") or k[2:12] >= (datetime.now(TZ).date() - timedelta(days=3)).isoformat()}
        try:
            box.save(st)
        except Exception as e:
            log.warning("couldn't save sent-alert list: %s", e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
