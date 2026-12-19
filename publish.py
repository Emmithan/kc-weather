#!/usr/bin/env python3
"""
Publish the dashboard to GitHub Pages.

One-time setup (see the README): create an empty public GitHub repo, then in this folder run
    git clone https://github.com/<you>/<repo>.git site
and turn on Pages (Settings > Pages > Deploy from a branch > main / root).

Each run copies data/dashboard.html (as index.html) plus the skew-T charts from the last
--days days into site/, and force-pushes ONE fresh commit, so the repo never grows.
If site/ doesn't exist yet, it does nothing.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA, SITE = HERE / "data", HERE / "site"


def git(*args, check=True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(SITE), *args], capture_output=True, text=True, check=check)


def assemble(dest: Path, days: int) -> int:
    """Copy the dashboard, icons, simulation frames and recent charts into dest (keeps dest/.git)."""
    dest.mkdir(parents=True, exist_ok=True)
    for item in dest.iterdir():
        if item.name == ".git":
            continue
        shutil.rmtree(item) if item.is_dir() else item.unlink()
    shutil.copy2(DATA / "dashboard.html", dest / "index.html")
    (dest / ".nojekyll").write_text("")
    if (DATA / "icons").exists():
        shutil.copytree(DATA / "icons", dest / "icons")
    if (DATA / "storms").exists():                                   # storm history tiles
        shutil.copytree(DATA / "storms", dest / "storms")
    if (DATA / "sim").exists():
        shutil.copytree(DATA / "sim", dest / "sim", ignore=shutil.ignore_patterns(".*"))
    for name in ("manifest.webmanifest", "version.json", "sw.js", "spc_outlook.json", "sky_data.json"):     # installable app files
        if (DATA / name).exists():
            shutil.copy2(DATA / name, dest / name)
    (dest / "charts").mkdir()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y%m%d%H")
    n = 0
    for png in (DATA / "charts").glob("skewt_*.png"):
        if png.stem.split("_")[-1] >= cutoff:
            shutil.copy2(png, dest / "charts" / png.name)
            n += 1
    return n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=30, help="Days of skew-T charts to publish (default 30)")
    ap.add_argument("--out", type=Path, help="Only build the site into this folder (no git). Used by the cloud.")
    args = ap.parse_args(argv)

    if args.out:
        n = assemble(args.out, args.days)
        print(f"publish: built site in {args.out} ({n} charts)")
        return 0
    if (HERE / ".cloud_enabled").exists() and os.environ.get("GITHUB_ACTIONS") != "true":
        print("publish: cloud is on (GitHub Actions publishes the site). Skipping on this PC.")
        return 0
    if not (SITE / ".git").exists():
        print("publish: no site/ repo yet (see README: GitHub Pages setup). Skipping.")
        return 0
    if not (DATA / "dashboard.html").exists():
        print("publish: no dashboard yet. Run make_charts.py first.")
        return 0

    n = assemble(SITE, args.days)

    # Commit identity for this repo only, if none is set
    if not git("config", "user.email", check=False).stdout.strip():
        git("config", "user.email", "sounding-collector@localhost")
        git("config", "user.name", "Sounding Collector")

    # One-commit history: orphan branch -> replace main -> force push
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    try:
        git("checkout", "--orphan", "publish-tmp")
        git("add", "-A")
        git("commit", "-m", f"Dashboard update {stamp}")
        git("branch", "-D", "main", check=False)
        git("branch", "-m", "main")
        push = git("push", "-f", "origin", "main", check=False)
        if push.returncode != 0:
            print("publish: push failed:\n" + push.stderr.strip())
            return 1
        git("gc", "--prune=now", "--quiet", check=False)
    except subprocess.CalledProcessError as exc:
        print(f"publish: git step failed: {' '.join(exc.cmd[3:])}\n{exc.stderr}")
        return 1
    url = git("remote", "get-url", "origin", check=False).stdout.strip()
    print(f"publish: pushed dashboard + {n} charts ({stamp}) to {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
