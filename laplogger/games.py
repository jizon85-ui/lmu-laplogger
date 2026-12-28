"""Game readers: watch LMU / AMS2 shared memory and report new session-best laps."""

from __future__ import annotations

import json
import logging
import time
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime

from . import ams2_data
from .shm import SharedMemoryReader, text
from .vendor import lmu_data

log = logging.getLogger(__name__)


@dataclass
class LapRecord:
    game: str  # "LMU" | "AMS2"
    circuit: str
    car: str
    cls: str
    lap: float  # seconds
    session: str
    time: str
    fields: dict = field(default_factory=dict)
    circuit_alt: str = ""
    car_alt: str = ""
    needs_garage: bool = False

    def complete(self):
        """Add the garage setup. Can take seconds, so the lap is announced before this runs."""
        if self.needs_garage:
            self.needs_garage = False
            self.fields.update(lmu_garage_fields(fetch_lmu_garage()))

    def payload(self) -> dict:
        return {
            "action": "record",
            "game": self.game,
            "circuit": self.circuit,
            "circuitAlt": self.circuit_alt,
            "car": self.car,
            "carAlt": self.car_alt,
            "cls": self.cls,
            "lap": round(self.lap, 3),
            "session": self.session,
            "time": self.time,
            "fields": self.fields,
            "known": known_columns(self.game),
        }


@dataclass
class Status:
    game: str = ""
    connected: bool = False
    circuit: str = ""
    car: str = ""
    session: str = ""
    session_best: float = 0.0
    cls: str = ""
    circuit_alt: str = ""
    car_alt: str = ""

    def key(self) -> tuple | None:
        """Identifies the circuit + car being driven, or None when not on track."""
        if not (self.connected and self.circuit and self.car):
            return None
        return (self.game, self.circuit, self.car)

    def best_query(self) -> dict:
        """Payload asking the sheet for this circuit + car's all-time best."""
        return {
            "action": "best",
            "game": self.game,
            "circuit": self.circuit,
            "circuitAlt": self.circuit_alt,
            "car": self.car,
            "carAlt": self.car_alt,
            "cls": self.cls,
        }


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def num(v, digits=1) -> str:
    """Format a number without trailing zeros (1.0 -> '1.0', 0.75 -> '0.75')."""
    s = f"{v:.{digits}f}"
    return s


def pair(a: str, b: str) -> str:
    return a if a == b else f"{a} / {b}"


class BestLapWatcher:
    """Turns a stream of 'session best lap' readings into new-best events.

    The first reading after the program starts (or after a session change) only sets a
    baseline, so a best lap set before we were watching isn't sent with settings that
    may not have been the ones used for it.
    """

    def __init__(self):
        self.key = None
        self.best = 0.0

    def update(self, key, best: float) -> bool:
        if key != self.key:
            self.key = key
            self.best = best if best > 0 else 0.0
            return False
        if best <= 0:
            self.best = 0.0
            return False
        if self.best <= 0 or best < self.best - 0.0005:
            self.best = best
            return True
        if best > self.best + 0.0005:  # restart / reset
            self.best = best
        return False


# ---------------------------------------------------------------- LMU

LMU_SESSIONS = {0: "테스트 데이"}
for _i in range(1, 5):
    LMU_SESSIONS[_i] = f"연습{_i}"
    LMU_SESSIONS[_i + 4] = f"예선{_i}"
    LMU_SESSIONS[_i + 9] = f"레이스{_i}"
LMU_SESSIONS[9] = "워밍업"

# 127.0.0.1 first: on Windows "localhost" tries IPv6 first and can waste about 2 seconds
LMU_REST = (
    "http://127.0.0.1:6397/rest/garage/getPlayerGarageData",
    "http://localhost:6397/rest/garage/getPlayerGarageData",
)
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never send this through a proxy

# (sheet group, sheet header) -> garage key
G_TIRE, G_AERO, G_BRAKE, G_ELEC = "타이어", "공력", "브레이크", "전자장비(차고)"
G_ENGINE, G_SUSP, G_DAMP, G_FUEL, G_OTHER = "엔진", "서스펜션", "댐퍼", "연료", "기타"
G_LIVE = "주행 중(휠 조작)"

