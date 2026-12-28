"""Window + tray icon."""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import queue
import secrets
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

from . import config as cfg
from . import sound, update
from .build_info import BUILD
from .games import GameWatcher, fmt_delta, fmt_lap, grade_for, now_text, setup_labels, setup_values
from .theme import AMBER, BAD, BG, CARD, FAINT, FG, INK, LINE, MUTED, SKY, UI, asset_dir, card_image, load_fonts, num_family
from .sheets import SheetError, Uploader, already_saved, call, is_held, same_lap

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
    COLUMNS = (18, 126, 168, 232, 300)  # left edge of each setup value; ends before the checkers

    def __init__(self, parent, num_font):
        super().__init__(parent, height=184, fill=SKY, checker=True)
        self.label = self.create_text(18, 18, anchor="w", text="서킷 전체 베스트", fill=INK, font=(UI, 9, "bold"))
        self.lap = self.create_text(16, 64, anchor="w", text="-:--.---", fill=INK, font=(num_font, 40, "bold"))
        self.setup = [(self.create_text(x, 108, anchor="w", text="", fill=INK, font=(UI, 8)),
                       self.create_text(x, 129, anchor="w", text="", fill=INK, font=(num_font, 13, "bold"))) for x in self.COLUMNS]
        self.note = self.create_text(18, 162, anchor="w", text="", fill=INK, font=(UI, 9))
        self.badge_bg = self.create_rectangle(0, 0, 0, 0, fill=INK, outline=INK, state="hidden")
        self.badge = self.create_text(0, 68, anchor="w", text="", fill=SKY, font=(UI, 10, "bold"))

    def show_setup(self, labels: list, values: dict):
        for i, (label, value) in enumerate(self.setup):
            name = labels[i] if i < len(labels) else ""
            self.set(label, text=name)
            self.set(value, text=(values.get(name) or "-") if name else "")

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
    POLL = 0.05  # seconds between looks at the game
    TICK = 50  # milliseconds between window updates
    STATUS_EVERY = 1.0  # send an unchanged status this often, for the retry timers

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
        self._best_changed = False  # self.best got a newer lap since the last question to the sheet
        self._best_asked = 0.0
        self._sound_after_upload: set = set()  # laps that may still turn out to be a personal best
        self._completing: list = []  # [record, sheet address, password] of laps waiting for their garage setup
        self._told: set = set()  # problems with waiting records that are already in the list
        self.sheet_ok = None  # None: checking, True / False: last answer
        self.sheet_url = ""  # the sheet's own address, or the Excel file's path
        self._sheet_checked = 0.0
        self._old_server_told = False
        self._last_error = ""
        self.settings = None
        self.release = None  # newer version on GitHub
        self.updating = False

        load_fonts()
        self.root = tk.Tk()
        self.root.report_callback_exception = lambda *exc: log.error("UI error", exc_info=exc)
        self.root.title(cfg.APP_TITLE)
        self.root.geometry("520x690")
        self.root.minsize(460, 610)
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
        if update.supported():
            threading.Thread(target=self._update_loop, daemon=True).start()
        self._check_sheet()
        self.root.after(self.TICK, self._tick)
        if start_hidden and self.config.target:
            self.root.withdraw()
        elif not self.config.target:
            self.root.after(400, self.open_welcome)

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
        self.head_line = tk.Frame(root, bg=LINE, height=1)
        self.head_line.pack(fill="x")

        # shown only while there is a newer version
        self.update_bar = tk.Frame(root, bg=CARD, padx=pad, pady=8)
        self.v_update = tk.StringVar(value="")
        tk.Label(self.update_bar, textvariable=self.v_update, bg=CARD, fg=FG, font=(UI, 10), anchor="w").pack(side="left")
        self.update_button = self._button(self.update_bar, "업데이트", self.start_update, primary=True)
        self.update_button.configure(pady=3)
        self.update_button.pack(side="right")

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
        self._button(btns, "기록 열기", self.open_sheet, primary=True).pack(side="right", padx=(8, 0))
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

    def _refresh_sheet_label(self):
        if not self.config.target:
            self.v_sheet.set("저장할 곳을 정하지 않았어요 → 설정")
            self.l_sheet.configure(fg=AMBER)
            return
        n, held = self.uploader.pending(), self.uploader.held()
        file = self.config.is_file
        if held:
            txt, color = f"기록 {held}개 보류 중 · {'파일' if file else '시트'} 확인 필요", BAD if self.sheet_ok is False else AMBER
        elif n and n == self.uploader.elsewhere(self.config.target):
            txt, color = f"이전 저장 위치로 보낼 기록 {n}개 · 자동 재전송", AMBER
        elif n:
            txt, color = f"저장 못 한 기록 {n}개 · 자동 재시도" if file else f"보내지 못한 기록 {n}개 · 자동 재전송", BAD if self.sheet_ok is False else AMBER
        elif file:
            txt, color = ("엑셀 파일을 쓰지 못했어요", BAD) if self.sheet_ok is False else ("엑셀 파일에 저장", MUTED)
        elif self.sheet_ok is False:
            txt, color = "구글시트에 연결하지 못했어요", BAD
        else:
            txt, color = "구글시트 연결됨" if self.sheet_ok else "구글시트 확인 중…", MUTED
        self.v_sheet.set(txt)
        self.l_sheet.configure(fg=color)

    # ------------------------------------------------------------ sheet connection
    SHEET_RECHECK = 60.0

    def _check_sheet(self):
        """Ask the sheet if it is there, so a wrong address shows up before the first lap."""
        self._sheet_checked = time.monotonic()
        if not self.config.target:
            return
        url, secret = self.config.target, self.config.secret

        def work():
            try:
                res, err = call(url, secret, {"action": "ping"}), None
            except SheetError as e:
                res, err = None, str(e)
            self.events.put(("ping", (url, res, err)))

        threading.Thread(target=work, daemon=True).start()

    def _ping_done(self, url, res, err):
        if url != self.config.target:
            return
        if res and self.config.is_file and self.uploader.pending():
            self.sheet_url = str(res.get("url") or "")
            return  # readable, but the waiting laps still can't be written (open in Excel)
        self._sheet_answer(err)
        if res:
            if res.get("created"):
                self.add_log(("새 기록 파일을 만들었어요", "muted"))
            self.sheet_url = str(res.get("url") or "")
            if old_server(res) and not self._old_server_told:
                self._old_server_told = True
                self.add_log((OLD_SERVER, "bad"))

    def _sheet_answer(self, err):
        """Remember whether the sheet is reachable; write each new problem in the list once."""
        self.sheet_ok = not err
        if err and err != self._last_error:
            self.add_log((f"{'파일 저장' if self.config.is_file else '구글시트 연결'} 문제: {err}", "bad"))
        self._last_error = err or ""
        self._refresh_sheet_label()

    # ------------------------------------------------------------ new version
    UPDATE_EVERY = 3 * 3600.0
    UPDATE_RETRY = 600.0  # after a check without an answer, e.g. no internet yet right after Windows starts

    def _update_loop(self):
        time.sleep(3)
        while self.running:
            wait = self.UPDATE_EVERY
            try:
                found = update.check()
                if found:
                    self.later(lambda r=found: self._update_found(r))
            except Exception as e:  # noqa: BLE001 - never bother the user with a failed check
                log.warning("update check failed: %s", e)
                wait = self.UPDATE_RETRY
            time.sleep(wait)

    def _update_found(self, release):
        if self.updating or (self.release and self.release.build >= release.build):
            return
        self.release = release
        self._show_update(f"새 버전이 나왔어요 (build {release.build})", "업데이트", self.start_update)
        self.add_log((f"새 버전이 나왔어요: build {release.build}", "muted"))
        self._tell_update(release)

    def _tell_update(self, release):
        """Tray message, held back while the user is on a circuit."""
        if self.release is not release or self.updating:
            return
        if self.status is not None and self.status.connected and self.status.circuit:
            self.root.after(30_000, lambda: self._tell_update(release))
            return
        self.notify("새 버전이 나왔어요", "창을 열고 [업데이트]를 누르면 바로 바뀌어요. 설정과 기록은 그대로예요.")

    def _show_update(self, text, button="", cmd=None):
        """The bar under the title. Without a button text the button can't be pressed."""
        self.v_update.set(text)
        if button:
            self.update_button.configure(text=button, command=cmd, state="normal")
        else:
            self.update_button.configure(state="disabled")
        self.update_bar.pack(fill="x", after=self.head_line)

    def start_update(self, downloaded: bool = False):
        """Download the new exe, start it and quit so it can take this one's place. downloaded: the file is already there (selftest)."""
        if self.updating:
            return
        self.updating = True
        release, hidden = self.release, self.root.state() == "withdrawn"
        self._show_update("새 버전을 받는 중…")

        def progress(percent):
            self.later(lambda: self._show_update(f"새 버전을 받는 중… {percent}%"))

        def work():
            try:
                if not downloaded:
                    update.download(release, progress)
                self.later(lambda: self._show_update("새 버전으로 바꾸는 중… 곧 다시 켜져요"))
                update.install(hidden)
            except Exception as e:  # noqa: BLE001 - the app goes on with the version it has
                log.exception("update failed")
                error = e if isinstance(e, update.UpdateError) else update.UpdateError("업데이트하지 못했어요", manual=True)
                self.later(lambda: self._update_failed(error))
                return
            self.later(self.quit)

        threading.Thread(target=work, daemon=True).start()

    def _update_failed(self, error):
        self.updating = False
        self.add_log((f"업데이트 실패: {error}", "bad"))
        if error.manual:
            self._show_update("자동으로 바꾸지 못했어요", "직접 받기", lambda: webbrowser.open(update.PAGE))
        else:
            self._show_update("새 버전을 받지 못했어요", "다시 시도", self.start_update)

    # ------------------------------------------------------------ loops
    def _game_loop(self):
        sent, sent_at = None, 0.0
        while self.running:
            try:
                for rec in self.watcher.poll():
                    self.events.put(("lap", rec))
                st, now = self.watcher.status, time.monotonic()
                if st != sent or now - sent_at >= self.STATUS_EVERY:
                    self.events.put(("status", st))
                    sent, sent_at = st, now
            except Exception:  # noqa: BLE001
                log.exception("poll failed")
            time.sleep(self.POLL)

    def _on_upload(self, item, res, err, target):
        self.events.put(("upload", (item, res, err, target)))

    def _tick(self):
        while self.running:
            try:
                kind, data = self.events.get_nowait()
            except queue.Empty:
                break
            try:
                self._handle(kind, data)
            except Exception:  # noqa: BLE001 - one bad event must not stop the window
                log.exception("event %s failed", kind)
        if self.running:
            if (self.sheet_ok is False or not self.sheet_url) and time.monotonic() - self._sheet_checked > self.SHEET_RECHECK:
                self._check_sheet()
            self.root.after(self.TICK, self._tick)

    def _handle(self, kind, data):
        if kind == "status":
            self._show_status(data)
        elif kind == "lap":
            self._new_lap(data)
        elif kind == "send":
            self._send_lap(data)
        elif kind == "upload":
            self._upload_done(*data)
        elif kind == "best":
            self._best_loaded(*data)
        elif kind == "ping":
            self._ping_done(*data)
        elif kind == "call":  # work handed over from another thread (tray menu, connection test)
            data()

    # ------------------------------------------------------------ circuit best
    REF_RETRY = 60.0  # seconds between quiet re-asks while the grade reference is missing
    ERROR_RETRY = 30.0  # and after a failed lookup

    def _fetch_best(self, st, quiet: bool = False):
        """Ask the sheet for this circuit + car's record. quiet: keep showing the current value meanwhile."""
        key = st.key()
        self.best_key = key
        self._best_asked = time.monotonic()
        self._best_changed = False
        if key is None:
            self.best = {"state": "idle"}
            return
        if not self.config.target:
            self.best = {"state": "nourl"}
            return
        if not quiet:
            self.best = {"state": "loading"}
        url, secret, query = self.config.target, self.config.secret, st.best_query()

        def work():
            try:
                res, err = call(url, secret, query, timeout=20), None
            except SheetError as e:
                res, err = None, str(e)
            self.events.put(("best", (url, key, res, err)))

        threading.Thread(target=work, daemon=True).start()

    def _best_loaded(self, url, key, res, err):
        if key != self.best_key or url != self.config.target:  # an answer from the previous sheet is no use
            return
        if err:
            log.warning("circuit best lookup failed: %s", err)
            if self._best_lap() is None:  # keep a value we already know
                self.best = {"state": "error"}
            self._render()
            return
        self._sheet_answer(None)
        sheet_best = float(res["best"]) if res.get("best") else None
        mine = self._best_lap() if self._best_changed else None
        if mine and (sheet_best is None or mine < sheet_best):
            pass  # a lap driven after we asked is faster than this answer
        elif sheet_best:
            self.best = {"state": "ok", "best": sheet_best, "grade": res.get("grade") or "", "time": res.get("time") or "",
                         "setup": res.get("setup") or self._known_setup(sheet_best)}
        else:
            self.best = {"state": "none"}
        self.best["ref"] = float(res["ref"]) if res.get("ref") else None
        self._render()

    def _known_setup(self, lap) -> dict:
        """The setup already on show, if it belongs to this very lap (an older sheet code doesn't send it)."""
        known = self._best_lap()
        return (self.best.get("setup") or {}) if known and abs(known - lap) < 0.0005 else {}

    def _set_best_from_sheet(self, item, lap, grade, when, setup):
        key = (item.get("game"), item.get("circuit"), item.get("car"))
        if key != self.best_key or not lap:
            return
        known = self._best_lap()
        if known and known < float(lap) - 0.0005:
            return  # a faster lap is already on its way to the sheet
        self._best_changed = True
        self.best = {"state": "ok", "best": float(lap), "grade": grade or "", "time": when or "",
                     "setup": setup or self._known_setup(float(lap)), "ref": self.best.get("ref")}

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
              and time.monotonic() - self._best_asked > self.REF_RETRY):
            self._fetch_best(st, quiet=True)  # e.g. the circuit was just linked in the sheet
        elif self.best.get("state") == "error" and time.monotonic() - self._best_asked > self.ERROR_RETRY:
            self._fetch_best(st, quiet=True)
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
            self.best_card.show_setup([], {})
            self.session_card.show("-:--.---", "", "", MUTED)
            return
        self.dot.itemconfigure(self.dot_item, fill=SKY)
        self.v_game.set("르망 얼티밋" if st.game == "LMU" else "오토모빌리스타2")
        self.v_session.set(st.session if st.circuit else "")
        if not st.circuit:
            self.v_track.set("메뉴 / 차고에 있어요")
            self.v_car.set("서킷에 들어가면 기록을 시작해요")
            self.best_card.show("-:--.---", "", "")
            self.best_card.show_setup([], {})
            self.session_card.show("-:--.---", "", "", MUTED)
            return
        self.v_track.set(st.circuit)
        self.v_car.set(f"{st.car} · {st.cls}" if st.cls else st.car)

        b = self.best
        notes = {
            "loading": "기록을 불러오는 중…",
            "none": "아직 저장된 기록이 없어요",
            "nourl": "저장할 곳을 정하면 보여요",
            "error": "기록을 불러오지 못했어요",
        }
        self.best_card.show_setup(setup_labels(st.game), b.get("setup") or {})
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
            elif gap <= 0.0005:
                self.session_card.show(fmt_lap(sb), "최고 기록", "이 세션에서 세웠어요", SKY, g)
            else:
                self.session_card.show(fmt_lap(sb), fmt_delta(gap), "베스트까지", AMBER, g)
        elif sb > 0 and b.get("state") == "none":
            self.session_card.show(fmt_lap(sb), "첫 기록", "새로 저장돼요", SKY, g)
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
                self._best_changed = True
                self.best = dict(self.best, best=rec.lap, grade="", time=now_text(), setup=setup_values(rec.fields))
        elif state == "none":
            self._play(True)
            self._best_changed = True
            self.best = {"state": "ok", "best": rec.lap, "grade": "", "time": now_text(), "setup": setup_values(rec.fields), "ref": self.best.get("ref")}
        else:
            # sheet record not known yet: ring now, and celebrate later if the sheet says it was one
            self._play(False)
            self._sound_after_upload.add(self._lap_id(rec.payload()))
        if not self.config.target:
            self.add_log(("저장할 곳이 없어 기록을 보관만 해요 (설정에서 선택)", "muted"))
        self._completing.append([rec, self.config.target, self.config.secret])

        def work():
            try:
                rec.complete()
            except Exception:  # noqa: BLE001 - save the lap even without its setup
                log.exception("garage setup failed")
            self.events.put(("send", rec))

        threading.Thread(target=work, daemon=True).start()

    def _send_lap(self, rec):
        for entry in self._completing:
            if entry[0] is rec:
                self._completing.remove(entry)
                self.uploader.add(rec.payload(), *entry[1:])
                self._refresh_sheet_label()
                return

    def _tell_once(self, key, *lines):
        """Retries repeat the same answer; write it in the list only the first time."""
        if key in self._told:
            return False
        self._told.add(key)
        for line in lines:
            self.add_log(*line)
        return True

    def _upload_held(self, item, res):
        lap = fmt_lap(item.get("lap"))
        name = f"{res.get('circuit') or item.get('circuit')} / {res.get('car') or item.get('car')}"
        if self._tell_once(  # newest line is on top, so the last one here is read first
            (self._lap_id(item), res.get("note")),
            (("그 칸을 고치면 이 랩을 자동으로 다시 저장해요 (5분 안)", "muted"),),
            ((str(res.get("note") or "저장된 기록을 읽을 수 없어요"), "bad"),),
            ("저장 보류 ", (lap, "warn"), (f"  {name}", "muted")),
        ):
            self.notify("기록 저장 보류", f"{lap}  {name}\n저장된 베스트랩을 읽을 수 없어요. 고치면 자동으로 다시 저장해요")

    def _upload_done_elsewhere(self, item, res, err, target):
        """Answer for a record that was kept for a previous sheet: it says nothing about the sheet in use."""
        lap = (fmt_lap(item.get("lap")), "hl")
        if err:
            self._tell_once((target, err), ((f"이전 저장 위치로 보내지 못했어요: {err}", "bad"),))
        elif is_held(res):
            self._upload_held(item, res)
        else:
            self._sound_after_upload.discard(self._lap_id(item))
            if res.get("updated") or already_saved(item, res):
                self.add_log("이전 저장 위치에 저장 ", lap)
            else:
                self.add_log(("이전 저장 위치의 기록이 더 빠르거나 같아서 그대로 둬요 ", "muted"), (fmt_lap(res.get("prev")), "num"))
        self._refresh_sheet_label()

    def _upload_done(self, item, res, err, target):
        if target != self.config.target:
            self._upload_done_elsewhere(item, res, err, target)
            return
        if err:
            self._sheet_answer(err)
            return
        self._sheet_answer(None)
        if is_held(res):  # still queued; its sound waits for the final answer too
            self._upload_held(item, res)
            return
        lap = fmt_lap(item.get("lap"))
        if res.get("updated"):
            prev = res.get("prev")
            if prev:
                self.add_log("기록 저장 ", (f"{fmt_lap(prev)} → {lap}", "hl"), (f"  {res['grade']}", "muted") if res.get("grade") else "",
                             right=(fmt_delta(item["lap"] - prev), "good"))
            else:
                self.add_log("기록 저장 ", (lap, "hl"), " · 첫 기록", (f"  {res['grade']}", "muted") if res.get("grade") else "",
                             right=("NEW", "good"))
            if res.get("newCar"):
                self.add_log((f"새 차량 탭을 만들었어요: {res.get('car')}", "muted"))
            self._set_best_from_sheet(item, item.get("lap"), res.get("grade"), res.get("time"), setup_values(item.get("fields") or {}))
            self.notify("개인 신기록 저장", f"{lap}  {res.get('circuit')} / {res.get('car')}")
            self._play_after_upload(item, True)
        elif already_saved(item, res):
            # our own earlier try was saved, only its answer got lost
            self.add_log("기록 저장 ", (lap, "hl"))
            self._set_best_from_sheet(item, item.get("lap"), res.get("grade"), res.get("time"), setup_values(item.get("fields") or {}))
            self._play_after_upload(item, True)
        else:
            self._play_after_upload(item, False)
            text = "저장된 기록과 같은 랩타임이에요 " if same_lap(item, res) else "저장된 기록이 더 빨라서 그대로 둬요 "
            self.add_log((text, "muted"), (fmt_lap(res.get("prev")), "num"))
            self._set_best_from_sheet(item, res.get("prev"), res.get("grade"), res.get("time"), res.get("setup"))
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
            if pb:  # the session sound already played when the lap was set
                self._play(True)

    def _refresh_autostart(self):
        """Keep the autostart entry pointing at this exe, e.g. after it was renamed."""
        try:
            if getattr(sys, "frozen", False) and cfg.autostart_enabled():
                cfg.set_autostart(True)
        except OSError:
            log.exception("autostart refresh failed")

    # ------------------------------------------------------------ actions
    def open_sheet(self):
        if not self.config.target:
            self._show()
            self.open_welcome()
            return
        if self.config.is_file:
            open_file(self.config.file_path, self.root)
            return
        if self.sheet_url.startswith("https://"):
            webbrowser.open(self.sheet_url)
            return
        url, secret = self.config.target, self.config.secret

        def work():
            try:
                res, err = call(url, secret, {"action": "ping"}), None
                webbrowser.open(res.get("url") or "https://docs.google.com/spreadsheets")
            except SheetError as e:
                res, err = None, str(e)
            self.events.put(("ping", (url, res, err)))

        threading.Thread(target=work, daemon=True).start()

    def open_settings(self):
        if self.settings is not None and self.settings.top.winfo_exists():
            self.settings.top.lift()
            return
        self.settings = SettingsDialog(self)

    def open_welcome(self):
        """First start: ask where the records should go."""
        if self.settings is not None and self.settings.top.winfo_exists():
            self.settings.top.lift()
            return
        self.settings = WelcomeDialog(self)

    def waiting_elsewhere(self, url: str) -> int:
        """Laps not saved yet that belong to a sheet other than this one."""
        return self.uploader.elsewhere(url) + sum(e[1] not in ("", url) for e in self._completing)

    def switch_sheet(self, before, after, move: bool):
        """Bind waiting laps after the (address, password) in the settings changed. move: older ones go to the new sheet."""
        for entry in self._completing:
            if after[0] and (move or entry[1] in ("", after[0])):
                entry[1:] = after
        self.uploader.switch(before, after, move)
        self._refresh_sheet_label()

    def settings_changed(self):
        """New address or password: check it and ask for the circuit best again."""
        self.sheet_ok, self.sheet_url, self._last_error, self._old_server_told = None, "", "", False
        self._refresh_sheet_label()
        self._check_sheet()
        self.uploader.retry_now()
        if self.status is not None:
            self._fetch_best(self.status)
            self._render()

    def later(self, fn):
        """Run fn on the window's own thread (Tk may only be used from there)."""
        self.events.put(("call", fn))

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
        for rec, *_ in list(self._completing):  # keep laps set moments before closing
            self._send_lap(rec)
        self.uploader.close()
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
            pystray.MenuItem("창 열기", lambda: self.later(self._show), default=True),
            pystray.MenuItem("기록 열기", lambda: self.later(self.open_sheet)),
            pystray.MenuItem("종료", lambda: self.later(self.quit)),
        )
        self.tray = pystray.Icon(cfg.APP_NAME, make_icon_image(64), cfg.APP_TITLE, menu)
        self.tray.run_detached()

    def run(self):
        self.root.mainloop()


