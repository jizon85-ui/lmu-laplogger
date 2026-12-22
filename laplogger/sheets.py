"""Google Sheets (Apps Script web app) client with an offline queue."""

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

from .config import Config, pending_path, write_json

log = logging.getLogger(__name__)


class SheetError(Exception):
    """Could not reach the sheet (no internet, wrong address, server busy)."""


class SheetRejected(SheetError):
    """The sheet answered, but refused this request."""


WRONG_SECRET = "비밀번호가 맞지 않습니다"  # same text as server/Code.gs


def call(url: str, secret: str, payload: dict, timeout: float = 30.0) -> dict:
    if not url:
        raise SheetError("구글시트 연결 주소가 없습니다")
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


class Uploader:
    """Sends records; keeps unsent ones on disk and retries."""

    RETRY_SECONDS = (30, 60, 120, 300)  # wait a little longer after each failed round

    def __init__(self, config: Config, on_result):
        self.config = config
        self.on_result = on_result  # callback(record_payload, result_dict | None, error_text | None)
        self.queue: list[dict] = self._load()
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
        return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []

    def _save(self):
        try:
            write_json(pending_path(), self.queue)
        except OSError:
            log.exception("pending save failed")

    def pending(self) -> int:
        with self.lock:
            return len(self.queue)

    def add(self, payload: dict):
        with self.lock:
            self.queue.append(payload)
            self._save()
        self.wake.set()

    def retry_now(self):
        self.wake.set()

    def close(self):
        self.stop = True
        self.wake.set()

    def _send_round(self) -> bool:
        """Try every queued record once. False if something is still waiting.

        A record the sheet refuses (say, the AMS2 file is missing) stays queued but doesn't
        hold up the others.
        """
        with self.lock:
            items = list(self.queue)
        clean = True
        for item in items:
            if self.stop:
                return False
            try:
                res = call(self.config.url, self.config.secret, item)
            except SheetRejected as e:
                clean = False
                self.on_result(item, None, str(e))
                if str(e) == WRONG_SECRET:  # the rest would be refused too
                    break
                continue
            except Exception as e:  # noqa: BLE001 - this thread must survive anything
                if not isinstance(e, SheetError):
                    log.exception("upload failed")
                self.on_result(item, None, str(e))
                return False
            with self.lock:
                self.queue = [x for x in self.queue if x is not item]
                self._save()
            self.on_result(item, res, None)
            time.sleep(0.2)
        return clean

    def _run(self):
        failed = 0
        while not self.stop:
            self.wake.clear()
            if not self.pending() or not self.config.url:
                self.wake.wait()
                failed = 0
                continue
            if self._send_round():
                failed = 0
                continue
            woken = self.wake.wait(self.RETRY_SECONDS[min(failed, len(self.RETRY_SECONDS) - 1)])
            failed = 0 if woken else failed + 1
