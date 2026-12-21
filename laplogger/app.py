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
from .games import GameWatcher, fmt_lap
from .sheets import SheetError, Uploader, call

log = logging.getLogger(__name__)

BG = "#14213a"
PANEL = "#1c2b45"
FG = "#e8eef8"
MUTED = "#93a3bd"
ACCENT = "#ff8000"
GOOD = "#5fd18b"
BAD = "#ff6b6b"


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


class App:
    POLL = 0.25

    def __init__(self, start_hidden: bool):
        self.config = cfg.Config.load()
        self.events: queue.Queue = queue.Queue()
        self.watcher = GameWatcher()
        self.uploader = Uploader(self.config, self._on_upload)
        self.running = True
        self.tray = None

        self.root = tk.Tk()
        self.root.title(cfg.APP_TITLE)
        self.root.geometry("520x430")
        self.root.minsize(460, 380)
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.hide)
        try:
            from PIL import ImageTk
            self._icon = ImageTk.PhotoImage(make_icon_image(32))
            self.root.iconphoto(True, self._icon)
        except Exception:  # noqa: BLE001
            pass
        self._build()

        threading.Thread(target=self._game_loop, daemon=True).start()
        self._start_tray()
        self.root.after(200, self._tick)
        if start_hidden and self.config.url:
            self.root.withdraw()
        elif not self.config.url:
            self.root.after(400, self.open_settings)

    # ------------------------------------------------------------ UI
    def _build(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TButton", padding=(10, 4))
        font = ("Malgun Gothic", 10)
        big = ("Malgun Gothic", 13, "bold")

        top = tk.Frame(self.root, bg=PANEL, padx=14, pady=10)
        top.pack(fill="x")
        self.v_game = tk.StringVar(value="게임을 기다리는 중")
        self.v_track = tk.StringVar(value="")
        self.v_car = tk.StringVar(value="")
        self.v_best = tk.StringVar(value="")
        self.l_game = tk.Label(top, textvariable=self.v_game, bg=PANEL, fg=MUTED, font=big, anchor="w")
        self.l_game.pack(fill="x")
        for var in (self.v_track, self.v_car):
            tk.Label(top, textvariable=var, bg=PANEL, fg=FG, font=font, anchor="w").pack(fill="x")
        tk.Label(top, textvariable=self.v_best, bg=PANEL, fg=ACCENT, font=("Malgun Gothic", 11, "bold"), anchor="w").pack(fill="x")

        mid = tk.Frame(self.root, bg=BG, padx=14, pady=8)
        mid.pack(fill="both", expand=True)
        tk.Label(mid, text="기록 내역", bg=BG, fg=MUTED, font=font, anchor="w").pack(fill="x")
        self.logbox = tk.Listbox(mid, bg="#0f1a2e", fg=FG, font=("Malgun Gothic", 9), borderwidth=0,
                                 highlightthickness=0, selectbackground=PANEL, activestyle="none")
        self.logbox.pack(fill="both", expand=True, pady=(4, 0))

        bottom = tk.Frame(self.root, bg=BG, padx=14, pady=10)
        bottom.pack(fill="x")
        self.v_sheet = tk.StringVar(value="")
        tk.Label(bottom, textvariable=self.v_sheet, bg=BG, fg=MUTED, font=("Malgun Gothic", 9), anchor="w").pack(side="left", fill="x", expand=True)
        ttk.Button(bottom, text="시트 열기", command=self.open_sheet).pack(side="right", padx=(6, 0))
        ttk.Button(bottom, text="설정", command=self.open_settings).pack(side="right")
        self._refresh_sheet_label()

    def add_log(self, text: str):
        stamp = time.strftime("%H:%M")
        self.logbox.insert(0, f"{stamp}  {text}")
        if self.logbox.size() > 200:
            self.logbox.delete(200, "end")
        log.info(text)

    def _refresh_sheet_label(self, extra: str = ""):
        if not self.config.url:
            self.v_sheet.set("구글시트가 연결되지 않았어요 → 설정")
            return
        n = self.uploader.pending()
        txt = "구글시트 연결됨"
        if n:
            txt = f"보내지 못한 기록 {n}개 (자동으로 다시 보내요)"
        self.v_sheet.set(extra or txt)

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
        except queue.Empty:
            pass
        if self.running:
            self.root.after(200, self._tick)

    def _show_status(self, st):
        if not st.connected:
            self.v_game.set("게임을 기다리는 중")
            self.l_game.configure(fg=MUTED)
            self.v_track.set("LMU 또는 오토모빌리스타2를 실행하면 자동으로 연결돼요")
            self.v_car.set("")
            self.v_best.set("")
            return
        name = "르망 얼티밋 (LMU)" if st.game == "LMU" else "오토모빌리스타2"
        self.v_game.set(f"● {name}")
        self.l_game.configure(fg=GOOD)
        if st.circuit:
            self.v_track.set(f"서킷  {st.circuit}" + (f"   ·   {st.session}" if st.session else ""))
            self.v_car.set(f"차량  {st.car}")
            self.v_best.set(f"이번 세션 베스트  {fmt_lap(st.session_best)}")
        else:
            self.v_track.set("메뉴 / 차고에 있어요")
            self.v_car.set("")
            self.v_best.set("")

    def _new_lap(self, rec):
        game = "LMU" if rec.game == "LMU" else "오모빌2"
        self.add_log(f"[{game}] 새 베스트 {fmt_lap(rec.lap)} — {rec.circuit} / {rec.car}")
        if not self.config.url:
            self.add_log("  구글시트가 연결되지 않아 기록을 보관만 해요 (설정에서 연결)")
        self.uploader.add(rec.payload())
        self._refresh_sheet_label()

    def _upload_done(self, item, res, err):
        if err:
            self._refresh_sheet_label(f"보내기 실패: {err}")
            return
        lap = fmt_lap(item.get("lap"))
        where = f"{res.get('circuit')} / {res.get('car')}"
        if res.get("updated"):
            prev = res.get("prev")
            gain = f" ({fmt_lap(prev)} → {lap}, {prev - item['lap']:.3f}초 단축)" if prev else " (첫 기록)"
            self.add_log(f"  ✔ 시트 저장{gain} — {where}")
            if res.get("newCar"):
                self.add_log(f"  새 차량 탭을 만들었어요: {res.get('car')}")
            self.notify("새 베스트랩 저장", f"{lap}  {where}")
            if self.config.sound:
                sound.play(self.config.sound_index)
        else:
            self.add_log(f"  시트 기록이 더 빨라서 그대로 둬요 ({fmt_lap(res.get('prev'))}) — {where}")
        self._refresh_sheet_label()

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
        tk.Checkbutton(top, text="윈도우를 켜면 자동으로 실행 (트레이로)", variable=self.v_auto, bg=BG, fg=FG,
                       selectcolor=PANEL, activebackground=BG, activeforeground=FG, font=font).grid(row=4, column=0, columnspan=2, sticky="w", pady=(10, 0))
        tk.Checkbutton(top, text="실행할 때 창 없이 트레이로 시작", variable=self.v_hidden, bg=BG, fg=FG,
                       selectcolor=PANEL, activebackground=BG, activeforeground=FG, font=font).grid(row=5, column=0, columnspan=2, sticky="w")
        tk.Checkbutton(top, text="신기록 저장되면 소리 내기", variable=self.v_sound, bg=BG, fg=FG,
                       selectcolor=PANEL, activebackground=BG, activeforeground=FG, font=font).grid(row=6, column=0, columnspan=2, sticky="w")
        snd = tk.Frame(top, bg=BG)
        snd.grid(row=7, column=0, columnspan=2, sticky="w", pady=(2, 0))
        tk.Label(snd, text="소리 종류", bg=BG, fg=FG, font=font).pack(side="left")
        self.cb_sound = ttk.Combobox(snd, state="readonly", width=16, values=[f"{i + 1}. {n}" for i, n in enumerate(sound.NAMES)])
        self.cb_sound.current(min(max(app.config.sound_index, 0), len(sound.NAMES) - 1))
        self.cb_sound.pack(side="left", padx=8)
        ttk.Button(snd, text="들어보기", command=lambda: sound.play(self.cb_sound.current())).pack(side="left")

        self.v_msg = tk.StringVar(value="")
        self.msg = tk.Label(top, textvariable=self.v_msg, bg=BG, fg=MUTED, font=font, anchor="w", justify="left", wraplength=460)
        self.msg.grid(row=8, column=0, columnspan=2, sticky="we", pady=(10, 4))

        btns = tk.Frame(top, bg=BG)
        btns.grid(row=9, column=0, columnspan=2, sticky="e", pady=(6, 0))
        ttk.Button(btns, text="연결 테스트", command=self.test).pack(side="left", padx=4)
        ttk.Button(btns, text="저장", command=self.save).pack(side="left", padx=4)
        ttk.Button(btns, text="닫기", command=top.destroy).pack(side="left", padx=4)
        top.grab_set()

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
            self.top.after(0, lambda: (self.v_msg.set(text), self.msg.configure(fg=GOOD if ok else BAD)))

        threading.Thread(target=work, daemon=True).start()

    def save(self):
        c = self.app.config
        c.url, c.secret = self.url.get().strip(), self.secret.get().strip()
        c.start_hidden = bool(self.v_hidden.get())
        c.sound = bool(self.v_sound.get())
        c.sound_index = max(self.cb_sound.current(), 0)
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