LMU_GARAGE_COLUMNS = [
    ("공기압 앞", "WM_PRESSURE-W_FL"), ("공기압 뒤", "WM_PRESSURE-W_RL"),
    ("캠버 앞", "WM_CAMBER-W_FL"), ("캠버 뒤", "WM_CAMBER-W_RL"),
    ("토 앞", "VM_FRONT_TOEIN"), ("토 뒤", "VM_REAR_TOEIN"),
    ("프론트 윙", "VM_FRONT_WING"), ("리어 윙", "VM_REAR_WING"),
    ("라디에이터", "VM_WATER_RADIATOR"), ("브레이크 덕트", "VM_BRAKE_DUCTS"),
    ("밸런스", "VM_BRAKE_BALANCE"), ("압력", "VM_BRAKE_PRESSURE"), ("마이그레이션", "VM_BRAKE_MIGRATION"),
    (f"{G_ELEC}|TC", "VM_TRACTIONCONTROLMAP"), (f"{G_ELEC}|TC Cut", "VM_TRACTIONCONTROLPOWERCUTMAP"),
    (f"{G_ELEC}|TC Slip", "VM_TRACTIONCONTROLSLIPANGLEMAP"), (f"{G_ELEC}|ABS", "VM_ANTILOCKBRAKESYSTEMMAP"),
    ("엔진 믹스처", "VM_ENGINE_MIXTURE"), ("엔진 브레이크", "VM_ENGINE_BRAKEMAP"),
    ("회생", "VM_REGEN_LEVEL"), (f"{G_ENGINE}|모터맵", "VM_ELECTRIC_MOTOR_MAP"),
    ("파이널", "VM_GEAR_FINAL"), ("기어셋", "VM_RATIO_SET"),
    ("디프 프리로드", "VM_DIFF_PRELOAD"), ("디프 파워", "VM_DIFF_POWER"), ("디프 코스트", "VM_DIFF_COAST"),
    ("ARB 앞", "VM_FRONT_ANTISWAY"), ("ARB 뒤", "VM_REAR_ANTISWAY"),
    ("스프링 앞", "WM_SPRING-W_FL"), ("스프링 뒤", "WM_SPRING-W_RL"),
    ("차고 앞", "WM_RIDEHEIGHT-W_FL"), ("차고 뒤", "WM_RIDEHEIGHT-W_RL"),
    ("패커 앞", "WM_PACKERS-W_FL"), ("패커 뒤", "WM_PACKERS-W_RL"),
    ("슬로우 범프 앞", "WM_SLOWBUMP-W_FL"), ("슬로우 범프 뒤", "WM_SLOWBUMP-W_RL"),
    ("패스트 범프 앞", "WM_FASTBUMP-W_FL"), ("패스트 범프 뒤", "WM_FASTBUMP-W_RL"),
    ("슬로우 리바운드 앞", "WM_SLOWREBOUND-W_FL"), ("슬로우 리바운드 뒤", "WM_SLOWREBOUND-W_RL"),
    ("패스트 리바운드 앞", "WM_FASTREBOUND-W_FL"), ("패스트 리바운드 뒤", "WM_FASTREBOUND-W_RL"),
    (f"{G_FUEL}|연료", "VM_FUEL_LEVEL"), ("가상 에너지", "VM_VIRTUAL_ENERGY"),
]
# Keys shown elsewhere (or useless), left out of '그 밖의 세팅'
LMU_GARAGE_SKIP = {"VM_STEER_LOCK", "VM_FRONT_3RD_SPRING", "VM_REAR_3RD_SPRING"}
# same value on all four wheels is usually only interesting for one corner pair
LMU_FR_PAIRS = ("-W_FR", "-W_RR")


def garage_value(entry) -> str:
    if isinstance(entry, dict):
        v = entry.get("stringValue")
        if v is None:
            v = entry.get("value")
        return "" if v is None else str(v).strip()
    if isinstance(entry, bool):
        return "켬" if entry else "끔"
    return "" if entry is None else str(entry)


def fetch_lmu_garage(timeout: float = 2.0) -> dict:
    for url in LMU_REST:
        try:
            with _LOCAL.open(url, timeout=timeout) as res:
                data = json.loads(res.read().decode("utf-8", "replace"))
            if isinstance(data, dict) and data:
                return data
        except Exception as e:  # noqa: BLE001 - game may be loading / API off
            log.info("LMU garage API %s: %s", url, e)
    return {}


def lmu_garage_fields(garage: dict) -> dict:
    out = {}
    used = set(LMU_GARAGE_SKIP)
    for header, key in LMU_GARAGE_COLUMNS:
        if key in garage:
            out[header] = garage_value(garage[key])
            used.add(key)
    third = [garage_value(garage[k]) for k in ("VM_FRONT_3RD_SPRING", "VM_REAR_3RD_SPRING") if k in garage]
    if third:
        out["3rd 스프링 앞/뒤"] = " / ".join(third)
    other = []
    for key in sorted(garage):
        if key in used or not key.startswith(("VM_", "WM_")):
            continue
        if any(key.endswith(p) for p in LMU_FR_PAIRS) and key.replace("-W_FR", "-W_FL").replace("-W_RR", "-W_RL") in used:
            continue
        val = garage_value(garage[key])
        if val:
            other.append(f"{key[3:]}={val}")
    if other:
        out["그 밖의 세팅"] = "; ".join(other)
    return out


