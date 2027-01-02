"""Stand-in for Google's sign-in, Drive and Sheets APIs. Nothing leaves this computer.

It refuses what the real API refuses (unknown requests, areas outside the grid, duplicate tab
names) and applies a batchUpdate completely or not at all.
"""

import base64
import copy
import hashlib
import io
import json
import threading
import urllib.error
import urllib.parse
import urllib.request


class Refuse(Exception):
    def __init__(self, code, status="", reason=""):
        self.code, self.body = code, {"error": {"code": code, "status": status, "errors": [{"reason": reason}]}}


class FakeTab:
    def __init__(self, props):
        self.props, self.cells, self.text, self.merges, self.looks = props, {}, set(), [], []

    @property
    def size(self):
        return self.props["gridProperties"]["rowCount"], self.props["gridProperties"]["columnCount"]

    def grid(self, formulas=False):
        rows = max((r for r, _ in self.cells), default=-1) + 1
        out = [[""] * (max((c for r2, c in self.cells if r2 == r), default=-1) + 1) for r in range(rows)]
        for (r, c), v in self.cells.items():
            out[r][c] = v if formulas or not v.startswith("=IFERROR(LET(") else "(formula)"
        return out


class FakeGoogle:
    def __init__(self):
        self.files = {}  # id -> {"owner", "name", "trashed", "appProperties", "tabs"}
        self.refresh = {}  # refresh token -> account
        self.access = {}  # access token -> account
        self.codes = {}  # code -> (account, challenge, redirect)
        self.log = []  # (method, path)
        self.fail = []  # functions (method, path) -> exception or None, asked before each request
        self.after = []  # the same, asked when the request was carried out: its answer gets lost
        self.n = 0
        self.scope = "https://www.googleapis.com/auth/drive.file"
        self.lock = threading.RLock()

    def new(self, kind):
        self.n += 1
        return f"{kind}-SECRET-{self.n}"

    # ---- the browser: answers the sign-in page as this account
    def browser(self, account, error="", state=None, visits=()):
        def open_url(url):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
            self.asked = q
            assert url.startswith("https://accounts.google.com/") and q["code_challenge_method"] == "S256"

            def work():
                for path in visits:
                    try:
                        real_open(q["redirect_uri"] + path, timeout=5)
                    except urllib.error.HTTPError as e:
                        assert e.code == 404
                back = {"state": state or q["state"]}
                if error:
                    back["error"] = error
                else:
                    back["code"] = code = self.new("code")
                    self.codes[code] = (account, q["code_challenge"], q["redirect_uri"])
                try:
                    self.page = real_open(q["redirect_uri"] + "?" + urllib.parse.urlencode(back), timeout=5).read().decode()
                except urllib.error.HTTPError as e:
                    self.page = str(e.code)

            threading.Thread(target=work, daemon=True).start()
            return True

        return open_url

    # ---- requests, in place of urllib's urlopen
    def __call__(self, req, timeout=None):
        url = urllib.parse.urlsplit(req.full_url)
        path = url.netloc + urllib.parse.unquote(url.path)
        with self.lock:
            self.log.append((req.method, path))
            try:
                self._maybe(self.fail, req.method, path)
                query = urllib.parse.parse_qs(url.query)
                if path == "oauth2.googleapis.com/token":
                    out = self.token(dict(urllib.parse.parse_qsl(req.data.decode())))
                else:
                    who = self.access.get(req.headers["Authorization"].removeprefix("Bearer "))
                    if not who:
                        raise Refuse(401, "UNAUTHENTICATED", "authError")
                    out = self.api(who, req.method, path, query, json.loads(req.data) if req.data else None)
                self._maybe(self.after, req.method, path)
            except Refuse as e:
                raise urllib.error.HTTPError(req.full_url, e.code, "", {}, io.BytesIO(json.dumps(e.body).encode())) from None
        return io.BytesIO(json.dumps(out).encode())

    @staticmethod
    def _maybe(rules, method, path):
        for rule in list(rules):
            e = rule(method, path)
            if e:
                raise e

    def token(self, f):
        if f.get("client_id") != "id" or f.get("client_secret") != "cs":
            e = Refuse(401)
            e.body = {"error": "invalid_client"}
            raise e
        bad = Refuse(400)
        bad.body = {"error": "invalid_grant"}
        out = {"expires_in": 3599, "scope": self.scope, "token_type": "Bearer"}
        if f["grant_type"] == "authorization_code":
            who, challenge, redirect = self.codes.pop(f["code"], (None, None, None))
            made = base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest()).rstrip(b"=").decode()
            if not who or made != challenge or redirect != f["redirect_uri"]:
                raise bad
            out["refresh_token"] = self.new("refresh")
            self.refresh[out["refresh_token"]] = who
        else:
            who = self.refresh.get(f["refresh_token"])
            if not who:
                raise bad
        out["access_token"] = self.new("access")
        self.access[out["access_token"]] = who
        return out

    def api(self, who, method, path, q, body):
        if path == "www.googleapis.com/drive/v3/about":
            return {"user": {"emailAddress": who}}
        if path == "www.googleapis.com/drive/v3/files" and method == "GET":
            assert q["q"] == ["appProperties has {key='laplogger' and value='records'} and trashed=false"]
            return {"files": [{"id": k} for k, f in self.files.items()
                              if f["owner"] == who and not f["trashed"] and f["appProperties"].get("laplogger") == "records"]}
        if path == "www.googleapis.com/drive/v3/files":
            assert body["mimeType"] == "application/vnd.google-apps.spreadsheet"
            sid = f"sheet{len(self.files) + 1}"
            first = FakeTab({"sheetId": 0, "title": "시트1", "index": 0, "gridProperties": {"rowCount": 1000, "columnCount": 26}})
            self.files[sid] = {"owner": who, "name": body["name"], "trashed": False, "appProperties": body["appProperties"], "tabs": [first]}
            return {"id": sid}
        host, _, rest = path.partition("/")
        parts = rest.removeprefix("drive/").split("/", 3)  # version, "files" or "spreadsheets", file, more
        sid, _, verb = parts[2].partition(":")
        f = self.files.get(sid)
        if not f or f["owner"] != who:
            raise Refuse(404, "NOT_FOUND", "notFound")
        if host == "www.googleapis.com":
            return {"name": f["name"], "trashed": f["trashed"]}
        assert host == "sheets.googleapis.com"
        if verb == "batchUpdate":
            tabs = copy.deepcopy(f["tabs"])
            for r in body["requests"]:
                (kind, arg), = r.items()
                getattr(self, "do_" + kind)(tabs, arg)
            for i, t in enumerate(tabs):
                t.props["index"] = i
            f["tabs"] = tabs
            return {"replies": []}
        if len(parts) == 3:
            return {"sheets": [{"properties": t.props} for t in f["tabs"]]}
        if parts[3] == "values:batchGet":
            formulas = q["valueRenderOption"] == ["FORMULA"]
            return {"valueRanges": [self.values(f, r, formulas) for r in q["ranges"]]}
        return self.values(f, parts[3].removeprefix("values/"), False)

    def values(self, f, name, formulas):
        name, _, area = name.partition("!")
        t = next((t for t in f["tabs"] if "'" + t.props["title"].replace("'", "''") + "'" == name), None)
        if not t:
            raise Refuse(400, "INVALID_ARGUMENT", "badRequest")
        grid = t.grid(formulas)
        if area:
            assert area == "A1:C3"
            grid = [r[:3] for r in grid[:3]]
        return {"values": grid} if grid else {}

    # ---- batchUpdate requests
    @staticmethod
    def tab(tabs, sheet_id):
        t = next((t for t in tabs if t.props["sheetId"] == sheet_id), None)
        if not t:
            raise Refuse(400, "INVALID_ARGUMENT", "badRequest")
        return t

    def area(self, tabs, a):
        t = self.tab(tabs, a["sheetId"])
        rows, cols = t.size
        if not (0 <= a["startRowIndex"] < a["endRowIndex"] <= rows and 0 <= a["startColumnIndex"] < a["endColumnIndex"] <= cols):
            raise Refuse(400, "INVALID_ARGUMENT", "badRequest")
        return t

    def do_addSheet(self, tabs, a):
        p = copy.deepcopy(a["properties"])
        if any(t.props["sheetId"] == p["sheetId"] or t.props["title"].lower() == p["title"].lower() for t in tabs) or len(p["title"]) > 100:
            raise Refuse(400, "INVALID_ARGUMENT", "badRequest")
        tabs.insert(p.get("index", len(tabs)), FakeTab(p))

    def do_deleteSheet(self, tabs, a):
        tabs.remove(self.tab(tabs, a["sheetId"]))
        assert tabs

    def do_updateSpreadsheetProperties(self, tabs, a):
        assert a["fields"] == "locale,timeZone"

    def do_updateCells(self, tabs, a):
        s = a["start"]
        t = self.tab(tabs, s["sheetId"])
        for i, row in enumerate(a["rows"]):
            for j, cell in enumerate(row["values"]):
                self.put(t, s["rowIndex"] + i, s["columnIndex"] + j, cell, a["fields"])

    def put(self, t, r, c, cell, fields):
        rows, cols = t.size
        if r >= rows or c >= cols:
            raise Refuse(400, "INVALID_ARGUMENT", "badRequest")
        assert "userEnteredValue" in fields.split(",")
        v = cell.get("userEnteredValue", {})
        t.cells.pop((r, c), None)
        if v:
            (kind, text), = v.items()
            assert kind in ("stringValue", "formulaValue") and text and text.startswith("=") >= (kind == "formulaValue")
            t.cells[(r, c)] = text
        if "userEnteredFormat.numberFormat" in fields:
            t.text.add((r, c))

    def do_appendCells(self, tabs, a):
        t = self.tab(tabs, a["sheetId"])
        for row in a["rows"]:
            r = len(t.grid())
            for c, cell in enumerate(row["values"]):
                self.put(t, r, c, cell, a["fields"])

    def do_insertDimension(self, tabs, a):
        r = a["range"]
        t = self.tab(tabs, r["sheetId"])
        assert r["dimension"] == "ROWS" and a["inheritFromBefore"] and 0 < r["startIndex"] < t.size[0]
        n = r["endIndex"] - r["startIndex"]
        t.cells = {(y + n if y >= r["startIndex"] else y, x): v for (y, x), v in t.cells.items()}
        t.props["gridProperties"]["rowCount"] += n

    def do_appendDimension(self, tabs, a):
        g = self.tab(tabs, a["sheetId"]).props["gridProperties"]
        g["rowCount" if a["dimension"] == "ROWS" else "columnCount"] += a["length"]

    def do_mergeCells(self, tabs, a):
        t, m = self.area(tabs, a["range"]), a["range"]
        for o in t.merges:
            assert o["endRowIndex"] <= m["startRowIndex"] or o["startRowIndex"] >= m["endRowIndex"] or \
                o["endColumnIndex"] <= m["startColumnIndex"] or o["startColumnIndex"] >= m["endColumnIndex"], "merged areas overlap"
        t.merges.append(m)

    def do_repeatCell(self, tabs, a):
        assert a["fields"] and all(f.startswith("userEnteredFormat.") for f in a["fields"].split(","))
        self.area(tabs, a["range"]).looks.append(a)

    def do_setBasicFilter(self, tabs, a):
        self.area(tabs, a["filter"]["range"]).filter = a["filter"]["range"]

    def do_updateBorders(self, tabs, a):
        self.area(tabs, a["range"])

    def do_updateDimensionProperties(self, tabs, a):
        r = a["range"]
        rows, cols = self.tab(tabs, r["sheetId"]).size
        assert 0 <= r["startIndex"] < r["endIndex"] <= (rows if r["dimension"] == "ROWS" else cols)

    def do_addConditionalFormatRule(self, tabs, a):
        for r in a["rule"]["ranges"]:
            self.area(tabs, r)


real_open = urllib.request.urlopen
