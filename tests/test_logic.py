"""Logic checks that run without the games (CI + local)."""

import ctypes
import io
import json
import os
import sys
import tempfile
import time

os.environ["APPDATA"] = tempfile.mkdtemp()  # keep the tests away from real settings

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from laplogger import ams2_data, games  # noqa: E402
from laplogger.vendor import lmu_data  # noqa: E402


def check(cond, msg):
    if not cond:
        raise SystemExit("FAIL: " + msg)
    print("ok -", msg)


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

seen = []
sheets.urllib.request.urlopen = answers(lambda b: '{"ok": false, "error": "no AMS2 tab"}' if b["game"] == "AMS2" else '{"ok": true}')
up = sheets.Uploader(config.Config(url="https://x"), lambda *x: seen.append(x))
up.add({"game": "AMS2"})
up.add({"game": "LMU"})
end = time.monotonic() + 5
while time.monotonic() < end and not any(x[1] for x in seen):
    time.sleep(0.02)
check(any(x[0]["game"] == "LMU" and x[1] for x in seen), "a refused AMS2 record doesn't block LMU records")
time.sleep(0.1)
check(up.queue == [{"game": "AMS2"}] and json.load(open(config.pending_path(), encoding="utf-8")) == up.queue, "the refused one is kept on disk")
up.close()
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
