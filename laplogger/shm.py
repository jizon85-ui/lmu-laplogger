"""Read-only access to a named Windows shared memory block (does not create it)."""

from __future__ import annotations

import ctypes
import sys

FILE_MAP_READ = 0x0004


class SharedMemoryReader:
    """Opens an existing named mapping and copies it into a ctypes structure."""

    def __init__(self, name: str, struct_type):
        self.name = name
        self.struct_type = struct_type
        self.size = ctypes.sizeof(struct_type)
        self._handle = None
        self._view = None

    def _open(self) -> bool:
        if sys.platform != "win32":
            return False
        k32 = ctypes.windll.kernel32
        k32.OpenFileMappingW.restype = ctypes.c_void_p
        k32.OpenFileMappingW.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_wchar_p]
        k32.MapViewOfFile.restype = ctypes.c_void_p
        k32.MapViewOfFile.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_size_t]
        handle = k32.OpenFileMappingW(FILE_MAP_READ, False, self.name)
        if not handle:
            return False
        view = k32.MapViewOfFile(handle, FILE_MAP_READ, 0, 0, 0)
        if not view:
            k32.CloseHandle(ctypes.c_void_p(handle))
            return False
        self._handle, self._view = handle, view
        return True

    def close(self) -> None:
        if sys.platform != "win32":
            return
        k32 = ctypes.windll.kernel32
        if self._view:
            k32.UnmapViewOfFile(ctypes.c_void_p(self._view))
        if self._handle:
            k32.CloseHandle(ctypes.c_void_p(self._handle))
        self._handle = self._view = None

    def read(self):
        """Return a private copy of the block, or None if the game isn't publishing it."""
        if not self._view and not self._open():
            return None
        try:
            return self.struct_type.from_buffer_copy(ctypes.string_at(self._view, self.size))
        except (OSError, ValueError):
            self.close()
            return None


def text(raw) -> str:
    """Decode a fixed C char array."""
    data = bytes(raw).split(b"\0", 1)[0]
    for enc in ("utf-8", "cp1252"):
        try:
            return data.decode(enc).strip()
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace").strip()
