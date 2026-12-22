"""Read-only access to a named Windows shared memory block (does not create it)."""

from __future__ import annotations

import ctypes
import sys

FILE_MAP_READ = 0x0004


class SharedMemoryReader:
    """Copies a game's named mapping into a ctypes structure.

    The mapping is opened and released on every read. Windows keeps a mapping alive while
    anyone holds it, so holding on to it would make a game that has exited look like it is
    still running (with its last data frozen).
    """

    def __init__(self, name: str, struct_type):
        self.name = name
        self.struct_type = struct_type
        self.size = ctypes.sizeof(struct_type)
        self._k32 = None

    def _kernel32(self):
        if self._k32 is None:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.OpenFileMappingW.restype = ctypes.c_void_p
            k32.OpenFileMappingW.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_wchar_p]
            k32.MapViewOfFile.restype = ctypes.c_void_p
            k32.MapViewOfFile.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_size_t]
            k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
            k32.CloseHandle.argtypes = [ctypes.c_void_p]
            self._k32 = k32
        return self._k32

    def read(self):
        """Return a private copy of the block, or None if the game isn't publishing it."""
        if sys.platform != "win32":
            return None
        k32 = self._kernel32()
        handle = k32.OpenFileMappingW(FILE_MAP_READ, False, self.name)
        if not handle:
            return None
        try:
            view = k32.MapViewOfFile(handle, FILE_MAP_READ, 0, 0, 0)
            if not view:
                return None
            try:
                return self.struct_type.from_buffer_copy(ctypes.string_at(view, self.size))
            except (OSError, ValueError):
                return None
            finally:
                k32.UnmapViewOfFile(view)
        finally:
            k32.CloseHandle(handle)


def text(raw) -> str:
    """Decode a fixed C char array."""
    data = bytes(raw).split(b"\0", 1)[0]
    for enc in ("utf-8", "cp1252"):
        try:
            return data.decode(enc).strip()
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace").strip()
