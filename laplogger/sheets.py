"""Google Sheets (Apps Script web app) client with an offline queue."""

from __future__ import annotations

import json
import logging
import ssl
import threading
import time
import urllib.error
import urllib.request

from .config import Config, pending_path

log = logging.getLogger(__name__)


class SheetError(Exception):
    pass


def call(url: str, secret: str, payload: dict, timeout: float = 30.0) -> dict:
    if not url:
        raise SheetError("구글시트 연결 주소가 없습니다")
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
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise SheetError(f"인터넷 연결 실패: {getattr(e, 'reason', e)}") from e
    try:
        out = json.loads(raw)
    except json.JSONDecodeError as e:
        hint = "웹 앱 주소가 맞는지, 액세스가 '모든 사용자'로 배포됐는지 확인하세요"
        raise SheetError(f"구글시트가 이상한 답을 보냈습니다 ({hint})") from e
    if not out.get("ok"):
        raise SheetError(out.get("error") or "알 수 없는 오류")
    return out


class Uploader:
    """Sends records in order; keeps unsent ones on disk and retries."""

    RETRY_SECONDS = 30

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
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _save(self):
        try:
            with open(pending_path(), "w", encoding="utf-8") as f:
                json.dump(self.queue, f, ensure_ascii=False, indent=1)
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

    def _run(self):
        while not self.stop:
            with self.lock:
                item = self.queue[0] if self.queue else None
            if item is None:
                self.wake.wait()
                self.wake.clear()
                continue
            try:
                res = call(self.config.url, self.config.secret, item)
            except SheetError as e:
                self.on_result(item, None, str(e))
                self.wake.wait(self.RETRY_SECONDS)
                self.wake.clear()
                continue
            with self.lock:
                if self.queue and self.queue[0] is item:
                    self.queue.pop(0)
                self._save()
            self.on_result(item, res, None)
            time.sleep(0.2)