OLD_SERVER = "구글시트 쪽 코드가 옛 버전이에요. 새 Code.gs로 다시 배포해 주세요"


def old_server(ping: dict) -> bool:
    try:
        return int(ping.get("version") or 0) < cfg.SERVER_VERSION
    except (TypeError, ValueError):
        return True


def open_file(path: str, parent):
    if not os.path.exists(path):
        messagebox.showinfo("기록 파일", f"파일이 아직 없어요. 첫 기록을 저장하면 만들어요.\n{path}", parent=parent)
        return
    try:
        os.startfile(path)
    except (AttributeError, OSError) as e:  # nothing on this PC opens .xlsx
        messagebox.showwarning("기록 파일", f"파일을 열 프로그램을 찾지 못했어요. 엑셀이나 구글시트에서 열어 주세요.\n{path}\n({e})", parent=parent)


def choose_file(parent, current: str = "") -> str:
    """Where to keep the Excel file: a new name, or a record file made before. "" when cancelled."""
    folder, name = os.path.split(current) if current else (cfg.documents_dir(), "랩타임 기록.xlsx")
    path = filedialog.asksaveasfilename(
        parent=parent, title="기록 파일 정하기 (전에 쓰던 파일을 골라도 돼요)", initialdir=folder, initialfile=name,
        defaultextension=".xlsx", filetypes=[("엑셀 파일", "*.xlsx")], confirmoverwrite=False)
    return tidy_path(path) if path else ""


