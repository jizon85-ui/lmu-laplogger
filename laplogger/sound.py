"""Short 'new record' jingle (Windows Beep, no sound files needed)."""

from __future__ import annotations

import sys
import threading

# (frequency Hz, duration ms): C5 E5 G5 C6 - rising fanfare
JINGLE = [(523, 110), (659, 110), (784, 110), (1047, 380)]


def play_record():
    if sys.platform != "win32":
        return

    def work():
        try:
            import winsound

            for f, d in JINGLE:
                winsound.Beep(f, d)
        except Exception:
            pass

    threading.Thread(target=work, daemon=True).start()
