"""Logic checks that run without the games (CI + local)."""

import ctypes
import faulthandler
import io
import json
import os
import sys
import tempfile
import threading
import time

os.environ["APPDATA"] = tempfile.mkdtemp()  # keep the tests away from real settings

faulthandler.dump_traceback_later(90, exit=True)  # a hang fails with the place it hung
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from laplogger import ams2_data, games  # noqa: E402
from laplogger.vendor import lmu_data  # noqa: E402


def check(cond, msg):
    if not cond:
        raise SystemExit("FAIL: " + msg)
    print("ok -", msg, flush=True)


# --- best-lap watcher
w = games.BestLapWatcher()
check(not w.update(("a",), 100.0), "baseline at start is not reported")
check(w.update(("a",), 99.0), "faster lap reported")
check(not w.update(("a",), 99.0), "same lap not reported twice")
check(not w.update(("b",), 98.0), "session change sets new baseline")
check(not w.update(("b",), 0.0), "reset to no-time")
check(w.update(("b",), 97.5), "first lap after reset reported")

# --- formatting
check(games.fmt_lap(122.892) == "2:02.892", "lap format")
check(games.ratio(1.0) == "1.0" and games.ratio(0.75) == "0.75" and games.ratio(0.9) == "0.9", "wing ratio format")
check(games.kpa(28.4) == 196 and games.kpa(196) == 196, "psi -> kPa")

# --- LMU garage mapping
garage = {
    "VM_TRACTIONCONTROLMAP": {"stringValue": "5", "value": 5},
    "VM_ANTILOCKBRAKESYSTEMMAP": {"stringValue": "6 (Balanced)"},
    "WM_PRESSURE-W_FL": {"stringValue": "136 kPa"},
    "WM_PRESSURE-W_FR": {"stringValue": "136 kPa"},
    "VM_FRONT_3RD_SPRING": {"stringValue": "N/A"},
    "VM_REAR_3RD_SPRING": {"stringValue": "N/A"},
    "VM_FUEL_LEVEL": {"stringValue": "0.86"},
    "VM_REV_LIMITER": {"stringValue": "8,000"},
    "symmetric": True,
}
f = games.lmu_garage_fields(garage)
check(f["전자장비(차고)|TC"] == "5", "garage TC map")
check(f["공기압 앞"] == "136 kPa", "garage front pressure")
check(f["연료|연료"] == "0.86", "fuel ratio into 연료 group")
check(f["3rd 스프링 앞/뒤"] == "N/A / N/A", "3rd spring pair")
check("REV_LIMITER=8,000" in f["그 밖의 세팅"] and "PRESSURE-W_FR" not in f["그 밖의 세팅"], "other settings list")

# --- LMU reader with a fake shared memory block
d = lmu_data.LMUObjectOut()
d.generic.gameVersion = 1100
d.scoring.scoringInfo.mTrackName = b"Bahrain International Circuit WEC"
d.scoring.scoringInfo.mSession = 5
d.scoring.scoringInfo.mNumVehicles = 2
v = d.scoring.vehScoringInfo[1]
v.mIsPlayer = True
v.mVehicleName = b"#59 United Autosports"
v.mVehicleClass = b"LMGT3"
v.mBestLapTime = 124.0
d.telemetry.playerHasVehicle = True
d.telemetry.playerVehicleIdx = 1
t = d.telemetry.telemInfo[1]
t.mVehicleModel = b"McLaren 720S GT3 Evo"
t.mTC, t.mTCSlip, t.mTCCut, t.mABS, t.mMotorMap = 5, 7, 5, 6, 1
t.mRearBrakeBias = 0.51
t.mFrontAntiSway, t.mRearAntiSway = 5, 3
t.mFrontTireCompoundName = b"Medium"
t.mRearTireCompoundName = b"Medium"
t.mFuel = 13.44

