"""Keeps the records in a Google sheet the app made in the user's own Drive, through Google's Sheets API.

`handle` answers the same requests as server/Code.gs and filestore.py (ping, best, record). The
matching rules are the ones in filestore.py. Every change is a single spreadsheets.batchUpdate,
which Google applies completely or not at all, so a cut connection can't leave half a row or tab.
"""

from __future__ import annotations

import json
import logging
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request

from . import google_auth as auth
from .config import SERVER_VERSION
from .filestore import CAR_TITLE, NewRecord, Table, best_answer, reference
from .sheet_format import (ALIAS_HEAD, ALIAS_TAB, AMS2_GROUPS, AMS2_TAB, BASE, HISTORY_FROZEN, HISTORY_TABS, HISTORY_WIDTHS, LMU_GROUPS,
                           LMU_TAB, TRACK_HEAD, TRACK_NOTES, TRACK_TAB, TRACKS, WIDTHS)
from .sheets import SheetError, SheetRejected

log = logging.getLogger(__name__)

SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
DRIVE = "https://www.googleapis.com/drive/v3"
NAME = "랩타임 기록 (LapLogger)"
MARK = ("laplogger", "records")  # private to this app; how its sheet is found again on another PC
ROWS = 1000

_LOCK = threading.Lock()  # one writer at a time

GONE = "구글시트를 찾을 수 없어요. 지웠거나 다른 계정의 시트예요. 설정에서 [다시 연결]을 눌러 주세요"
TRASHED = "구글시트가 휴지통에 있어요. 구글 드라이브에서 복원하거나, 설정에서 [다시 연결]을 눌러 새 시트를 만드세요"


def handle(sheet: str, payload: dict, timeout: float = 30.0) -> dict:
    google = Google(lambda renew: auth.access_token(sheet, renew), timeout)
    try:
        action = payload.get("action")
        if action == "ping":
            return _ping(google, sheet)
        table = reference() if payload.get("game") == "LMU" else []  # may take a while, so before reading the sheet
        if action == "best":
            return best_answer(_read(google, sheet, payload.get("game")), payload, table)
        if action == "record":
            with _LOCK:
                return _record(google, sheet, payload, table)
        raise SheetRejected("알 수 없는 요청")
    except SheetError:
        raise
    except Exception as e:  # noqa: BLE001 - callers only expect SheetError
        log.exception("google sheet failed")
        raise SheetError(f"구글시트를 처리하지 못했어요: {type(e).__name__}") from e


def page_url(sheet: str) -> str:
    """The sheet's page, opened with the right account when the browser is signed in to several."""
    who = auth.email(sheet)
    return f"https://docs.google.com/spreadsheets/d/{sheet}/edit" + (f"?authuser={urllib.parse.quote(who)}" if who else "")


# ---------------------------------------------------------------- Google's API

class Conflict(SheetError):
    """Google refused a change as it doesn't fit the sheet (any more)."""


class Google:
    def __init__(self, token, timeout: float = 30.0):
        self.token = token  # function(renew: bool) -> access token
        self.timeout = timeout

    def call(self, method: str, url: str, query: dict | list | None = None, body: dict | None = None) -> dict:
        if query:
            url += "?" + urllib.parse.urlencode(query)
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        for renew in (False, True):
            headers = {"Authorization": f"Bearer {self.token(renew)}", "Content-Type": "application/json; charset=utf-8"}
            try:
                return auth.send(urllib.request.Request(url, data=data, headers=headers, method=method), self.timeout)
            except urllib.error.HTTPError as e:
                if e.code == 401 and not renew:
                    continue  # ran out early, or the PC's clock is wrong
                raise self._explain(e) from None
        raise AssertionError

    @staticmethod
    def _explain(e: urllib.error.HTTPError) -> SheetError:
        err = auth.error_body(e).get("error")
        err = err if isinstance(err, dict) else {}
        why = {str(x.get("reason")) for k in ("errors", "details") for x in err.get(k) or [] if isinstance(x, dict)}
        log.warning("google api: %s %s %s", e.code, err.get("status"), sorted(why))
        if e.code == 401 or why & {"ACCESS_TOKEN_SCOPE_INSUFFICIENT", "insufficientPermissions"}:
            return auth.AuthNeeded(auth.RECONNECT)
        if e.code == 429 or why & {"rateLimitExceeded", "userRateLimitExceeded", "RATE_LIMIT_EXCEEDED"}:
            return SheetError("구글시트 요청이 잠시 몰렸어요. 잠시 뒤 다시 시도해요")
        if why & {"SERVICE_DISABLED", "accessNotConfigured"}:
            return SheetError(auth.NOT_SET_UP)
        if "storageQuotaExceeded" in why:
            return SheetError("구글 드라이브 저장 공간이 가득 찼어요")
        if e.code == 404:
            return SheetError(GONE)
        if e.code == 403:
            return SheetError("이 구글시트를 고칠 권한이 없어요. 설정에서 [다시 연결]을 눌러 주세요")
        if e.code == 400:
            return Conflict("구글시트가 요청을 받아들이지 않았어요")
        return SheetError(f"구글시트 응답 오류 {e.code}")

    def batch(self, sheet: str, requests: list) -> dict:
        return self.call("POST", f"{SHEETS}/{sheet}:batchUpdate", body={"requests": requests})