def tidy_path(path: str) -> str:
    path = path.strip().strip('"')
    if not path:
        return ""
    if not path.lower().endswith(".xlsx"):
        path += ".xlsx"
    return os.path.normpath(os.path.abspath(path))


def file_problem(path: str) -> str:
    """Try the file once (makes it when it is new). "" when it can be used."""
    try:
        call(cfg.FILE + path, "", {"action": "ping"})
        return ""
    except SheetError as e:
        return str(e)


def sheet_code(secret: str) -> str:
    """The Apps Script to paste into the user's own sheet, with their password filled in."""
    with open(os.path.join(asset_dir("sheet"), "sheet_code.gs"), encoding="utf-8") as f:
        return f.read().replace("const SECRET = '__SECRET__';", f"const SECRET = {json.dumps(secret, ensure_ascii=False)};", 1)


def big_button(parent, text, note, cmd):
    tk.Button(parent, text=text, command=cmd, bg=CARD, fg=FG, activebackground=LINE, activeforeground=FG,
              relief="flat", borderwidth=0, cursor="hand2", pady=9, font=(UI, 11, "bold")).pack(fill="x", pady=(8, 0))
    tk.Label(parent, text=note, bg=BG, fg=MUTED, font=(UI, 9), justify="left", anchor="w", wraplength=400).pack(fill="x", pady=(4, 6))


