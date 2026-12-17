#!/usr/bin/env python3
"""Add 1 to the Timberwolf Wx version (run by push_update.bat on every push).

    python bump_version.py "what changed"

version.json keeps the number and the last 20 change notes; the website shows the number,
a "What's new" list, and makes open copies of the site reload when a newer number is published.
"""
import json
import sys
from datetime import datetime
from pathlib import Path

p = Path(__file__).resolve().parent / "version.json"
v = json.loads(p.read_text()) if p.exists() else {"version": 0, "notes": []}
v["version"] = int(v.get("version", 0)) + 1
msg = " ".join(sys.argv[1:]).strip() or "Update"
v["notes"] = ([{"v": v["version"], "date": datetime.now().strftime("%Y-%m-%d"), "msg": msg[:200]}] + v.get("notes", []))[:20]
p.write_text(json.dumps(v, indent=1) + "\n")
print(f"Timberwolf Wx is now version {v['version']}")