# ---------------------------------------------------------------- connecting

class Connection:
    """One press of the connect button. `run` can be repeated after an error without signing in again."""

    def __init__(self, current: str = "", hint: str = ""):
        self.current, self.hint = current, hint  # sheet used until now, account to suggest
        self.cancel = threading.Event()
        self.grant: auth.Grant | None = None

    def _token(self, renew: bool) -> str:
        if renew or self.grant is None:
            raise auth.AuthNeeded(auth.RECONNECT)
        return self.grant.access_token

    def _step(self):
        if self.cancel.is_set():
            raise auth.Cancelled

    def run(self, on_url=None, on_step=lambda text: None) -> dict:
        """{"id", "created"}. The sign-in is remembered only when everything has worked."""
        if self.grant is None:
            self.grant = auth.sign_in(self.cancel, self.hint, on_url)
        google = Google(self._token)
        try:
            self._step()
            on_step("구글시트를 준비하는 중…")
            self.grant.email = str((google.call("GET", f"{DRIVE}/about", {"fields": "user(emailAddress)"}).get("user") or {}).get("emailAddress") or "")
            with _LOCK:
                self._step()
                sheet, created = self._find(google)
                prepare(google, sheet)
            self._step()
            auth.remember(sheet, self.grant)
        except auth.AuthNeeded:
            self.grant = None  # the next try has to ask the user again
            raise SheetError("구글 로그인이 도중에 끊어졌어요. 다시 시도해 주세요") from None
        return {"id": sheet, "created": created}

    def _find(self, google: Google) -> tuple[str, bool]:
        """The sheet this app made in this account before, also on another PC. Only without one a new one is made."""
        query = {"q": f"appProperties has {{key='{MARK[0]}' and value='{MARK[1]}'}} and trashed=false",
                 "orderBy": "createdTime", "pageSize": 100, "fields": "files(id)"}
        found = [f["id"] for f in google.call("GET", f"{DRIVE}/files", query).get("files") or []]
        if found:  # the oldest, so that every PC picks the same one
            return (self.current if self.current in found else found[0]), False
        made = google.call("POST", f"{DRIVE}/files", {"fields": "id"}, {
            "name": NAME, "mimeType": "application/vnd.google-apps.spreadsheet", "appProperties": dict([MARK])})
        return made["id"], True


def prepare(google: Google, sheet: str):
    """Adds the record tabs that are missing. Tabs that are there are never changed."""
    for again in (True, False):
        tabs = _tabs(google, sheet)
        missing = [t for t in (LMU_TAB, AMS2_TAB, ALIAS_TAB, TRACK_TAB) if t not in tabs]  # Google opens the first tab: the records
        if not missing:
            break
        requests, blank = [], None
        if len(missing) == 4 and len(tabs) == 1:  # a new file has one empty tab
            (title, props), = tabs.items()
            if not google.call("GET", f"{SHEETS}/{sheet}/values/{urllib.parse.quote(_quoted(title), safe='')}").get("values"):
                blank = props["sheetId"]
                # the car tabs' formulas are written with commas and decimal points
                requests.append({"updateSpreadsheetProperties": {"properties": {"locale": "ko_KR", "timeZone": "Asia/Seoul"}, "fields": "locale,timeZone"}})
        used = {p["sheetId"] for p in tabs.values()}
        for title in missing:
            tab = _new_id(used)
            if title == ALIAS_TAB:
                requests += _head_tab(tab, title, [ALIAS_HEAD], (130, 130, 300, 300))
            elif title == TRACK_TAB:
                rows = [[t, t, TRACK_NOTES[i] if i < len(TRACK_NOTES) else ""] for i, t in enumerate(TRACKS)]
                requests += _head_tab(tab, title, [TRACK_HEAD, *rows], (230, 330, 560))
            else:
                requests += _record_tab(tab, title, LMU_GROUPS if title == LMU_TAB else AMS2_GROUPS)
        if blank is not None:
            requests.append({"deleteSheet": {"sheetId": blank}})
        try:
            google.batch(sheet, requests)
            break
        except Conflict:  # another PC may have added them a moment ago
            if not again:
                raise
    for game in ("LMU", "AMS2"):  # a table someone changed too much is better told now than at the first lap
        Table(_read(google, sheet, game), game)