class WelcomeDialog:
    def __init__(self, app: App):
        self.app = app
        top = self.top = tk.Toplevel(app.root)
        top.title("처음 설정")
        top.configure(bg=BG, padx=22, pady=18)
        top.resizable(False, False)
        top.transient(app.root)
        tk.Label(top, text="기록을 어디에 저장할까요?", bg=BG, fg=FG, font=(UI, 13, "bold"), anchor="w").pack(fill="x")
        tk.Label(top, text="나중에 설정에서 바꿀 수 있어요. 표 양식은 둘 다 같아요.", bg=BG, fg=MUTED, font=(UI, 9), anchor="w").pack(fill="x", pady=(2, 6))
        big_button(top, "내 PC에 엑셀 파일로 저장", "구글 계정 없이 바로 시작해요. 파일을 둘 위치만 정하면 돼요.", self.use_file)
        big_button(top, "내 구글시트에 연결", "내 계정의 새 시트에 저장해요. 처음 한 번 5분 정도 설정이 필요하고, 폰에서도 볼 수 있어요.", self.use_sheet)
        top.grab_set()

    def use_file(self):
        path = choose_file(self.top)
        if not path:
            return
        problem = file_problem(path)
        if problem:
            messagebox.showwarning("기록 파일", problem, parent=self.top)
            return
        c = self.app.config
        before = (c.target, c.secret)
        c.mode, c.file_path = "file", path
        try:
            c.save()
        except OSError as e:
            c.mode, c.file_path = "sheet", ""
            messagebox.showwarning("설정", f"설정을 저장하지 못했어요: {e}", parent=self.top)
            return
        self.top.destroy()
        self.app.switch_sheet(before, (c.target, c.secret), False)
        self.app.settings_changed()
        self.app.add_log(("기록 파일: " + path, "muted"))

    def use_sheet(self):
        self.top.destroy()
        self.app.settings = SettingsDialog(self.app)
        self.app.settings.guide()


