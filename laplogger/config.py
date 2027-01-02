"""Settings stored in %APPDATA%\\LMU_LapLogger."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass

from .build_info import TEST

# folder of the settings, and name of the autostart entry
APP_NAME = "LMU_LapLogger" + ("_Test" if TEST else "")
APP_TITLE = "랩타임 자동 기록기" + (" (시험용)" if TEST else "")
VERSION = "3.2.0"
FILE = "file:"  # start of a target that is an Excel file
GSHEET = "gsheet:"  # start of a target that is a Google sheet this app made itself (its id follows)
SERVER_VERSION = 6  # server/Code.gs ping version this app expects


def write_json(path: str, data, indent: int = 1):
    """Write to a temp file and swap it in, so a crash can't leave a half-written file."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=indent)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def data_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    path = os.path.join(base, APP_NAME)
    os.makedirs(path, exist_ok=True)
    return path


def config_path() -> str:
    return os.path.join(data_dir(), "config.json")


def pending_path() -> str:
    return os.path.join(data_dir(), "pending.json")


def ref_path() -> str:
    """Last good copy of the public reference laps (file mode only)."""
    return os.path.join(data_dir(), "reference.json")


def documents_dir() -> str:
    """The user's Documents folder, also when OneDrive has moved it."""
    if sys.platform == "win32":
        import ctypes

        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and os.path.isdir(buf.value):  # CSIDL_PERSONAL
            return buf.value
    path = os.path.join(os.path.expanduser("~"), "Documents")
    return path if os.path.isdir(path) else os.path.expanduser("~")


def log_path() -> str:
    return os.path.join(data_dir(), "laplogger.log")


@dataclass
class Config:
    url: str = ""
    secret: str = ""
    start_hidden: bool = False
    sound: bool = True  # session best
    sound_index: int = 0
    pb_sound: bool = True  # personal best (beats the sheet record)
    pb_sound_index: int = 0
    mode: str = "sheet"  # "google": sheet google_sheet, "sheet": Apps Script web app at url, "file": Excel file at file_path
    file_path: str = ""
    google_sheet: str = ""  # id of the sheet the app made; its sign-in is kept by google_auth, never here

    @property
    def is_file(self) -> bool:
        return self.mode == "file"

    @property
    def is_google(self) -> bool:
        return self.mode == "google"

    @property
    def target(self) -> str:
        """Where the records go: a web app address, "file:" + path, "gsheet:" + id, or "" when nothing is set up yet."""
        if self.is_google:
            return GSHEET + self.google_sheet if self.google_sheet else ""
        if self.is_file:
            return FILE + self.file_path if self.file_path else ""
        return self.url

    @classmethod
    def load(cls) -> "Config":
        try:
            with open(config_path(), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return cls()
        out = cls()
        if isinstance(data, dict):
            for name in cls.__dataclass_fields__:
                if type(data.get(name)) is type(getattr(out, name)):  # skip missing or damaged values
                    setattr(out, name, data[name])
        return out

    def save(self):
        write_json(config_path(), asdict(self), indent=2)


# ---- Windows autostart (HKCU Run key)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def exe_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --tray'
    return f'"{sys.executable}" "{os.path.abspath(sys.argv[0])}" --tray'


def autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_NAME)
            return True
    except OSError:
        return False


def set_autostart(on: bool):
    if sys.platform != "win32":
        return
    import winreg
    # a fresh Windows account may not have this key yet
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, exe_command())
        else:
            try:
                winreg.DeleteValue(k, APP_NAME)
            except OSError:
                pass