r = games.LMUReader()
r.shm.read = lambda: d
garage_calls = []
games.fetch_lmu_garage = lambda timeout=2.0: garage_calls.append(1) or garage
st = games.Status()
check(r.poll(st) is None and st.circuit.startswith("Bahrain"), "LMU baseline + status")
v.mBestLapTime = 122.892
rec = r.poll(games.Status())
check(rec is not None and abs(rec.lap - 122.892) < 1e-6, "LMU new best detected")
check(not garage_calls, "a lap is reported before the slow garage lookup")
rec.complete()
p = rec.payload()
check(p["car"] == "McLaren 720S GT3 Evo" and p["carAlt"] == "#59 United Autosports", "LMU car names")
check(p["session"] == "예선1" and p["cls"] == "LMGT3", "LMU session/class")
check(p["fields"]["브레이크 바이어스(앞%)"] == "49" and p["fields"]["ARB 앞/뒤"] == "5 / 3", "LMU live fields")
check(p["fields"]["주행 중(휠 조작)|TC Slip"] == "7" and p["fields"]["연료(L)"] == "13.4", "LMU TC slip / fuel")

# --- AMS2 struct and reader
size = ctypes.sizeof(ams2_data.AMS2SharedMemory)
check(size > 20000, f"AMS2 struct size {size}")
a = ams2_data.AMS2SharedMemory()
a.mVersion = 14
a.mGameState = ams2_data.GAME_INGAME_PLAYING
a.mSessionState = 1
a.mViewedParticipantIndex = 0
a.mTrackLocation = b"Nurburgring"
a.mTrackVariation = b"Nordschleife 24h 2025"
a.mTranslatedTrackLocation = "뉘르부르크링".encode()
a.mTranslatedTrackVariation = "노르트슐라이페 24 아워 2025".encode()
a.mCarName = b"McLaren 720S GT3 Evo"
a.mCarClassName = b"GT3_Gen2"
a.mBestLapTime = 520.0
a.mBrakeBias = 0.56
a.mAntiLockSetting = -1
a.mTractionControlSetting = 3
a.mAirPressure[:] = [28.4, 28.3, 28.1, 28.1]
a.mWings[:] = [1.0, 0.9]
a.mFuelLevel = 0.2263
a.mFuelCapacity = 114.0
a.mAmbientTemperature = 28.0
a.mTrackTemperature = 38.4
for k in range(4):
    a.mTyreCompound[k].value = "소프트 슬릭".encode()
r2 = games.AMS2Reader()
r2.shm.read = lambda: a
check(r2.poll(games.Status()) is None, "AMS2 baseline")
a.mBestLapTime = 513.235
rec2 = r2.poll(games.Status())
check(rec2 is not None, "AMS2 new best")
p2 = rec2.payload()
check(p2["circuit"] == "뉘르부르크링 (노르트슐라이페 24 아워 2025)", "AMS2 translated track name")
check(p2["circuitAlt"] == "Nurburgring (Nordschleife 24h 2025)", "AMS2 english alt name")
fx = p2["fields"]
check(fx["브레이크 바이어스(앞%)"] == "56" and fx["ABS"] == "" and fx["TC"] == "3", "AMS2 aids")
check(fx["공기압 앞(kPa·주행 중)"] == "196 / 195" and fx["공기압 뒤(kPa·주행 중)"] == "194", "AMS2 pressures")
check(fx["윙 앞/뒤(0~1)"] == "1.0 / 0.9" and fx["연료(L)"] == "25.8" and fx["탱크(L)"] == "114", "AMS2 wings/fuel")
check(fx["컴파운드"] == "소프트 슬릭" and fx["비"] == "맑음", "AMS2 compound / weather")
st2 = games.Status()
r2.poll(st2)
q = st2.best_query()
check(q["action"] == "best" and q["circuitAlt"] == "Nurburgring (Nordschleife 24h 2025)" and q["car"] == st2.car, "AMS2 status -> circuit best query")
check(st2.key() == ("AMS2", st2.circuit, st2.car) and games.Status().key() is None, "status key only on track")
check(games.fmt_delta(0.675) == "+0.675" and games.fmt_delta(-0.3114) == "−0.311" and games.fmt_delta(-61.2) == "−61.200", "lap gap format")
check(games.grade_for(239.24, 234.55) == "D2" and games.grade_for(234.0, 234.55) == "D1" and games.grade_for(236.9, 234.55) == "D2", "grade from reference lap")
check(games.grade_for(240.0, None) == "" and games.grade_for(0, 234.55) == "", "no grade without reference")

