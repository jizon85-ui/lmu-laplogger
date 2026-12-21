"""Window + tray icon."""

from __future__ import annotations

import logging
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

from . import config as cfg
from . import sound
from .games import GameWatcher, fmt_delta, fmt_lap, grade_for, now_text
from .theme import AMBER, BAD, BG, CARD, FAINT, FG, INK, LINE, MUTED, SKY, UI, card_image, load_fonts, num_family
from .sheets import SheetError, Uploader, call

log = logging.getLogger(__name__)

def make_icon_image(size=64):
    from PIL import Image, ImageDraw

    S = 768
    k = S / 192  # artwork is laid out on a 192 x 192 grid
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    WHITE, LIME = (255, 255, 255, 255), (163, 248, 15, 255)

    def P(*v):
        return [x * k for x in v]

    d.rounded_rectangle(P(2, 2, 190, 190), radius=26 * k, fill=(28, 32, 34, 255))
    cx, cy, r = 92, 110, 61
    # lime checkered band, clipped to the dial
    band = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    b = ImageDraw.Draw(band)
    cw, ch, skew = 26, 20, 8
    for row, (y0, cols) in enumerate([(86, (0, 2)), (108, (-1, 1))]):
        for c in cols:
            x0 = 64 + c * cw - row * skew
            b.polygon(P(x0 + skew, y0, x0 + cw + skew, y0, x0 + cw, y0 + ch, x0, y0 + ch), fill=LIME)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).ellipse(P(cx - r + 6, cy - r + 6, cx + r - 6, cy + r - 6), fill=255)
    img.paste(band, (0, 0), Image.composite(band, Image.new("RGBA", (S, S)), mask).getchannel("A"))
    # dial ring, crown and side button
    d.ellipse(P(cx - r, cy - r, cx + r, cy + r), outline=WHITE, width=round(13 * k))
    d.rounded_rectangle(P(73, 16, 119, 31), radius=4 * k, fill=WHITE)
    d.rectangle(P(85, 30, 99, 46), fill=WHITE)
    btn = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(btn).rounded_rectangle(P(126, 43, 154, 57), radius=3 * k, fill=WHITE)
    btn = btn.rotate(-42, center=(140 * k, 50 * k), resample=Image.BICUBIC)
    img.alpha_composite(btn)
    return img.resize((size, size), Image.LANCZOS)


class Card(tk.Canvas):
    """A rounded card drawn from a PIL image; `layout(w, h)` places its text items."""

    def __init__(self, parent, height: int, fill: str, checker: bool = False):
        super().__init__(parent, height=height, bg=BG, highlightthickness=0, borderwidth=0)
        self.fill, self.checker = fill, checker
        self._img = None
        self._bg = self.create_image(0, 0, anchor="nw")
        self.bind("<Configure>", self._resize)

    def _resize(self, e):
        try:
            from PIL import ImageTk

            self._img = ImageTk.PhotoImage(card_image(e.width, e.height, self.fill, checker=self.checker))
            self.itemconfigure(self._bg, image=self._img)
        except Exception:  # noqa: BLE001
            self.configure(bg=self.fill)  # square card if the artwork can't be drawn
        self.layout(e.width, e.height)

    def layout(self, w, h):
        pass

    def set(self, item, **kw):
        cur = {k: self.itemcget(item, k) for k in kw}
        if any(str(cur[k]) != str(v) for k, v in kw.items()):
            self.itemconfigure(item, **kw)


class BestCard(Card):
    def __init__(self, parent, num_font):
        super().__init__(parent, height=134, fill=SKY, checker=True)
        self.label = self.create_text(18, 18, anchor="w", text="서킷 전체 베스트", fill=INK, font=(UI, 9, "bold"))
        self.lap = self.create_text(16, 64, anchor="w", text="-:--.---", fill=INK, font=(num_font, 40, "bold"))
        self.note = self.create_text(18, 112, anchor="w", text="", fill=INK, font=(UI, 9))
        self.badge_bg = self.create_rectangle(0, 0, 0, 0, fill=INK, outline=INK, state="hidden")
        self.badge = self.create_text(0, 68, anchor="w", text="", fill=SKY, font=(UI, 10, "bold"))

    def _badge_box(self):
        if not self.itemcget(self.badge, "text"):
            self.itemconfigure(self.badge_bg, state="hidden")
            return
        self.coords(self.badge, self.bbox(self.lap)[2] + 20, 68)
        x1, y1, x2, y2 = self.bbox(self.badge)
        self.coords(self.badge_bg, x1 - 8, y1 - 2, x2 + 8, y2 + 2)
        self.itemconfigure(self.badge_bg, state="normal")
        self.tag_raise(self.badge)

    def show(self, lap: str, note: str, grade: str):
        lap_changed = self.itemcget(self.lap, "text") != lap
        self.set(self.lap, text=lap)
        self.set(self.note, text=note)
        badge = f"{grade} 등급" if grade else ""
        if lap_changed or self.itemcget(self.badge, "text") != badge:
            self.itemconfigure(self.badge, text=badge)
            self._badge_box()


