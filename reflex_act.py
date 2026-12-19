"""stormrider-mcp act — hands for harnesses without their own (click/type/hotkey/scroll/drag/focus).

Two layers:
  1. UI Automation patterns on a tree id from reflex_tree:
     Invoke / Toggle / SelectionItem.Select / Value.SetValue
  2. SendInput fallback at bbox centre (or explicit x,y):
     click, double_click, right_click, type (unicode), hotkey, scroll, drag
     (drag holds the button down across interpolated moves — needed for Paint etc.)

Every action runs DPI-aware (per-monitor v2). Safety (mode gate, confirmation
for risky labels, event log) lives in the hub; this module only executes.
"""

from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes
from typing import Any, Dict, List, Optional, Tuple

IS_WINDOWS = sys.platform == "win32"

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79

_VK = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "cmd": 0x5B,
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "space": 0x20,
    "backspace": 0x08, "del": 0x2E, "delete": 0x2E, "ins": 0x2D, "insert": 0x2D,
    "home": 0x24, "end": 0x23, "pgup": 0x21, "pageup": 0x21, "pagedown": 0x22, "pgdn": 0x22,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "pause": 0x13, "capslock": 0x14,
    "printscreen": 0x2C, "minus": 0xBD, "plus": 0xBB, "comma": 0xBC, "period": 0xBE,
    "slash": 0xBF, "backslash": 0xDC, "semicolon": 0xBA, "quote": 0xDE,
    "bracketleft": 0xDB, "bracketright": 0xDD, "grave": 0xC0,
}
for _i in range(1, 13):
    _VK[f"f{_i}"] = 0x6F + _i
_EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x2C, 0x5B, 0x5C, 0x5D, 0x90, 0xA3, 0xA5}

if IS_WINDOWS:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_void_p)]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_void_p)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("_pad", ctypes.c_byte * 32)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    _user32.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(_INPUT), ctypes.c_int]
    _user32.SendInput.restype = ctypes.c_uint
    _user32.MapVirtualKeyW.argtypes = [ctypes.c_uint, ctypes.c_uint]
    _user32.MapVirtualKeyW.restype = ctypes.c_uint
    _user32.VkKeyScanW.argtypes = [wintypes.WCHAR]
    _user32.VkKeyScanW.restype = ctypes.c_short
    _user32.VkKeyScanExW.argtypes = [wintypes.WCHAR, ctypes.c_void_p]
    _user32.VkKeyScanExW.restype = ctypes.c_short
    _user32.MapVirtualKeyExW.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]
    _user32.MapVirtualKeyExW.restype = ctypes.c_uint
    _user32.GetKeyboardLayout.argtypes = [wintypes.DWORD]
    _user32.GetKeyboardLayout.restype = ctypes.c_void_p
    _user32.GetKeyState.argtypes = [ctypes.c_int]
    _user32.GetKeyState.restype = ctypes.c_short
    _user32.ToUnicodeEx.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_ubyte), wintypes.LPWSTR,
                                    ctypes.c_int, ctypes.c_uint, ctypes.c_void_p]
    _user32.ToUnicodeEx.restype = ctypes.c_int
    _user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _user32.GetForegroundWindow.restype = ctypes.c_void_p
    _user32.GetWindowTextW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    _user32.BringWindowToTop.argtypes = [ctypes.c_void_p]
    _user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    _user32.IsIconic.argtypes = [ctypes.c_void_p]
    _user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD


def set_dpi_aware() -> None:
    if not IS_WINDOWS:
        return
    try:
        fn = _user32.SetThreadDpiAwarenessContext
        fn.restype = wintypes.HANDLE
        fn.argtypes = [wintypes.HANDLE]
        fn(wintypes.HANDLE(-4))
    except Exception:
        pass


# --------------------------------------------------------------------------
# Raw input helpers
# --------------------------------------------------------------------------

def _send(inp: "_INPUT") -> bool:
    return bool(_user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT)))


def _mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> bool:
    inp = _INPUT(type=INPUT_MOUSE)
    inp.u.mi = _MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, None)
    return _send(inp)


