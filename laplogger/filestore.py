"""Keeps the records in an Excel file on this PC, laid out like the Google sheet.

`handle` answers the same requests as server/Code.gs (ping, best, record), so the rest of
the app doesn't care where the records go. The matching rules below follow Code.gs; when one
of them changes, change the other too.
"""

from __future__ import annotations

import copy
import csv
import io
import logging
import os
import re
import ssl
import threading
import time
import unicodedata
import urllib.request
import zipfile
from datetime import datetime, timedelta
from datetime import time as clock

from .config import SERVER_VERSION, ref_path, write_json
from .games import fmt_lap, grade_for, now_text, setup_values
from .sheet_format import (ALIAS_HEAD, ALIAS_TAB, AMS2_GROUPS, AMS2_TAB, BASE, GROUP_COLOURS, HISTORY_FROZEN, HISTORY_GROUP, HISTORY_TABS,
                           HISTORY_WIDTHS, LMU_GROUPS, LMU_TAB, TRACK_HEAD, TRACK_NOTES, TRACK_TAB, TRACKS, WIDTHS)
from .sheets import SheetError, SheetRejected

log = logging.getLogger(__name__)

_LOCK = threading.Lock()  # one reader or writer of the file at a time

NOT_OURS = "랩타임 기록 파일이 아니에요. 다른 파일을 고르거나 새 이름을 적어 주세요"


def handle(path: str, payload: dict) -> dict:
    try:
        action = payload.get("action")
        if action == "ping":
            with _LOCK:
                created = not os.path.exists(path)
                _open(path)
            return {"ok": True, "version": SERVER_VERSION, "name": os.path.basename(path), "url": path, "created": created}
        table = reference() if payload.get("game") == "LMU" else []  # may use the internet, so before the lock
        with _LOCK:
            if action == "best":
                return best_answer(_open(path), payload, table)
            if action == "record":
                return _record(path, payload, table)
        raise SheetRejected("알 수 없는 요청")
    except SheetError:
        raise
    except Exception as e:  # noqa: BLE001 - callers only expect SheetError
        log.exception("record file failed")
        raise SheetError(f"기록 파일을 처리하지 못했어요: {e}") from e


# ---------------------------------------------------------------- opening and saving

def _open(path: str):
    """The workbook at path; a new one is made if there is none."""
    import openpyxl
    from openpyxl.utils.exceptions import InvalidFileException

    if not os.path.isdir(os.path.dirname(path)):
        raise SheetError(f"기록 파일을 둘 폴더가 없어요: {os.path.dirname(path)}")
    if not os.path.exists(path):
        wb = _new_book()
        _save(wb, path)
        return wb
    try:
        wb = openpyxl.load_workbook(path)
    except PermissionError as e:
        raise SheetError("기록 파일을 열 권한이 없거나 다른 프로그램이 쓰고 있어요") from e
    except (zipfile.BadZipFile, InvalidFileException, KeyError, ValueError) as e:
        raise SheetError(f"기록 파일이 손상됐거나 엑셀 파일이 아니에요: {os.path.basename(path)}") from e
    if LMU_TAB not in wb.sheetnames and AMS2_TAB not in wb.sheetnames:
        raise SheetRejected(NOT_OURS)
    return wb


def _save(wb, path: str):
    """Write next to the file and swap it in, so a crash can't damage the records."""
    tmp = f"{path}.tmp"
    try:
        wb.save(tmp)
        os.replace(tmp, path)
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        if isinstance(e, PermissionError):
            raise SheetError("기록 파일이 엑셀에서 열려 있어요. 엑셀을 닫으면 5분 안에 자동으로 저장해요") from e
        raise SheetError(f"기록 파일을 저장하지 못했어요: {e}") from e


# ---------------------------------------------------------------- styles and new tabs

def _style(**kw):
    from openpyxl.styles import Alignment, Font, PatternFill

    out = {"alignment": Alignment(horizontal=kw.get("h", "center"), vertical="center", wrap_text=kw.get("wrap", False)),
           "font": Font(name="맑은 고딕", bold=kw.get("bold", False), size=kw.get("size", 9), color=kw.get("color", "000000"))}
    if kw.get("fill"):
        out["fill"] = PatternFill("solid", fgColor=kw["fill"])
    return out


def _apply(cell, style: dict):
    for k, v in style.items():
        setattr(cell, k, v)


def _put(cell, text):
    """Write a value as it is shown. Plain numbers become real numbers with the same digits."""
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE, MergedCell

    if isinstance(cell, MergedCell):
        return
    s = ILLEGAL_CHARACTERS_RE.sub("", str("" if text is None else text))
    if re.fullmatch(r"-?(0|[1-9]\d{0,9})(\.\d{1,6})?", s):
        digits = len(s.partition(".")[2])
        cell.value = float(s) if digits else int(s)
        cell.number_format = "0." + "0" * digits if digits else "0"
        return
    cell.value = s or None
    cell.number_format = "@"
    if s.startswith("="):
        cell.data_type = "s"  # text, not a formula