class SessionCard(Card):
    def __init__(self, parent, num_font):
        super().__init__(parent, height=86, fill=CARD)
        self.label = self.create_text(18, 22, anchor="w", text="이번 세션 베스트", fill=MUTED, font=(UI, 9))
        self.lap = self.create_text(16, 54, anchor="w", text="-:--.---", fill=FG, font=(num_font, 25, "bold"))
        self.badge_bg = self.create_rectangle(0, 0, 0, 0, fill=SKY, outline=SKY, state="hidden")
        self.badge = self.create_text(0, 54, anchor="w", text="", fill=INK, font=(UI, 9, "bold"))
        self.delta = self.create_text(0, 40, anchor="e", text="", fill=AMBER, font=(num_font, 15, "bold"))
        self.caption = self.create_text(0, 64, anchor="e", text="", fill=MUTED, font=(UI, 9))

    def layout(self, w, h):
        self.coords(self.delta, w - 18, 38)
        self.coords(self.caption, w - 18, 62)

    def show(self, lap: str, delta: str, caption: str, color: str, grade: str = ""):
        lap_changed = self.itemcget(self.lap, "text") != lap
        self.set(self.lap, text=lap)
        self.set(self.delta, text=delta, fill=color)
        self.set(self.caption, text=caption)
        badge = f"{grade} 등급" if grade else ""
        if lap_changed or self.itemcget(self.badge, "text") != badge:
            self.itemconfigure(self.badge, text=badge)
            if badge:
                x2 = self.bbox(self.lap)[2]
                self.coords(self.badge, x2 + 18, 56)
                bx1, by1, bx2, by2 = self.bbox(self.badge)
                self.coords(self.badge_bg, bx1 - 8, by1 - 2, bx2 + 8, by2 + 2)
                self.itemconfigure(self.badge_bg, state="normal")
                self.tag_raise(self.badge)
            else:
                self.itemconfigure(self.badge_bg, state="hidden")