# --- who is driving
v.mControl, v.mBestLapTime = 2, 121.0
check(r.poll(games.Status()) is None, "a teammate's or AI's lap in our car is not ours")
v.mControl = 0
check(r.poll(games.Status()) is None, "and is not reported when we take over")
v.mBestLapTime = 120.5
check(r.poll(games.Status()) is not None, "our next faster lap is")
a.mParticipantInfo[0].mName, a.mParticipantInfo[3].mName = b"Me", b"Someone"
r2.poll(games.Status())
a.mViewedParticipantIndex, a.mBestLapTime = 3, 400.0
st3 = games.Status()
check(r2.poll(st3) is None and st3.session == "관전 중" and st3.car == rec2.car and st3.session_best == 0, "watching another AMS2 driver is shown as watching")
a.mBestLapTime = 390.0
check(r2.poll(games.Status()) is None, "a new best by the watched driver is not ours")
a.mSessionState = 5
check(r2.poll(games.Status()) is None, "not after the session changes either")
a.mBestLapTime = 380.0
check(r2.poll(games.Status()) is None, "and not their next one")
a.mSessionState, a.mViewedParticipantIndex, a.mBestLapTime = 1, 0, 513.235
check(r2.poll(games.Status()) is None, "back in our car: nothing new")
a.mBestLapTime = 512.0
check(r2.poll(games.Status()) is not None, "our own new best is recorded again")
a.mParticipantInfo[7].mName, a.mViewedParticipantIndex, a.mBestLapTime = b"Me", 7, 511.0
check(r2.poll(games.Status()) is not None, "also when our slot number changed")
a.mGameState = ams2_data.GAME_FRONT_END
r2.poll(games.Status())
a.mParticipantInfo[0].mName, a.mViewedParticipantIndex, a.mBestLapTime = b"New name", 0, 0.0
a.mGameState = ams2_data.GAME_INGAME_INMENU_TIME_TICKING
r2.poll(games.Status())
check(r2.me is None, "the player isn't guessed from the session menu")
a.mGameState = ams2_data.GAME_INGAME_PLAYING
r2.poll(games.Status())
a.mBestLapTime = 400.0
check(r2.poll(games.Status()) is not None, "a new event after the main menu starts fresh")
check(set(f) <= set(p["known"]) and set(p["fields"]) <= set(p["known"]), "every LMU column is declared to the sheet")
check(set(fx) <= set(p2["known"]), "every AMS2 column is declared to the sheet")

# --- LMU left open (or frozen) while AMS2 is being driven
gw = games.GameWatcher()
gw.readers = [r, r2]
gw.poll()
check(gw.status.game in ("LMU", "AMS2"), "a game is shown")
for k in ("LMU", "AMS2"):
    gw._stamps[k] = (gw._stamps[k][0], time.monotonic() - 60)
a.mSequenceNumber += 2
gw.poll()
check(gw.status.game == "AMS2", "the game that is moving wins over a frozen one")
a.mBestLapTime = 399.0
check([x.game for x in gw.poll()] == ["AMS2"], "its laps are recorded")

# --- settings and unsent records on disk
from laplogger import config, sheets  # noqa: E402

config.Config(url="https://x", sound_index=3).save()
check(config.Config.load().sound_index == 3, "settings survive a restart")
for bad in ("[1]", "{", '{"url": 5, "secret": "s"}'):
    with open(config.config_path(), "w", encoding="utf-8") as fh:
        fh.write(bad)
    check(config.Config.load().url == "", f"damaged settings file {bad!r} doesn't stop the app")


def answers(body):
    def fake(req, timeout=None, context=None):
        out = body(json.loads(req.data)) if callable(body) else body
        if isinstance(out, Exception):
            raise out
        return io.BytesIO(out.encode())
    return fake


def error_of(url, body=""):
    sheets.urllib.request.urlopen = answers(body)
    try:
        sheets.call(url, "s", {})
    except sheets.SheetError as e:
        return type(e).__name__
    return None


import http.client  # noqa: E402

real_urlopen = sheets.urllib.request.urlopen
check(error_of("hello") == "SheetError", "a mistyped address is a normal error")
check(error_of("https://x", "[]") == "SheetError" and error_of("https://x", "<html>") == "SheetError", "odd answers are normal errors")
check(error_of("https://x", http.client.IncompleteRead(b"")) == "SheetError", "a cut connection is a normal error")
check(error_of("https://x", '{"ok": false}') == "SheetRejected", "a refusal is told apart")

