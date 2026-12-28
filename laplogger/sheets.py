"""Google Sheets (Apps Script web app) client with an offline queue. Excel files go through here too."""

from __future__ import annotations

import http.client
import json
import logging
import os
import ssl
import threading
import time
import urllib.error
import urllib.request

from .config import FILE, Config, pending_path, write_json

log = logging.getLogger(__name__)


class SheetError(Exception):
    """Could not reach the sheet (no internet, wrong address, server busy)."""


class SheetRejected(SheetError):
    """The sheet answered, but refused this request."""


WRONG_SECRET = "비밀번호가 맞지 않습니다"  # same text as server/Code.gs


def call(url: str, secret: str, payload: dict, timeout: float = 30.0) -> dict:
    if not url:
        raise SheetError("기록을 저장할 곳이 없습니다")
    if url.startswith(FILE):
        from . import filestore

        return filestore.handle(url[len(FILE):], payload)
    if "docs.google.com/spreadsheets" in url:
        raise SheetError("시트 주소가 아니라 Apps Script에서 배포한 '웹 앱 URL'을 넣어 주세요")
    if not url.startswith("https://"):
        raise SheetError("구글시트 웹 앱 주소는 https:// 로 시작해야 합니다")
    body = dict(payload)
    body["secret"] = secret
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as res:
            raw = res.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise SheetError(f"구글시트 응답 오류 {e.code}") from e
    except (http.client.InvalidURL, ValueError) as e:
        raise SheetError("구글시트 웹 앱 주소가 올바르지 않습니다") from e
    except (OSError, http.client.HTTPException) as e:  # URLError and timeouts are OSErrors
        raise SheetError(f"인터넷 연결 실패: {getattr(e, 'reason', e)}") from e
    try:
        out = json.loads(raw)
        if not isinstance(out, dict):
            raise ValueError("not an object")
    except ValueError as e:
        hint = "웹 앱 주소가 맞는지, 액세스가 '모든 사용자'로 배포됐는지 확인하세요"
        raise SheetError(f"구글시트가 이상한 답을 보냈습니다 ({hint})") from e
    if not out.get("ok"):
        raise SheetRejected(out.get("error") or "알 수 없는 오류")
    return out


def same_lap(item: dict, res: dict) -> bool:
    """The sheet's record is this very lap time (it comes back through text, so not bit for bit equal)."""
    return bool(res.get("prev")) and abs(res["prev"] - item["lap"]) < 0.0005


def already_saved(item: dict, res: dict) -> bool:
    """An earlier try of this record was saved and only its answer got lost."""
    return same_lap(item, res) and res.get("time") in (None, "", item.get("time"))


def is_held(res: dict) -> bool:
    """The sheet kept its own record because it can't read it, so this lap must be sent again later.

    Code.gs v4 before `held` was added says so only with a note and no previous lap.
    """
    return bool(res.get("held") or (res.get("note") and not res.get("updated") and not res.get("prev")))