class LMUReader:
    game = "LMU"

    def __init__(self):
        self.shm = SharedMemoryReader(lmu_data.LMUConstants.LMU_SHARED_MEMORY_FILE, lmu_data.LMUObjectOut)
        self.watch = BestLapWatcher()
        self.stamp = None  # changes while the game is running

    def poll(self, status: Status) -> LapRecord | None:
        d = self.shm.read()
        if d is None or d.generic.gameVersion <= 0:
            return None
        sc = d.scoring.scoringInfo
        tel = d.telemetry
        self.stamp = (sc.mCurrentET, sc.mTimeOfDay, tel.telemInfo[0].mElapsedTime)
        n = min(max(sc.mNumVehicles, 0), lmu_data.LMUConstants.MAX_MAPPED_VEHICLES)
        player = None
        for v in d.scoring.vehScoringInfo[:n]:
            if v.mIsPlayer:
                player = v
                break
        if player is None or not tel.playerHasVehicle:
            status.game, status.connected = self.game, True
            status.circuit = status.car = status.session = ""
            status.session_best = 0.0
            self.watch.update(None, 0)
            return None
        t = tel.telemInfo[min(tel.playerVehicleIdx, lmu_data.LMUConstants.MAX_MAPPED_VEHICLES - 1)]

        track = text(sc.mTrackName)
        model = text(t.mVehicleModel)
        entry = text(player.mVehicleName)
        car = model or entry
        cls = text(player.mVehicleClass)
        session = LMU_SESSIONS.get(sc.mSession, f"세션{sc.mSession}")
        best = float(player.mBestLapTime)

        status.game, status.connected = self.game, True
        status.circuit, status.car, status.session = track, car, session
        status.cls, status.car_alt = cls, entry if model else ""
        status.session_best = best if best > 0 else 0.0

        key = (track, sc.mSession, entry, model)
        if not self.watch.update(key, best):
            return None
        if player.mControl in (1, 2, 3):  # AI, a teammate or a replay is driving this car
            log.info("best lap %s ignored: not driven by the player (control %s)", fmt_lap(best), player.mControl)
            return None

        fields = {
            f"{G_LIVE}|TC": str(t.mTC),
            f"{G_LIVE}|TC Slip": str(t.mTCSlip),
            f"{G_LIVE}|TC Cut": str(t.mTCCut),
            f"{G_LIVE}|ABS": str(t.mABS),
            f"{G_LIVE}|모터맵": str(t.mMotorMap),
            "브레이크 바이어스(앞%)": num((1.0 - t.mRearBrakeBias) * 100, 1).rstrip("0").rstrip("."),
            "ARB 앞/뒤": f"{t.mFrontAntiSway} / {t.mRearAntiSway}",
            "타이어": pair(text(t.mFrontTireCompoundName), text(t.mRearTireCompoundName)),
            "연료(L)": num(t.mFuel, 1),
        }
        return LapRecord(
            game=self.game, circuit=track, car=car, car_alt=entry if model else "",
            cls=cls, lap=best, session=session, time=now_text(), fields=fields, needs_garage=True,
        )


# ---------------------------------------------------------------- AMS2

PSI_TO_KPA = 6.894757


def kpa(v: float) -> int:
    return round(v * PSI_TO_KPA) if 0 < v < 80 else round(v)


def ratio(v: float) -> str:
    s = f"{v:.2f}".rstrip("0")
    return s + "0" if s.endswith(".") else s