class SheetGuide:
    """Steps for connecting the user's own Google sheet."""

    STEPS = (
        "1. 아래 [새 구글시트 만들기]를 누르고, 열린 시트에 이름을 붙이세요.",
        "2. 그 시트의 위쪽 메뉴에서 [확장 프로그램] → [Apps Script]를 누르세요.",
        "3. 아래 [코드 복사]를 누르고, Apps Script에 원래 있던 글을 모두 지운 뒤 붙여 넣으세요 (Ctrl+A, Ctrl+V). Ctrl+S로 저장하세요.",
        "4. 오른쪽 위 [배포] → [새 배포] → 톱니바퀴 → [웹 앱]을 고르세요. '다음 사용자 인증 정보로 실행'은 [나], "
        "'액세스 권한이 있는 사용자'는 [모든 사용자]로 두고 [배포]를 누르세요.",
        "5. [액세스 승인]을 누르고 내 계정을 고르세요. '확인되지 않은 앱' 화면이 나오면 [고급] → [(으)로 이동]을 누르고 허용하세요. "
        "내가 방금 붙여 넣은 코드라서 나오는 화면이에요.",
        "6. 마지막에 나오는 '웹 앱 URL'을 복사해서 설정 창에 붙여 넣고 [연결 테스트] → [저장]을 누르세요. 표는 자동으로 만들어져요.",
    )

    def __init__(self, dialog: SettingsDialog):
        self.dialog = dialog
        top = self.top = tk.Toplevel(dialog.top)
        top.title("내 구글시트 연결하는 방법")
        top.configure(bg=BG, padx=20, pady=16)
        top.resizable(False, False)
        for step in self.STEPS:
            tk.Label(top, text=step, bg=BG, fg=FG, font=(UI, 10), justify="left", anchor="w", wraplength=520).pack(fill="x", pady=4)
        note = "비밀번호는 코드에 자동으로 들어가요. '모든 사용자'로 배포해도 비밀번호를 모르면 기록을 보거나 바꿀 수 없어요."
        if dialog.app.config.url:
            note += "\n이미 연결된 시트가 있어요. 새 시트를 만들 때만 이 코드를 쓰세요."
        tk.Label(top, text=note, bg=BG, fg=MUTED, font=(UI, 9), justify="left", anchor="w", wraplength=520).pack(fill="x", pady=(8, 4))
        self.v_msg = tk.StringVar(value="")
        tk.Label(top, textvariable=self.v_msg, bg=BG, fg=SKY, font=(UI, 9), anchor="w").pack(fill="x")
        btns = tk.Frame(top, bg=BG)
        btns.pack(fill="x", pady=(8, 0))
        ttk.Button(btns, text="새 구글시트 만들기", command=lambda: webbrowser.open("https://sheets.new")).pack(side="left")
        ttk.Button(btns, text="코드 복사", command=self.copy).pack(side="left", padx=8)
        ttk.Button(btns, text="닫기", command=top.destroy).pack(side="right")

    def copy(self):
        d = self.dialog
        if not d.secret.get().strip():
            made = secrets.token_urlsafe(12)
            d.secret.insert(0, made)
            c = d.app.config
            if not c.url:  # remember it even if the app is closed before the address is pasted
                c.secret = made
                try:
                    c.save()
                except OSError:
                    log.exception("password not saved")
        try:
            code = sheet_code(d.secret.get().strip())
        except OSError as e:
            self.v_msg.set(f"코드를 읽지 못했어요: {e}")
            return
        self.top.clipboard_clear()
        self.top.clipboard_append(code)
        self.v_msg.set("코드를 복사했어요. Apps Script에 붙여 넣으세요.")