back = 60 + 40.123  # how the sheet reads "1:40.123"
check(back != 100.123 and sheets.already_saved({"lap": 100.123, "time": "t"}, {"prev": back, "time": "t"}), "a record whose answer got lost counts as saved")
check(sheets.same_lap({"lap": 100.123}, {"prev": back}) and not sheets.already_saved({"lap": 100.123, "time": "t"}, {"prev": back, "time": "old"}), "an older equal lap is only a tie")
check(not sheets.same_lap({"lap": 100.123}, {"prev": 100.122}) and not sheets.same_lap({"lap": 1.0}, {"prev": None}), "a faster or missing record is neither")

check(sheets.is_held({"held": True, "updated": False}) and sheets.is_held({"updated": False, "prev": None, "note": "x"}), "a lap on hold is recognised, also from a v4 sheet without the flag")
check(not any(map(sheets.is_held, ({"updated": True, "note": "x"}, {"updated": False, "prev": 98.5}, {}))), "saved and slower laps are not on hold")


class Sheets:
    """Stand-in web apps by address. `reply[address]` is an answer, an error to raise, or a function of the request."""

    def __init__(self, **reply):
        self.reply = {f"https://{k}": v for k, v in reply.items()}
        self.got = []  # (address, password, lap)
        sheets.urllib.request.urlopen = self

    def __call__(self, req, timeout=None, context=None):
        body = json.loads(req.data)
        self.got.append((req.full_url, body["secret"], body.get("lap")))
        out = self.reply[req.full_url]
        out = out(body) if callable(out) else out
        if isinstance(out, Exception):
            raise out
        return io.BytesIO(json.dumps(out).encode())


def wait(cond):
    end = time.monotonic() + 5
    while time.monotonic() < end and not cond():
        time.sleep(0.02)
    return cond()


def on_disk():
    with open(config.pending_path(), encoding="utf-8") as fh:
        return json.load(fh)


def uploader(conf, on_result=lambda *x: None):
    return sheets.Uploader(conf, on_result)


def clear_queue():
    if os.path.exists(config.pending_path()):
        os.remove(config.pending_path())


A, B = "https://a", "https://b"
SAVED = {"ok": True, "updated": True}
HOLD = {"ok": True, "updated": False, "held": True, "prev": None, "note": "can't read it"}
OFFLINE = OSError("offline")

# refused records
seen = []
web = Sheets(a=lambda b: {"ok": False, "error": "no AMS2 tab"} if b["game"] == "AMS2" else SAVED)
up = uploader(config.Config(url=A, secret="s"), lambda *x: seen.append(x))
up.add({"game": "AMS2"}, A, "s")
up.add({"game": "LMU"}, A, "s")
check(wait(lambda: any(x[0]["game"] == "LMU" and x[1] for x in seen)), "a refused AMS2 record doesn't block LMU records")
check([e["record"] for e in up.queue] == [{"game": "AMS2"}] and on_disk() == up.queue, "the refused one is kept on disk")
up.close()

# records on hold
clear_queue()
web = Sheets(a=lambda b: HOLD if b["lap"] == 99.0 else SAVED)
seen = []
conf = config.Config(url=A, secret="s")
up = uploader(conf, lambda *x: seen.append(x))
up.add({"lap": 99.0}, A, "s")
up.add({"lap": 50.0}, A, "s")
check(wait(lambda: len(seen) >= 2 and up.pending() == 1), "a lap on hold stays queued and doesn't block others")
check(up.held() == 1 and on_disk()[0]["held"] and on_disk()[0]["record"] == {"lap": 99.0}, "it is kept on disk as on hold")
time.sleep(0.4)
check(sum(x[2] == 99.0 for x in web.got) <= 2, "it is not sent over and over")
up.close()
up = uploader(conf)
check(up.held() == 1, "it survives a restart")
web.reply[A] = SAVED  # the cell was fixed
up.retry_now()
check(wait(lambda: up.pending() == 0) and on_disk() == [], "it is saved and dropped once the sheet can read its record")
up.close()

# each record belongs to one sheet
conf = config.Config(url=A, secret="new-a")
web = Sheets(a=OFFLINE, b=SAVED)
up = uploader(conf)
up.add({"lap": 1.0}, A, "old-a")
check(wait(lambda: web.got), "tried")
check(up.elsewhere(B) == 1 and up.elsewhere(A) == 0, "laps of another sheet are counted")
conf.url, conf.secret = B, "b"
up.switch((A, "new-a"), (B, "b"), move=False)
up.add({"lap": 2.0}, B, "b")
check(wait(lambda: (B, "b", 2.0) in web.got and up.pending() == 1), "an unreachable old sheet doesn't block the new one")
check(on_disk()[0]["target"] == A and on_disk()[0]["secret"] == "new-a", "a kept lap stays bound to its sheet, with that sheet's last password")
web.reply[A], web.got = SAVED, []
up.retry_now()
check(wait(lambda: up.pending() == 0) and web.got == [(A, "new-a", 1.0)], "a kept lap goes to its own sheet only")
up.close()

