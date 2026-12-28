"""Logic checks that run without the games (CI + local)."""

import ctypes
import datetime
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

# --- the code for other people's sheets
import re  # noqa: E402
import runpy  # noqa: E402

from laplogger import filestore, sheet_format  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "assets", "sheet", "sheet_code.gs"), encoding="utf-8") as fh:
    code = fh.read()
check(code == runpy.run_path(os.path.join(ROOT, "tools", "make_sheet_code.py"))["build"](), "sheet_code.gs is up to date (python tools/make_sheet_code.py)")


def js_const(name):
    return json.loads(re.search(rf"^const {name} = (.*?);$", code, re.S | re.M).group(1))


check([tuple(x) for x in js_const("NEW_LMU_GROUPS")] == sheet_format.LMU_GROUPS
      and [tuple(x) for x in js_const("NEW_AMS2_GROUPS")] == sheet_format.AMS2_GROUPS
      and js_const("NEW_TRACKS") == sheet_format.TRACKS, "a new Google sheet and the Excel file have the same layout")
for game, groups in (("LMU", sheet_format.LMU_GROUPS), ("AMS2", sheet_format.AMS2_GROUPS)):
    cols = {h for _, _, hs in groups for h in hs} | {f"{g}|{h}" for g, _, hs in groups for h in hs}
    check(set(games.known_columns(game)) <= cols, f"{game}: every value the app sends has a column")

# --- Excel file
import openpyxl  # noqa: E402

folder = tempfile.mkdtemp()
XL = os.path.join(folder, "기록.xlsx")
REF = [["Fuji (chicane)", "LMGT3", 100.12], ["Fuji (classic)", "LMGT3", 96.21], ["Spa", "LMGT3", 137.65], ["Monza", "LMGT3", 108.81]]
filestore.reference = lambda: REF


def xl(action="record", **kw):
    p = {"action": action, "game": "LMU", "circuit": "Fuji Speedway", "car": "BMW M4 LMGT3", "cls": "GT3", "lap": 101.5, "time": "t1", "session": "예선1",
         "fields": {}, "known": games.known_columns(kw.get("game", "LMU"))}
    return sheets.call(config.FILE + XL, "", {**p, **kw})


def grid(tab):
    return [["" if v is None else v for v in row] for row in openpyxl.load_workbook(XL)[tab].iter_rows(values_only=True)]