class AMS2Reader:
    game = "AMS2"

    def __init__(self):
        self.shm = SharedMemoryReader(ams2_data.AMS2_SHARED_MEMORY_FILE, ams2_data.AMS2SharedMemory)
        self.watch = BestLapWatcher()
        self.stamp = None
        self.me = None  # (slot, driver name) of the player, see _is_me
        self.my_car = ("", "")  # car, class

    def _is_me(self, d, idx: int) -> bool:
        """Is the car on screen the player's own?

        AMS2 publishes the lap times of whichever car is being watched and doesn't say which
        one is the player's. The first driver seen on track after the main menu is taken to be
        the player, and stays so until the game goes back to the main menu.
        """
        name = text(d.mParticipantInfo[idx].mName)
        if self.me is None:
            if d.mGameState != ams2_data.GAME_INGAME_PLAYING:
                return False
            self.me = (idx, name)
        slot, mine = self.me
        if not (name == mine if name and mine else idx == slot):
            return False
        self.me = (idx, name or mine)  # the slot can change between sessions
        return True

    def _read(self):
        """An odd sequence number means the game is in the middle of writing, so look again."""
        d = self.shm.read()
        for _ in range(3):
            if d is None or not d.mSequenceNumber & 1:
                break
            time.sleep(0.002)
            d = self.shm.read()
        return d

    def poll(self, status: Status) -> LapRecord | None:
        d = self._read()
        if d is None or d.mVersion == 0 or d.mGameState == ams2_data.GAME_EXITED:
            self.me = None
            return None
        if d.mGameState in (ams2_data.GAME_FRONT_END, ams2_data.GAME_FRONT_END_REPLAY):
            self.me = None
        self.stamp = (d.mSequenceNumber, d.mGameState, d.mCurrentTime)
        status.game, status.connected = self.game, True
        in_car = d.mGameState in (
            ams2_data.GAME_INGAME_PLAYING, ams2_data.GAME_INGAME_PAUSED, ams2_data.GAME_INGAME_INMENU_TIME_TICKING,
        )
        idx = d.mViewedParticipantIndex
        if not in_car or not (0 <= idx < ams2_data.STORED_PARTICIPANTS_MAX):
            status.circuit = status.car = status.session = ""
            status.session_best = 0.0
            self.watch.update(None, 0)
            return None

        loc = text(d.mTranslatedTrackLocation) or text(d.mTrackLocation)
        var = text(d.mTranslatedTrackVariation) or text(d.mTrackVariation)
        track = f"{loc} ({var})" if var else loc
        track_en = f"{text(d.mTrackLocation)} ({text(d.mTrackVariation)})" if text(d.mTrackVariation) else text(d.mTrackLocation)
        car = text(d.mCarName)
        cls = text(d.mCarClassName)
        session = ams2_data.SESSION_NAMES.get(d.mSessionState, "")
        best = float(d.mBestLapTime)

        status.circuit, status.circuit_alt = track, track_en if track_en != track else ""
        if not self._is_me(d, idx):
            # keep the watcher as it was, so our own best is still known when we come back
            if self.me is not None:
                status.car, status.cls = self.my_car
                status.session = "관전 중"
            return None
        self.my_car = (car, cls)
        status.car, status.cls, status.session = car, cls, session
        status.session_best = best if best > 0 else 0.0

        key = (track, d.mSessionState, car)
        if not self.watch.update(key, best):
            return None

        p = list(d.mAirPressure)
        compounds = [text(c) for c in d.mTyreCompound]
        front_c = pair(compounds[0], compounds[1])
        rear_c = pair(compounds[2], compounds[3])
        fuel_l = d.mFuelLevel * d.mFuelCapacity if d.mFuelLevel <= 1.0 else d.mFuelLevel
        fields = {
            "브레이크 바이어스(앞%)": str(round(d.mBrakeBias * 100)) if d.mBrakeBias >= 0 else "",
            "ABS": str(d.mAntiLockSetting) if d.mAntiLockSetting >= 0 else "",
            "TC": str(d.mTractionControlSetting) if d.mTractionControlSetting >= 0 else "",
            "ERS 모드": ams2_data.ERS_MODES.get(d.mErsDeploymentMode, ""),
            "컴파운드": pair(front_c, rear_c),
            "공기압 앞(kPa·주행 중)": pair(str(kpa(p[0])), str(kpa(p[1]))) if p[0] > 0 else "",
            "공기압 뒤(kPa·주행 중)": pair(str(kpa(p[2])), str(kpa(p[3]))) if p[2] > 0 else "",
            "윙 앞/뒤(0~1)": f"{ratio(d.mWings[0])} / {ratio(d.mWings[1])}",
            "연료(L)": num(fuel_l, 1),
            "탱크(L)": str(round(d.mFuelCapacity)) if d.mFuelCapacity > 0 else "",
            "기온(℃)": num(d.mAmbientTemperature, 1),
            "노면(℃)": num(d.mTrackTemperature, 1),
            "비": "맑음" if d.mRainDensity <= 0.001 else f"비 {round(d.mRainDensity * 100)}%",
        }
        return LapRecord(
            game=self.game, circuit=track, circuit_alt=track_en if track_en != track else "",
            car=car, cls=cls, lap=best, session=session, time=now_text(), fields=fields,
        )


