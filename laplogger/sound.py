"""'New record' jingles, synthesized in pure Python (no sound files needed)."""

from __future__ import annotations

import io
import math
import random
import struct
import sys
import threading
import wave

SR = 22050
NAMES = ["팡파레", "종소리", "레벨업", "코인 획득", "승리 박수"]


def _note(freq, dur, harm, decay, attack=0.008, vol=1.0, t0=0.0, buf=None, vib=0.0):
    """Add a note with additive harmonics [(multiple, amp)], exponential decay."""
    n = int(dur * SR)
    start = int(t0 * SR)
    for i in range(n):
        t = i / SR
        env = min(1.0, t / attack) * math.exp(-t * decay)
        f = freq * (1 + vib * math.sin(2 * math.pi * 5.5 * t))
        s = 0.0
        for m, a in harm:
            s += a * math.sin(2 * math.pi * f * m * t)
        j = start + i
        if j < len(buf):
            buf[j] += s * env * vol


def _empty(sec):
    return [0.0] * int(sec * SR)


BRASS = [(1, 1.0), (2, 0.6), (3, 0.45), (4, 0.3), (5, 0.18), (6, 0.1)]
PIANO = [(1, 1.0), (2, 0.4), (3, 0.2), (4, 0.1), (5, 0.05)]
BELL = [(1, 1.0), (2.76, 0.6), (5.4, 0.35), (8.93, 0.2), (13.3, 0.1)]
SPARK = [(1, 1.0), (2, 0.3), (3, 0.1)]


def _fanfare():
    b = _empty(2.4)
    # C5 C5 C5 E5 / then big C major chord held
    for t0, f in [(0.0, 523.25), (0.16, 523.25), (0.32, 523.25)]:
        _note(f, 0.18, BRASS, 5, vol=0.5, t0=t0, buf=b)
    _note(659.25, 0.3, BRASS, 3, vol=0.5, t0=0.48, buf=b)
    for f in (523.25, 659.25, 783.99, 1046.5):
        _note(f, 1.6, BRASS, 1.6, attack=0.02, vol=0.38, t0=0.85, buf=b, vib=0.004)
    return b


def _bell():
    b = _empty(3.0)
    for t0, f in [(0.0, 880.0), (0.38, 1108.7), (0.76, 1318.5)]:
        _note(f, 2.0, BELL, 2.2, attack=0.002, vol=0.4, t0=t0, buf=b)
    _note(1760.0, 2.0, BELL, 2.2, attack=0.002, vol=0.3, t0=1.2, buf=b)
    return b


def _levelup():
    b = _empty(2.2)
    seq = [523.25, 659.25, 783.99, 1046.5, 1318.5, 1568.0]
    for i, f in enumerate(seq):
        _note(f, 0.5, PIANO, 6, attack=0.004, vol=0.5, t0=i * 0.085, buf=b)
    for f in (1046.5, 1318.5, 1568.0, 2093.0):
        _note(f, 1.5, SPARK, 2.4, attack=0.004, vol=0.28, t0=0.6, buf=b)
    return b


def _coin():
    b = _empty(1.4)
    _note(987.77, 0.12, SPARK, 8, attack=0.002, vol=0.5, t0=0.0, buf=b)
    _note(1318.5, 1.1, [(1, 1.0), (2, 0.5), (3, 0.3)], 3.5, attack=0.002, vol=0.55, t0=0.09, buf=b)
    return b


def _applause():
    rnd = random.Random(7)
    b = _empty(3.2)
    # chord fanfare
    for f in (392.0, 523.25, 659.25, 783.99):
        _note(f, 1.2, BRASS, 2.2, attack=0.02, vol=0.3, t0=0.0, buf=b)
    # applause: dense random clicks with decaying density
    for i in range(len(b)):
        t = i / SR
        if t < 0.3:
            continue
        dens = min(1.0, (t - 0.3) / 0.4) * math.exp(-(max(0.0, t - 1.4)) * 0.9)
        if rnd_p(rnd, 0.08 * dens):
            amp = rnd.uniform(0.3, 1.0) * 0.5 * dens
            for k in range(40):
                j = i + k
                if j < len(b):
                    b[j] += amp * math.exp(-k / 6) * rnd.uniform(-1, 1)
    return b


def rnd_p(rnd, p):
    return rnd.random() < p


_BUILD = [_fanfare, _bell, _levelup, _coin, _applause]
_cache: dict[int, bytes] = {}


def render(index: int) -> bytes:
    index = index if 0 <= index < len(_BUILD) else 0
    if index in _cache:
        return _cache[index]
    buf = _BUILD[index]()
    peak = max(1e-9, max(abs(x) for x in buf))
    scale = 0.85 * 32767 / peak
    pcm = struct.pack("<%dh" % len(buf), *[max(-32768, min(32767, int(x * scale))) for x in buf])
    bio = io.BytesIO()
    with wave.open(bio, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm)
    _cache[index] = bio.getvalue()
    return _cache[index]


def play(index: int):
    if sys.platform != "win32":
        return

    def work():
        try:
            import winsound

            winsound.PlaySound(render(index), winsound.SND_MEMORY)
        except Exception:
            pass

    threading.Thread(target=work, daemon=True).start()
