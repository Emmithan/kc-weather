#!/usr/bin/env python3
"""
One-time setup for Timberwolf Wx phone alerts. Run it once on your PC:

    python push_keys.py

It makes:
  * push_config.json   the PUBLIC key (safe to publish; the website needs it) and the mailbox address
  * push_secrets.txt   two SECRETS to paste into GitHub and Cloudflare. Never commit or share this file.
Running it again does nothing unless you add --new (which would make everyone turn alerts on again).
"""
import base64
import json
import secrets
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CFG, SECRETS = HERE / "push_config.json", HERE / "push_secrets.txt"
b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()

cfg = json.loads(CFG.read_text()) if CFG.exists() else {}
if cfg.get("public_key") and "--new" not in sys.argv:
    print("Keys already exist (push_config.json). Your secrets are in push_secrets.txt.")
    print("Add --new only if you really want new keys (everyone would have to turn alerts on again).")
    sys.exit(0)
try:
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization
except ImportError:
    sys.exit("Needs the 'cryptography' package:  pip install cryptography   then run this again.")

key = ec.generate_private_key(ec.SECP256R1())
private = b64(key.private_numbers().private_value.to_bytes(32, "big"))
public = b64(key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
token = secrets.token_urlsafe(32)
cfg = {"public_key": public, "worker_url": cfg.get("worker_url", "")}
CFG.write_text(json.dumps(cfg, indent=1) + "\n")
SECRETS.write_text(f"""Timberwolf Wx phone alert SECRETS. Do not commit, share, or paste these anywhere except where listed.

VAPID_PRIVATE = {private}
   -> GitHub: repo Settings > Secrets and variables > Actions > New repository secret, name VAPID_PRIVATE

PUSH_TOKEN = {token}
   -> GitHub: another repository secret, name PUSH_TOKEN
   -> Cloudflare: your Worker > Settings > Variables and Secrets > Add > type Secret, name PUSH_TOKEN
""")
gi = HERE / ".gitignore"
lines = gi.read_text().splitlines() if gi.exists() else []
if "push_secrets.txt" not in lines:
    gi.write_text("\n".join(lines + ["push_secrets.txt"]) + "\n")
print("Done.\n  push_config.json  - public key (gets published, that's fine)\n  push_secrets.txt  - 2 secrets; open it and follow the steps inside\n  .gitignore        - keeps push_secrets.txt off GitHub")
