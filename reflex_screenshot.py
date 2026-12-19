"""stormrider-mcp screenshots for the user: a PNG in the local Pictures folder and a copy in the clipboard.

The picture is for the user only. The agent that asked for it gets the file path, never the picture.
"""

from __future__ import annotations

import ctypes
import io
import os
import time
from pathlib import Path


def folder() -> Path:
    """Pictures in the home folder itself, not the known folder: that one may be synchronised to OneDrive."""
    return Path.home() / "Pictures" / "Stormrider"


def to_clipboard(img) -> bool:
    if os.name != "nt":
        return False
    from ctypes import wintypes as w
    u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    k.GlobalAlloc.restype, k.GlobalAlloc.argtypes = w.HGLOBAL, [w.UINT, ctypes.c_size_t]
    k.GlobalLock.restype, k.GlobalLock.argtypes = ctypes.c_void_p, [w.HGLOBAL]
    k.GlobalUnlock.argtypes = k.GlobalFree.argtypes = [w.HGLOBAL]
    u.OpenClipboard.argtypes = [w.HWND]
    u.SetClipboardData.restype, u.SetClipboardData.argtypes = w.HANDLE, [w.UINT, w.HANDLE]
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "BMP")
    data = buf.getvalue()[14:]  # a DIB is a BMP without the file header
    for _ in range(10):  # another program may have the clipboard open for a moment
        if u.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        mem = k.GlobalAlloc(2, len(data))  # GMEM_MOVEABLE
        at = k.GlobalLock(mem) if mem else None
        if not at:
            return False
        ctypes.memmove(at, data, len(data))
        k.GlobalUnlock(mem)
        u.EmptyClipboard()
        if not u.SetClipboardData(8, mem):  # CF_DIB; the clipboard owns the memory from here on
            k.GlobalFree(mem)
            return False
        return True
    finally:
        u.CloseClipboard()


def save(img) -> dict:
    d = folder()
    d.mkdir(parents=True, exist_ok=True)
    name = time.strftime("Stormrider %Y-%m-%d %H-%M-%S")
    path = next(p for p in (d / f"{name}{n}.png" for n in [""] + [f" ({i})" for i in range(2, 1000)]) if not p.exists())
    img.save(path)
    return {"ok": True, "saved_to": str(path), "size": list(img.size), "clipboard": to_clipboard(img)}