class App:
    POLL = 0.25

    def __init__(self, start_hidden: bool):
        self.config = cfg.Config.load()
        self.events: queue.Queue = queue.Queue()
        self.watcher = GameWatcher()
        self.uploader = Uploader(self.config, self._on_upload)
        self.running = True
        self.tray = None
        self.status = None
        # sheet's all-time best for the circuit + car being driven
        self.best_key = None
        self.best = {"state": "idle"}
        self._sound_after_upload: set = set()  # laps whose sound waits for the sheet's answer

        load_fonts()
        self.root = tk.Tk()
        self.root.title(cfg.APP_TITLE)
        self.root.geometry("520x640")
        self.root.minsize(460, 560)
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.hide)
        try:
            from PIL import ImageTk
            self._icon = ImageTk.PhotoImage(make_icon_image(32))
            self.root.iconphoto(True, self._icon)
        except Exception:  # noqa: BLE001
            pass
        self.num_font = num_family(self.root)
        self._build()
        self._refresh_autostart()

        threading.Thread(target=self._game_loop, daemon=True).start()
        self._start_tray()
        self.root.after(200, self._tick)
        if start_hidden and self.config.url:
            self.root.withdraw()
        elif not self.config.url:
            self.root.after(400, self.open_settings)

    # ------------------------------------------------------------ UI
    def _build(self):
        root = self.root
        pad = 20

        head = tk.Frame(root, bg=BG, padx=pad, pady=12)
        head.pack(fill="x")
        self.dot = tk.Canvas(head, width=10, height=10, bg=BG, highlightthickness=0)
        self.dot_item = self.dot.create_oval(1, 1, 9, 9, fill=FAINT, outline="")
        self.dot.pack(side="left", padx=(0, 8))
        self.v_game = tk.StringVar(value="연결 안 됨")
        self.v_session = tk.StringVar(value="")
        tk.Label(head, textvariable=self.v_game, bg=BG, fg=FG, font=(UI, 10, "bold")).pack(side="left")
        tk.Label(head, textvariable=self.v_session, bg=BG, fg=MUTED, font=(UI, 9)).pack(side="left", padx=(8, 0))
        self.v_sheet = tk.StringVar(value="")
        self.l_sheet = tk.Label(head, textvariable=self.v_sheet, bg=BG, fg=MUTED, font=(UI, 9))
        self.l_sheet.pack(side="right")
        tk.Frame(root, bg=LINE, height=1).pack(fill="x")

        title = tk.Frame(root, bg=BG, padx=pad)
        title.pack(fill="x", pady=(16, 0))
        self.v_track = tk.StringVar(value="게임을 기다리는 중")
        self.v_car = tk.StringVar(value="")
        tk.Label(title, textvariable=self.v_track, bg=BG, fg=FG, font=(UI, 16, "bold"), anchor="w").pack(fill="x")
        tk.Label(title, textvariable=self.v_car, bg=BG, fg="#b9c0bc", font=(UI, 10), anchor="w").pack(fill="x")

        self.best_card = BestCard(root, self.num_font)
        self.best_card.pack(fill="x", padx=pad, pady=(14, 0))
        self.session_card = SessionCard(root, self.num_font)
        self.session_card.pack(fill="x", padx=pad, pady=(10, 0))

        tk.Label(root, text="기록 내역", bg=BG, fg=MUTED, font=(UI, 9), anchor="w").pack(fill="x", padx=pad, pady=(16, 4))

        bottom = tk.Frame(root, bg=BG)
        bottom.pack(side="bottom", fill="x")
        tk.Frame(bottom, bg=LINE, height=1).pack(fill="x")
        btns = tk.Frame(bottom, bg=BG, padx=pad, pady=12)
        btns.pack(fill="x")
        self._button(btns, "시트 열기", self.open_sheet, primary=True).pack(side="right", padx=(8, 0))
        self._button(btns, "설정", self.open_settings).pack(side="right")

        self.logbox = tk.Text(root, bg=BG, fg=FG, font=(UI, 9), borderwidth=0, highlightthickness=0,
                              wrap="none", cursor="arrow", spacing1=6, spacing3=6, height=6)
        self.logbox.pack(fill="both", expand=True, padx=pad)
        self.logbox.tag_configure("time", foreground=FAINT, font=(self.num_font, 9))
        self.logbox.tag_configure("hl", foreground=SKY, font=(self.num_font, 9, "bold"))
        self.logbox.tag_configure("num", font=(self.num_font, 9, "bold"))
        self.logbox.tag_configure("good", foreground=SKY, font=(self.num_font, 9, "bold"))
        self.logbox.tag_configure("warn", foreground=AMBER, font=(self.num_font, 9, "bold"))
        self.logbox.tag_configure("muted", foreground=MUTED)
        self.logbox.tag_configure("bad", foreground=BAD)
        self.logbox.bind("<Configure>", lambda e: self.logbox.configure(tabs=(max(e.width - 4, 50), "right")))
        self.logbox.configure(state="disabled")

        self._refresh_sheet_label()
        self._render()

    def _button(self, parent, text, cmd, primary=False):
        bg, fg = (FG, INK) if primary else (CARD, FG)
        return tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg, activebackground=SKY if primary else LINE,
                         activeforeground=INK if primary else FG, relief="flat", borderwidth=0, highlightthickness=0, cursor="hand2",
                         padx=16, pady=6, font=(UI, 10, "bold" if primary else "normal"))

    def add_log(self, *parts, right=None):
        """parts: plain strings or (text, tag) pairs; right: (text, tag) shown at the right edge."""
        segs = [p if isinstance(p, tuple) else (p, None) for p in parts]
        box = self.logbox
        box.configure(state="normal")
        box.insert("1.0", "\n")
        if right:
            box.insert("1.0", right[0], right[1] or ())
            box.insert("1.0", "\t")
        for text, tag in reversed(segs):
            box.insert("1.0", text, tag or ())
        box.insert("1.0", time.strftime("%H:%M") + "   ", "time")
        if int(box.index("end-1c").split(".")[0]) > 200:
            box.delete("201.0", "end")
        box.configure(state="disabled")
        log.info("".join(t for t, _ in segs) + (f"  {right[0]}" if right else ""))

    def _refresh_sheet_label(self, extra: str = ""):
        if not self.config.url:
            self.v_sheet.set("구글시트 연결 안 됨 → 설정")
            self.l_sheet.configure(fg=AMBER)
            return
        n = self.uploader.pending()
        txt = f"보내지 못한 기록 {n}개 · 자동 재전송" if n else "구글시트 연결됨"
        self.v_sheet.set(extra or txt)
        self.l_sheet.configure(fg=BAD if extra else (AMBER if n else MUTED))

    # ------------------------------------------------------------ loops
    def _game_loop(self):
        while self.running:
            try:
                for rec in self.watcher.poll():
                    self.events.put(("lap", rec))
                self.events.put(("status", self.watcher.status))
            except Exception:  # noqa: BLE001
                log.exception("poll failed")
            time.sleep(self.POLL)

    def _on_upload(self, item, res, err):
        self.events.put(("upload", (item, res, err)))

    def _tick(self):
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == "status":
                    self._show_status(data)
                elif kind == "lap":
                    self._new_lap(data)
                elif kind == "upload":
                    self._upload_done(*data)
                elif kind == "best":
                    self._best_loaded(*data)
        except queue.Empty:
            pass
        if self.running:
            self.root.after(200, self._tick)

    # ------------------------------------------------------------ circuit best
    REF_RETRY = 60.0  # seconds between quiet re-asks while the grade reference is missing

    def _fetch_best(self, st, quiet: bool = False):
        """Ask the sheet for this circuit + car's record. quiet: keep showing the current value meanwhile."""
        key = st.key()
        self.best_key = key
        self._best_asked = time.monotonic()
        if key is None:
            self.best = {"state": "idle"}
            return
        if not self.config.url:
            self.best = {"state": "nourl"}
            return
        if not quiet:
            self.best = {"state": "loading"}
        url, secret, query = self.config.url, self.config.secret, st.best_query()

        def work():
            try:
                res, err = call(url, secret, query, timeout=20), None
            except SheetError as e:
                res, err = None, str(e)
            self.events.put(("best", (key, res, err)))

        threading.Thread(target=work, daemon=True).start()

    def _best_loaded(self, key, res, err):
        if key != self.best_key:
            return
        if err:
            log.warning("circuit best lookup failed: %s", err)
            self.best = {"state": "error"}
        elif res.get("best"):
            self.best = {"state": "ok", "best": float(res["best"]), "grade": res.get("grade") or "", "time": res.get("time") or ""}
        else:
            self.best = {"state": "none"}
        self.best["ref"] = float(res["ref"]) if res and res.get("ref") else None
        self._render()

    def _set_best_from_sheet(self, item, lap, grade, when):
        key = (item.get("game"), item.get("circuit"), item.get("car"))
        if key != self.best_key or not lap:
            return
        self.best = {"state": "ok", "best": float(lap), "grade": grade or "", "time": when or "", "ref": self.best.get("ref")}

    def _grade(self, sec, stored: str = "") -> str:
        """Grade from the live reference lap (LMU) or, failing that, what the sheet stored."""
        return grade_for(sec, self.best.get("ref")) or stored

    def _best_lap(self):
        return self.best.get("best") if self.best.get("state") == "ok" else None

    # ------------------------------------------------------------ rendering
    def _show_status(self, st):
        self.status = st
        if st.key() != self.best_key:
            self._fetch_best(st)
        elif (st.game == "LMU" and self.best.get("state") in ("ok", "none") and not self.best.get("ref")
              and time.monotonic() - getattr(self, "_best_asked", 0) > self.REF_RETRY):
            self._fetch_best(st, quiet=True)  # e.g. the circuit was just linked in the sheet
        self._render()

    def _render(self):
        st = self.status
        if st is None or not st.connected:
            self.dot.itemconfigure(self.dot_item, fill=FAINT)
            self.v_game.set("연결 안 됨")
            self.v_session.set("")
            self.v_track.set("게임을 기다리는 중")
            self.v_car.set("LMU 또는 오토모빌리스타2를 실행하면 자동으로 연결돼요")
            self.best_card.show("-:--.---", "서킷에 들어가면 이 차량의 최고 기록이 보여요", "")
            self.session_card.show("-:--.---", "", "", MUTED)
            return
        self.dot.itemconfigure(self.dot_item, fill=SKY)
        self.v_game.set("르망 얼티밋" if st.game == "LMU" else "오토모빌리스타2")
        self.v_session.set(st.session if st.circuit else "")
        if not st.circuit:
            self.v_track.set("메뉴 / 차고에 있어요")
            self.v_car.set("서킷에 들어가면 기록을 시작해요")
            self.best_card.show("-:--.---", "", "")
            self.session_card.show("-:--.---", "", "", MUTED)
            return
        self.v_track.set(st.circuit)
        self.v_car.set(f"{st.car} · {st.cls}" if st.cls else st.car)

        b = self.best
        notes = {
            "loading": "시트에서 불러오는 중…",
            "none": "시트에 아직 기록이 없어요",
            "nourl": "구글시트를 연결하면 보여요",
            "error": "시트에서 불러오지 못했어요",
        }
        if b.get("state") == "ok":
            self.best_card.show(fmt_lap(b["best"]), f"{b['time']} 기록" if b.get("time") else "", self._grade(b["best"], b.get("grade", "")))
        else:
            self.best_card.show("-:--.---", notes.get(b.get("state"), ""), "")

        sb, best = st.session_best, self._best_lap()
        g = self._grade(sb) if sb > 0 else ""
        if sb > 0 and best:
            gap = sb - best
            if gap < -0.0005:
                self.session_card.show(fmt_lap(sb), fmt_delta(gap), "새 기록!", SKY, g)
            else:
                self.session_card.show(fmt_lap(sb), fmt_delta(gap), "베스트까지", AMBER, g)
        elif sb > 0 and b.get("state") == "none":
            self.session_card.show(fmt_lap(sb), "첫 기록", "시트에 새로 올라가요", SKY, g)
        else:
            self.session_card.show(fmt_lap(sb) if sb > 0 else "-:--.---", "", "", MUTED, g)

    def _new_lap(self, rec):
        best = self._best_lap() if (rec.game, rec.circuit, rec.car) == self.best_key else None
        right = None
        if best:
            gap = rec.lap - best
            right = (fmt_delta(gap), "good" if gap < 0 else "warn")
        g = self._grade(rec.lap) if (rec.game, rec.circuit, rec.car) == self.best_key else ""
        self.add_log("세션 베스트 ", (fmt_lap(rec.lap), "hl"), (f"  {g}", "muted") if g else "", right=right)
        # personal best = faster than the sheet's record for this circuit + car
        state = self.best.get("state") if (rec.game, rec.circuit, rec.car) == self.best_key else None
        if state == "ok":
            pb = rec.lap < best - 0.0005
            self._play(pb)
            if pb:
                self.best = dict(self.best, best=rec.lap, grade="", time=now_text())
        elif state == "none":
            self._play(True)
            self.best = {"state": "ok", "best": rec.lap, "grade": "", "time": now_text(), "ref": self.best.get("ref")}
        else:
            self._sound_after_upload.add(self._lap_id(rec.payload()))
        if not self.config.url:
            self.add_log(("구글시트가 연결되지 않아 기록을 보관만 해요 (설정에서 연결)", "muted"))
        self.uploader.add(rec.payload())
        self._refresh_sheet_label()

    def _upload_done(self, item, res, err):
        if err:
            self._refresh_sheet_label(f"보내기 실패: {err}")
            return
        lap = fmt_lap(item.get("lap"))
        if res.get("updated"):
            prev = res.get("prev")
            if prev:
                self.add_log("시트 저장 ", (f"{fmt_lap(prev)} → {lap}", "hl"), (f"  {res['grade']}", "muted") if res.get("grade") else "",
                             right=(fmt_delta(item["lap"] - prev), "good"))
            else:
                self.add_log("시트 저장 ", (lap, "hl"), " · 첫 기록", (f"  {res['grade']}", "muted") if res.get("grade") else "",
                             right=("NEW", "good"))
            if res.get("newCar"):
                self.add_log((f"새 차량 탭을 만들었어요: {res.get('car')}", "muted"))
            self._set_best_from_sheet(item, item.get("lap"), res.get("grade"), res.get("time"))
            self.notify("개인 신기록 저장", f"{lap}  {res.get('circuit')} / {res.get('car')}")
            self._play_after_upload(item, True)
        else:
            self._play_after_upload(item, False)
            self.add_log(("시트 기록이 더 빨라서 그대로 둬요 ", "muted"), (fmt_lap(res.get("prev")), "num"))
            self._set_best_from_sheet(item, res.get("prev"), res.get("grade"), res.get("time"))
        self._refresh_sheet_label()
        self._render()

    def _play(self, pb: bool):
        if pb and self.config.pb_sound:
            sound.play(self.config.pb_sound_index, pb=True)
        elif not pb and self.config.sound:
            sound.play(self.config.sound_index)

    @staticmethod
    def _lap_id(payload: dict) -> tuple:
        return (payload.get("game"), payload.get("circuit"), payload.get("car"), payload.get("lap"), payload.get("time"))

    def _play_after_upload(self, item: dict, pb: bool):
        lid = self._lap_id(item)
        if lid in self._sound_after_upload:
            self._sound_after_upload.discard(lid)
            self._play(pb)

    def _refresh_autostart(self):
        """Keep the autostart entry pointing at this exe, e.g. after it was renamed."""
        try:
            if getattr(sys, "frozen", False) and cfg.autostart_enabled():
                cfg.set_autostart(True)
        except OSError:
            log.exception("autostart refresh failed")

    # ------------------------------------------------------------ actions
    def open_sheet(self):
        if not self.config.url:
            self.open_settings()
            return

        def work():
            try:
                res = call(self.config.url, self.config.secret, {"action": "ping"})
                webbrowser.open(res.get("url") or "https://docs.google.com/spreadsheets")
            except SheetError as e:
                self.events.put(("upload", ({}, None, str(e))))

        threading.Thread(target=work, daemon=True).start()

    def open_settings(self):
        SettingsDialog(self)

    def show(self):
        self.root.after(0, self._show)

    def _show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def hide(self):
        self.root.withdraw()
        if not getattr(self, "_hint_shown", False):
            self._hint_shown = True
            self.notify(cfg.APP_TITLE, "트레이에서 계속 기록해요. 아이콘을 두 번 누르면 창이 열려요.")

    def notify(self, title, msg):
        if self.tray is not None:
            try:
                self.tray.notify(msg, title)
            except Exception:  # noqa: BLE001
                pass

    def quit(self):
        self.running = False
        self.uploader.close()
        self.watcher.close()
        if self.tray is not None:
            try:
                self.tray.stop()
            except Exception:  # noqa: BLE001
                pass
        self.root.after(0, self.root.destroy)

    def _start_tray(self):
        try:
            import pystray
        except ImportError:
            return
        menu = pystray.Menu(
            pystray.MenuItem("창 열기", lambda: self.show(), default=True),
            pystray.MenuItem("구글시트 열기", lambda: self.open_sheet()),
            pystray.MenuItem("종료", lambda: self.root.after(0, self.quit)),
        )
        self.tray = pystray.Icon(cfg.APP_NAME, make_icon_image(64), cfg.APP_TITLE, menu)
        self.tray.run_detached()

    def run(self):
        self.root.mainloop()


