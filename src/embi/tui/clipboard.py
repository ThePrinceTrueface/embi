"""OS clipboard access for the interactive TUI.

Textual's ``Input`` pastes from an internal clipboard that is only populated by
the app itself. On Windows we can read and write the real system clipboard via
``ctypes`` so ``Ctrl+V`` works with text copied from other applications, even in
legacy consoles that do not send bracketed paste events.
"""

from __future__ import annotations

import ctypes
import os
import time

_IS_WINDOWS = os.name == "nt"

_CF_UNICODETEXT = 13
_GMEM_MOVEABLE = 0x0002
_MAX_ATTEMPTS = 5
_RETRY_DELAY = 0.02


def _open_clipboard() -> bool:
    """Open the Windows clipboard, retrying briefly while another app holds it."""
    for _ in range(_MAX_ATTEMPTS):
        if ctypes.windll.user32.OpenClipboard(None):
            return True
        time.sleep(_RETRY_DELAY)
    return False


def get_clipboard_text() -> str:
    """Return the Windows clipboard text, or an empty string if unavailable."""
    if not _IS_WINDOWS:
        return ""

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.GetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]

    if not _open_clipboard():
        return ""
    try:
        handle = user32.GetClipboardData(_CF_UNICODETEXT)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return ""
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)
    except OSError:
        return ""
    finally:
        user32.CloseClipboard()


def set_clipboard_text(text: str) -> bool:
    """Copy text to the Windows clipboard. Returns True on success."""
    if not _IS_WINDOWS:
        return False

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]

    if not _open_clipboard():
        return False
    try:
        user32.EmptyClipboard()
        buffer = ctypes.create_unicode_buffer(text)
        size = ctypes.sizeof(buffer)
        handle = kernel32.GlobalAlloc(_GMEM_MOVEABLE, size)
        if not handle:
            return False
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return False
        try:
            ctypes.memmove(pointer, buffer, size)
        finally:
            kernel32.GlobalUnlock(handle)
        return bool(user32.SetClipboardData(_CF_UNICODETEXT, handle))
    except OSError:
        return False
    finally:
        user32.CloseClipboard()