def ask_waiting_laps(parent, count: int):
    """What to do with laps of the previous sheet: "keep", "move", or None (cancelled)."""
    top = tk.Toplevel(parent)
    top.title("보내지 못한 기록")
    top.configure(bg=BG, padx=18, pady=16)
    top.resizable(False, False)
    top.transient(parent)
    top.geometry(f"+{parent.winfo_rootx() + 40}+{parent.winfo_rooty() + 40}")
    answer = []

    def choose(value):
        answer.append(value)
        top.destroy()

    tk.Label(top, text=f"이전 저장 위치로 보낼 기록이 {count}개 남아 있어요.\n어떻게 할까요?", bg=BG, fg=FG,
             font=(UI, 11, "bold"), justify="left", anchor="w").pack(fill="x", pady=(0, 10))
    for text, note, value in (
        ("이전 저장 위치에 남기기", "새 저장 위치에는 넣지 않고, 이전 저장 위치로 계속 보내요.", "keep"),
        ("새 저장 위치로 옮기기", "이 기록을 새 저장 위치에 저장해요. 같은 곳인데 주소만 바뀌었으면 이걸 고르세요.", "move"),
    ):
        tk.Button(top, text=text, command=lambda v=value: choose(v), bg=CARD, fg=FG, activebackground=LINE, activeforeground=FG,
                  relief="flat", borderwidth=0, cursor="hand2", pady=7, font=(UI, 10, "bold")).pack(fill="x", pady=(6, 0))
        tk.Label(top, text=note, bg=BG, fg=MUTED, font=(UI, 9), justify="left", anchor="w", wraplength=380).pack(fill="x", pady=(3, 4))
    ttk.Button(top, text="취소", command=top.destroy).pack(anchor="e", pady=(10, 0))
    top.grab_set()
    top.focus_set()
    parent.wait_window(top)
    return answer[0] if answer else None