conf = config.Config(url=A, secret="a")
web = Sheets(a=OFFLINE, b=SAVED)
up = uploader(conf)
up.add({"lap": 1.0}, A, "a")
wait(lambda: web.got)
conf.url, conf.secret = B, "b"
up.switch((A, "a"), (B, "b"), move=True)
check(wait(lambda: up.pending() == 0) and (B, "b", 1.0) in web.got, "a moved lap goes to the new sheet")
up.close()

# the sheet is switched while a round of three waiting laps is being sent
SLOWER = {"ok": True, "updated": False, "prev": 0.5, "time": "old"}
LOST = {"ok": True, "updated": False, "prev": 1.0, "time": "t"}  # an earlier try was saved, its answer got lost
REFUSED = {"ok": False, "error": "no tab"}


class ByHand(sheets.Uploader):
    """No thread of its own; `before_first` runs when a round has copied the queue but sent nothing yet."""

    before_first = None

    def _run(self):
        pass

    @property
    def stop(self):
        if self.before_first:
            hook, self.before_first = self.before_first, None
            hook()
        return False

    @stop.setter
    def stop(self, value):
        pass


def three_waiting():
    config.write_json(config.pending_path(), [{"target": A, "secret": "a", "held": False, "record": {"lap": x, "time": "t"}} for x in (1.0, 2.0, 3.0)])
    return config.Config(url=A, secret="a")


def switched(when, answer=SAVED, move=True, back=False):
    """Switch A -> B (and back) at `when`: before lap 1 is sent, while it is being sent, or right after its answer.

    `answer` is what A says to lap 1. Returns the laps sent to A and to B, one list per round.
    """
    conf = three_waiting()
    todo, first = [when], [answer]

    def switch(now):
        if todo != [now]:
            return
        todo.clear()
        conf.url, conf.secret = B, "b"
        up.switch((A, "a"), (B, "b"), move=move)
        if back:
            conf.url, conf.secret = A, "a"
            up.switch((B, "b"), (A, "a"), move=True)

    def a(body):
        switch("sending")
        return first.pop() if first else SAVED

    web = Sheets(a=a, b=SAVED)
    up = ByHand(conf, lambda *x: switch("answered"))
    if when == "before":
        up.before_first = lambda: switch("before")
    rounds = []
    for _ in range(2):
        web.got = []
        up._send_round()
        rounds.append(([x[2] for x in web.got if x[0] == A], [x[2] for x in web.got if x[0] == B]))
        check(all(x[1] == ("a" if x[0] == A else "b") for x in web.got), "each sheet gets its own password")
    check(up.queue == [] and on_disk() == [], "nothing is left waiting")
    return rounds


ALL, REST = [1.0, 2.0, 3.0], [2.0, 3.0]
check(switched("before") == [([], []), ([], ALL)], "switched before the first send: everything goes to the new sheet only")
check(switched("sending") == [([1.0], []), ([], REST)], "switched while lap 1 is sent and saved: only the others go to the new sheet")
check(switched("answered") == [([1.0], []), ([], REST)], "switched after lap 1 was saved: only the others go to the new sheet")
check(switched("sending", LOST) == [([1.0], []), ([], REST)], "the old sheet had it already: not sent to the new one")
for answer, why in ((OFFLINE, "unreachable"), (REFUSED, "refusing"), (HOLD, "holding"), (SLOWER, "keeping a faster lap")):
    check(switched("sending", answer) == [([1.0], []), ([], ALL)], f"old sheet {why}: the lap under way goes to the new sheet too")
for when in ("before", "sending", "answered"):
    check(switched(when, move=False) == [(ALL, []), ([], [])], f"kept laps all stay with the old sheet ({when})")
check(switched("sending", back=True) == [([1.0], []), (REST, [])], "moved there and back while lap 1 is sent: every lap once")
check(switched("sending", OFFLINE, back=True) == [([1.0], []), (ALL, [])], "and none lost if that send failed")

