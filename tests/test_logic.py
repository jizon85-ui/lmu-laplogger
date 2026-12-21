"""Logic checks that run without the games (CI + local)."""

import ctypes
import os
import sys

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
games.fetch_lmu_garage = lambda timeout=2.0: garage
st = games.Status()
check(r.poll(st) is None and st.circuit.startswith("Bahrain"), "LMU baseline + status")
v.mBestLapTime = 122.892
rec = r.poll(games.Status())
check(rec is not None and abs(rec.lap - 122.892) < 1e-6, "LMU new best detected")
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
from laplogger import theme  # noqa: E402

check(any(f.endswith(".ttf") for f in os.listdir(theme.asset_dir("fonts"))), "number font bundled")
from laplogger import sound  # noqa: E402

check(all(os.path.isfile(sound.path(i)) for i in range(len(sound.NAMES))), "sound files bundled")
check(sound.path(99) == sound.path(0), "bad sound index falls back to 1")
check(all(os.path.isfile(sound.path(i, pb=True)) for i in range(len(sound.PB_NAMES))), "personal-best sounds bundled")
check(sound.path(0, pb=True) != sound.path(0), "personal-best sounds are separate files")
print("all good")