r = xl("ping")
check(r["ok"] and r["created"] and openpyxl.load_workbook(XL).sheetnames == ["이름 바꾸기", "트랙 목록", "LMU", "오모빌2"], "the file is made with its tabs")
r = xl("best")
check(r["best"] is None and r["ref"] == 100.12 and r["circuit"] == "Fuji (chicane)", "no record yet, but the reference lap is known")
live = {"주행 중(휠 조작)|TC": "4", "전자장비(차고)|TC": "5", "브레이크 바이어스(앞%)": "49", "공기압 앞": "136 kPa", "마이그레이션": "0.0"}
r = xl(fields=live)
check(r["updated"] and r["newCar"] and r["grade"] == "D2" and r["prev"] is None, "first lap saved with its grade")
g = grid("LMU")
check(g[2][:8] == ["Fuji (chicane)", "GT3", "BMW M4 LMGT3", "1:41.500", "D2", "t1", "예선1", 4] and g[2][29] == 5, "every value lands in its own column")
want = {"Bias": "49.0 : 51.0", "TC": "4", "TC Cut": "", "TC Slip": "", "ABS": ""}
check(games.setup_values(live) == want and xl("best")["setup"] == want and xl(lap=101.6)["setup"] == want, "the best lap comes with its setup, same from a record and from the file")
check(games.setup_values({"전자장비(차고)|TC": "5", "밸런스": "51.0:49.0", "브레이크 바이어스(앞%)": ""}) == {**want, "Bias": "51.0:49.0", "TC": "5"}, "garage values fill in for empty ones")
check(xl("best", circuit="Spa")["setup"] is None, "no record, no setup")
check(not xl(lap=101.6)["updated"] and xl(lap=101.6)["prev"] == 101.5, "slower lap leaves the row")
r = xl(lap=101.0, time="t2")
check(r["updated"] and abs(r["prev"] - 101.5) < 1e-9 and grid("LMU")[2][28] == "", "faster lap replaces the row and its old setup")
xl(circuit="Circuit de Spa-Francorchamps", lap=140.0)
xl(circuit="Fuji Speedway Classic", lap=97.0)
r = xl(car="Ferrari 296 LMGT3", lap=102.0)
g = grid("LMU")
check([x[0] for x in g[2:]] == ["Fuji (chicane)", "", "Spa", "Fuji (classic)"] and g[3][2] == "Ferrari 296 LMGT3", "new car goes under its circuit, other layouts apart")
check(xl("best", car="Ferrari 296 LMGT3")["best"] == 102.0 and xl("best", circuit="Circuit de Spa-Francorchamps")["best"] == 140.0, "and each is found again")
car = grid("BMW M4 LMGT3")
names = [x[0] for x in car[2:]]
check(names == sheet_format.TRACKS and car[1][:9] == ["서킷", "베스트랩", "등급", "Bias (앞:뒤)", "TC", "TC Cut", "TC Slip", "ABS", "연료비율"], "a car tab lists every track in order")
line = car[2 + names.index("Fuji (chicane)")]
check(abs(filestore.to_sec(line[1]) - 101.0) < 1e-6 and line[2] == "D1", "with the car's laps")
r = xl(game="AMS2", circuit="Spa", car="Formula Trainer", fields={"브레이크 바이어스(앞%)": "56"})
check(r["updated"] and r["grade"] == "" and grid("오모빌2")[2][7] == 56, "AMS2 has its own tab")
check(xl(game="AMS2", circuit="Spa", car="Formula Trainer Advanced", lap=90)["prev"] is None, "AMS2 names with the same start stay apart")
xl(circuit="Moon Base", lap=50)
check(["LMU", "기준 서킷", "Moon Base", ""] in grid("이름 바꾸기"), "unknown circuit asks to be linked")

wb = openpyxl.load_workbook(XL)  # what a user may do to the file
ws = wb["LMU"]
ws["D3"], ws["D5"] = datetime.time(0, 1, 40, 900000), "약 1분 38"
ws.merge_cells("A3:A4")
ws.cell(2, 63).value, ws.cell(3, 63).value = "메모", "내 메모"
wb["이름 바꾸기"].append(["LMU", "차량", "M4 새 이름", "BMW M4 LMGT3"])
wb.create_sheet("내 탭")["A1"] = "hi"
wb.save(XL)
check(abs(xl("best")["best"] - 100.9) < 1e-6, "a lap typed into Excel is read")
r = xl(circuit="Circuit de Spa-Francorchamps", lap=130)
check(sheets.is_held(r) and grid("LMU")[4][3] == "약 1분 38", "an unreadable record is not overwritten")
r = xl(car="M4 새 이름", lap=100.0)
check(r["updated"] and r["car"] == "BMW M4 LMGT3" and grid("LMU")[2][62] == "내 메모" and grid("내 탭")[0][0] == "hi", "names are linked; own notes and tabs are kept")
xl(car="Aston Martin", lap=103.0)
check([x[2] for x in grid("LMU")[2:5]] == ["BMW M4 LMGT3", "Ferrari 296 LMGT3", "Aston Martin"] and xl("best", car="Aston Martin")["best"] == 103.0, "merged circuit cells are fine")
check(sum(w.sheet_view.tabSelected for w in openpyxl.load_workbook(XL).worksheets) == 1, "one tab is selected")

before = open(XL, "rb").read()
real_replace = os.replace


def locked(a, b):
    if b == XL:
        raise PermissionError("open in Excel")
    real_replace(a, b)