# the same with the real thread: the switch comes from another thread while A is still answering
for answer, to_b in ((SAVED, REST), (OFFLINE, ALL)):
    conf = three_waiting()
    asked, go = threading.Event(), threading.Event()

    def slow(body):
        asked.set()
        go.wait(5)
        return answer

    web = Sheets(a=slow, b=SAVED)
    up = uploader(conf)
    check(asked.wait(5), "lap 1 is on its way")
    conf.url, conf.secret = B, "b"
    up.switch((A, "a"), (B, "b"), move=True)
    check([e["target"] for e in on_disk()] == [B] * 3, "the move is on disk at once")
    go.set()
    check(wait(lambda: up.pending() == 0) and web.got == [(A, "a", 1.0)] + [(B, "b", x) for x in to_b], "threaded: no lap lost or sent twice")
    up.close()
clear_queue()

conf = config.Config(url=A, secret="typo")
web = Sheets(a=lambda b: SAVED if b["secret"] == "right" else {"ok": False, "error": sheets.WRONG_SECRET})
up = uploader(conf)
up.add({"lap": 1.0}, A, "typo")
wait(lambda: web.got)
conf.secret = "right"
up.switch((A, "typo"), (A, "right"), move=False)
check(wait(lambda: up.pending() == 0), "a corrected password is used for laps already waiting")
up.close()

conf = config.Config()
up = uploader(conf)
up.add({"lap": 1.0}, "", "")
check(up.elsewhere(B) == 0, "a lap driven before any sheet was set up belongs to none")
conf.url, conf.secret = B, "b"
web = Sheets(b=SAVED)
up.switch(("", ""), (B, "b"), move=False)
check(wait(lambda: up.pending() == 0) and web.got == [(B, "b", 1.0)], "and goes to the first one that is")
up.close()

config.write_json(config.pending_path(), [{"action": "record", "lap": 7.0}])  # as saved by build 14 and older
web = Sheets(a=OFFLINE)
up = uploader(config.Config(url=A, secret="a"))
check(up.queue == [{"target": A, "secret": "a", "held": False, "record": {"action": "record", "lap": 7.0}}], "an old pending.json is bound to the sheet in use")
up.close()
clear_queue()

# --- the window's side of it (needs Tk and a screen; always there on Windows)
try:
    import tkinter as tk

    root = tk.Tk()
except Exception as e:  # noqa: BLE001
    if sys.platform == "win32":
        raise
    print("skipped - window checks:", e)
