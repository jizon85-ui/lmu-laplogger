"""Writes the OAuth client from the environment into laplogger/google_client.py (release workflow only).

Without the two values the app is built as before and doesn't offer the easy Google connection.
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "laplogger", "google_client.py")

client, secret = (os.environ.get(k, "").strip() for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"))
if bool(client) != bool(secret) or (client and not client.endswith(".apps.googleusercontent.com")):
    sys.exit("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must both be set, or both be missing")
if client:
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"CLIENT_ID = {client!r}\nCLIENT_SECRET = {secret!r}\n")
print("easy Google connection:", "on" if client else "off")