class SettingsDialog:
    def __init__(self, app: App):
        self.app = app
        top = self.top = tk.Toplevel(app.root)
        top.title("설정")
        top.configure(bg=BG, padx=16, pady=14)
        top.resizable(False, False)
        top.transient(app.root)
        font = ("Malgun Gothic", 10)

        def label(t, r):
            tk.Label(top, text=t, bg=BG, fg=FG, font=font, anchor="w").grid(row=r, column=0, sticky="w", pady=4)

        label("구글시트 웹 앱 주소", 0)
        self.url = ttk.Entry(top, width=58)
        self.url.insert(0, app.config.url)
        self.url.grid(row=1, column=0, columnspan=2, sticky="we")
        label("비밀번호 (Apps Script 의 SECRET)", 2)
        self.secret = ttk.Entry(top, width=30, show="•")
        self.secret.insert(0, app.config.secret)
        self.secret.grid(row=3, column=0, sticky="w")

        self.v_auto = tk.BooleanVar(value=cfg.autostart_enabled())
        self.v_hidden = tk.BooleanVar(value=app.config.start_hidden)
        self.v_sound = tk.BooleanVar(value=app.config.sound)
        self.v_pb_sound = tk.BooleanVar(value=app.config.pb_sound)
        tk.Checkbutton(top, text="윈도우를 켜면 자동으로 실행 (트레이로)", variable=self.v_auto, bg=BG, fg=FG,
                       selectcolor=CARD, activebackground=BG, activeforeground=FG, font=font).grid(row=4, column=0, columnspan=2, sticky="w", pady=(10, 0))
        tk.Checkbutton(top, text="실행할 때 창 없이 트레이로 시작", variable=self.v_hidden, bg=BG, fg=FG,
                       selectcolor=CARD, activebackground=BG, activeforeground=FG, font=font).grid(row=5, column=0, columnspan=2, sticky="w")
        self.cb_sound = self._sound_row(6, "이번 세션 베스트 갱신 소리", self.v_sound, sound.NAMES, app.config.sound_index, False)
        self.cb_pb_sound = self._sound_row(7, "개인 신기록 (시트 기록 갱신) 소리", self.v_pb_sound, sound.PB_NAMES,
                                           app.config.pb_sound_index, True)

        self.v_msg = tk.StringVar(value="")
        self.msg = tk.Label(top, textvariable=self.v_msg, bg=BG, fg=MUTED, font=font, anchor="w", justify="left", wraplength=460)
        self.msg.grid(row=8, column=0, columnspan=2, sticky="we", pady=(10, 4))

        btns = tk.Frame(top, bg=BG)
        btns.grid(row=9, column=0, columnspan=2, sticky="e", pady=(6, 0))
        ttk.Button(btns, text="연결 테스트", command=self.test).pack(side="left", padx=4)
        ttk.Button(btns, text="저장", command=self.save).pack(side="left", padx=4)
        ttk.Button(btns, text="닫기", command=top.destroy).pack(side="left", padx=4)
        top.grab_set()

    def _sound_row(self, row, text, var, names, index, pb):
        font = ("Malgun Gothic", 10)
        box = tk.Frame(self.top, bg=BG)
        box.grid(row=row, column=0, columnspan=2, sticky="w", pady=(10 if row == 6 else 4, 0))
        tk.Checkbutton(box, text=text, variable=var, bg=BG, fg=FG, selectcolor=CARD, activebackground=BG,
                       activeforeground=FG, font=font, width=28, anchor="w").pack(side="left")
        cb = ttk.Combobox(box, state="readonly", width=14, values=[f"{i + 1}. {n}" for i, n in enumerate(names)])
        cb.current(min(max(index, 0), len(names) - 1))
        cb.pack(side="left", padx=6)
        ttk.Button(box, text="들어보기", command=lambda: sound.play(cb.current(), pb=pb)).pack(side="left")
        return cb

    def test(self):
        url, secret = self.url.get().strip(), self.secret.get().strip()
        self.v_msg.set("연결하는 중…")
        self.msg.configure(fg=MUTED)

        def work():
            try:
                res = call(url, secret, {"action": "ping"}, timeout=20)
                ams2 = res.get("ams2")
                text = f"연결 성공: {res.get('name')}" + (f"\n오모빌2 파일: {ams2}" if ams2 else "\n오모빌2 파일을 찾지 못했어요")
                ok = True
            except SheetError as e:
                text, ok = f"연결 실패: {e}", False
            self.top.after(0, lambda: (self.v_msg.set(text), self.msg.configure(fg=SKY if ok else BAD)))

        threading.Thread(target=work, daemon=True).start()

    def save(self):
        c = self.app.config
        c.url, c.secret = self.url.get().strip(), self.secret.get().strip()
        c.start_hidden = bool(self.v_hidden.get())
        c.sound = bool(self.v_sound.get())
        c.sound_index = max(self.cb_sound.current(), 0)
        c.pb_sound = bool(self.v_pb_sound.get())
        c.pb_sound_index = max(self.cb_pb_sound.current(), 0)
        c.save()
        try:
            cfg.set_autostart(bool(self.v_auto.get()))
        except OSError as e:
            messagebox.showwarning("자동 실행", f"자동 실행 설정을 못 했어요: {e}", parent=self.top)
        self.app._refresh_sheet_label()
        self.app.uploader.retry_now()
        self.top.destroy()


def single_instance() -> bool:
    if sys.platform != "win32":
        return True
    import ctypes

    ctypes.windll.kernel32.CreateMutexW(None, False, "Global\\LMU_LapLogger_v3")
    return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(cfg.log_path(), encoding="utf-8")],
    )
    if not single_instance():
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo(cfg.APP_TITLE, "이미 실행 중이에요. 트레이 아이콘을 확인하세요.")
        return
    config = cfg.Config.load()
    App(start_hidden="--tray" in sys.argv or config.start_hidden).run()