# ---------------------------------------------------------------- new tabs

def _new_id(used: set) -> int:
    while True:
        n = secrets.randbelow(2**31 - 1) + 1
        if n not in used:
            used.add(n)
            return n


def _quoted(title: str) -> str:
    return "'" + title.replace("'", "''") + "'"


def _rgb(colour: str) -> dict:
    return {"rgbColor": dict(zip(("red", "green", "blue"), (int(colour[i:i + 2], 16) / 255 for i in (0, 2, 4))))}


def _area(tab: int, row: int, col: int, rows: int = 1, cols: int = 1) -> dict:
    """GridRange from 1-based row and column."""
    return {"sheetId": tab, "startRowIndex": row - 1, "endRowIndex": row - 1 + rows, "startColumnIndex": col - 1, "endColumnIndex": col - 1 + cols}


def _look(area: dict, **kw) -> dict:
    """repeatCell that sets only the given parts of the format."""
    form, text = {}, {}
    if "h" in kw:
        form["horizontalAlignment"] = kw["h"]
    if "fill" in kw:
        form["backgroundColorStyle"] = _rgb(kw["fill"])
    if "wrap" in kw:
        form["wrapStrategy"] = "WRAP"
    if "number" in kw:
        form["numberFormat"] = dict(zip(("type", "pattern"), kw["number"]))
    if "middle" in kw:
        form["verticalAlignment"] = "MIDDLE"
    if "bold" in kw:
        text["bold"] = kw["bold"]
    if "size" in kw:
        text["fontSize"] = kw["size"]
    if "color" in kw:
        text["foregroundColorStyle"] = _rgb(kw["color"])
    fields = [f"userEnteredFormat.{k}" for k in form] + [f"userEnteredFormat.textFormat.{k}" for k in text]
    if text:
        form["textFormat"] = text
    return {"repeatCell": {"range": area, "cell": {"userEnteredFormat": form}, "fields": ",".join(fields)}}


def _write(tab: int, row: int, col: int, rows: list, text_format: bool = False) -> dict:
    """Values as plain text ("=…" stays text too)."""
    def cell(v):
        v = "" if v is None else str(v)
        out = {"userEnteredValue": {"stringValue": v}} if v else {}
        if text_format:
            out["userEnteredFormat"] = {"numberFormat": {"type": "TEXT", "pattern": "@"}}
        return out

    return {"updateCells": {"start": {"sheetId": tab, "rowIndex": row - 1, "columnIndex": col - 1},
                            "rows": [{"values": [cell(v) for v in r]} for r in rows],
                            "fields": "userEnteredValue" + (",userEnteredFormat.numberFormat" if text_format else "")}}


def _size(tab: int, what: str, first: int, count: int, px: int) -> dict:
    return {"updateDimensionProperties": {"range": {"sheetId": tab, "dimension": what, "startIndex": first - 1, "endIndex": first - 1 + count},
                                          "properties": {"pixelSize": px}, "fields": "pixelSize"}}


def _add(tab: int, title: str, rows: int, cols: int, frozen: tuple, **more) -> dict:
    grid = {"rowCount": rows, "columnCount": cols, "frozenRowCount": frozen[0], "frozenColumnCount": frozen[1]}
    return {"addSheet": {"properties": {"sheetId": tab, "title": title, "gridProperties": grid, **more}}}


