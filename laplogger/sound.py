"""'New record' sounds: short wav files bundled in assets/sounds (1.wav ~ 5.wav)."""

from __future__ import annotations

import os
import sys
import threading

NAMES = ["소프트벨 두 음", "글래스 터치", "소프트 코드", "트리플 업", "탭 앤 핑"]


def _sound_dir() -> str:
    base = getattr(sys, "_MEIPASS", None)  # PyInstaller one-file temp dir
    if base:
        return os.path.join(base, "sounds")
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "sounds")


def path(index: int) -> str:
    index = index if 0 <= index < len(NAMES) else 0
    return os.path.join(_sound_dir(), f"{index + 1}.wav")


def play(index: int):
    if sys.platform != "win32":
        return

    def work():
        try:
            import winsound

            winsound.PlaySound(path(index), winsound.SND_FILENAME | winsound.SND_NODEFAULT)
        except Exception:
            pass

    threading.Thread(target=work, daemon=True).start()
