"""Google sign-in for a desktop app: system browser, PKCE, answer on 127.0.0.1. Tokens stay on this PC.

The refresh tokens are kept in google.dat, encrypted by Windows for this Windows user (DPAPI).
Nothing here may log a token, a code, an address with either in it, or the account's email.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import logging
import os
import secrets
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import google_client
from .config import data_dir
from .sheets import SheetError

log = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/drive.file"  # only files this app made
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SIGN_IN_SECONDS = 300

RECONNECT = "구글 연결이 끊어졌어요. 설정에서 [다시 연결]을 눌러 주세요"
NOT_SET_UP = "이 앱의 구글 연결 설정에 문제가 있어요. 앱을 최신 버전으로 업데이트해 주세요"


class AuthNeeded(SheetError):
    """The user has to sign in again. Waiting laps stay on this PC until then."""


class Cancelled(Exception):
    """The user closed the connection window."""


def available() -> bool:
    return bool(google_client.CLIENT_ID)


# ---------------------------------------------------------------- where tokens are kept

def _crypt(name: str, data: bytes) -> bytes:
    """CryptProtectData / CryptUnprotectData: only this Windows user can read the result."""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    fn = getattr(ctypes.WinDLL("crypt32", use_last_error=True), name)
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes, free.restype = [ctypes.c_void_p], ctypes.c_void_p
    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):  # 1: never show a window
        raise OSError(f"{name} failed ({ctypes.get_last_error()})")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        free(out.data)


def protect(data: bytes) -> bytes:
    return _crypt("CryptProtectData", data)


def unprotect(data: bytes) -> bytes:
    return _crypt("CryptUnprotectData", data)


def store_path() -> str:
    return os.path.join(data_dir(), "google.dat")


_lock = threading.RLock()
_accounts: dict | None = None  # sheet id -> {"refresh_token", "email"}
_access: dict = {}  # sheet id -> (access token, when it ends)


def _load() -> dict:
    global _accounts
    if _accounts is None:
        _accounts = {}
        try:
            with open(store_path(), "rb") as f:
                data = json.loads(unprotect(f.read()))
            _accounts = {k: v for k, v in data.items() if isinstance(v, dict) and v.get("refresh_token")}
        except FileNotFoundError:
            pass
        except Exception as e:  # noqa: BLE001 - e.g. copied from another PC: the user signs in again
            log.warning("google.dat can't be read: %s", type(e).__name__)
    return _accounts


def _store(accounts: dict):
    global _accounts
    if sys.platform == "win32":  # elsewhere (development only) tokens are never written to disk
        path = store_path()
        if accounts:
            tmp = path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(protect(json.dumps(accounts).encode()))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        elif os.path.exists(path):
            os.remove(path)
    _accounts = accounts


def remember(sheet: str, grant: Grant):
    with _lock:
        try:
            _store({**_load(), sheet: {"refresh_token": grant.refresh_token, "email": grant.email}})
        except OSError as e:
            raise SheetError("구글 연결을 이 PC에 저장하지 못했어요. 다시 시도해 주세요") from e
        _access[sheet] = (grant.access_token, grant.ends)


def keep_only(sheets) -> None:
    """Forget the sign-ins of sheets nothing is saved to any more."""
    with _lock:
        accounts = _load()
        left = {k: v for k, v in accounts.items() if k in sheets}
        for k in accounts.keys() - left.keys():
            _access.pop(k, None)
        if left != accounts:
            _store(left)


def email(sheet: str) -> str:
    with _lock:
        return str(_load().get(sheet, {}).get("email") or "")


def access_token(sheet: str, renew: bool = False) -> str:
    """A token for this sheet's account; asks Google for a new one when the last one has run out."""
    with _lock:
        account = _load().get(sheet)
        if not account:
            raise AuthNeeded(RECONNECT)
        token, ends = _access.get(sheet, ("", 0.0))
        if token and not renew and time.time() < ends - 60:
            return token
        try:
            res = _token_request({"grant_type": "refresh_token", "refresh_token": account["refresh_token"]})
        except AuthNeeded:
            _access.pop(sheet, None)
            raise
        _access[sheet] = (res["access_token"], time.time() + float(res.get("expires_in") or 0))
        return res["access_token"]


# ---------------------------------------------------------------- requests

def _open(req, timeout):
    return urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context())


def send(req, timeout: float = 30.0) -> dict:
    """The JSON answer. HTTPError is passed on for the caller to explain; other trouble is a SheetError."""
    try:
        with _open(req, timeout) as res:
            raw = res.read()
        out = json.loads(raw) if raw else {}
    except urllib.error.HTTPError:
        raise
    except (OSError, http.client.HTTPException) as e:  # URLError and timeouts are OSErrors
        raise SheetError(f"인터넷 연결 실패: {getattr(e, 'reason', e)}") from e
    except ValueError as e:
        raise SheetError("구글이 이상한 답을 보냈어요. 잠시 뒤 다시 시도해 주세요") from e
    if not isinstance(out, dict):
        raise SheetError("구글이 이상한 답을 보냈어요. 잠시 뒤 다시 시도해 주세요")
    return out