def _head_tab(tab: int, title: str, rows: list, widths: tuple) -> list:
    n = len(widths)
    return [_add(tab, title, ROWS, n, (1, 0)), _look(_area(tab, 1, 1, ROWS, n), number=("TEXT", "@")), _write(tab, 1, 1, rows),
            _look(_area(tab, 1, 1, 1, n), bold=True, fill="1C2B45", color="FFFFFF"),
            *(_size(tab, "COLUMNS", c, 1, px) for c, px in enumerate(widths, 1))]


def _body(tab: int, row: int, rows: int, n: int, left=(1, 3), bold=(1, 4)) -> list:
    """The look of record rows, same as in server/시트준비.gs."""
    out = [_look(_area(tab, row, 1, rows, n), number=("TEXT", "@"), size=9, h="CENTER", middle=True)]
    out += [_look(_area(tab, row, c, rows), h="LEFT") for c in left]
    out += [_look(_area(tab, row, c, rows), bold=True) for c in bold]
    return out


def _record_tab(tab: int, title: str, groups: list, widths: list = WIDTHS, frozen: int = len(BASE), **body) -> list:
    heads = [h for _, _, hs in groups for h in hs]
    n = len(heads)
    out = [_add(tab, title, ROWS, n, (2, frozen)), *_body(tab, 3, ROWS - 2, n, **body), _size(tab, "COLUMNS", 1, n, 100)]
    out += [_size(tab, "COLUMNS", c, 1, px) for c, px in enumerate(widths, 1)]
    out.append(_write(tab, 1, 1, [[g if i == 0 else "" for g, _, hs in groups for i in range(len(hs))], heads]))
    c = 1
    for _, colour, hs in groups:
        out.append(_look(_area(tab, 1, c, 2, len(hs)), bold=True, fill=colour, color="FFFFFF", h="CENTER", middle=True, wrap=True))
        if len(hs) > 1:
            out.append({"mergeCells": {"range": _area(tab, 1, c, 1, len(hs)), "mergeType": "MERGE_ALL"}})
        c += len(hs)
    return out


# ---------------------------------------------------------------- reading

class _Cell:
    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value


class Tab:
    """A tab's shown texts, read the way filestore.py reads an Excel sheet."""

    def __init__(self, props: dict, grid: list):
        self.id, self.title, self.grid = props["sheetId"], props["title"], grid
        self.rows, self.cols = props["gridProperties"]["rowCount"], props["gridProperties"]["columnCount"]
        self.added: list = []  # rows filestore wants at the end

    @property
    def max_row(self) -> int:
        return max(len(self.grid), 1)

    @property
    def max_column(self) -> int:
        return max((len(r) for r in self.grid), default=1) or 1

    def cell(self, row: int, col: int) -> _Cell:
        r = self.grid[row - 1] if row <= len(self.grid) else []
        return _Cell(r[col - 1] if col <= len(r) else "")

    def iter_rows(self, min_row: int = 1, max_col: int = 1, values_only: bool = True):
        for r in self.grid[min_row - 1:]:
            yield tuple((r + [""] * max_col)[:max_col])

    def append(self, row: list):
        self.added.append(row)


class Book(dict):
    """Tabs by title; `all` has the properties of every tab in the file."""

    def __init__(self, tabs: dict):
        super().__init__()
        self.all = tabs

    @property
    def sheetnames(self) -> list:
        return list(self)


def _tabs(google: Google, sheet: str) -> dict:
    res = google.call("GET", f"{SHEETS}/{sheet}", {"fields": "sheets.properties(sheetId,title,index,gridProperties(rowCount,columnCount))"})
    return {s["properties"]["title"]: {"sheetId": 0, "index": 0, **s["properties"]}
            for s in res.get("sheets") or [] if "gridProperties" in s["properties"]}  # charts have no grid


def _values(google: Google, sheet: str, ranges: list, render: str = "FORMATTED_VALUE") -> list:
    query = [("ranges", r) for r in ranges] + [("valueRenderOption", render)]
    res = google.call("GET", f"{SHEETS}/{sheet}/values:batchGet", query)
    return [[[str(v) for v in row] for row in x.get("values") or []] for x in res.get("valueRanges") or []]


