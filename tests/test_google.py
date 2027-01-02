"""The easy Google connection, against a stand-in for Google (fake_google.py). No network, no real account."""

import faulthandler
import io
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time

os.environ["APPDATA"] = tempfile.mkdtemp()  # keep the tests away from real settings
for k in ("http_proxy", "HTTP_PROXY"):
    os.environ.pop(k, None)  # the fake browser talks to 127.0.0.1
faulthandler.dump_traceback_later(90, exit=True)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]

from fake_google import FakeGoogle, Refuse  # noqa: E402

from laplogger import config, filestore, games, google_auth, google_client, gsheets, sheet_format, sheets  # noqa: E402

logs = io.StringIO()
logging.basicConfig(level=logging.DEBUG, stream=logs)


def check(cond, msg):
    if not cond:
        raise SystemExit("FAIL: " + msg)
    print("ok -", msg, flush=True)


def wait(cond, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not cond():
        time.sleep(0.02)
    return cond()


def error_of(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except sheets.SheetError as e:
        return e
    return None


g = FakeGoogle()
google_auth._open = g
filestore.reference = lambda: [["Fuji (chicane)", "LMGT3", 100.12], ["Spa", "LMGT3", 137.65], ["Monza", "LMGT3", 108.81]]
gsheets.reference = filestore.reference
ME, OTHER = "me@example.com", "other@example.com"


def page_has(text):  # the browser may show its page a moment after the app has the answer
    return wait(lambda: text in g.page)


def as_user(account, **kw):
    g.page = ""
    google_auth.webbrowser.open = g.browser(account, **kw)


check(not google_auth.available(), "the repository has no OAuth client, so the easy connection is off")
google_client.CLIENT_ID, google_client.CLIENT_SECRET = "id", "cs"
check(google_auth.available(), "it is on in a build that has one")

# --- signing in
as_user(ME, visits=("favicon.ico", "?code=x&state=wrong"))
c = gsheets.Connection()
steps = []
r = c.run(on_step=steps.append)
S1 = r["id"]
check(r["created"] and list(g.files) == [S1] and steps, "one sign-in makes and connects the sheet")
q = g.asked
check(q["scope"] == "https://www.googleapis.com/auth/drive.file", "only access to the app's own files is asked for")
check(q["redirect_uri"].startswith("http://127.0.0.1:") and len(q["code_challenge"]) == 43 and len(q["state"]) > 30 and "client_secret" not in q, "PKCE, state and a loopback address")
check(page_has("승인을 받았어요"), "the browser says to go back; other visits don't end the sign-in")
check(google_auth.email(S1) == ME and gsheets.page_url(S1).endswith("?authuser=me%40example.com"), "the account is remembered")

tabs = {t.props["title"]: t for t in g.files[S1]["tabs"]}
check(list(tabs) == ["LMU", "오모빌2", "이름 바꾸기", "트랙 목록"], "all tabs are there, the records first, and the empty first one is gone")
for title, groups in (("LMU", sheet_format.LMU_GROUPS), ("오모빌2", sheet_format.AMS2_GROUPS)):
    grid = tabs[title].grid()
    check(grid[1] == [h for _, _, hs in groups for h in hs] and [x for x in grid[0] if x] == [x for x, _, _ in groups], f"{title}: same table as the Excel file")
check([r[1] for r in tabs["트랙 목록"].grid()[1:]] == sheet_format.TRACKS, "track list")

# --- the same answers as the Excel file, lap for lap
XL = os.path.join(tempfile.mkdtemp(), "기록.xlsx")
live = {"주행 중(휠 조작)|TC": "4", "전자장비(차고)|TC": "5", "브레이크 바이어스(앞%)": "49", "공기압 앞": "136 kPa", "마이그레이션": "0.0"}
LAP = {"action": "record", "game": "LMU", "circuit": "Fuji Speedway", "car": "BMW M4 LMGT3", "cls": "GT3", "lap": 101.5, "time": "t1", "session": "예선1", "fields": {}}
T1 = config.GSHEET + S1


def ask(target=T1, **kw):
    p = {**LAP, **kw}
    return sheets.call(target, "", {**p, "known": games.known_columns(p["game"])})


def grid(tab, sid=S1):
    return next(t for t in g.files[sid]["tabs"] if t.props["title"] == tab).grid()


for kw in (dict(action="best"), dict(fields=live), dict(action="best"), dict(lap=101.6), dict(lap=101.0, time="t2"),
           dict(circuit="Circuit de Spa-Francorchamps", lap=140.0), dict(circuit="Fuji Speedway Classic", lap=97.0),
           dict(car="Ferrari 296 LMGT3", lap=102.0), dict(car="Ferrari 296 LMGT3", action="best"),
           dict(game="AMS2", circuit="Spa", car="Formula Trainer", fields={"브레이크 바이어스(앞%)": "56"}),
           dict(game="AMS2", circuit="Spa", car="Formula Trainer Advanced", lap=90), dict(game="AMS2", circuit="Spa", car="Formula Trainer", action="best"),
           dict(circuit="Moon Base", lap=50), dict(car="Aston Martin", lap=103.0), dict(circuit="Autodromo Nazionale Monza", lap=110.0, session="=1+1")):
    a, b = ask(**kw), ask(config.FILE + XL, **kw)
    if a != b:
        print("google:", a, "\nexcel: ", b)
    check(a == b, "same answer as the Excel file: " + ", ".join(f"{k}={v}" for k, v in kw.items() if k != "fields"))
import openpyxl  # noqa: E402

for tab in ("LMU", "오모빌2", "이름 바꾸기", "LMU 이력", "오모빌2 이력"):
    want = [[filestore._shown(c) for c in row] for row in openpyxl.load_workbook(XL)[tab].iter_rows()]
    got = [r + [""] * (len(want[0]) - len(r)) for r in grid(tab)]
    check(got == want, f"and the same '{tab}' table")
check(ask(fields=live, lap=100.9)["updated"] and ask(action="best")["setup"]["Bias"] == "49.0 : 51.0" and ask(action="best")["grade"] == "D1", "grade and setup come with the best lap")

# --- history
past = lambda: next(t for t in g.files[S1]["tabs"] if t.props["title"] == "LMU 이력")  # noqa: E731
check(past().grid()[-1][:7] == ["t1", "Fuji (chicane)", "GT3", "BMW M4 LMGT3", "1:40.900", "0.100", "D1"] and past().filter["startRowIndex"] == 1, "each record is added to the history")
size = len(past().grid())
past().props["gridProperties"]["rowCount"] = size
check(ask(lap=100.8)["updated"] and len(past().grid()) == size + 1, "a full history grows")
g.files[S1]["tabs"].remove(past())
check(ask(lap=100.7)["updated"] and [x[4] for x in past().grid()[2:]] == ["1:40.800", "1:40.700"], "a deleted history starts again, with the record being replaced")
real_past = gsheets._history_requests
gsheets._history_requests = lambda *a: [{"deleteSheet": {"sheetId": -5}}]
check(ask(lap=100.6)["updated"] and ask(action="best")["best"] == 100.6, "a history Google refuses doesn't keep the lap from being saved")
gsheets._history_requests = real_past
check(ask(lap=100.5)["updated"] and [x[4] for x in past().grid()[2:]][-2:] == ["1:40.600", "1:40.500"], "and the missing row is added with the next record")

# --- car tabs
names = [t.props["title"] for t in g.files[S1]["tabs"]]
check(names[:3] == ["BMW M4 LMGT3", "Ferrari 296 LMGT3", "Aston Martin"], "one tab a car, in front")
car = grid("BMW M4 LMGT3")
check(car[1][:9] == ["서킷", "베스트랩", "등급", "Bias (앞:뒤)", "TC", "TC Cut", "TC Slip", "ABS", "연료비율"] and car[2] == ["(formula)"], "with the main values first")
js = """
const fs = require('fs'), vm = require('vm'), heads = JSON.parse(process.argv[2]), out = {};
const any = () => new Proxy(function () {}, { get: (_, k) => k === 'setFormula' ? (f) => { out.formula = f; } : k === 'setValues' ? (v) => { out.heads = v[0]; return any(); } : any(), apply: () => any() });
const src = { getLastColumn: () => heads.length, getLastRow: () => 3, getRange: (r, c) => ({ getDisplayValues: () => r === 2 ? [heads] : [['A "B"']] }) };
const car = new Proxy({}, { get: (_, k) => k.startsWith('getMax') ? () => 1000 : any() });
const ss = { getSheetByName: (n) => n === 'LMU' ? src : null, insertSheet: () => car, setActiveSheet() {} };
const app = new Proxy({ getActive: () => ss }, { get: (t, k) => t[k] || any() });
const ctx = { SpreadsheetApp: app, Logger: { log() {} } };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8') + ';setupLapTabs()', ctx);
console.log(JSON.stringify(out));
"""
heads = [h for _, _, hs in sheet_format.LMU_GROUPS for h in hs] + ["메모"]
res = subprocess.run(["node", "-e", js, os.path.join(ROOT, "server", "차량탭.gs"), json.dumps(heads)], capture_output=True, encoding="utf-8")
check(res.returncode == 0, "차량탭.gs runs " + res.stderr)
theirs = json.loads(res.stdout)


def table_of(rows):
    props = {"sheetId": 1, "title": "LMU", "gridProperties": {"rowCount": 1000, "columnCount": 99}}
    return filestore.Table(type("B", (dict,), {"sheetnames": property(list)})(LMU=gsheets.Tab(props, rows)), "LMU")


t = table_of([[], heads])
cols, _ = gsheets.car_columns(t)
check([h for h, _ in cols] == theirs["heads"] and gsheets.car_formula(t, 'A "B"', cols) == theirs["formula"], "the car tab's formula is the one of 차량탭.gs")

# --- what a user may do to the sheet
lmu = next(t for t in g.files[S1]["tabs"] if t.props["title"] == "LMU")
lmu.props["gridProperties"]["columnCount"] += 1
n = len(heads) - 1
lmu.cells[(1, n)], lmu.cells[(2, n)] = "메모", "내 메모"
bottom = len(lmu.grid())
lmu.cells[(bottom + 2, 4)] = "표 아래 메모"
spa = next(i for i, r in enumerate(lmu.grid()) if r and r[0] == "Spa")
lmu.cells[(spa, 3)] = "약 1분 38"
alias = next(t for t in g.files[S1]["tabs"] if t.props["title"] == "이름 바꾸기")
i = len(alias.grid())
for c, v in enumerate(["LMU", "차량", "M4 새 이름", "BMW M4 LMGT3"]):
    alias.cells[(i, c)] = v
before = json.dumps(grid("LMU"))
r = ask(circuit="Circuit de Spa-Francorchamps", lap=130)
check(sheets.is_held(r) and "시트의" in r["note"] and json.dumps(grid("LMU")) == before, "an unreadable record is not overwritten")
r = ask(car="M4 새 이름", lap=100.0)
check(r["updated"] and r["car"] == "BMW M4 LMGT3" and grid("LMU")[2][n] == "내 메모", "names are linked and own notes are kept")
old_formula = next(t for t in g.files[S1]["tabs"] if t.props["title"] == "BMW M4 LMGT3").cells[(2, 0)]
r = ask(circuit="Sebring", car="Porsche 911", lap=120.0)
g_lmu = grid("LMU")
check(any(len(x) == 5 and x[4] == "표 아래 메모" for x in g_lmu) and g_lmu[-1][:3] == ["Sebring", "GT3", "Porsche 911"], "a new circuit goes below notes under the table")
check(next(t for t in g.files[S1]["tabs"] if t.props["title"] == "BMW M4 LMGT3").cells[(2, 0)] != old_formula and "메모" in grid("BMW M4 LMGT3")[1], "older car tabs learn about the new column")
lmu = next(t for t in g.files[S1]["tabs"] if t.props["title"] == "LMU")
lmu.props["gridProperties"]["rowCount"] = len(lmu.grid())
check(ask(circuit="Sebring", car="Porsche 912", lap=121.0)["updated"] and ask(circuit="Imola", car="Porsche 912", lap=99.0)["updated"], "a full table grows")
g.files[S1]["tabs"] = [t for t in g.files[S1]["tabs"] if t.props["title"] != "오모빌2"]
check(isinstance(error_of(ask, game="AMS2"), sheets.SheetRejected), "a deleted tab is explained")

# --- partial failures: nothing half done, and the next try finishes the job
offline = OSError("offline")


def once(verb, exc, skip=0):
    left = [skip]

    def rule(method, path):
        if verb in f"{method} {path}":
            if left[0] == 0:
                left[0] = -1
                return exc
            left[0] -= 1
    return rule


before = json.dumps(grid("LMU"))
g.fail = [once("batchUpdate", offline)]
check(error_of(ask, lap=99.0) and json.dumps(grid("LMU")) == before, "offline while saving: nothing changed")
g.fail = [once("batchUpdate", offline, skip=1)]
r = ask(car="Lexus RC F", lap=99.5)
check(r["updated"] and not r["newCar"] and "Lexus RC F" not in [t.props["title"] for t in g.files[S1]["tabs"]], "the lap is saved also when its car tab fails")
r = ask(car="Lexus RC F", lap=99.4)
check(r["newCar"] and "Lexus RC F" in [t.props["title"] for t in g.files[S1]["tabs"]], "and the tab is made with the next record")
g.fail, g.after = [], [once("batchUpdate", offline)]
check(error_of(ask, lap=98.0, time="t9") is not None, "the answer to a save got lost")
r = ask(lap=98.0, time="t9")
check(not r["updated"] and sheets.already_saved({"lap": 98.0, "time": "t9"}, r) and sum(x[2:3] == ["BMW M4 LMGT3"] and x[0] == "Fuji (chicane)" for x in grid("LMU")) == 1,
      "sending it again finds it saved, without a second row")
check(sum(x[4] == "1:38.000" for x in past().grid()) == 1, "nor a second one in the history")
g.after = []
for code, reason, text in ((429, "rateLimitExceeded", "몰렸어요"), (403, "userRateLimitExceeded", "몰렸어요"), (403, "accessNotConfigured", "설정에 문제"), (500, "", "500"), (404, "notFound", "찾을 수 없어요")):
    g.fail = [once("GET", Refuse(code, "", reason))]
    check(text in str(error_of(ask, action="best")), f"told in words: {code} {reason}")
g.fail = []

# --- connecting again and again
count = lambda: sum(m == "POST" and p.endswith("/drive/v3/files") for m, p in g.log)  # noqa: E731
as_user(ME)
before, made = json.dumps(grid("LMU")), count()
r = gsheets.Connection(S1, ME).run()
check(r == {"id": S1, "created": False} and count() == made and json.dumps(grid("LMU")) == before, "connecting again finds the same sheet; records untouched")
check(g.asked["login_hint"] == ME and "오모빌2" in [t.props["title"] for t in g.files[S1]["tabs"]], "and brings back the deleted tab")
check(gsheets.Connection().run()["id"] == S1 and count() == made, "so does another PC with the same account")

as_user(OTHER)
g.fail = [once("batchUpdate", offline)]
c = gsheets.Connection()
check(error_of(c.run) and count() == made + 1, "offline after the file was made")
S2 = list(g.files)[-1]
check(len(g.files[S2]["tabs"]) == 1 and not google_auth.email(S2), "no half-made tabs, and nothing remembered yet")
g.asked = None
r = c.run()
check(r == {"id": S2, "created": False} and count() == made + 1 and g.asked is None and len(g.files[S2]["tabs"]) == 4, "try again: same file, without signing in again")
del g.files[S2]
g.after = [once("POST www.googleapis.com/drive/v3/files", offline)]
c = gsheets.Connection()
error_of(c.run)
g.after = []
r = c.run()
check(len(g.files) == 2 and r["id"] in g.files, "a lost answer to 'make a file' doesn't leave two files")
S2 = r["id"]
g.fail = [once("batchUpdate", offline)]
g.files[S2]["tabs"] = [t for t in g.files[S2]["tabs"] if t.props["title"] == "LMU"]
g.files[S2]["tabs"][0].cells[(2, 0)] = "내 서킷"
error_of(gsheets.Connection().run)
g.fail = []
check(gsheets.Connection().run()["id"] == S2 and grid("LMU", S2)[2] == ["내 서킷"] and len(g.files[S2]["tabs"]) == 4, "only missing tabs are added; an existing one keeps its rows")

del g.files[S2]
real_batch = gsheets.Google.batch


def race(self, sheet, requests):  # another PC adds the tabs between our look and our change
    gsheets.Google.batch = real_batch
    gsheets.prepare(self, sheet)
    return real_batch(self, sheet, requests)


gsheets.Google.batch = race
S2 = gsheets.Connection().run()["id"]
check(len(g.files[S2]["tabs"]) == 4, "two PCs at the same moment end with one set of tabs")

g.files[S2]["trashed"] = True
check("휴지통" in str(error_of(ask, config.GSHEET + S2, action="ping")), "a sheet in the trash is noticed")
r = gsheets.Connection(S2, OTHER).run()
check(r["created"] and r["id"] != S2 and g.files[S2]["trashed"], "connecting again then makes a new one and leaves the old one alone")
S2 = r["id"]

# --- refusals
known = len(g.files)
as_user(ME, error="access_denied")
check("허용하지 않아" in str(error_of(gsheets.Connection().run)) and page_has("연결하지 않았어요"), "the user says no")
as_user(ME)
g.scope = "openid"
check("드라이브 권한" in str(error_of(gsheets.Connection().run)), "signed in without the permission")
g.scope = google_auth.SCOPE
google_auth.SIGN_IN_SECONDS = 0.6
as_user(ME, state="forged")
check("시간이 지나서" in str(error_of(gsheets.Connection().run)) and page_has("404"), "an answer with a wrong state is ignored")
google_auth.SIGN_IN_SECONDS = 300
google_auth.webbrowser.open = lambda url: True
c = gsheets.Connection()
got = []


def cancelled():
    try:
        c.run()
    except google_auth.Cancelled:
        got.append(1)


th = threading.Thread(target=cancelled)
th.start()
c.cancel.set()
th.join(5)
check(got == [1] and len(g.files) == known, "closing the window stops the sign-in")
google_client.CLIENT_SECRET = "wrong"
as_user(ME)
check(str(error_of(gsheets.Connection().run)) == google_auth.NOT_SET_UP, "a wrong OAuth client is told apart")
google_client.CLIENT_SECRET = "cs"

# --- staying connected
n_tokens = sum(p.endswith("/token") for _, p in g.log)
ask(action="best")
check(sum(p.endswith("/token") for _, p in g.log) == n_tokens, "a token is used until it runs out")
google_auth._access[S1] = (google_auth._access[S1][0], time.time() + 30)
ask(action="best")
check(sum(p.endswith("/token") for _, p in g.log) == n_tokens + 1, "and renewed by itself just before")
g.access.clear()
check(ask(action="best")["ok"], "also when Google ends it early")
google_auth._access.clear()
g.fail = [once("/token", offline)]
e = error_of(ask, action="best")
check(e and not isinstance(e, google_auth.AuthNeeded) and ask(action="best")["ok"], "offline while renewing is not a lost connection")
g.fail = []

# waiting laps when the permission is taken away
conf = config.Config(mode="google", google_sheet=S1)
check(conf.target == T1 and config.Config(mode="google").target == "", "where records go")
seen = []
up = sheets.Uploader(conf, lambda *x: seen.append(x))
gone, g.refresh = g.refresh, {}
g.access.clear()
google_auth._access.clear()
rec = {**LAP, "lap": 95.0, "time": "w", "known": []}
up.add(rec, T1, "")
check(wait(lambda: seen) and seen[0][2] == google_auth.RECONNECT and up.pending() == 1, "permission removed: the lap waits and the user is told to connect again")
as_user(ME)
gsheets.Connection(S1, ME).run()
up.retry_now()
check(wait(lambda: up.pending() == 0) and ask(action="best")["best"] == 95.0, "after connecting again it is saved")
up.close()

# --- the token file
if sys.platform != "win32":
    check(not os.path.exists(google_auth.store_path()), "without Windows' protection tokens are not written to disk")
    google_auth.protect = lambda b: bytes(x ^ 0x5A for x in b)
    google_auth.unprotect = google_auth.protect
    google_auth.sys = type("S", (), {"platform": "win32"})
    with google_auth._lock:
        google_auth._store(dict(google_auth._load()))
raw = open(google_auth.store_path(), "rb").read()
check(b"refresh" not in raw and ME.encode() not in raw, "the token file is not readable as text")
google_auth._accounts = None
google_auth._access.clear()
check(google_auth.email(S1) == ME and ask(action="best")["ok"], "it survives a restart")
google_auth.keep_only({S1})
check(google_auth.email(S1) == ME and not google_auth.email(S2), "sign-ins nobody needs are forgotten")
open(google_auth.store_path(), "wb").write(b"from another PC")
google_auth._accounts = None
google_auth._access.clear()
check(isinstance(error_of(ask, action="best"), google_auth.AuthNeeded), "an unreadable token file means connecting again")
gsheets.Connection(S1, ME).run()
google_auth.keep_only(())
check(not os.path.exists(google_auth.store_path()), "disconnecting removes the file")

# --- the windows
try:
    import tkinter as tk

    root = tk.Tk()
except Exception as e:  # noqa: BLE001
    if sys.platform == "win32":
        raise
    print("skipped - window checks:", e)
else:
    import queue

    from laplogger import app as ui

    APPS = "https://script.google.com/macros/s/x/exec"
    boxes, opened = [], []
    ui.messagebox.showwarning = lambda t, m, **kw: boxes.append(m)
    ui.messagebox.askyesno = lambda t, m, **kw: boxes.append(m) or True
    config.set_autostart = lambda on: None
    conf = config.Config()
    win = ui.App.__new__(ui.App)
    win.root, win.config, win.events = root, conf, queue.Queue()
    win.uploader = sheets.Uploader(conf, win._on_upload)
    win._completing, win._told, win._sound_after_upload = [], set(), set()
    win.sheet_ok, win.sheet_url, win._last_error, win._old_server_told, win._sheet_checked = None, "", "", False, 0.0
    win.tray, win.best_key, win.best, win.status, win.settings, win.running = None, None, {"state": "idle"}, None, None, True
    win.v_sheet, win.l_sheet = tk.StringVar(root), tk.Label(root)
    win._render = lambda: None
    win._show_status = lambda st: None
    lines = []
    win.add_log = lambda *parts, right=None: lines.append("".join(x if isinstance(x, str) else x[0] for x in parts))

    def widgets(w):
        for x in w.winfo_children():
            yield x
            yield from widgets(x)

    def texts(w):
        out = []
        for x in widgets(w):
            if x.winfo_ismapped() or not w.winfo_ismapped():
                for opt in ("text", "textvariable"):
                    try:
                        v = str(x.cget(opt))
                    except tk.TclError:
                        continue
                    out.append(root.getvar(v) if opt == "textvariable" and v else v)
        return out

    def press(w, text):
        next(x for x in widgets(w) if x.winfo_class().endswith("Button") and x.cget("text") == text).invoke()

    def pump(cond, seconds=5):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not cond():
            while not win.events.empty():
                win._handle(*win.events.get())
            root.update()
            time.sleep(0.01)
        return cond()

    def dialog(parent):
        return next(w for w in parent.winfo_children() if isinstance(w, tk.Toplevel) and w.title() == "구글시트 연결")

    # first start: two presses in the app, everything else in the browser
    win.uploader.add({**LAP, "circuit": "Monza", "lap": 109.0, "known": []}, "", "")
    as_user(ME)
    win.open_welcome()
    root.update()
    press(win.settings.top, "구글시트 연결")
    d = dialog(root)
    check(pump(lambda: "연결했어요" in texts(d)), "first start: one button, then the browser")
    check(conf.target == T1 and config.Config.load().target == T1 and "내 구글시트 열기" in texts(d), "saved as connected, with a button to open the sheet")
    check(pump(lambda: win.uploader.pending() == 0), "a lap driven before that is saved there")
    google_auth.webbrowser.open = opened.append
    press(d, "내 구글시트 열기")
    check(opened == [gsheets.page_url(S1)], "the button opens the user's sheet")
    press(d, "닫기")
    check(not [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)], "and that is all")
    check(ME not in open(config.config_path(), encoding="utf-8").read() + "".join(lines), "the settings file and the list don't show the account")

    # settings: other account, with a lap still waiting for the first sheet
    g.fail = [lambda m, p: offline if S1 in p else None]
    win.uploader.add({**LAP, "lap": 90.0, "known": []}, T1, "")
    dlg = ui.SettingsDialog(win)
    root.update()
    check(f"연결된 계정: {ME}" in texts(dlg.top), "the settings show the account")
    as_user(OTHER)

    def answer(text):
        for w in widgets(dlg.top):
            if isinstance(w, tk.Toplevel) and w.title() == "보내지 못한 기록":
                press(w, text)
                return
        root.after(50, answer, text)

    root.after(50, answer, "이전 저장 위치에 남기기")
    press(dlg.top, "다른 계정 연결")
    d = dialog(dlg.top)
    check(pump(lambda: "연결했어요" in texts(d)) and conf.google_sheet == S2, "another account gets its own sheet")
    press(d, "닫기")
    root.update()
    check(f"연결된 계정: {OTHER}" in texts(dlg.top) and any("보낼 기록 1개" in x for x in texts(dlg.top)), "the waiting lap stays with the first one")
    g.fail = []
    win.uploader.retry_now()
    check(pump(lambda: win.uploader.pending() == 0) and ask(action="best")["best"] == 90.0, "and is sent there with the first account")
    win._tidy_sign_ins()
    check(not google_auth.email(S1), "after which that account is forgotten")

    # a failed try changes nothing and can be repeated
    as_user(ME, error="access_denied")
    press(dlg.top, "다른 계정 연결")
    d = dialog(dlg.top)
    check(pump(lambda: "다시 시도" in texts(d)) and conf.google_sheet == S2, "refused: the old connection stays")
    as_user(OTHER)
    press(d, "다시 시도")
    check(pump(lambda: "연결했어요" in texts(d)), "try again works in the same window")
    press(d, "닫기")

    # disconnect
    g.fail = [lambda m, p: offline if "batchUpdate" in p else None]
    win.uploader.add({**LAP, "lap": 88.0, "known": []}, conf.target, "")
    pump(lambda: False, 0.3)
    press(dlg.top, "연결 해제")
    g.fail = []
    root.update()
    check(conf.target == "" and not google_auth.email(S2) and S2 in g.files and "기록 1개" in boxes[-1], "disconnect forgets the account and keeps sheet and waiting lap")
    check(win.uploader.pending() == 1 and "구글시트 연결" in texts(dlg.top), "the connect button is back")
    press(dlg.top, "구글시트 연결")
    d = dialog(dlg.top)
    check(pump(lambda: win.uploader.pending() == 0) and ask(config.GSHEET + S2, action="best")["best"] == 88.0, "connecting the same account sends it")
    press(d, "닫기")
    dlg.top.destroy()

    # somebody with an Apps Script sheet
    conf.mode, conf.url, conf.secret, conf.google_sheet = "sheet", APPS, "pw", ""
    conf.save()
    conf2 = config.Config.load()
    check(conf2.target == APPS and conf2.secret == "pw", "an existing Apps Script connection is loaded as before")
    dlg = ui.SettingsDialog(win)
    root.update()
    check(dlg.v_mode.get() == "sheet" and dlg.url.get() == APPS and dlg.sheet_box.winfo_ismapped(), "and its settings are shown as before")
    dlg.save()
    check(conf.target == APPS and conf.mode == "sheet", "saving keeps it")
    dlg = ui.SettingsDialog(win)
    dlg.v_mode.set("google")
    dlg.save()
    check(conf.target == APPS and dlg.v_msg.get() == ui.NOT_CONNECTED, "choosing Google without connecting doesn't drop it")
    as_user(ME)
    dlg.connect()
    d = dialog(dlg.top)
    check(pump(lambda: "연결했어요" in texts(d)) and conf.target == T1 and conf.url == APPS and conf.secret == "pw", "moving to the easy way keeps the old address for going back")
    press(d, "닫기")
    dlg.v_mode.set("sheet")
    dlg.save()
    check(conf.target == APPS, "and going back works")
    google_client.CLIENT_ID = ""
    dlg = ui.SettingsDialog(win)
    root.update()
    check("내 구글시트에 저장" in texts(dlg.top) and not any("Apps Script)" in x and "직접 설정" in x for x in texts(dlg.top)), "a build without an OAuth client looks as before")
    dlg.top.destroy()
    win.uploader.close()
    root.destroy()

shown = logs.getvalue()
check("SECRET" not in shown and "example.com" not in shown and "code=" not in shown, "no token, code or account in the log")
pend = config.pending_path()
check(not os.path.exists(pend) or "SECRET" not in open(pend, encoding="utf-8").read(), "nor next to the waiting laps")
print("all good")