os.replace = locked
conf = config.Config(mode="file", file_path=XL)
check(conf.target == config.FILE + XL and config.Config(url=A).target == A and config.Config().target == "", "where records go")
up = uploader(conf)
up.add({"action": "record", "game": "LMU", "circuit": "Monza", "car": "BMW M4 LMGT3", "lap": 110.0}, conf.target, "")
time.sleep(1.5)
check(up.pending() == 1 and open(XL, "rb").read() == before and os.listdir(folder) == ["기록.xlsx"], "file open in Excel: the lap waits")
os.replace = real_replace
up.retry_now()
check(wait(lambda: up.pending() == 0) and xl("best", circuit="Monza")["best"] == 110.0, "and is saved once it is closed")
up.close()
clear_queue()

for name, make in (("other.xlsx", lambda p: openpyxl.Workbook().save(p)), ("broken.xlsx", lambda p: open(p, "w").write("x"))):
    p = os.path.join(folder, name)
    make(p)
    was = open(p, "rb").read()
    try:
        sheets.call(config.FILE + p, "", {"action": "record", "game": "LMU", "circuit": "a", "car": "b", "lap": 1})
        check(False, name)
    except sheets.SheetError:
        check(open(p, "rb").read() == was, f"{name} is refused and left alone")

same = {"Fuji Speedway": "Fuji (chicane)", "Bahrain International Circuit": "Bahrain (wec)", "Bahrain Outer Circuit": "Bahrain (outer)",
        "Circuit de la Sarthe Mulsanne": "Circuit de la Sarthe (straight)", "Circuit of the Americas National": "COTA (national)",
        "Autodromo Nazionale Monza": "Monza", "Monza Curva Grande Circuit": "Monza (curvagrande)", "Autódromo José Carlos Pace": "Interlagos",
        "Lusail Short Circuit": "Qatar (short)", "Silverstone Circuit": "Silverstone (GP)", "Silverstone International Circuit": "Silverstone (International)",
        "Paul Ricard 1A V2 Short": "Paul Ricard (1A v2 short)", "Algarve International Circuit": "Portimao", "Sebring International Raceway": "Sebring",
        "Daytona Oval": None, "Moon Base": None}
rows = [(x, x) for x in sheet_format.TRACKS]
for k, want in same.items():
    check(filestore.listed_track([k], rows) == want, f"track list: {k}")