def _read(google: Google, sheet: str, game, history: bool = False) -> Book:
    tabs = _tabs(google, sheet)
    main = AMS2_TAB if game == "AMS2" else LMU_TAB
    if main not in tabs:
        raise SheetRejected(f"구글시트에 '{main}' 탭이 없어요. 설정에서 [다시 연결]을 누르면 다시 만들어요")
    past = (HISTORY_TABS["AMS2" if game == "AMS2" else "LMU"],) if history else ()
    names = [t for t in (main, ALIAS_TAB, TRACK_TAB, *past) if t in tabs]
    book = Book(tabs)
    for name, grid in zip(names, _values(google, sheet, [_quoted(t) for t in names])):
        book[name] = Tab(tabs[name], grid)
    return book


# ---------------------------------------------------------------- requests

def _ping(google: Google, sheet: str) -> dict:
    res = google.call("GET", f"{DRIVE}/files/{sheet}", {"fields": "name,trashed"})
    if res.get("trashed"):
        raise SheetError(TRASHED)
    return {"ok": True, "version": SERVER_VERSION, "name": res.get("name"), "url": page_url(sheet), "ams2": res.get("name")}


def _record(google: Google, sheet: str, p: dict, table: list) -> dict:
    book = _read(google, sheet, p.get("game"), history=True)
    new = NewRecord(book, p, table, "시트")
    requests, past = [], []
    if new.save:
        requests, past = _row_requests(new), _history_requests(book, new)
    if ALIAS_TAB in book and book[ALIAS_TAB].added:  # asks to link an unknown circuit
        rows = _write(0, 1, 1, book[ALIAS_TAB].added, True)["updateCells"]
        requests.append({"appendCells": {"sheetId": book[ALIAS_TAB].id, "rows": rows["rows"], "fields": rows["fields"]}})
    if requests:
        try:
            google.batch(sheet, requests + past)
        except Conflict:  # a history tab in the way must not keep the lap itself from being saved
            if not past:
                raise
            log.warning("history not written")
            google.batch(sheet, requests)
    if new.save and new.game == "LMU":
        try:
            new.answer["newCar"] = _car_tab(google, sheet, book, new)
        except SheetError as e:  # the lap itself is saved; the tab is tried again with this car's next record
            log.warning("car tab: %s", e)
            new.answer["newCar"] = False
    return new.answer


HISTORY_LOOK = {"left": (2, 4), "bold": (5,)}


def _history_requests(book: Book, new: NewRecord) -> list:
    past = new.history
    if not past.rows:
        return []
    n, out = len(past.rows[0]), []
    if past.ws is None:
        tab = _new_id({p["sheetId"] for p in book.all.values()})
        out = _record_tab(tab, past.title, past.groups, HISTORY_WIDTHS, HISTORY_FROZEN, **HISTORY_LOOK)
        out.append({"setBasicFilter": {"filter": {"range": _area(tab, 2, 1, ROWS - 1, n)}}})
        book.all[past.title] = {"sheetId": tab, "title": past.title, "index": len(book.all)}
    else:
        tab = past.ws.id
        if past.row + len(past.rows) - 1 > past.ws.rows:
            out = [{"appendDimension": {"sheetId": tab, "dimension": "ROWS", "length": 200}}, *_body(tab, past.ws.rows + 1, 200, past.ws.cols, **HISTORY_LOOK)]
    return [*out, _write(tab, past.row, 1, past.rows, True)]


def _row_requests(new: NewRecord) -> list:
    tab, n = new.table.ws, len(new.table.heads)
    out = []
    if new.row:
        row = new.row["row"]
    elif new.same:  # under the other cars of this circuit; the circuit's thick line moves down with it
        last = new.same[-1]["row"]
        row = last + 1
        if last < tab.rows:
            out.append({"insertDimension": {"range": {"sheetId": tab.id, "dimension": "ROWS", "startIndex": last, "endIndex": last + 1},
                                            "inheritFromBefore": True}})
        else:
            out += [{"appendDimension": {"sheetId": tab.id, "dimension": "ROWS", "length": 1}}, *_body(tab.id, row, 1, n)]
        out.append({"updateBorders": {"range": _area(tab.id, last, 1, 1, n), "bottom": {"style": "NONE"}}})
    else:
        row = max(tab.max_row, 2) + 1  # below everything, also below notes someone wrote under the table
        if row > tab.rows:
            out += [{"appendDimension": {"sheetId": tab.id, "dimension": "ROWS", "length": 20}}, *_body(tab.id, row, 20, n)]
    if not new.row:
        out.append({"updateBorders": {"range": _area(tab.id, row, 1, 1, n), "bottom": {"style": "SOLID_MEDIUM", "colorStyle": _rgb("404040")}}})
    cols = sorted(new.values)
    while cols:  # neighbouring columns together; the ones in between (circuit, own notes) are not touched
        run = 1
        while run < len(cols) and cols[run] == cols[0] + run:
            run += 1
        out.append(_write(tab.id, row, cols[0], [[new.values[c] for c in cols[:run]]], True))
        cols = cols[run:]
    return out