def _width(ws, col: int, px: int):
    from openpyxl.utils import get_column_letter

    ws.column_dimensions[get_column_letter(col)].width = round((px - 5) / 7, 1)


def _new_book():
    import openpyxl

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    notes = [[t, t, TRACK_NOTES[i] if i < len(TRACK_NOTES) else ""] for i, t in enumerate(TRACKS)]
    for name, rows, widths in ((ALIAS_TAB, [ALIAS_HEAD], (130, 130, 300, 300)), (TRACK_TAB, [TRACK_HEAD, *notes], (230, 330, 560))):
        ws = wb.create_sheet(name)
        head = _style(bold=True, size=10, color="FFFFFF", fill="1C2B45", h="left")
        for r, row in enumerate(rows, 1):
            for c, v in enumerate(row, 1):
                ws.cell(r, c).value = v or None
                if r == 1:
                    _apply(ws.cell(r, c), head)
        for c, px in enumerate(widths, 1):
            _width(ws, c, px)
        ws.freeze_panes = "A2"
    _record_tab(wb, LMU_TAB, LMU_GROUPS)
    _record_tab(wb, AMS2_TAB, AMS2_GROUPS)
    _select(wb, LMU_TAB)
    return wb


def _record_tab(wb, name: str, groups, widths=WIDTHS, frozen: int = len(BASE)):
    ws = wb.create_sheet(name)
    c = 1
    for group, colour, heads in groups:
        style = _style(bold=True, size=10, color="FFFFFF", fill=colour, wrap=True)
        for i, h in enumerate(heads):
            ws.cell(2, c + i).value = h
            for r in (1, 2):
                _apply(ws.cell(r, c + i), style)
            _width(ws, c + i, widths[c + i - 1] if c + i <= len(widths) else 100)
        ws.cell(1, c).value = group
        if len(heads) > 1:
            ws.merge_cells(start_row=1, start_column=c, end_row=1, end_column=c + len(heads) - 1)
        c += len(heads)
    ws.row_dimensions[1].height, ws.row_dimensions[2].height = 20, 30
    ws.freeze_panes = ws.cell(3, frozen + 1)
    return ws


def _select(wb, title: str):
    """Show this tab when the file is opened; no other tab stays selected with it."""
    wb.active = wb.sheetnames.index(title)
    for ws in wb.worksheets:
        ws.sheet_view.tabSelected = ws.title == title


# ---------------------------------------------------------------- names (see Code.gs)

def norm(s) -> str:
    s = "".join(c for c in unicodedata.normalize("NFD", str("" if s is None else s)) if not "\u0300" <= c <= "\u036f")
    return re.sub(r"[^0-9a-z\u3131-\u318e\uac00-\ud7a3]", "", unicodedata.normalize("NFC", s).lower())


LAYOUT_WORDS = [
    "classic", "short", "national", "outer", "paddock", "endurance", "school", "straight", "mulsanne", "curvagrande",
    "historic", "oval", "kart", "club", "indy", "north", "south", "east", "west", "sprint", "junior", "reverse", "chicane",
    "클래식", "쇼트", "숏", "내셔널", "아우터", "패독", "스쿨", "히스토릭", "오벌", "카트", "클럽", "인디",
    "노스", "사우스", "이스트", "웨스트", "스프린트", "주니어",
]


def _digits(s: str) -> str:
    return re.sub(r"[^0-9]", "", s)


def _different(a: str, b: str, kind: str) -> bool:
    if kind == "서킷":
        return _digits(a) != _digits(b) or any((w in a) != (w in b) for w in LAYOUT_WORDS)
    return any((w in a) != (w in b) for w in ("gt4", "gte"))


