"""'New record' jingles (Windows Beep, no sound files needed).

Each tune is a list of (frequency Hz, duration ms). Frequency 0 = silence.
"""

from __future__ import annotations

import sys
import threading
import time

SOUNDS: list[tuple[str, list[tuple[int, int]]]] = [
    ("팡파레", [(523, 110), (659, 110), (784, 110), (1047, 380)]),
    ("딩동", [(988, 160), (784, 380)]),
    ("코인", [(988, 70), (1319, 320)]),
    ("레벨업", [(523, 80), (659, 80), (784, 80), (1047, 80), (784, 80), (1047, 300)]),
    ("짧은 삑", [(1200, 160)]),
    ("두 번 삑", [(1000, 100), (0, 70), (1000, 100)]),
    ("승리", [(392, 140), (0, 30), (392, 140), (0, 30), (392, 140), (523, 480)]),
    ("상승 스윕", [(600 + i * 100, 40) for i in range(9)]),
    ("경쾌한 멜로디", [(659, 100), (784, 100), (659, 100), (880, 100), (1047, 320)]),
    ("사이렌", [(800, 120), (1200, 120), (800, 120), (1200, 120)]),
]

NAMES = [n for n, _ in SOUNDS]


def tune(index: int):
    return SOUNDS[index if 0 <= index < len(SOUNDS) else 0][1]


def play(index: int):
    if sys.platform != "win32":
        return

    def work():
        try:
            import winsound

            for f, d in tune(index):
                if f <= 0:
                    time.sleep(d / 1000)
                else:
                    winsound.Beep(f, d)
        except Exception:
            pass

    threading.Thread(target=work, daemon=True).start()