# ---------------------------------------------------------------- one tab a car (server/차량탭.gs)

CAR_ROWS = 300
FORMULA_START = "=IFERROR(LET(d,LMU!A3:"


def _letter(n: int) -> str:
    s = ""
    while n > 0:
        n, m = divmod(n - 1, 26)
        s = chr(65 + m) + s
    return s


def car_columns(t: Table) -> tuple[list, int]:
    """[(header, formula part)] and how many of them are the main ones on the left. Same as setupLapTabs."""
    def col(k: int) -> str:
        return f"CHOOSECOLS(f,{k + 2})" if k else 'MAP(CHOOSECOLS(f,1),LAMBDA(x,""))'  # empty when the column was removed

    def fill(name: str) -> str:
        a, b = t.col(name), t.col(name, 2)
        return f'MAP({col(a)},{col(b)},LAMBDA(x,y,IF(x="",y,x)))' if b else col(a)

    bias = t.col("브레이크 바이어스(앞%)")
    bias_text = (f'MAP({col(bias)},{col(t.col("밸런스") or bias)}'
                 ',LAMBDA(x,y,IF(x="",y,IFERROR(TEXT(VALUE(x),"0.0")&" : "&TEXT(100-VALUE(x),"0.0"),x))))')
    first = [("서킷", "CHOOSECOLS(f,1)"), ("베스트랩", col(t.col("베스트랩"))), ("등급", col(t.col("등급"))), ("Bias (앞:뒤)", bias_text),
             ("TC", fill("TC")), ("TC Cut", fill("TC Cut")), ("TC Slip", fill("TC Slip")), ("ABS", fill("ABS")), ("연료비율", col(t.col("연료")))]
    rest = [("클래스", "CHOOSECOLS(f,2)"), ("기록일시", col(t.col("기록일시"))), ("세션", col(t.col("세션")))]
    used = {t.col(h) for h in ("서킷", "클래스", "차량", "베스트랩", "등급", "기록일시", "세션", "브레이크 바이어스(앞%)", "밸런스", "연료", "그 밖의 세팅")}
    used |= {t.col(h, i) for h in ("TC", "TC Slip", "TC Cut", "ABS") for i in (1, 2)}
    for k, h in enumerate(t.heads, 1):
        if h and k not in used:
            rest.append(("모터맵(차고)" if h == "모터맵" and k > t.col("TC", 2) else h, col(k)))
    return first + rest, len(first)


def car_formula(t: Table, car: str, cols: list) -> str:
    trk = f"'{TRACK_TAB}'!B2:B"
    name = car.replace('"', '""')
    return (f"{FORMULA_START}{_letter(len(t.heads))}"
            f',a,SCAN("",CHOOSECOLS(d,{t.col("서킷")}),LAMBDA(p,x,IF(x="",p,x)))'
            f',b,SCAN("",CHOOSECOLS(d,{t.col("클래스") or t.col("서킷")}),LAMBDA(p,x,IF(x="",p,x)))'
            f',f,FILTER(HSTACK(a,b,d),TRIM(CHOOSECOLS(d,{t.col("차량")}))="{name}")'
            f",rec,HSTACK({','.join(c for _, c in cols)})"
            f',trk,IFERROR(FILTER({trk},{trk}<>""),"")'
            ',res,ARRAYFORMULA(IFNA(VSTACK(rec,FILTER(trk,ISNA(XMATCH(trk,CHOOSECOLS(rec,1))))),""))'
            ',SORT(res,ARRAYFORMULA(IFNA(XMATCH(CHOOSECOLS(res,1),trk),999)),TRUE)),"")')


def _formula_cell(tab: int, formula: str) -> dict:
    return {"updateCells": {"start": {"sheetId": tab, "rowIndex": 2, "columnIndex": 0},
                            "rows": [{"values": [{"userEnteredValue": {"formulaValue": formula}}]}], "fields": "userEnteredValue"}}


