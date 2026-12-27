"""Builds assets/sheet/sheet_code.gs: the one file a new user pastes into their own Google sheet.

It is server/*.gs without anything personal. The app fills in the password when it copies the code.
Run after changing server/*.gs: python tools/make_sheet_code.py
"""

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets", "sheet", "sheet_code.gs")


def build() -> str:
    parts = []
    for name in ("Code.gs", "차량탭.gs", "시트준비.gs"):
        with open(os.path.join(ROOT, "server", name), encoding="utf-8") as f:
            parts.append(f.read().strip())
    code = "\n\n".join(parts) + "\n"
    code = re.sub(r"// <개인용>.*?// </개인용>\n", "", code, flags=re.S)
    for const in ("AMS2_FILE_ID", "CT_FAV"):
        code, n = re.subn(rf"^const {const} = '.*?';", f"const {const} = '';", code, flags=re.M)
        if n != 1:
            raise SystemExit(f"{const} not found")
    return code


if __name__ == "__main__":
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(build())
    print("wrote", OUT)