laps = {"1:38.500": 98.5, "1:38,5": 98.5, "1.38.500": 98.5, "1'38\"500": 98.5, "98.5": 98.5, "-": None, "": None}
check(all(filestore.to_sec(k) == want for k, want in laps.items()), "lap text")
csv_rows = [["", "", "", "", "L M G T 3"], ["", "Track", "Patch", "x", "~100%"], ["SpaLMGT3", "Spa", "1", "", "2:17.65"]]
check(filestore.parse_reference(csv_rows) == [["Spa", "LMGT3", 137.65]], "reference sheet is read")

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
    check(change_to(B, "이전 저장 위치에 남기기") == (True, False) and conf.url == B and changed == [B], "the address is changed after an answer")
    check(targets() == [A] and win._completing == [[driving, A, "a"]], "keep: laps stay with the old sheet")
    check("이전 저장 위치로 보낼 기록 1개" in win.v_sheet.get(), "the window says laps wait for the old sheet")
    check(change_to("https://c", "새 저장 위치로 옮기기") == (True, False) and targets() == ["https://c"] and win._completing[0][1] == "https://c", "move: laps go to the new sheet")
    win._completing.clear()
    change_to(A, "이전 저장 위치에 남기기")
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
    check("sound True" in logs and any(x.startswith("기록 저장") for x in logs), "and celebrated when it is finally saved")
    logs.clear()
    win.sheet_ok, win.best_key, win.best = True, ("LMU", "Spa", "M4"), {"state": "none"}
    win._upload_done(lap, None, "gone", B)
    win._upload_done(lap, SAVED, None, B)
    check(win.sheet_ok and win.best == {"state": "none"} and any("이전 저장 위치에 저장" in x for x in logs), "answers of the old sheet don't touch the one in use")
    win._best_loaded(B, win.best_key, {"best": 90.0}, None)
    check(win.best == {"state": "none"}, "a late circuit best from the old sheet is ignored")
    full = {"Bias": "49.0 : 51.0", "TC": "4", "TC Cut": "3", "TC Slip": "2", "ABS": "0"}
    win._best_changed = False
    win._best_loaded(A, win.best_key, {"best": 100.0, "setup": full}, None)
    check(win.best["setup"] == full, "the circuit best keeps its setup")
    win._upload_done(lap, {"ok": True, "updated": False, "prev": 99.0, "setup": dict(full, TC="5")}, None, A)
    check(win.best["best"] == 99.0 and win.best["setup"]["TC"] == "5", "a faster record in the sheet brings its own setup")
    fast = dict(lap, lap=98.0, fields={"주행 중(휠 조작)|TC": "7", "브레이크 바이어스(앞%)": "50"})
    win._upload_done(fast, dict(SAVED, prev=99.0), None, A)
    check(win.best["setup"]["TC"] == "7" and win.best["setup"]["Bias"] == "50.0 : 50.0", "a new record shows the setup it was driven with")
    win._best_loaded(A, win.best_key, {"best": 98.0}, None)
    check(win.best["setup"]["TC"] == "7", "an older sheet code without setups doesn't wipe it")
    card = ui.BestCard(root, "Arial")
    shown = lambda: [tuple(card.itemcget(x, "text") for x in pair) for pair in card.setup]  # noqa: E731
    card.show_setup(games.setup_labels("LMU"), full)
    check(shown() == list(full.items()), "the card lists Bias, TC, TC Cut, TC Slip, ABS")
    card.show_setup(games.setup_labels("AMS2"), {"Bias": "56.0 : 44.0", "ABS": "1"})
    check(shown() == [("Bias", "56.0 : 44.0"), ("TC", "-"), ("ABS", "1"), ("", ""), ("", "")], "AMS2 only the three it has")
    card.destroy()
    win.uploader.close()

    # file mode, and a new user's first choice
    win.uploader.queue.clear()
    XL2 = os.path.join(folder, "new.xlsx")
    dlg = ui.SettingsDialog(win)
    dlg.v_mode.set("file")
    dlg.file.delete(0, "end")
    dlg.file.insert(0, XL2[:-5])
    dlg.save()
    check(conf.target == config.FILE + XL2 and os.path.exists(XL2) and config.Config.load().target == conf.target, "the settings switch to an Excel file")
    check(conf.url == A and conf.secret == "a", "and keep the sheet's address for switching back")
    dlg = ui.SettingsDialog(win)
    dlg.file.delete(0, "end")
    dlg.file.insert(0, os.path.join(folder, "other.xlsx"))
    dlg.save()
    check(dlg.top.winfo_exists() and conf.target == config.FILE + XL2, "another Excel file is refused")
    dlg.top.destroy()
    conf.mode, conf.url, conf.secret, conf.file_path = "sheet", "", "", ""
    ui.choose_file = lambda parent, current="": XL2
    ui.WelcomeDialog(win).use_file()
    check(conf.target == config.FILE + XL2, "first start: Excel file")
    conf.mode, conf.file_path = "sheet", ""
    ui.WelcomeDialog(win).use_sheet()
    dlg = win.settings
    guide = [w for w in dlg.top.winfo_children() if isinstance(w, tk.Toplevel)]
    check(len(guide) == 1 and dlg.v_mode.get() == "sheet", "first start: own Google sheet opens the steps")
    ui.SheetGuide(dlg).copy()
    made = dlg.secret.get()
    check(len(made) >= 12 and f'const SECRET = "{made}";' in root.clipboard_get() and config.Config.load().secret == made, "the copied code has a new password")
    dlg.top.destroy()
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

# --- update: which release counts, checksum, swap and going back
import hashlib  # noqa: E402

from laplogger import update  # noqa: E402

NEW_EXE = b"MZ new version" * 1000


def release_json(**asset):
    a = {"name": "LapLogger.exe", "state": "uploaded", "size": len(NEW_EXE), "digest": "sha256:" + hashlib.sha256(NEW_EXE).hexdigest(),
         "browser_download_url": update.DOWNLOADS + "build-30/LapLogger.exe", **asset}
    return {"tag_name": "build-30", "assets": [a]}


