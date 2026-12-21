"""Alert sounds bundled in assets/sounds.

- session best (calm "ding"): sounds/1.wav ~ 5.wav
- personal best, i.e. beats the sheet record (celebratory): sounds/pb/1.wav ~ 5.wav
"""

from __future__ import annotations

import os
import sys
import threading

NAMES = ["소프트벨 두 음", "글래스 터치", "소프트 코드", "트리플 업", "탭 앤 핑"]
PB_NAMES = ["팡파레", "골드 차임", "빅토리 벨", "스파클 라이즈", "체커기 피니시"]


def _sound_dir() -> str:
    base = getattr(sys, "_MEIPASS", None)  # PyInstaller one-file temp dir
    if base:
        return os.path.join(base, "sounds")
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "sounds")


def path(index: int, pb: bool = False) -> str:
    names = PB_NAMES if pb else NAMES
    index = index if 0 <= index < len(names) else 0
    folder = os.path.join(_sound_dir(), "pb") if pb else _sound_dir()
    return os.path.join(folder, f"{index + 1}.wav")


def play(index: int, pb: bool = False):
    if sys.platform != "win32":
        return

    def work():
        try:
            import winsound

            winsound.PlaySound(path(index, pb), winsound.SND_FILENAME | winsound.SND_NODEFAULT)
        except Exception:
            pass

    threading.Thread(target=work, daemon=True).start()
