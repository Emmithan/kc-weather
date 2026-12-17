#!/usr/bin/env python3
"""
One-time move of Timberwolf Wx to GitHub Actions (run on your PC, in the wx window).

What it does:
  1. Makes this folder a git repo (code only; data/, logs, site/ and your private settings are left out)
     and uploads it to the main branch of your GitHub repo. This REPLACES what's on main now
     (the old copy of the website; the cloud builds the website from now on).
  2. Uploads your current data/ folder to a separate "data" branch, so the cloud continues
     your history instead of starting from scratch.
  3. Creates the file .cloud_enabled here, which tells this PC to stop publishing the website and
     stop sending pushes (so you don't get everything twice). Delete that file to undo.

Usage:
  python cloud_setup.py                    # uses the repo that site/ points to
  python cloud_setup.py https://github.com/<you>/<repo>.git
  python cloud_setup.py --data-only        # re-upload just the data branch
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent

GITIGNORE = """# Collected data lives on the "data" branch, not here
data/
site/
_site/
__pycache__/
*.log
run.log
# Private settings (your ntfy topic). In the cloud it comes from the NTFY_TOPIC secret.
alerts_config.json
.cloud_enabled
collector_running.flag
timberwolf_workflow.yml
"""


def run(*args, cwd=HERE, check=True):
    print("  >", "git", *args)
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if check and r.returncode != 0:
        print(r.stdout + r.stderr)
        sys.exit(f"git {args[0]} failed. Nothing else was changed after this step.")
    return r


def main() -> None:
    data_only = "--data-only" in sys.argv
    urls = [a for a in sys.argv[1:] if a.startswith("http")]
    if urls:
        url = urls[0]
    else:
        r = subprocess.run(["git", "-C", str(HERE / "site"), "remote", "get-url", "origin"], capture_output=True, text=True)
        url = r.stdout.strip()
    if not url:
        sys.exit("Couldn't find your GitHub repo address. Run: python cloud_setup.py https://github.com/<you>/<repo>.git")
    print(f"GitHub repo: {url}\n")

    if not data_only:
        print("1) Uploading the code to the main branch")
        (HERE / ".gitignore").write_text(GITIGNORE)
        src = HERE / "timberwolf_workflow.yml"   # the workflow file, put where GitHub looks for it
        if src.exists():
            (HERE / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, HERE / ".github" / "workflows" / "timberwolf.yml")
        if not (HERE / ".github" / "workflows" / "timberwolf.yml").exists():
            sys.exit("Missing the workflow file (timberwolf_workflow.yml). Nothing was uploaded.")
        if not (HERE / ".git").exists():
            run("init", "-q", "-b", "main")
        run("remote", "remove", "origin", check=False)
        run("remote", "add", "origin", url)
        if not run("config", "user.email", check=False).stdout.strip():
            run("config", "user.email", "timberwolf-wx@localhost")
            run("config", "user.name", "Timberwolf Wx")
        run("add", "-A")
        run("commit", "-q", "-m", "Timberwolf Wx code + GitHub Actions workflow", check=False)
        run("branch", "-M", "main")
        run("push", "-f", "-u", "origin", "main")
        print("   done\n")

    print("2) Uploading your data to the data branch")
    tmp = Path(tempfile.mkdtemp(prefix="tw_data_"))
    try:
        shutil.copytree(HERE / "data", tmp, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".*_new", "__pycache__"))
        run("init", "-q", "-b", "data", cwd=tmp)
        run("config", "user.email", "timberwolf-wx@localhost", cwd=tmp)
        run("config", "user.name", "Timberwolf Wx", cwd=tmp)
        run("add", "-A", cwd=tmp)
        run("commit", "-q", "-m", "Data from PC", cwd=tmp)
        run("push", "-f", url, "data", cwd=tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("   done\n")

    (HERE / ".cloud_enabled").write_text("The cloud (GitHub Actions) publishes and sends pushes. Delete this file to let the PC do it again.\n")
    print("3) This PC will no longer publish the website or send pushes (.cloud_enabled created).\n")
    print("Next: finish the steps in GitHub (Pages source, NTFY_TOPIC secret, run the workflow).")


if __name__ == "__main__":
    main()