class Uploader:
    """Sends records; keeps unsent ones on disk and retries.

    Each queued entry is {"target": web app address or "file:" + path, "secret": its password, "held": bool, "record": payload}.
    A record only ever goes to its own target. Target "" means no sheet was set up when the lap was driven.
    """

    RETRY_SECONDS = (30, 60, 120, 300)  # wait a little longer after each failed round

    def __init__(self, config: Config, on_result):
        self.config = config
        self.on_result = on_result  # callback(record_payload, result_dict | None, error_text | None, target)
        self.queue: list[dict] = self._load()
        self.sending: dict | None = None  # the queued entry being sent now, or what switch() replaced it with
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.stop = False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _load(self) -> list[dict]:
        try:
            with open(pending_path(), encoding="utf-8") as f:
                data = json.load(f)
        except OSError:
            return []
        except ValueError:
            log.exception("pending.json is damaged; kept as pending.json.bad")
            try:
                os.replace(pending_path(), pending_path() + ".bad")
            except OSError:
                pass
            return []
        return [self._entry(x) for x in data if isinstance(x, dict)] if isinstance(data, list) else []

    def _entry(self, x: dict) -> dict:
        """One entry from disk. Older versions saved the bare payload; those belong to the sheet in use now."""
        old = not isinstance(x.get("record"), dict)
        target = "" if old else str(x.get("target") or "")
        if not target:
            return {"target": self.config.target, "secret": self.config.secret, "held": False, "record": x if old else x["record"]}
        return {"target": target, "secret": str(x.get("secret") or ""), "held": bool(x.get("held")), "record": x["record"]}

    def _save(self):
        try:
            write_json(pending_path(), self.queue)
        except OSError:
            log.exception("pending save failed")

    def pending(self) -> int:
        with self.lock:
            return len(self.queue)

    def held(self) -> int:
        """Records waiting for someone to fix a cell in the sheet."""
        with self.lock:
            return sum(e["held"] for e in self.queue)

    def elsewhere(self, url: str) -> int:
        """Records that belong to a sheet other than this one."""
        with self.lock:
            return sum(e["target"] not in ("", url) for e in self.queue)

    def add(self, payload: dict, target: str, secret: str):
        with self.lock:
            self.queue.append({"target": target, "secret": secret, "held": False, "record": payload})
            self._save()
        self.wake.set()

    def switch(self, before: tuple[str, str], after: tuple[str, str], move: bool):
        """The sheet in use changed from `before` to `after` (address, password).

        Records of other sheets keep their own address unless move is True. A record whose send
        is under way moves too, but stays with the old sheet if that turns out to have saved it.
        """
        url, secret = after
        with self.lock:
            queue = []
            for e in self.queue:
                if e["target"] and e["target"] == before[0]:
                    e["secret"] = before[1]  # the password may have changed since the lap was driven
                if url and e["target"] != url and (move or not e["target"]):
                    # a new object, so a round under way sees that the old one is no longer to be sent
                    moved = {"target": url, "secret": secret, "held": False, "record": e["record"]}
                    if e is self.sending:
                        self.sending = moved
                    e = moved
                queue.append(e)
            self.queue = queue
            self._save()
        self.wake.set()

    def retry_now(self):
        self.wake.set()

    def close(self):
        self.stop = True
        self.wake.set()

    def _secret(self, entry: dict) -> str:
        return self.config.secret if entry["target"] == self.config.target else entry["secret"]

    def _send_round(self) -> bool:
        """Try every queued record once. False if something is still waiting.

        A record the sheet refuses (say, the AMS2 file is missing) or puts on hold (its own
        record is unreadable) stays queued but doesn't hold up the others. Neither does a
        sheet that can't be reached hold up the records of another sheet.
        """
        with self.lock:
            entries = list(self.queue)
        clean = True
        skip = {""}  # targets not worth another try in this round
        for entry in entries:
            if self.stop:
                return False
            target, item = entry["target"], entry["record"]
            if target in skip:
                clean = False
                continue
            with self.lock:
                if not any(x is entry for x in self.queue):
                    continue  # moved to another sheet since this round began; the next round sends it there
                self.sending = entry
                secret = self._secret(entry)
            try:
                res = call(target, secret, item)
            except SheetRejected as e:
                clean = False
                if str(e) == WRONG_SECRET:  # the rest would be refused too
                    skip.add(target)
                self.on_result(item, None, str(e), target)
                continue
            except Exception as e:  # noqa: BLE001 - this thread must survive anything
                if not isinstance(e, SheetError):
                    log.exception("upload failed")
                clean = False
                skip.add(target)
                self.on_result(item, None, str(e), target)
                continue
            held = is_held(res)
            with self.lock:
                now = self.sending  # not `entry` if it was moved while the sheet was answering
                if now["target"] != target and not (res.get("updated") or already_saved(item, res)):
                    changed = clean = False  # the old sheet didn't store it, so the new one gets it
                elif held:
                    clean = False
                    changed, now["held"] = not now["held"], True
                else:
                    changed, self.queue = True, [x for x in self.queue if x is not now]
                if changed:
                    self._save()
            self.on_result(item, res, None, target)
            time.sleep(0.2)
        return clean

    def _run(self):
        failed = 0
        while not self.stop:
            self.wake.clear()
            if not self.pending() or not self.config.target:
                self.wake.wait()
                failed = 0
                continue
            if self._send_round():
                failed = 0
                continue
            woken = self.wake.wait(self.RETRY_SECONDS[min(failed, len(self.RETRY_SECONDS) - 1)])
            failed = 0 if woken else failed + 1