AMS2_COLUMNS = [
    "브레이크 바이어스(앞%)", "ABS", "TC", "ERS 모드", "컴파운드", "공기압 앞(kPa·주행 중)", "공기압 뒤(kPa·주행 중)",
    "윙 앞/뒤(0~1)", "연료(L)", "탱크(L)", "기온(℃)", "노면(℃)", "비",
]
LMU_COLUMNS = [
    *(f"{G_LIVE}|{h}" for h in ("TC", "TC Slip", "TC Cut", "ABS", "모터맵")),
    "브레이크 바이어스(앞%)", "ARB 앞/뒤", "타이어", "연료(L)", "3rd 스프링 앞/뒤", "그 밖의 세팅",
    *(h for h, _ in LMU_GARAGE_COLUMNS),
]


# what the window shows under the circuit best: (label, column, column of the garage setup used when that one is empty)
SETUP_ITEMS = [
    ("Bias", "브레이크 바이어스(앞%)", "밸런스"),
    ("TC", f"{G_LIVE}|TC", f"{G_ELEC}|TC"),
    ("TC Cut", f"{G_LIVE}|TC Cut", f"{G_ELEC}|TC Cut"),
    ("TC Slip", f"{G_LIVE}|TC Slip", f"{G_ELEC}|TC Slip"),
    ("ABS", f"{G_LIVE}|ABS", f"{G_ELEC}|ABS"),
]


def setup_labels(game: str) -> list[str]:
    """AMS2 has no TC Cut / TC Slip."""
    return ["Bias", "TC", "ABS"] if game == "AMS2" else [label for label, _, _ in SETUP_ITEMS]


def setup_values(fields: dict) -> dict:
    """{label: text} from a record's fields. server/Code.gs setup_ does the same with a row of the sheet."""
    out = {}
    for label, column, garage in SETUP_ITEMS:
        value = str(fields.get(column) or fields.get(column.split("|")[-1]) or "").strip()
        if value and label == "Bias":
            try:
                value = f"{float(value):.1f} : {100 - float(value):.1f}"
            except ValueError:
                pass
        out[label] = value or str(fields.get(garage) or "").strip()
    return out


def known_columns(game: str) -> list[str]:
    """Every sheet column the app fills. The sheet leaves other columns (e.g. your own notes) alone."""
    return AMS2_COLUMNS if game == "AMS2" else LMU_COLUMNS


class GameWatcher:
    """Polls every supported game and returns the active one's status + new laps."""

    LIVE_SECONDS = 5.0

    def __init__(self):
        self.readers = [LMUReader(), AMS2Reader()]
        self.status = Status()
        self._stamps: dict = {}  # game -> (last stamp, when it last changed)

    def _is_live(self, reader) -> bool:
        now = time.monotonic()
        old = self._stamps.get(reader.game)
        if old is None or old[0] != reader.stamp:
            self._stamps[reader.game] = old = (reader.stamp, now)
        return now - old[1] < self.LIVE_SECONDS

    def poll(self) -> list[LapRecord]:
        """Reads every game. If two look open, the one whose data is moving is shown."""
        records, found = [], []
        for r in self.readers:
            st = Status()
            try:
                rec = r.poll(st)
            except Exception:  # noqa: BLE001
                log.exception("%s read failed", r.game)
                continue
            if rec:
                records.append(rec)
            if st.connected:
                found.append(((self._is_live(r), bool(st.circuit), st.game == self.status.game), st))
        self.status = max(found, key=lambda f: f[0])[1] if found else Status()
        return records


def fmt_lap(sec: float | None) -> str:
    if not sec or sec <= 0:
        return "-"
    ms = round(sec * 1000)
    return f"{ms // 60000}:{(ms // 1000) % 60:02d}.{ms % 1000:03d}"


def fmt_delta(sec: float) -> str:
    """Signed gap in seconds: +0.675 / −0.311 (true minus sign)."""
    ms = round(sec * 1000)
    sign = "+" if ms > 0 else "−" if ms < 0 else "±"
    return f"{sign}{abs(ms) // 1000}.{abs(ms) % 1000:03d}"


def grade_for(sec: float | None, ref: float | None) -> str:
    """Grade against a ~100% reference lap: 100% -> D1, 101% -> D2 … (same rule as the sheet)."""
    if not sec or not ref or sec <= 0 or ref <= 0:
        return ""
    import math

    return f"D{max(1, math.floor((sec / ref - 1) * 100 + 1e-9) + 1)}"


if __name__ == "__main__":  # quick console check
    logging.basicConfig(level=logging.INFO)
    w = GameWatcher()
    while True:
        for rec in w.poll():
            rec.complete()
            print(rec.payload())
        print(w.status, end="\r")
        time.sleep(0.5)