class SettingsDialog:
    def __init__(self, app: App):
        self.app = app
        top = self.top = tk.Toplevel(app.root)
        top.title("설정" + (f" · build {BUILD}" if BUILD != "dev" else ""))
        top.configure(bg=BG, padx=16, pady=14)
        top.resizable(False, False)
        top.transient(app.root)
        font = ("Malgun Gothic", 10)

        self.v_mode = tk.StringVar(value=app.config.mode if app.config.mode == "file" else "sheet")
        modes = tk.Frame(top, bg=BG)
        modes.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        for text, value in (("내 구글시트에 저장", "sheet"), ("내 PC에 엑셀 파일로 저장", "file")):
            tk.Radiobutton(modes, text=text, value=value, variable=self.v_mode, command=self._show_mode, bg=BG, fg=FG,
                           selectcolor=CARD, activebackground=BG, activeforeground=FG, font=font).pack(side="left", padx=(0, 16))

        def label(box, t):
            tk.Label(box, text=t, bg=BG, fg=FG, font=font, anchor="w").pack(fill="x", pady=4)

        box = self.sheet_box = tk.Frame(top, bg=BG)
        label(box, "구글시트 웹 앱 주소")
        self.url = ttk.Entry(box, width=62)
        self.url.insert(0, app.config.url)
        self.url.pack(fill="x")
        label(box, "비밀번호 (Apps Script 의 SECRET)")
        row = tk.Frame(box, bg=BG)
        row.pack(fill="x")
        self.secret = ttk.Entry(row, width=30, show="•")
        self.secret.insert(0, app.config.secret)
        self.secret.pack(side="left")
        ttk.Button(row, text="내 시트 연결하는 방법", command=self.guide).pack(side="right")

        box = self.file_box = tk.Frame(top, bg=BG)
        label(box, "엑셀 파일 위치")
        row = tk.Frame(box, bg=BG)
        row.pack(fill="x")
        self.file = ttk.Entry(row, width=50)
        self.file.insert(0, app.config.file_path or os.path.join(cfg.documents_dir(), "랩타임 기록.xlsx"))
        self.file.pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="찾아보기", command=self.browse).pack(side="left", padx=(8, 0))
        tk.Label(box, text="구글시트와 같은 양식이에요. 저장할 때 파일이 엑셀에서 열려 있으면 닫은 뒤에 저장돼요.", bg=BG, fg=MUTED,
                 font=(UI, 9), anchor="w").pack(fill="x", pady=(6, 0))
        self._show_mode()

        self.v_auto = tk.BooleanVar(value=cfg.autostart_enabled())
        self.v_hidden = tk.BooleanVar(value=app.config.start_hidden)
        self.v_sound = tk.BooleanVar(value=app.config.sound)
        self.v_pb_sound = tk.BooleanVar(value=app.config.pb_sound)
        tk.Checkbutton(top, text="윈도우를 켜면 자동으로 실행 (트레이로)", variable=self.v_auto, bg=BG, fg=FG,
                       selectcolor=CARD, activebackground=BG, activeforeground=FG, font=font).grid(row=4, column=0, columnspan=2, sticky="w", pady=(10, 0))
        tk.Checkbutton(top, text="실행할 때 창 없이 트레이로 시작", variable=self.v_hidden, bg=BG, fg=FG,
                       selectcolor=CARD, activebackground=BG, activeforeground=FG, font=font).grid(row=5, column=0, columnspan=2, sticky="w")
        self.cb_sound = self._sound_row(6, "이번 세션 베스트 갱신 소리", self.v_sound, sound.NAMES, app.config.sound_index, False)
        self.cb_pb_sound = self._sound_row(7, "개인 신기록 (저장된 기록 갱신) 소리", self.v_pb_sound, sound.PB_NAMES,
                                           app.config.pb_sound_index, True)

        self.v_msg = tk.StringVar(value="")
        self.msg = tk.Label(top, textvariable=self.v_msg, bg=BG, fg=MUTED, font=font, anchor="w", justify="left", wraplength=460)
        self.msg.grid(row=8, column=0, columnspan=2, sticky="we", pady=(10, 4))

        self.old_laps = None
        n = app.waiting_elsewhere(app.config.target)
        if n and app.config.target:
            box = self.old_laps = tk.Frame(top, bg=BG)
            box.grid(row=9, column=0, columnspan=2, sticky="w", pady=(4, 0))
            tk.Label(box, text=f"이전 저장 위치로 보낼 기록 {n}개가 남아 있어요", bg=BG, fg=AMBER, font=font).pack(side="left")
            ttk.Button(box, text="지금 저장 위치로 옮기기", command=self.move_old_laps).pack(side="left", padx=8)

        btns = tk.Frame(top, bg=BG)
        btns.grid(row=10, column=0, columnspan=2, sticky="e", pady=(6, 0))
        ttk.Button(btns, text="연결 테스트", command=self.test).pack(side="left", padx=4)
        ttk.Button(btns, text="저장", command=self.save).pack(side="left", padx=4)
        ttk.Button(btns, text="닫기", command=top.destroy).pack(side="left", padx=4)
        top.grab_set()

    def _show_mode(self):
        file = self.v_mode.get() == "file"
        (self.sheet_box if file else self.file_box).grid_remove()
        (self.file_box if file else self.sheet_box).grid(row=1, column=0, columnspan=2, sticky="we")

    def guide(self):
        SheetGuide(self)

    def browse(self):
        path = choose_file(self.top, tidy_path(self.file.get()))
        if path:
            self.file.delete(0, "end")
            self.file.insert(0, path)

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
        if self.v_mode.get() == "file":
            path = tidy_path(self.file.get())
            problem = file_problem(path) if path else "파일 위치를 정해 주세요"
            self._show_result(problem or f"사용할 수 있어요: {path}", BAD if problem else SKY)
            return
        url, secret = self.url.get().strip(), self.secret.get().strip()
        self.v_msg.set("연결하는 중…")
        self.msg.configure(fg=MUTED)

        def work():
            try:
                res = call(url, secret, {"action": "ping"}, timeout=90)  # the first one makes the tabs
                ams2 = res.get("ams2")
                text = f"연결 성공: {res.get('name')}" + (f"\n오모빌2 파일: {ams2}" if ams2 else "\n오모빌2 파일을 찾지 못했어요")
                color = SKY
                if old_server(res):
                    text, color = f"{text}\n{OLD_SERVER}", AMBER
            except SheetError as e:
                text, color = f"연결 실패: {e}", BAD
            self.app.later(lambda: self._show_result(text, color))

        threading.Thread(target=work, daemon=True).start()

    def _show_result(self, text, color):
        if self.top.winfo_exists():
            self.v_msg.set(text)
            self.msg.configure(fg=color)

    def move_old_laps(self):
        """Second thoughts about laps that were kept for a previous sheet."""
        now = (self.app.config.target, self.app.config.secret)
        self.app.switch_sheet(now, now, move=True)
        self.old_laps.destroy()

    def save(self):
        c = self.app.config
        old = (c.mode, c.url, c.secret, c.file_path)
        before = (c.target, c.secret)
        mode, path = self.v_mode.get(), tidy_path(self.file.get())
        if mode == "file" and cfg.FILE + path != before[0]:
            problem = file_problem(path) if path else "파일 위치를 정해 주세요"
            if problem:
                self._show_result(problem, BAD)
                return
        after = (cfg.FILE + path if mode == "file" else self.url.get().strip(), self.secret.get().strip())
        move = False
        waiting = self.app.waiting_elsewhere(after[0])
        if after[0] and after[0] != before[0] and waiting:
            choice = ask_waiting_laps(self.top, waiting)
            if choice is None:  # nothing is changed; back to the settings
                if self.top.winfo_exists():
                    self.top.grab_set()
                return
            move = choice == "move"
        c.mode, c.url, c.secret = mode, self.url.get().strip(), after[1]
        if mode == "file":
            c.file_path = path
        c.start_hidden = bool(self.v_hidden.get())
        c.sound = bool(self.v_sound.get())
        c.sound_index = max(self.cb_sound.current(), 0)
        c.pb_sound = bool(self.v_pb_sound.get())
        c.pb_sound_index = max(self.cb_pb_sound.current(), 0)
        try:
            c.save()
        except OSError as e:
            c.mode, c.url, c.secret, c.file_path = old  # waiting laps are still bound to the old sheet
            messagebox.showwarning("설정", f"설정을 저장하지 못했어요: {e}", parent=self.top)
            return
        try:
            cfg.set_autostart(bool(self.v_auto.get()))
        except OSError as e:
            messagebox.showwarning("자동 실행", f"자동 실행 설정을 못 했어요: {e}", parent=self.top)
        if after != before:
            self.app.switch_sheet(before, after, move)
            self.app.settings_changed()
        self.top.destroy()