def _similarity(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if len(a) < 2 or len(b) < 2:
        return 0.0
    left = [a[i:i + 2] for i in range(len(a) - 1)]
    right = [b[i:i + 2] for i in range(len(b) - 1)]
    both = sum(min(left.count(g), right.count(g)) for g in set(left))
    return 2 * both / (len(left) + len(right))


def match_name(incoming, candidates, alias: dict, kind: str, game: str):
    names = [norm(x) for x in incoming if norm(x)]
    for n in names:
        if n in alias:
            return alias[n]
    uniq = {norm(c): c for c in candidates if norm(c)}
    for n in names:
        if n in uniq:
            return uniq[n]
    if game == "AMS2":
        return None
    for n in names:
        hits = [k for k in uniq if min(len(k), len(n)) >= 4 and (n.startswith(k) or k.startswith(n)) and not _different(n, k, kind)]
        if len(hits) == 1:
            return uniq[hits[0]]
    for n in names:
        scored = [(_similarity(n, k), k) for k in uniq if _digits(n) == _digits(k) and not _different(n, k, kind)]
        if scored:
            score, k = max(scored, key=lambda x: x[0])
            if score >= 0.9:
                return uniq[k]
    return None


REF_TRACK_WORDS = {
    "circuitdelasarthe": ["sarthe", "lemans"], "cota": ["cota", "americas"], "imola": ["imola", "enzoedino"],
    "interlagos": ["interlagos", "carlospace", "saopaulo"], "portimao": ["portimao", "algarve"], "qatar": ["qatar", "lusail"],
    "spa": ["spa", "francorchamps"], "paulricard": ["paulricard", "castellet"], "barcelona": ["barcelona", "catalunya"],
    "watkinsglen": ["watkinsglen", "watkins"], "lagunaseca": ["lagunaseca", "laguna"], "roadatlanta": ["roadatlanta", "atlanta"],
    "indianapolis": ["indianapolis", "indy"],
}
REF_LAYOUT_WORDS = {"straight": ["straight", "mulsanne", "nochicane"], "curvagrande": ["curvagrande"]}
REF_DEFAULT_LAYOUTS = ["", "wec", "gp", "chicane"]


def _layout(track: str) -> str:
    m = re.search(r"\((.*)\)$", track)
    return norm(m.group(1)) if m else ""


def guess_track(names, tracks):
    """Circuit name in the game -> name in the reference sheet ('Fuji Speedway' -> 'Fuji (chicane)')."""
    groups: dict = {}
    for t in tracks:
        groups.setdefault(norm(re.sub(r"\s*\(.*\)$", "", t)), {})[_layout(t)] = t
    for n in filter(None, map(norm, names)):
        pick, size, tie = None, 0, False
        for base in groups:
            for w in REF_TRACK_WORDS.get(base, [base]):
                if w not in n:
                    continue
                if len(w) > size:
                    pick, size, tie = base, len(w), False
                elif len(w) == size and base != pick:
                    tie = True
        if not pick or tie:
            continue
        layouts = groups[pick]
        named = [x for x in layouts if x and any(w in n for w in REF_LAYOUT_WORDS.get(x, [x]))]
        if named:
            return layouts[max(named, key=len)]
        for d in REF_DEFAULT_LAYOUTS:
            if d in layouts:
                return layouts[d]
    return None


def listed_track(names, rows):
    """Name in the track list for a circuit that has no record yet. rows: [(reference name, name to use)]"""
    refs = [r[0] for r in rows]
    for name in names:
        n = norm(name)
        if not n:
            continue
        for ref, use in rows:
            if n in (norm(ref), norm(use)):
                return use
        t = guess_track([name], refs)
        if not t:
            continue
        layout = _layout(t)
        named = layout and any(w in n for w in REF_LAYOUT_WORDS.get(layout, [layout]))
        rest = n.replace("international", "")  # 'national' is a layout, 'international' is not
        if not named and (_digits(n) or any(w in rest for w in LAYOUT_WORDS)):
            continue  # a layout the list doesn't have must not be mixed into the default one
        return rows[refs.index(t)][1]
    return None


# ---------------------------------------------------------------- lap times

def to_sec(v):
    if v is None or v == "" or isinstance(v, bool):
        return None
    if isinstance(v, timedelta):
        return v.total_seconds()
    if isinstance(v, (datetime, clock)):  # typed into Excel as a time
        return v.hour * 3600 + v.minute * 60 + v.second + v.microsecond / 1e6
    if isinstance(v, (int, float)):
        return v * 86400 if v < 1 else float(v)
    t = str(v).strip().replace(",", ".")
    t = re.sub(r"^(\d+)\s*['′’]\s*(\d+)\s*[\"″”.]?\s*(\d*)[\"″”]?$", r"\1:\2.\3", t)
    t = re.sub(r"\.$", "", re.sub(r"^(\d+)\.(\d{2})\.(\d+)$", r"\1:\2.\3", t))
    m = re.fullmatch(r"(?:(\d+):)?(\d+(?:\.\d+)?)", t)
    if not m:
        return None
    return int(m.group(1) or 0) * 60 + float(m.group(2))


# ---------------------------------------------------------------- grades (public reference sheet)

REF_CSV_URL = (
    "https://docs.google.com/spreadsheets/d/e/2PACX-1vTN03UvJDm99byA6vQPZHKOCYVvfxLu1zkJAzdaKyROykzEKY2-Xl1rl1q5znZEf36m88dxMKsY2eaO"
    "/pub?gid=1766901750&single=true&output=csv"
)
REF_SECONDS = 600
REF_RETRY = 60
_ref_lock = threading.Lock()
_ref: dict = {"table": None, "next": 0.0}


def ref_class(s) -> str:
    u = re.sub(r"[^0-9A-Z]", "", str(s or "").upper())
    if "HYPER" in u or u in ("LMH", "LMDH", "HY"):
        return "LMH"
    for word, cls in (("ELMS", "LMP2ELMS"), ("LMP2", "LMP2WEC"), ("LMP3", "LMP3"), ("NASCAR", "NASCAR"), ("GTE", "GTE"), ("GT3", "LMGT3")):
        if word in u:
            return cls
    return u


def parse_reference(rows) -> list:
    """[[track, class, ~100% lap]] from the reference sheet's CSV rows."""
    out = []
    t_col = p_col = -1
    title = ""
    for i, raw in enumerate(rows):
        r = [c.strip() for c in raw]
        if "Track" in r and "~100%" in r:
            t_col, p_col, title = r.index("Track"), r.index("~100%"), ""
            for above in reversed(rows[max(0, i - 4):i]):
                title = next((re.sub(r"\s+", "", c) for c in map(str.strip, above)
                              if re.fullmatch(r"[A-Z0-9](?: [A-Z0-9])+(?:\s+[A-Z0-9](?: [A-Z0-9])*)*", c)), "")
                if title:
                    break
            continue
        if t_col < 0 or len(r) <= max(t_col, p_col) or not r[t_col]:
            continue
        lap = to_sec(r[p_col])
        if not lap:
            continue
        track = r[t_col]
        key = r[t_col - 1] if t_col > 0 else ""
        cls = key[len(track):] if key.startswith(track) and len(key) > len(track) else title
        out.append([track, ref_class(cls), lap])
    return out


def reference() -> list:
    """The reference laps, read again every 10 minutes. The last good copy is kept on disk for offline use."""
    import json

    with _ref_lock:
        if time.monotonic() < _ref["next"] and _ref["table"] is not None:
            return _ref["table"]
        try:
            with urllib.request.urlopen(REF_CSV_URL, timeout=10, context=ssl.create_default_context()) as res:
                table = parse_reference(list(csv.reader(io.StringIO(res.read().decode("utf-8")))))
            if not table:
                raise ValueError("no laps found")
            _ref.update(table=table, next=time.monotonic() + REF_SECONDS)
            write_json(ref_path(), table)
        except Exception as e:  # noqa: BLE001 - a lap is saved without its grade
            log.warning("reference sheet: %s", e)
            if _ref["table"] is None:
                try:
                    with open(ref_path(), encoding="utf-8") as f:
                        _ref["table"] = [[str(t), str(c), float(s)] for t, c, s in json.load(f)]
                except (OSError, ValueError, TypeError):
                    _ref["table"] = []
            _ref["next"] = time.monotonic() + REF_RETRY
        return _ref["table"]


REF_ALIAS_KIND = "기준 서킷"


def _ref_lap(wb, names, classes, table, note: bool = False):
    """~100% lap of this circuit + class. note: ask in the alias tab when the circuit is unknown."""
    classes = [c for c in map(ref_class, classes) if c]
    if not table or not classes:
        return None
    tracks = [r[0] for r in table]
    names = [n for n in names if n]
    track = match_name(names, tracks, _aliases(wb, "LMU", REF_ALIAS_KIND), "서킷", "LMU") or guess_track(names, tracks)
    if not track:
        if note and names and ALIAS_TAB in wb.sheetnames:
            ws = wb[ALIAS_TAB]
            asked = any(_text(r[0]) == "LMU" and _text(r[1]) == REF_ALIAS_KIND and norm(r[2]) == norm(names[0])
                        for r in ws.iter_rows(min_row=2, max_col=3, values_only=True))
            if not asked:
                ws.append(["LMU", REF_ALIAS_KIND, names[0]])
        return None
    for c in classes:
        for t, cls, lap in table:
            if t == track and cls == c:
                return lap
    return None


# ---------------------------------------------------------------- reading the tables

def _text(v) -> str:
    return "" if v is None else str(v).strip()


def _aliases(wb, game: str, kind: str) -> dict:
    if ALIAS_TAB not in wb.sheetnames:
        return {}
    return {norm(r[2]): _text(r[3]) for r in wb[ALIAS_TAB].iter_rows(min_row=2, max_col=4, values_only=True)
            if _text(r[0]) in (game, "", "전체") and _text(r[1]) == kind and _text(r[2]) and _text(r[3])}


def _tracks(wb) -> list:
    if TRACK_TAB not in wb.sheetnames:
        return []
    return [(_text(r[0]), _text(r[1])) for r in wb[TRACK_TAB].iter_rows(min_row=2, max_col=2, values_only=True) if _text(r[0]) and _text(r[1])]


class Table:
    """A record tab: group names in row 1, headers in row 2, one circuit + car a row from row 3."""

    def __init__(self, wb, game: str):
        name = AMS2_TAB if game == "AMS2" else LMU_TAB
        if name not in wb.sheetnames:
            raise SheetRejected(f"기록 파일에 '{name}' 탭이 없어요")
        self.ws = wb[name]
        self.heads, self.groups = [], []
        group = ""
        for c in range(1, self.ws.max_column + 1):
            group = _text(self.ws.cell(1, c).value) or group
            self.groups.append(group)
            self.heads.append(_text(self.ws.cell(2, c).value))
        for h in ("서킷", "차량", "베스트랩"):
            if h not in self.heads:
                raise SheetRejected(f"'{name}' 탭의 둘째 줄에 '{h}' 칸이 없어요")
        self.rows = self._rows()

    def col(self, name: str, nth: int = 1) -> int:
        """Column number, or 0 when there is none."""
        found = [i for i, h in enumerate(self.heads, 1) if h == name]
        return found[nth - 1] if len(found) >= nth else 0

    def _rows(self) -> list[dict]:
        out = []
        circuit = cls = ""
        c_circuit, c_cls, c_car = self.col("서킷"), self.col("클래스"), self.col("차량")
        for r in range(3, self.ws.max_row + 1):
            own = _text(self.ws.cell(r, c_circuit).value)
            car = _text(self.ws.cell(r, c_car).value)
            circuit = own or circuit
            cls = (_text(self.ws.cell(r, c_cls).value) if c_cls else "") or cls
            if own or car:
                out.append({"row": r, "circuit": circuit, "cls": cls, "car": car})
        return out

    def find(self, circuit, car):
        return next((r for r in self.rows if norm(r["circuit"]) == norm(circuit) and norm(r["car"]) == norm(car)), None)

    def shown(self, row, name: str) -> str:
        c = self.col(name)
        return _text(self.ws.cell(row["row"], c).value) if row and c else ""

    def setup(self, row) -> dict:
        """The main setup values of a record, as the window shows them."""
        fields = {}
        for c, (group, h) in enumerate(zip(self.groups, self.heads), 1):
            if h:
                fields[f"{group}|{h}"] = value = _text(self.ws.cell(row["row"], c).value)
                fields.setdefault(h, value)
        return setup_values(fields)

    def lap(self, row):
        return to_sec(self.ws.cell(row["row"], self.col("베스트랩")).value) if row else None

    def insert_after(self, row: int):
        """openpyxl moves the cells but not the merged areas, so those are moved here."""
        merged = [m for m in self.ws.merged_cells.ranges if m.max_row > row]
        areas = [(m.min_row, m.min_col, m.max_row, m.max_col) for m in merged]
        for m in merged:
            self.ws.unmerge_cells(str(m))
        self.ws.insert_rows(row + 1)
        for r1, c1, r2, c2 in areas:
            self.ws.merge_cells(start_row=r1 + (r1 > row), start_column=c1, end_row=r2 + 1, end_column=c2)

    def style_row(self, row: int):
        for c, h in enumerate(self.heads, 1):
            _apply(self.ws.cell(row, c), _style(bold=h in ("서킷", "베스트랩"), h="left" if h in ("서킷", "차량") else "center", wrap=h == "서킷"))

    def borders(self):
        """A thick line under each circuit, thin ones between its cars."""
        from openpyxl.styles import Border, Side

        thin, thick = Border(bottom=Side("thin", color="D9D9D9")), Border(bottom=Side("medium", color="404040"))
        rows = self._rows()
        for i, r in enumerate(rows):
            last = i + 1 == len(rows) or norm(rows[i + 1]["circuit"]) != norm(r["circuit"])
            for c in range(1, len(self.heads) + 1):
                self.ws.cell(r["row"], c).border = thick if last else thin


def _resolve(wb, t: Table, p: dict) -> tuple:
    game = "AMS2" if p.get("game") == "AMS2" else "LMU"
    circuits, cars = [p.get("circuit"), p.get("circuitAlt")], [p.get("car"), p.get("carAlt")]
    circuit = match_name(circuits, [r["circuit"] for r in t.rows], _aliases(wb, game, "서킷"), "서킷", game)
    if not circuit and game == "LMU":
        circuit = listed_track(circuits, _tracks(wb))
    circuit = circuit or _text(p.get("circuit"))
    alias = _aliases(wb, game, "차량")
    here = [r["car"] for r in t.rows if norm(r["circuit"]) == norm(circuit)]
    car = (match_name(cars, here, alias, "차량", game) or match_name(cars, [r["car"] for r in t.rows], alias, "차량", game)
           or _text(p.get("car")))
    return game, circuit, car


# ---------------------------------------------------------------- requests

def best_answer(wb, p: dict, table: list) -> dict:
    t = Table(wb, p.get("game"))
    game, circuit, car = _resolve(wb, t, p)
    r = t.find(circuit, car)
    ref = _ref_lap(wb, [p.get("circuit"), p.get("circuitAlt"), circuit], [p.get("cls"), r and r["cls"]], table) if game == "LMU" else None
    return {"ok": True, "circuit": circuit, "car": car, "cls": r["cls"] if r else "", "best": t.lap(r), "ref": ref,
            "grade": t.shown(r, "등급"), "time": t.shown(r, "기록일시"), "setup": t.setup(r) if r else None}


class NewRecord:
    """What to do with a lap. `answer` is final when `save` is False; otherwise `values` go into the row.

    Shared with gsheets.py: wb needs only what Table and the lookups above read.
    """

    def __init__(self, wb, p: dict, table: list, place: str):
        self.sec = sec = float(p.get("lap") or 0)
        if sec <= 0:
            raise SheetRejected("랩타임이 없습니다")
        self.table = t = Table(wb, p.get("game"))
        self.game, self.circuit, self.car = game, circuit, car = _resolve(wb, t, p)
        self.row = r = t.find(circuit, car)
        self.save = False
        prev = t.lap(r)
        self.answer = {"ok": True, "updated": False, "prev": prev, "circuit": circuit, "car": car}
        shown = t.shown(r, "베스트랩")
        if r and not prev and re.search(r"\d", shown):  # never write over a record we can't read
            self.answer.update(held=True, note=f'{place}의 베스트랩 "{shown}"을 읽을 수 없어요. 1:38.500 처럼 고쳐 주세요')
            return
        if prev and prev <= sec + 0.0005:
            self.answer.update(grade=t.shown(r, "등급"), time=t.shown(r, "기록일시"), setup=t.setup(r))
            return
        self.save = True
        self.cls = (r["cls"] if r else "") or _text(p.get("cls"))
        self.new_car = not r and all(norm(x["car"]) != norm(car) for x in t.rows)
        self.same = [x for x in t.rows if norm(x["circuit"]) == norm(circuit)]  # rows of this circuit
        grade = ""
        if game == "LMU":
            grade = grade_for(sec, _ref_lap(wb, [p.get("circuit"), p.get("circuitAlt"), circuit], [p.get("cls"), self.cls], table, note=True))
        when = p.get("time") or now_text()
        self.answer.update(updated=True, lap=sec, newCar=self.new_car and game == "LMU", grade=grade, time=when)
        own = {"베스트랩": fmt_lap(sec), "등급": grade, "기록일시": when, "세션": p.get("session")}
        self.values = {}  # column -> text
        fields, known = p.get("fields") or {}, p.get("known")
        for c, (group, h) in enumerate(zip(t.groups, t.heads), 1):
            if not h or h in ("서킷", "클래스", "차량"):
                continue
            key = f"{group}|{h}"
            if h in own:
                v = own[h]
            else:
                v = fields.get(key, fields.get(h, ""))
                if v in ("", None) and isinstance(known, list) and key not in known and h not in known:
                    continue  # a column of the user's own
            self.values[c] = v
        self.history = History(wb, t, self, p, r, prev)
        if r:
            return
        c_cls = t.col("클래스")
        if not self.same:
            self.values[t.col("서킷")] = circuit
        if c_cls and (not self.same or norm(self.same[-1]["cls"]) != norm(self.cls)):
            self.values[c_cls] = self.cls
        self.values[t.col("차량")] = car


class History:
    """The rows this record adds to the history tab: itself, and the record it replaces when that one isn't there yet."""

    def __init__(self, wb, t: Table, new: NewRecord, p: dict, old, prev):
        self.title = HISTORY_TABS[new.game]
        self.ws = wb[self.title] if self.title in wb.sheetnames else None
        known = p.get("known")
        mine = [(c, g, h) for c, (g, h) in enumerate(zip(t.groups, t.heads), 1)
                if h and h not in BASE and (not isinstance(known, list) or f"{g}|{h}" in known or h in known)]
        self.groups = [HISTORY_GROUP]  # the layout of a new tab
        for _, g, h in mine:
            if g != self.groups[-1][0] or len(self.groups) == 1:
                self.groups.append((g, GROUP_COLOURS.get(g, "525252"), []))
            self.groups[-1][2].append(h)

        def line(lap, circuit, cls, car, base, setup) -> dict:
            own = dict(zip(HISTORY_GROUP[2], (base("기록일시"), circuit, cls, car, fmt_lap(lap), "", base("등급"), base("세션"))))
            return {**own, **{f"{g}|{h}": setup(c) for c, g, h in mine}}

        self.lines = []
        if prev:
            self.lines.append((prev, line(prev, old["circuit"], old["cls"], old["car"], lambda h: t.shown(old, h),
                                          lambda c: _shown(t.ws.cell(old["row"], c)))))
        now = line(new.sec, new.circuit, new.cls, new.car, lambda h: new.values.get(t.col(h), ""), lambda c: new.values.get(c, ""))
        now["단축(초)"] = f"{prev - new.sec:.3f}" if prev else ""
        self.lines.append((new.sec, now))
        self.row, self.rows = 3, []  # where they go, and their texts by column
        self._place(new)

    def _place(self, new: NewRecord):
        if self.ws is None:
            keys = [h if g == HISTORY_GROUP[0] else f"{g}|{h}" for g, _, hs in self.groups for h in hs]
            have = []
        else:
            keys, group = [], ""
            for c in range(1, self.ws.max_column + 1):
                group = _text(self.ws.cell(1, c).value) or group
                h = _text(self.ws.cell(2, c).value)
                keys.append(h if h in HISTORY_GROUP[2] and h not in keys else f"{group}|{h}" if h else "")
            if not all(h in keys for h in ("서킷", "차량", "랩타임")):
                log.warning("history tab '%s' has no circuit, car or lap column; left alone", self.title)
                return
            at = [keys.index(h) + 1 for h in ("서킷", "차량", "랩타임")]
            have = []
            for r in range(3, self.ws.max_row + 1):
                if any(_text(self.ws.cell(r, c).value) for c in range(1, len(keys) + 1)):
                    self.row = r + 1
                circuit, car, lap = (self.ws.cell(r, c).value for c in at)
                if norm(circuit) == norm(new.circuit) and norm(car) == norm(new.car):
                    have.append(to_sec(lap))
        self.rows = [[line.get(k, "") for k in keys] for lap, line in self.lines
                     if not any(x and abs(x - lap) < 0.0006 for x in have)]


def _shown(cell) -> str:
    """A value as it is shown; numbers in an Excel file keep their digits."""
    digits = re.fullmatch(r"0\.(0+)", getattr(cell, "number_format", "") or "")
    if digits and isinstance(cell.value, (int, float)):
        return f"{cell.value:.{len(digits.group(1))}f}"
    return _text(cell.value)


def _add_history(wb, history: History):
    from openpyxl.utils import get_column_letter

    if not history.rows:
        return
    ws = history.ws
    if ws is None:
        ws = _record_tab(wb, history.title, history.groups, HISTORY_WIDTHS, HISTORY_FROZEN)
        ws.auto_filter.ref = "A2:A2"  # its real size is set below
    for r, line in enumerate(history.rows, history.row):
        for c, v in enumerate(line, 1):
            _apply(ws.cell(r, c), _style(bold=_text(ws.cell(2, c).value) == "랩타임", h="left" if _text(ws.cell(2, c).value) in ("서킷", "차량") else "center"))
            _put(ws.cell(r, c), v)
    if ws.auto_filter.ref:  # the user may have taken it away
        ws.auto_filter.ref = f"A2:{get_column_letter(len(history.rows[0]))}{history.row + len(history.rows) - 1}"


def _record(path: str, p: dict, table: list) -> dict:
    wb = _open(path)
    new = NewRecord(wb, p, table, "파일")
    if not new.save:
        return new.answer
    _add_history(wb, new.history)
    t = new.table
    if new.row:
        row = new.row["row"]
    else:
        if new.same:
            row = new.same[-1]["row"] + 1
            t.insert_after(row - 1)
        else:
            row = max([x["row"] for x in t.rows], default=2) + 1
        t.style_row(row)
    for c, v in new.values.items():
        _put(t.ws.cell(row, c), v)
    t.borders()
    if new.game == "LMU":
        _car_tabs(wb, Table(wb, "LMU"))
    _save(wb, path)
    return new.answer


# ---------------------------------------------------------------- one tab a car (server/차량탭.gs)

CAR_TITLE = "LMU 서킷별 베스트랩 · 세팅 기록"


def _is_car_tab(ws) -> bool:
    return ws.cell(1, 3).value == CAR_TITLE and ws.cell(2, 1).value == "서킷"


def _car_columns(t: Table) -> list:
    """[(header, column, column to use when that one is empty)] - the main values first, then the rest."""
    c = t.col
    first = [("베스트랩", c("베스트랩"), 0), ("등급", c("등급"), 0), ("Bias (앞:뒤)", c("브레이크 바이어스(앞%)"), c("밸런스")),
             ("TC", c("TC"), c("TC", 2)), ("TC Cut", c("TC Cut"), c("TC Cut", 2)), ("TC Slip", c("TC Slip"), c("TC Slip", 2)),
             ("ABS", c("ABS"), c("ABS", 2)), ("연료비율", c("연료"), 0)]
    rest = [("기록일시", c("기록일시"), 0), ("세션", c("세션"), 0)]
    used = {x for _, a, b in first + rest for x in (a, b)} | {c("서킷"), c("클래스"), c("차량"), c("그 밖의 세팅")}
    for i, h in enumerate(t.heads, 1):
        if h and i not in used:
            rest.append(("모터맵(차고)" if h == "모터맵" and i == c("모터맵", 2) else h, i, 0))
    return first, rest


def _tab_name(car: str, taken: set) -> str:
    base = re.sub(r"[\[\]:*?/\\]", " ", car).strip().strip("'")[:31] or "차량"
    name, n = base, 2
    while name.lower() in taken:
        name = f"{base[:31 - len(f' ({n})')]} ({n})"
        n += 1
    taken.add(name.lower())
    return name


def _car_tabs(wb, t: Table):
    """Makes every car's tab again from the LMU tab. Tabs the user added are left alone."""
    from openpyxl.styles import PatternFill

    active = wb.active.title if wb.active is not None else ""
    for ws in [w for w in wb.worksheets if _is_car_tab(w)]:
        wb.remove(ws)
    order = [use for _, use in _tracks(wb)]
    place = {norm(x): i for i, x in reversed(list(enumerate(order)))}
    by_car: dict = {}
    for r in t.rows:
        if r["car"]:
            by_car.setdefault(r["car"], []).append(r)
    cars = sorted(by_car, key=lambda x: -len(by_car[x]))
    taken = {s.lower() for s in wb.sheetnames}
    first, rest = _car_columns(t)
    cols = [("서킷", None, 0), *first, ("클래스", None, 0), *rest]
    n_key = 1 + len(first)
    title = _style(bold=True, size=14, color="FFFFFF", fill="1C2B45")
    sub = _style(bold=True, size=12, color="FFFFFF", fill="1C2B45")
    head_key = _style(bold=True, size=10, color="FFFFFF", fill="2F6DB5", wrap=True)
    head_rest = _style(bold=True, size=10, color="FFFFFF", fill="6B7A8F", wrap=True)
    cell_style, bold_style = _style(size=10), _style(size=10, bold=True)
    name_style, lap_style = _style(size=10, bold=True, h="left"), _style(size=10, bold=True, color="1C2B45")
    band = PatternFill("solid", fgColor="E3EEFA")

    for pos, car in enumerate(cars):
        ws = wb.create_sheet(_tab_name(car, taken), pos)
        for c, (h, _, _) in enumerate(cols, 1):
            _apply(ws.cell(1, c), title if c < 3 else sub)
            ws.cell(2, c).value = h
            _apply(ws.cell(2, c), head_key if c <= n_key else head_rest)
            _width(ws, c, 100)
        ws.cell(1, 1).value, ws.cell(1, 3).value = car, CAR_TITLE
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=2)
        ws.merge_cells(start_row=1, start_column=3, end_row=1, end_column=n_key)
        for c, px in enumerate((240, 95, 55, 110, 70, 70, 70, 70, 70), 1):
            _width(ws, c, px)
        _width(ws, n_key + 2, 140)
        ws.row_dimensions[1].height, ws.row_dimensions[2].height = 30, 28
        ws.freeze_panes = ws.cell(3, n_key + 1)
        ws.sheet_properties.tabColor = "2F6DB5"

        done = {norm(r["circuit"]) for r in by_car[car]}
        lines = [(r["circuit"], r) for r in by_car[car]] + [(x, None) for x in order if norm(x) not in done]
        lines.sort(key=lambda x: place.get(norm(x[0]), 999))
        for i, (circuit, r) in enumerate(lines, 3):
            for c, (h, a, b) in enumerate(cols, 1):
                cell = ws.cell(i, c)
                _apply(cell, name_style if c == 1 else lap_style if h == "베스트랩" else bold_style if h == "등급" else cell_style)
                if i % 2 == 0:
                    cell.fill = band
                if c == 1:
                    cell.value = circuit
                elif r is None:
                    continue
                elif h == "클래스":
                    cell.value = r["cls"]
                elif h == "베스트랩":
                    sec = t.lap(r)
                    cell.value = sec / 86400 if sec else t.shown(r, h)
                    cell.number_format = "[m]:ss.000"
                else:
                    src = t.ws.cell(r["row"], a) if a else None
                    bias = h.startswith("Bias")
                    if (src is None or _text(src.value) == "") and b:
                        src, bias = t.ws.cell(r["row"], b), False
                    if src is None:
                        continue
                    if bias and isinstance(src.value, (int, float)):
                        cell.value = f"{src.value:.1f} : {100 - src.value:.1f}"
                    else:
                        cell.value, cell.number_format = src.value, copy.copy(src.number_format)
                        if src.data_type == "s" and _text(src.value).startswith("="):
                            cell.data_type = "s"
    # the first car on top the first time; later whatever the user was looking at
    _select(wb, active if active in wb.sheetnames and active != LMU_TAB else wb.sheetnames[0])