else:
    from laplogger import app as ui

    if sys.platform == "win32":
        import winreg

        real_key, config.RUN_KEY = config.RUN_KEY, r"Software\LapLoggerTest"  # not there yet, like on a fresh account
        config.set_autostart(False)
        check(not config.autostart_enabled(), "autostart off without the registry key")
        config.set_autostart(True)
        check(config.autostart_enabled(), "autostart on")
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, config.RUN_KEY)
        config.RUN_KEY = real_key
    config.set_autostart = lambda on: None  # leave this computer's own setting alone

    def no_box(title, text, **kw):
        raise SystemExit(f"FAIL: unexpected message box: {text}")

    ui.messagebox.showwarning = no_box
    root.withdraw()
    web = Sheets(a=OFFLINE, b=OFFLINE, c=OFFLINE)
    conf = config.Config(url=A, secret="a")
    logs, changed = [], []
    win = ui.App.__new__(ui.App)
    win.root, win.config, win.uploader = root, conf, uploader(conf)
    win._completing, win._told, win._sound_after_upload = [], set(), set()
    win.sheet_ok, win._last_error, win.tray, win.best_key, win.best = True, "", None, None, {"state": "idle"}
    win.v_sheet, win.l_sheet = tk.StringVar(root), tk.Label(root)
    win._render = lambda: None
    win._play = lambda pb: logs.append(f"sound {pb}")
    win.settings_changed = lambda: changed.append(conf.url)
    win.add_log = lambda *parts, right=None: logs.append("".join(x if isinstance(x, str) else x[0] for x in parts))
    lap = {"game": "LMU", "circuit": "Spa", "car": "M4", "lap": 100.0, "time": "t"}
    targets = lambda: [e["target"] for e in win.uploader.queue]  # noqa: E731

    def change_to(url, answer):
        """Type a new address in the settings and press save; click `answer` if the question comes up."""
        asked = []

        def click():
            if not dlg.top.winfo_exists():
                return
            boxes = [w for w in dlg.top.winfo_children() if isinstance(w, tk.Toplevel)]
            if not boxes:
                root.after(100, click)  # not open yet
            for box in boxes:
                asked.append(True)
                next(w for w in box.winfo_children() if w.winfo_class().endswith("Button") and w.cget("text") == answer).invoke()

        dlg = ui.SettingsDialog(win)
        dlg.url.delete(0, "end")
        dlg.url.insert(0, url)
        root.after(300, click)
        dlg.save()
        root.after(400, root.quit)
        root.mainloop()
        still_open = bool(dlg.top.winfo_exists())
        if still_open:
            dlg.top.destroy()
        return bool(asked), still_open

    root.deiconify()
    check(change_to(A, None) == (False, False) and not changed, "saving without a new address asks nothing")
    win.uploader.add(lap, A, "a")
    driving = object()
    win._completing.append([driving, A, "a"])
    check(win.waiting_elsewhere(B) == 2, "a lap still reading its setup counts too")
    check(change_to(B, "취소") == (True, True) and conf.url == A and targets() == [A] and not changed, "cancel changes nothing")
    check(change_to(B, "이전 시트에 남기기") == (True, False) and conf.url == B and changed == [B], "the address is changed after an answer")
    check(targets() == [A] and win._completing == [[driving, A, "a"]], "keep: laps stay with the old sheet")
    check("이전 시트로 보낼 기록 1개" in win.v_sheet.get(), "the window says laps wait for the old sheet")
    check(change_to("https://c", "새 시트로 옮기기") == (True, False) and targets() == ["https://c"] and win._completing[0][1] == "https://c", "move: laps go to the new sheet")
    win._completing.clear()
    change_to(A, "이전 시트에 남기기")
    dlg = ui.SettingsDialog(win)
    dlg.move_old_laps()
    dlg.top.destroy()
    check(targets() == [A], "kept laps can still be moved later from the settings")

    logs.clear()
    win._sound_after_upload.add(win._lap_id(lap))
    win._upload_done(lap, HOLD, None, A)
    n = len(logs)
    win._upload_done(lap, HOLD, None, A)
    check(n == 3 and len(logs) == n and not any("sound" in x for x in logs), "a lap on hold is told once, without a sound")
    win._upload_done(lap, dict(SAVED, prev=101.0), None, A)
    check("sound True" in logs and any(x.startswith("시트 저장") for x in logs), "and celebrated when it is finally saved")
    logs.clear()
    win.sheet_ok, win.best_key, win.best = True, ("LMU", "Spa", "M4"), {"state": "none"}
    win._upload_done(lap, None, "gone", B)
    win._upload_done(lap, SAVED, None, B)
    check(win.sheet_ok and win.best == {"state": "none"} and any("이전 시트에 저장" in x for x in logs), "answers of the old sheet don't touch the one in use")
    win._best_loaded(B, win.best_key, {"best": 90.0}, None)
    check(win.best == {"state": "none"}, "a late circuit best from the old sheet is ignored")
    win.uploader.close()
    root.destroy()
sheets.urllib.request.urlopen = real_urlopen

# --- real shared memory (Windows only)
if sys.platform == "win32":
    import mmap

    from laplogger.shm import SharedMemoryReader

    block = mmap.mmap(-1, size, "laplogger_test")
    block[: size] = bytes(a)
    sr = SharedMemoryReader("laplogger_test", ams2_data.AMS2SharedMemory)
    check(sr.read().mCarName == b"McLaren 720S GT3 Evo", "shared memory is read")
    block.close()
    check(sr.read() is None, "a game that closed is noticed")

from laplogger import theme  # noqa: E402

check(any(f.endswith(".ttf") for f in os.listdir(theme.asset_dir("fonts"))), "number font bundled")
from laplogger import sound  # noqa: E402

check(all(os.path.isfile(sound.path(i)) for i in range(len(sound.NAMES))), "sound files bundled")
check(sound.path(99) == sound.path(0), "bad sound index falls back to 1")
check(all(os.path.isfile(sound.path(i, pb=True)) for i in range(len(sound.PB_NAMES))), "personal-best sounds bundled")
check(sound.path(0, pb=True) != sound.path(0), "personal-best sounds are separate files")
print("all good")