def error_body(e: urllib.error.HTTPError) -> dict:
    try:
        out = json.loads(e.read())
        return out if isinstance(out, dict) else {}
    except (OSError, ValueError, http.client.HTTPException):
        return {}


def _token_request(form: dict) -> dict:
    form = {"client_id": google_client.CLIENT_ID, "client_secret": google_client.CLIENT_SECRET, **form}
    data = urllib.parse.urlencode({k: v for k, v in form.items() if v}).encode()
    req = urllib.request.Request(TOKEN_URL, data=data, headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
    try:
        res = send(req)
    except urllib.error.HTTPError as e:
        kind = str(error_body(e).get("error") or "")
        log.warning("google token request refused: %s %s", e.code, kind)
        if kind == "invalid_grant":  # access removed, unused for 6 months, or the sign-in took too long
            raise AuthNeeded(RECONNECT) from None
        if e.code in (400, 401, 403):
            raise SheetError(NOT_SET_UP) from None
        raise SheetError(f"구글 로그인 서버 응답 오류 {e.code}. 잠시 뒤 다시 시도해요") from None
    if not res.get("access_token"):
        raise SheetError("구글이 이상한 답을 보냈어요. 잠시 뒤 다시 시도해 주세요")
    return res


# ---------------------------------------------------------------- signing in

@dataclass(repr=False)  # so a stray log line can't show the tokens
class Grant:
    refresh_token: str
    access_token: str
    ends: float
    email: str = ""


PAGE = """<!doctype html><html lang="ko"><meta charset="utf-8"><title>랩타임 자동 기록기</title>
<body style="font-family:'Malgun Gothic',sans-serif;background:#0f1112;color:#f2f4f0;text-align:center;padding-top:18vh">
<h2>{title}</h2><p>{text}</p></body></html>"""


class _Answer(BaseHTTPRequestHandler):
    timeout = 10  # browsers may open a connection and never use it

    def do_GET(self):
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).items()}
        ours = hmac.compare_digest(q.get("state", "").encode(), self.server.state.encode()) and ("code" in q or "error" in q)
        if not ours:  # favicon, or a page that isn't Google's answer to this very sign-in
            self.send_error(404)
            return
        if "code" in q:
            page = PAGE.format(title="구글 승인을 받았어요", text="이 창을 닫고 앱으로 돌아가세요. 나머지는 앱이 알아서 해요.")
        else:
            page = PAGE.format(title="연결하지 않았어요", text="이 창을 닫고 앱에서 다시 시도할 수 있어요.")
        body = page.encode()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass  # the tab was closed already; the answer still counts
        self.server.answer = self.server.answer or q

    def log_message(self, *args):
        pass  # the request line has the code in it


class _Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows this would let another program share the port
    daemon_threads = True
    block_on_close = False
    state = ""
    answer: dict | None = None

    def handle_error(self, request, client_address):
        pass


def sign_in(cancel: threading.Event, hint: str = "", on_url=None) -> Grant:
    """Opens the browser and waits for the user's answer. hint: account to suggest."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    try:
        server = _Server(("127.0.0.1", 0), _Answer)
    except OSError as e:
        raise SheetError("로그인 답을 받을 준비를 하지 못했어요. PC를 다시 켠 뒤 시도해 주세요") from e
    with server:
        server.state, server.timeout = secrets.token_urlsafe(32), 0.3
        redirect = f"http://127.0.0.1:{server.server_port}/"
        query = {"client_id": google_client.CLIENT_ID, "redirect_uri": redirect, "response_type": "code", "scope": SCOPE,
                 "code_challenge": challenge, "code_challenge_method": "S256", "state": server.state, "access_type": "offline",
                 # "consent" makes sure that Google sends a new refresh token also when this account was connected before
                 "prompt": "consent" if hint else "select_account consent"}
        if hint:
            query["login_hint"] = hint
        url = f"{AUTH_URL}?{urllib.parse.urlencode(query)}"
        if on_url:
            on_url(url)
        webbrowser.open(url)
        end = time.monotonic() + SIGN_IN_SECONDS
        while server.answer is None:
            if cancel.is_set():
                raise Cancelled
            if time.monotonic() > end:
                raise SheetError("시간이 지나서 연결을 멈췄어요. 다시 시도해 주세요")
            server.handle_request()
        answer = server.answer
    if "code" not in answer:
        if answer.get("error") == "access_denied":
            raise SheetError("구글에서 권한을 허용하지 않아 연결하지 않았어요")
        raise SheetError("구글이 로그인을 거절했어요. 다른 계정으로 시도하거나 잠시 뒤 다시 해 주세요")
    try:
        res = _token_request({"grant_type": "authorization_code", "code": answer["code"], "code_verifier": verifier, "redirect_uri": redirect})
    except AuthNeeded:
        raise SheetError("구글 로그인을 마치지 못했어요. 다시 시도해 주세요") from None
    if SCOPE not in str(res.get("scope") or "").split():
        raise SheetError("시트를 만들 권한을 받지 못했어요. 다시 시도해서 구글 드라이브 권한을 허용해 주세요")
    if not res.get("refresh_token"):
        raise SheetError("구글이 자동 연결 권한을 주지 않았어요. 다시 시도해 주세요")
    return Grant(res["refresh_token"], res["access_token"], time.time() + float(res.get("expires_in") or 0))