def _car_tab(google: Google, sheet: str, book: Book, new: NewRecord) -> bool:
    """Makes this car's tab if it isn't there. True when it was made."""
    title = new.car[:100]
    lower = {t.lower() for t in book.all}
    if title.lower() in lower:
        return False
    t = new.table
    cols, n_key = car_columns(t)
    n = len(cols)
    cars = {r["car"][:100] for r in t.rows if r["car"]}
    others = [x for x in book.all if x in cars and x not in (LMU_TAB, AMS2_TAB, ALIAS_TAB, TRACK_TAB)]
    requests, place = [], 0
    if others:  # the other car tabs follow when columns were added to or moved in the LMU tab
        for name, grid in zip(others, _values(google, sheet, [f"{_quoted(x)}!A1:C3" for x in others], "FORMULA")):
            row1, row3 = (grid + [[], [], []])[0], (grid + [[], [], []])[2]
            if row1[2:3] != [CAR_TITLE] or not row3 or not row3[0].startswith(FORMULA_START):
                continue  # not made by the app
            props = book.all[name]
            place = max(place, props["index"] + 1)
            formula = car_formula(t, row1[0], cols)
            if formula == row3[0]:
                continue
            have = props["gridProperties"]["columnCount"]
            if have < n:
                requests.append({"appendDimension": {"sheetId": props["sheetId"], "dimension": "COLUMNS", "length": n - have}})
            requests += [_write(props["sheetId"], 2, 1, [[h for h, _ in cols] + [""] * max(have - n, 0)]), _formula_cell(props["sheetId"], formula)]

    tab = _new_id({p["sheetId"] for p in book.all.values()})
    body = CAR_ROWS - 2
    requests += [
        _add(tab, title, CAR_ROWS, n, (2, n_key), index=place, tabColorStyle=_rgb("2F6DB5")),
        _look(_area(tab, 1, 1, 1, n), fill="1C2B45", color="FFFFFF", bold=True, middle=True, h="CENTER", size=12),
        _look(_area(tab, 1, 1), size=14),
        _write(tab, 1, 1, [[new.car, "", CAR_TITLE], [h for h, _ in cols]]),
        {"mergeCells": {"range": _area(tab, 1, 1, 1, 2), "mergeType": "MERGE_ALL"}},
        {"mergeCells": {"range": _area(tab, 1, 3, 1, n_key - 2), "mergeType": "MERGE_ALL"}},
        _look(_area(tab, 2, 1, 1, n), fill="6B7A8F", color="FFFFFF", bold=True, middle=True, h="CENTER", wrap=True),
        _look(_area(tab, 2, 1, 1, n_key), fill="2F6DB5"),
        _formula_cell(tab, car_formula(t, new.car, cols)),
        _look(_area(tab, 3, 1, body, n), h="CENTER", middle=True, size=10),
        _look(_area(tab, 3, 1, body), h="LEFT", bold=True),
        _look(_area(tab, 3, 2, body), bold=True, color="1C2B45", number=("TIME", "[m]:ss.000")),
        _look(_area(tab, 3, n_key + 2, body), number=("DATE_TIME", "yyyy-mm-dd hh:mm")),
        {"addConditionalFormatRule": {"index": 0, "rule": {"ranges": [_area(tab, 3, 1, body, n)], "booleanRule": {
            "condition": {"type": "CUSTOM_FORMULA", "values": [{"userEnteredValue": '=AND($A3<>"",ISEVEN(ROW()))'}]},
            "format": {"backgroundColorStyle": _rgb("E3EEFA")}}}}},
        {"updateBorders": {"range": _area(tab, 2, n_key, CAR_ROWS - 1), "right": {"style": "SOLID_MEDIUM", "colorStyle": _rgb("1C2B45")}}},
        _size(tab, "ROWS", 1, 1, 40), _size(tab, "ROWS", 2, 1, 32), _size(tab, "ROWS", 3, body, 24),
        _size(tab, "COLUMNS", 1, n, 100), *(_size(tab, "COLUMNS", c, 1, px) for c, px in enumerate((240, 95, 55, 110, 70, 70, 70, 70, 70), 1)),
        _size(tab, "COLUMNS", n_key + 2, 1, 140),
    ]
    google.batch(sheet, requests)
    return True
