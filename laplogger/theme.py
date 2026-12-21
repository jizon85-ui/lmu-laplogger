"""Colours, fonts and card artwork for the main window (design A, sky blue)."""

from __future__ import annotations

import os
import sys

BG = "#0f1112"
CARD = "#1a1d1f"
LINE = "#23272a"
FG = "#f2f4f0"
MUTED = "#9aa39f"
FAINT = "#7f8884"
SKY = "#5cc8ff"
INK = "#0f1112"  # text on the sky card
AMBER = "#ffb547"
BAD = "#ff6b6b"

UI = "Malgun Gothic"
NUM_FAMILY = "Chakra Petch"
NUM_FALLBACK = "Segoe UI"


def asset_dir(name: str) -> str:
    base = getattr(sys, "_MEIPASS", None)  # PyInstaller one-file temp dir
    if base:
        return os.path.join(base, name)
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", name)


def load_fonts() -> None:
    """Make the bundled number font usable by Tk (Windows, this process only)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        folder = asset_dir("fonts")
        for f in os.listdir(folder):
            if f.lower().endswith(".ttf"):
                ctypes.windll.gdi32.AddFontResourceExW(os.path.join(folder, f), 0x10, 0)  # FR_PRIVATE
    except Exception:  # noqa: BLE001
        pass


def num_family(root) -> str:
    from tkinter import font

    return NUM_FAMILY if NUM_FAMILY in font.families(root) else NUM_FALLBACK


def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _mix(a: str, b: str, t: float) -> tuple[int, int, int]:
    ra, rb = _rgb(a), _rgb(b)
    return tuple(round(x + (y - x) * t) for x, y in zip(ra, rb))


def card_image(w: int, h: int, fill: str, behind: str = BG, radius: int = 14, checker: bool = False):
    """A rounded card as a PIL image, drawn 3x and scaled down for smooth corners."""
    from PIL import Image, ImageDraw

    k = 3
    W, H, R = max(w, 1) * k, max(h, 1) * k, radius * k
    img = Image.new("RGB", (W, H), _rgb(behind))
    card = Image.new("RGB", (W, H), _rgb(fill))
    if checker:
        d = ImageDraw.Draw(card)
        sq = 10 * k
        tone = _mix(fill, INK, 0.16)
        x0 = W - 130 * k
        for row in range(0, H // sq + 1):
            for col in range(0, (W - x0) // sq + 1):
                if (row + col) % 2 == 0:
                    x, y = x0 + col * sq, row * sq
                    d.rectangle([x, y, x + sq - 1, y + sq - 1], fill=tone)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, W - 1, H - 1], radius=R, fill=255)
    img.paste(card, (0, 0), mask)
    return img.resize((max(w, 1), max(h, 1)), Image.LANCZOS)