def _move_abs(x: float, y: float) -> None:
    vx = _user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    vy = _user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    vw = max(2, _user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
    vh = max(2, _user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
    nx = int(round((x - vx) * 65535.0 / (vw - 1)))
    ny = int(round((y - vy) * 65535.0 / (vh - 1)))
    _mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny)


def _send_vk(vk: int, up: bool = False, scan: Optional[int] = None) -> None:
    if scan is None:
        scan = int(_user32.MapVirtualKeyW(vk, 0))
    flags = KEYEVENTF_KEYUP if up else 0
    if vk in _EXTENDED:
        flags |= KEYEVENTF_EXTENDEDKEY
    inp = _INPUT(type=INPUT_KEYBOARD)
    inp.u.ki = _KEYBDINPUT(vk, scan, flags, 0, None)
    _send(inp)


def _tap_vk(vk: int, hold_s: float = 0.01) -> None:
    _send_vk(vk, False)
    time.sleep(hold_s)
    _send_vk(vk, True)


# --------------------------------------------------------------------------
# Public actions
# --------------------------------------------------------------------------

def click(x: float, y: float, button: str = "left", double: bool = False) -> Dict[str, Any]:
    set_dpi_aware()
    down = MOUSEEVENTF_RIGHTDOWN if button == "right" else MOUSEEVENTF_LEFTDOWN
    up = MOUSEEVENTF_RIGHTUP if button == "right" else MOUSEEVENTF_LEFTUP
    _move_abs(x, y)
    time.sleep(0.03)
    _mouse(down)
    time.sleep(0.035)
    _mouse(up)
    if double:
        time.sleep(0.07)
        _mouse(down)
        time.sleep(0.035)
        _mouse(up)
    return {"ok": True, "method": "sendinput_click", "x": x, "y": y}


def drag(x1: float, y1: float, x2: float, y2: float, duration_ms: int = 500, steps: int = 24) -> Dict[str, Any]:
    """Press, move with interpolated points while the button stays down, release."""
    set_dpi_aware()
    duration_ms = max(120, int(duration_ms))
    steps = max(4, min(int(steps), 120))
    _move_abs(x1, y1)
    time.sleep(0.05)
    _mouse(MOUSEEVENTF_LEFTDOWN)
    time.sleep(0.05)
    try:
        for i in range(1, steps + 1):
            t = i / steps
            _move_abs(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t)
            time.sleep((duration_ms / 1000.0) / steps)
        time.sleep(0.06)
    finally:
        _mouse(MOUSEEVENTF_LEFTUP)
    return {"ok": True, "method": "sendinput_drag", "from": [x1, y1], "to": [x2, y2], "steps": steps, "duration_ms": duration_ms}


def scroll(direction: str = "down", amount: int = 3, x: Optional[float] = None, y: Optional[float] = None) -> Dict[str, Any]:
    set_dpi_aware()
    if x is not None and y is not None:
        _move_abs(x, y)
        time.sleep(0.03)
    steps = max(1, min(int(amount), 50))
    delta = -120 if direction.lower() in ("down", "unten") else 120
    for _ in range(steps):
        _mouse(MOUSEEVENTF_WHEEL, 0, 0, delta)
        time.sleep(0.035)
    return {"ok": True, "method": "sendinput_wheel", "direction": direction, "amount": steps}


def _parse_key(token: str) -> Tuple[int, bool]:
    t = token.strip().lower()
    if t in _VK:
        return _VK[t], False
    if len(t) == 1:
        ch = t.upper()
        if "A" <= ch <= "Z" or "0" <= ch <= "9":
            return ord(ch), False
        v = _user32.VkKeyScanW(t)
        if v != -1:
            return v & 0xFF, bool((v >> 8) & 1)
    raise ValueError(f"unknown key: {token!r}")


def hotkey(keys: Any) -> Dict[str, Any]:
    set_dpi_aware()
    if isinstance(keys, str):
        tokens = [k for k in keys.replace("-", "+").split("+") if k.strip()]
    else:
        tokens = list(keys)
    parsed = []
    for tok in tokens:
        vk, needs_shift = _parse_key(str(tok))
        parsed.append((vk, needs_shift))
    if not parsed:
        raise ValueError("no keys")
    pressed: List[int] = []
    try:
        if any(ns for _, ns in parsed) and not any(vk == 0x10 for vk, _ in parsed):
            _send_vk(0x10, False)
            pressed.append(0x10)
        for vk, _ in parsed:
            _send_vk(vk, False)
            pressed.append(vk)
            time.sleep(0.012)
        time.sleep(0.02)
    finally:
        for vk in reversed(pressed):
            _send_vk(vk, True)
            time.sleep(0.008)
    return {"ok": True, "method": "sendinput_hotkey", "keys": "+".join(str(t) for t in tokens)}


_VK_SHIFT, _VK_CONTROL, _VK_MENU, _VK_CAPITAL, _VK_ALTGR = 0x10, 0x11, 0x12, 0x14, 0xA5
_VK_UNASSIGNED = 0xE8
_SHIFT_BIT, _ALTGR_BITS = 1, 6  # VkKeyScanEx shift state: 1 = Shift, 2 = Ctrl, 4 = Alt; Ctrl+Alt = AltGr
_IME_LANGS = {0x04, 0x11, 0x12, 0x2A}  # Chinese, Japanese, Korean, Vietnamese: real keys would start a composition


def _foreground_layout() -> int:
    """Keyboard layout of the window the keys go to (0 = unknown)."""
    fg = _user32.GetForegroundWindow()
    tid = _user32.GetWindowThreadProcessId(ctypes.c_void_p(fg), None) if fg else 0
    return int(_user32.GetKeyboardLayout(tid) or 0) if tid else 0


def _char_key(ch: str, layout: int, caps: bool = False) -> Optional[Tuple[int, int, int]]:
    """(vk, scan, shift state) of the key press that gives exactly `ch` on this layout, or None if no single one does."""
    if len(ch) != 1 or ord(ch) > 0xFFFF or not ch.isprintable() or not layout or (layout & 0x3FF) in _IME_LANGS:
        return None
    found = _user32.VkKeyScanExW(ch, layout)
    if found == -1:
        return None
    vk, mods = found & 0xFF, (found >> 8) & 0xFF
    if mods & ~_SHIFT_BIT not in (0, _ALTGR_BITS):  # Ctrl or Alt alone is a shortcut, not a character
        return None
    scan = int(_user32.MapVirtualKeyExW(vk, 0, layout))
    # Caps Lock may swap the case, and a dead key (^ on a German keyboard) gives nothing until the next key: ask Windows.
    for m in ((mods, mods ^ _SHIFT_BIT) if caps else (mods,)):
        state = (ctypes.c_ubyte * 256)()
        state[_VK_CAPITAL] = 1 if caps else 0
        if m & _SHIFT_BIT:
            state[_VK_SHIFT] = 0x80
        if m & _ALTGR_BITS:
            state[_VK_CONTROL] = state[_VK_MENU] = 0x80
        buf = ctypes.create_unicode_buffer(8)
        # flag 4: leave the keyboard state of the system alone
        if _user32.ToUnicodeEx(vk, scan, state, buf, len(buf), 4, layout) == 1 and buf[0] == ch:
            return vk, scan, m
    return None


def _press_char(vk: int, scan: int, mods: int) -> None:
    held = ([_VK_SHIFT] if mods & _SHIFT_BIT else []) + ([_VK_ALTGR] if mods & _ALTGR_BITS else [])
    pressed: List[int] = []
    try:
        for m in held:
            pressed.append(m)
            _send_vk(m, False)
        _send_vk(vk, False, scan)
        _send_vk(vk, True, scan)
    finally:
        for m in reversed(pressed):
            _send_vk(m, True)


def _send_unicode(ch: str) -> None:
    data = ch.encode("utf-16-le")
    for i in range(0, len(data), 2):
        unit = int.from_bytes(data[i:i + 2], "little")
        for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
            inp = _INPUT(type=INPUT_KEYBOARD)
            inp.u.ki = _KEYBDINPUT(0, unit, flags, 0, None)
            _send(inp)


def type_text(text: str, per_char_s: float = 0.006) -> Dict[str, Any]:
    """Type with real key presses; programs with their own input handling (Blender, many games) ignore Unicode input.
    Characters the keyboard layout has no single key press for (emoji, other scripts) are still sent as Unicode."""
    set_dpi_aware()
    layout = _foreground_layout()
    caps = bool(_user32.GetKeyState(_VK_CAPITAL) & 1)
    n = as_unicode = 0
    for ch in str(text):
        if ch == "\n":
            _tap_vk(0x0D)
        elif ch == "\t":
            _tap_vk(0x09)
        elif ch == "\r":
            continue
        else:
            key = _char_key(ch, layout, caps)
            if key:
                _press_char(*key)
            else:
                _send_unicode(ch)
                as_unicode += 1
        n += 1
        if per_char_s:
            time.sleep(per_char_s)
    res: Dict[str, Any] = {"ok": True, "method": "sendinput_type", "chars": n}
    if as_unicode:
        res["unicode_chars"] = as_unicode  # some programs ignore these
    return res


def focus_window(hwnd: int) -> Dict[str, Any]:
    set_dpi_aware()
    h = ctypes.c_void_p(int(hwnd))
    minimized = bool(_user32.IsIconic(h))
    if minimized:  # only then: SW_RESTORE would also shrink a maximized window
        _user32.ShowWindow(h, 9)
    fg = int(_user32.GetForegroundWindow() or 0)
    if fg == int(hwnd) and not minimized:
        return {"ok": True, "method": "already_in_front", "hwnd": int(hwnd), "foreground": fg}
    cur_tid = _kernel32.GetCurrentThreadId()
    fg_tid = _user32.GetWindowThreadProcessId(ctypes.c_void_p(fg), None) if fg else 0
    tgt_tid = _user32.GetWindowThreadProcessId(h, None)
    attached = []
    for tid in {fg_tid, tgt_tid}:
        if tid and tid != cur_tid:
            try:
                if _user32.AttachThreadInput(cur_tid, tid, True):
                    attached.append(tid)
            except Exception:
                pass
    try:
        # Alt unlocks SetForegroundWindow for background processes. Alt alone would also open the menu bar, which then
        # swallows the first typed character; an unassigned key in between prevents that.
        _send_vk(_VK_MENU, False)
        _tap_vk(_VK_UNASSIGNED)
        _send_vk(_VK_MENU, True)
        _user32.BringWindowToTop(h)
        ok = bool(_user32.SetForegroundWindow(h))
    finally:
        for tid in attached:
            try:
                _user32.AttachThreadInput(cur_tid, tid, False)
            except Exception:
                pass
    now = int(_user32.GetForegroundWindow() or 0)
    return {"ok": now == int(hwnd), "method": "setforegroundwindow", "hwnd": int(hwnd), "foreground": now}


def foreground_title() -> str:
    if not IS_WINDOWS:
        return ""
    try:
        h = int(_user32.GetForegroundWindow() or 0)
        if not h:
            return ""
        buf = ctypes.create_unicode_buffer(512)
        _user32.GetWindowTextW(ctypes.c_void_p(h), buf, 512)
        return buf.value
    except Exception:
        return ""


# --------------------------------------------------------------------------
# UIA patterns on a tree id
# --------------------------------------------------------------------------

_ITEM_ROLES = ("ListItemControl", "DataItemControl", "TreeItemControl")


def try_uia_click(ctrl, double: bool = False) -> Optional[str]:
    """Click through UI Automation. For list/tree items a click selects (like a mouse click) and a double click opens
    (Invoke = the item's default action); for buttons, checkboxes etc. a click invokes/toggles."""
    try:
        item = (ctrl.ControlTypeName or "") in _ITEM_ROLES
    except Exception:
        item = False
    invoke, toggle = ("GetInvokePattern", "Invoke", "invoke"), ("GetTogglePattern", "Toggle", "toggle")
    select, expand = ("GetSelectionItemPattern", "Select", "select"), ("GetExpandCollapsePattern", "Expand", "expand")
    if double:
        order = (invoke,) if item else ()
    else:
        order = (select, toggle, expand) if item else (invoke, toggle, select, expand)
    for getter, call, name in order:
        try:
            g = getattr(ctrl, getter, None)
            if g is None:
                continue
            pat = g()
            if pat is None:
                continue
            getattr(pat, call)(waitTime=0)  # the library sleeps 0.5 s by default; the hub's settle wait does that job
            return name
        except Exception:
            continue
    return None


def try_uia_set_value(ctrl, text: str) -> Optional[str]:
    try:
        pat = ctrl.GetValuePattern()
        if pat is None:
            return None
        pat.SetValue(str(text), waitTime=0)
        return "value"
    except Exception:
        return None


def try_uia_focus(ctrl) -> bool:
    try:
        ctrl.SetFocus()
        return True
    except Exception:
        return False
