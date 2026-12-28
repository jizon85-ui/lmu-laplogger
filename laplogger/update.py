"""Find a newer release on GitHub and put it in place of this exe.

Windows lets a running exe be renamed but not overwritten, so the new file is downloaded next to it
("LapLogger.exe.new"), the running one steps aside ("LapLogger.exe.old") and the new one is started.
The old program leaves only after the new one has said it is up; otherwise the old file is put back.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import logging
import os
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from . import config as cfg
from .build_info import BUILD

log = logging.getLogger(__name__)

REPO = "jizon85-ui/lmu-laplogger"
PAGE = f"https://github.com/{REPO}/releases/latest"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
ASSET = "LapLogger.exe"
START_WAIT = 60.0  # seconds the new exe gets to unpack and report (virus scanners slow the first start)


class UpdateError(Exception):
    """manual: trying again won't help, the user should download the file themselves."""

    def __init__(self, text: str, manual: bool = False):
        super().__init__(text)
        self.manual = manual


@dataclass
class Release:
    build: int
    url: str
    size: int
    sha256: str


def supported() -> bool:
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False)) and BUILD.isdigit()


def newer_release(data: dict, build: str = BUILD) -> Release | None:
    """The release described by GitHub's answer, if it is newer than this build and complete."""
    tag = str(data.get("tag_name") or "")
    number = tag.removeprefix("build-")
    if not (tag.startswith("build-") and number.isdigit() and build.isdigit()) or int(number) <= int(build):
        return None
    for a in data.get("assets") or []:
        url, digest = str(a.get("browser_download_url") or ""), str(a.get("digest") or "")
        if (a.get("name") == ASSET and a.get("state", "uploaded") == "uploaded" and url.startswith(DOWNLOADS)
                and digest.startswith("sha256:")):
            return Release(int(number), url, int(a.get("size") or 0), digest[7:].lower())
    return None  # still being uploaded


def _open(url: str, timeout: float):
    req = urllib.request.Request(url, headers={"User-Agent": "LapLogger"})
    return urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context())


def check() -> Release | None:
    try:
        with _open(API, 20) as res:
            data = json.loads(res.read().decode("utf-8"))
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise UpdateError(f"새 버전을 확인하지 못했어요 ({e})") from e
    return newer_release(data) if isinstance(data, dict) else None


def new_path() -> str:
    return sys.executable + ".new"


def old_path() -> str:
    return sys.executable + ".old"


def ready_path() -> str:
    """Written by the freshly started exe to say that it works."""
    return os.path.join(cfg.data_dir(), "update.ready")


def _remove(path: str) -> bool:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


def download(release: Release, progress=lambda percent: None):
    """Save the release next to this exe and compare it with the checksum GitHub lists."""
    path, digest, done, shown = new_path(), hashlib.sha256(), 0, -1
    try:
        f = open(path, "wb")
    except OSError as e:
        raise UpdateError("앱이 있는 폴더에 새 파일을 저장할 수 없어요", manual=True) from e
    try:
        with f, _open(release.url, 30) as res:
            while chunk := res.read(256 * 1024):
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                percent = min(done * 100 // release.size, 100) if release.size else 0
                if percent != shown:
                    shown = percent
                    progress(percent)
    except (OSError, http.client.HTTPException) as e:
        _remove(path)
        raise UpdateError(f"새 버전을 받지 못했어요 ({getattr(e, 'reason', e)})") from e
    if digest.hexdigest() != release.sha256:
        _remove(path)
        raise UpdateError("받은 파일이 온전하지 않아요")


def _start(args: list[str]) -> subprocess.Popen:
    # a one-file exe that starts itself must not share this process's unpacked files, which go away with it
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    if sys.platform != "win32":
        return subprocess.Popen(args, env=env)
    import ctypes

    ctypes.windll.kernel32.SetDllDirectoryW(None)
    try:
        return subprocess.Popen(args, env=env)
    finally:
        ctypes.windll.kernel32.SetDllDirectoryW(getattr(sys, "_MEIPASS", None))


def _stop(proc: subprocess.Popen):
    """End the new exe together with the child it unpacked itself into."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], creationflags=subprocess.CREATE_NO_WINDOW, check=False)
    else:
        proc.kill()
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        pass


def install(hidden: bool):
    """Swap in the downloaded exe and start it. Returns once it runs; then this program has to quit.

    Raises UpdateError with the old exe back in its place if the new one doesn't come up.
    """
    # modules are read from the exe's own path, so load the late ones before another file sits there
    from . import filestore  # noqa: F401

    exe, old = sys.executable, old_path()
    _remove(ready_path())
    try:
        if not _remove(old):
            raise OSError("old file is in use")
        os.rename(exe, old)
    except OSError as e:
        raise UpdateError("앱 파일을 바꿀 수 없어요", manual=True) from e
    proc = None
    try:
        os.rename(new_path(), exe)
        proc = _start([exe, "--updated"] + (["--tray"] if hidden else []))
        end = time.monotonic() + START_WAIT
        while not os.path.exists(ready_path()):
            if proc.poll() is not None:
                raise OSError(f"new exe ended with {proc.returncode}")
            if time.monotonic() > end:
                raise OSError("new exe did not report")
            time.sleep(0.1)
    except OSError as e:
        log.exception("update failed; going back")
        if proc is not None and proc.poll() is None:
            _stop(proc)
        _put_back(old, exe)
        raise UpdateError("새 버전이 켜지지 않아 원래 버전으로 되돌렸어요", manual=True) from e


def _put_back(old: str, exe: str):
    for _ in range(20):
        try:
            os.replace(old, exe)
            return
        except OSError:  # the stopped exe may stay locked for a moment
            time.sleep(0.5)
    raise UpdateError(f"원래 파일로 되돌리지 못했어요. {os.path.basename(old)} 파일 이름에서 .old를 지워 주세요", manual=True)


def report_ready():
    try:
        with open(ready_path(), "w", encoding="utf-8") as f:
            f.write(BUILD)
    except OSError:
        log.exception("could not report the start")


def cleanup():
    """Delete what an update left behind. The old exe stays locked until its process is gone."""
    _remove(ready_path())
    for path in (new_path(), old_path()):
        for _ in range(60):
            if _remove(path):
                break
            time.sleep(1)
