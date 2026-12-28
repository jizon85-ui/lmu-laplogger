"""Writes the OAuth client from the environment into laplogger/google_client.py (release workflow only).

Without the two values the app is built as before and doesn't offer the easy Google connection.
"""

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "laplogger", "google_client.py")

client, secret = (os.environ.get(k, "").strip() for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"))
# says what is wrong without ever printing a value
ID, SECRET = r"\d+-[0-9a-z]+\.apps\.googleusercontent\.com", r"GOCSPX-[0-9A-Za-z_-]+"
problem = ""
if bool(client) != bool(secret):
    problem = "only one of the two is set"
elif client and re.fullmatch(SECRET, client) and re.fullmatch(ID, secret):
    problem = "the two values are swapped"
elif client and not re.fullmatch(ID, client):
    problem = "GOOGLE_CLIENT_ID doesn't look like a client ID (…apps.googleusercontent.com)"
elif client and not re.fullmatch(SECRET, secret):
    problem = "GOOGLE_CLIENT_SECRET doesn't look like a client secret (GOCSPX-…)"
if problem:
    sys.exit("Google OAuth client: " + problem)
if client:
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"CLIENT_ID = {client!r}\nCLIENT_SECRET = {secret!r}\n")
print("easy Google connection:", "on (both values have the right form)" if client else "off")