def single_instance(wait: float = 0.0) -> bool:
    """Become the one running copy. wait: seconds to let another copy finish closing first."""
    if sys.platform != "win32":
        return True
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    end = time.monotonic() + wait
    while True:
        handle = k32.CreateMutexW(None, False, "Global\\LMU_LapLogger_v3")
        if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
            return True
        k32.CloseHandle(handle)  # or our own handle would keep it alive
        if time.monotonic() >= end:
            return False
        time.sleep(0.2)


def selftest_update() -> int:
    """Install the LapLogger.new.exe lying next to this exe (release workflow, on the finished exe)."""
    single_instance()  # the new copy has to wait for this one, like in real use
    app = App(start_hidden=False)
    result = []
    failed, app._update_failed = app._update_failed, lambda e: (failed(e), result.append(1), app.root.after(500, app.quit))
    app.root.after(1000, lambda: app.start_update(downloaded=True))
    app.run()
    return 1 if result else 0


def selftest() -> int:
    """Build the whole window once and leave (run by the release workflow on the finished exe)."""
    import tempfile

    from .theme import NUM_FAMILY

    app = App(start_hidden=False)
    problems = []

    def check():
        if app.num_font != NUM_FAMILY:
            problems.append("number font not loaded")
        if not all(os.path.isfile(sound.path(i, pb)) for pb in (False, True) for i in range(5)):
            problems.append("sounds missing")
        if app.tray is None:
            problems.append("no tray icon")
        try:  # what a new user needs: the code for their sheet, and the Excel file
            if "const SECRET = \"x\";" not in sheet_code("x"):
                problems.append("sheet code broken")
            path = cfg.FILE + os.path.join(tempfile.mkdtemp(), "기록.xlsx")
            lap = {"action": "record", "game": "AMS2", "circuit": "Spa", "car": "M4", "lap": 100.5}
            if not (call(path, "", lap)["updated"] and call(path, "", dict(lap, action="best"))["best"] == 100.5):
                problems.append("excel file broken")
            from . import filestore

            log.info("reference laps: %s", len(filestore.reference()))  # needs the internet, so not a failure
        except Exception as e:  # noqa: BLE001
            log.exception("selftest")
            problems.append(str(e))
        app.root.after(500, app.quit)

    app.root.after(1500, check)
    app.run()
    log.info("selftest build %s: %s", BUILD, problems or "ok")
    return 1 if problems else 0


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.handlers.RotatingFileHandler(cfg.log_path(), maxBytes=1_000_000, backupCount=2, encoding="utf-8")],
    )
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if "--selftest-update" in sys.argv:
        sys.exit(selftest_update())
    log.info("start build %s", BUILD)
    if "--install" in sys.argv[:-1]:  # the freshly downloaded exe, started by the old version
        update.report_ready()  # the old version closes now
        if single_instance(wait=60.0):
            update.take_over(sys.argv[sys.argv.index("--install") + 1], "--tray" in sys.argv)
        return
    updated, failed = "--updated" in sys.argv, "--update-failed" in sys.argv
    if not single_instance(wait=60.0 if updated or failed else 0.0):
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo(cfg.APP_TITLE, "이미 실행 중이에요. 트레이 아이콘을 확인하세요.")
        return
    config = cfg.Config.load()
    if update.supported():
        threading.Thread(target=update.cleanup, daemon=True).start()
    # after an update the window comes back the way it was, whatever the start setting says
    app = App(start_hidden="--tray" in sys.argv or (config.start_hidden and not (updated or failed)))
    if updated:
        app.add_log((f"새 버전으로 바꿨어요 (build {BUILD})", "good"))
    if failed:
        app._update_failed(update.UpdateError("앱 파일을 바꿀 수 없어요", manual=True))
    app.run()