rel = update.newer_release(release_json(), "28")
check(rel and rel.build == 30, "a newer release is offered")
check(not update.newer_release(release_json(), "30") and not update.newer_release(release_json(), "31"), "the same or an older one is not")
check(update.newer_release(dict(release_json(), tag_name="build-100"), "99").build == 100, "build numbers are compared as numbers")
check(not update.newer_release(release_json(), "dev"), "a copy run from source is never updated")
check(not update.newer_release({"tag_name": "build-30", "assets": []}, "28") and not update.newer_release(release_json(digest=None), "28"),
      "a release without a finished, checksummed exe waits")
check(not update.newer_release(release_json(browser_download_url="https://example.com/LapLogger.exe"), "28"), "only files of this repository")

real_exe, real_open, real_start = sys.executable, update._open, update._start
upd = tempfile.mkdtemp()
sys.executable = os.path.join(upd, "LapLogger.exe")


def content(path):
    with open(path, "rb") as fh:
        return fh.read()


with open(sys.executable, "wb") as fh:
    fh.write(b"old version")
update._open = lambda url, timeout: io.BytesIO(NEW_EXE[:-1])
try:
    update.download(rel)
    check(False, "a damaged download is refused")
except update.UpdateError as e:
    check(not e.manual and os.listdir(upd) == ["LapLogger.exe"], "a damaged download is refused and removed")
update._open = lambda url, timeout: io.BytesIO(NEW_EXE)
percents = []
update.download(rel, percents.append)
check(content(update.new_path()) == NEW_EXE and percents[-1] == 100, "the new exe is downloaded")


class Started:
    def __init__(self, code):
        self.returncode = code

    def poll(self):
        return self.returncode


started = []


def start_ok(args):
    started.append(args)
    update.report_ready()
    return Started(None)


def start_blocked(args):
    raise OSError("blocked")


for name, start in (("can't be started", start_blocked), ("ends at once", lambda args: Started(1))):
    update._start = start
    update.download(rel)
    try:
        update.install(False)
        check(False, "a new exe that doesn't run is refused")
    except update.UpdateError as e:
        check(e.manual and content(sys.executable) == b"old version" and os.listdir(upd) == ["LapLogger.exe"], f"nothing changes if the new exe {name}")
update._start = start_ok
update.download(rel)
update.install(True)
exe, new = sys.executable, update.new_path()
check(started == [[new, "--install", exe, "--tray"]] and content(exe) == b"old version", "the new exe is started before anything is replaced")

# from here on in the new program
started.clear()
sys.executable = new
real_copy = update.shutil.copyfile


def disk_full(src, dst):
    with open(dst, "wb") as fh:
        fh.write(b"half")
    raise OSError("disk full")


update.shutil.copyfile = disk_full
update.take_over(exe, False)
check(content(exe) == b"old version" and started.pop() == [exe, "--update-failed"], "the old exe comes back if the new one can't be copied")
update.shutil.copyfile = real_copy
update.take_over(exe, True)
check(content(exe) == NEW_EXE and started.pop() == [exe, "--updated", "--tray"], "the new exe takes its place and starts in the tray if the window was hidden")
sys.executable = exe
update.cleanup()
check(os.listdir(upd) == ["LapLogger.exe"] and not os.path.exists(update.ready_path()), "nothing is left behind")
sys.executable, update._open, update._start = real_exe, real_open, real_start

from laplogger import theme  # noqa: E402

check(any(f.endswith(".ttf") for f in os.listdir(theme.asset_dir("fonts"))), "number font bundled")
from laplogger import sound  # noqa: E402

check(all(os.path.isfile(sound.path(i)) for i in range(len(sound.NAMES))), "sound files bundled")
check(sound.path(99) == sound.path(0), "bad sound index falls back to 1")
check(all(os.path.isfile(sound.path(i, pb=True)) for i in range(len(sound.PB_NAMES))), "personal-best sounds bundled")
check(sound.path(0, pb=True) != sound.path(0), "personal-best sounds are separate files")
print("all good")
