"""stormrider-mcp motor — app-agnostic mouse control at 60-240 Hz, no model in the loop.

    m = Motor(hz=120)
    m.move_to(x, y)                 # smooth minimum-jerk path, ~150-400 ms depending on distance
    m.click(x, y)                   # move + click
    m.drag((x0, y0), (x1, y1))      # press, smooth path, release
    m.path([(x, y), ...])           # one stroke through the points with the button held (drawing, sculpting, lasso):
                                    # soft start and end, gentle bends become curves, sharp corners stay corners
    m.track(get_target, duration)   # follow a moving target: get_target() -> (x, y) or None, called every tick

Safety on every tick: if the real cursor is more than `takeover_px` away from where we put it (the user
grabbed the mouse) or Esc is held, the button is released and `Takeover` is raised. `guard` (optional
callable) is checked before any input; return a string to refuse (e.g. "target window not in front").

Screen coordinates are physical pixels (process is made per-monitor DPI aware on import).
"""

from __future__ import annotations

import ctypes
import math
import threading
import time
from ctypes import wintypes
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

user32 = ctypes.windll.user32
winmm = ctypes.windll.winmm

MOVE, LDOWN, LUP, RDOWN, RUP, ABSOLUTE, VIRTUALDESK = 0x0001, 0x0002, 0x0004, 0x0008, 0x0010, 0x8000, 0x4000
MDOWN, MUP = 0x0020, 0x0040
BUTTONS = {"left": (LDOWN, LUP), "right": (RDOWN, RUP), "middle": (MDOWN, MUP)}
HOLD_KEYS = {"shift": 0x10, "ctrl": 0x11, "alt": 0x12}

CORNER_DEG = 75.0   # a sharper turn is meant as a corner; from 50 degrees if the way is straight before and after it
RAMP_S = 0.10       # time to reach full speed, like a hand
CRAWL = 0.12        # share of the speed at the ends and in corners


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


class Takeover(Exception):
    """The user moved the mouse / pressed Esc - all input stopped, button released."""


class Refused(Exception):
    """The guard refused to send input."""


Point = Tuple[float, float]


def cursor() -> Point:
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return float(p.x), float(p.y)


def min_jerk(t: float) -> float:
    return t * t * t * (10 - 15 * t + 6 * t * t)


def hold_keys(keys) -> List[str]:
    """'ctrl+shift' or ['ctrl', 'shift'] -> list; only modifier keys can be held during a mouse action."""
    names = [str(k).strip().lower() for k in (keys.replace(",", "+").split("+") if isinstance(keys, str) else keys or [])]
    names = [{"strg": "ctrl", "control": "ctrl", "umschalt": "shift"}.get(n, n) for n in names if n]
    if any(n not in HOLD_KEYS for n in names):
        raise ValueError(f"hold_keys can be {', '.join(HOLD_KEYS)}; got {keys!r}")
    return list(dict.fromkeys(names))


def _turn(a: Point, b: Point, c: Point) -> float:
    """Change of direction at b in degrees (0 = straight on, 180 = back)."""
    d = math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0])
    return abs(math.degrees((d + math.pi) % (2 * math.pi) - math.pi))


def _spline(p0: Point, p1: Point, p2: Point, p3: Point) -> List[Point]:
    """Points from p1 (exclusive) to p2 (inclusive) on a centripetal Catmull-Rom curve: no loops, no overshoot."""
    t1 = max(1e-6, math.dist(p0, p1) ** 0.5)
    t2 = t1 + max(1e-6, math.dist(p1, p2) ** 0.5)
    t3 = t2 + max(1e-6, math.dist(p2, p3) ** 0.5)
    mix = lambda a, b, ta, tb, t: ((a[0] * (tb - t) + b[0] * (t - ta)) / (tb - ta),
                                   (a[1] * (tb - t) + b[1] * (t - ta)) / (tb - ta))
    n, out = max(1, math.ceil(math.dist(p1, p2) / 2.0)), []
    for i in range(1, n):
        t = t1 + (t2 - t1) * i / n
        a1, a2, a3 = mix(p0, p1, 0.0, t1, t), mix(p1, p2, t1, t2, t), mix(p2, p3, t2, t3, t)
        out.append(mix(mix(a1, a2, 0.0, t2, t), mix(a2, a3, t1, t3, t), t1, t2, t))
    return out + [p2]


def stroke(pts: Sequence[Point], speed: float, hz: float, smooth: Optional[bool] = None) -> List[Point]:
    """The mouse positions, one per tick, of a stroke through `pts` (without the first point, with the last one).

    smooth  None: bends become curves, sharp or single turns stay corners (see CORNER_DEG); True: curve through all points;
            False: straight lines between the points.
    The speed is even along the way however dense the points are; it ramps up and down, and drops in corners and
    tight bends."""
    p: List[Point] = []
    for x, y in pts:
        if not p or math.dist(p[-1], (x, y)) > 0.01:
            p.append((float(x), float(y)))
    if len(p) < 2:
        return []
    limit = 181.0 if smooth else -1.0 if smooth is False else CORNER_DEG
    turn = [0.0] + [_turn(a, b, c) for a, b, c in zip(p, p[1:], p[2:])] + [0.0]
    corner = [True] + [turn[i] > limit or (smooth is None and turn[i] > 50 and max(turn[i - 1], turn[i + 1]) < turn[i] / 3)
                       for i in range(1, len(p) - 1)] + [True]
    ring = len(p) > 3 and math.dist(p[0], p[-1]) < 1.5 and _turn(p[-2], p[0], p[1]) <= limit  # closed and round there too
    way, stop = [p[0]], [True]          # dense points; stop = slow down here
    for i in range(len(p) - 1):
        a, b = p[i], p[i + 1]
        before = None if corner[i] else p[i - 1]
        after = None if corner[i + 1] else p[i + 2]
        if ring and i == 0:
            before = p[-2]
        if ring and i == len(p) - 2:
            after = p[1]
        if before is None and after is None:
            n = max(1, math.ceil(math.dist(a, b) / 2.0))
            new = [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(1, n)] + [b]
        else:
            new = _spline(before or (2 * a[0] - b[0], 2 * a[1] - b[1]), a, b, after or (2 * b[0] - a[0], 2 * b[1] - a[1]))
        way += new
        stop += [False] * (len(new) - 1) + [corner[i + 1]]
    # speed allowed at every point, then no faster braking/accelerating than `acc` (forwards and backwards)
    acc, slow = speed / RAMP_S, max(30.0, CRAWL * speed)
    seg = [math.dist(a, b) for a, b in zip(way, way[1:])]
    v = [min(slow, speed) if s else float(speed) for s in stop]
    for i in range(1, len(way) - 1):
        if not stop[i] and seg[i - 1] + seg[i] > 1e-6:
            bend = math.radians(_turn(way[i - 1], way[i], way[i + 1])) / ((seg[i - 1] + seg[i]) / 2)
            if bend > 1e-6:
                v[i] = max(min(slow, speed), min(v[i], math.sqrt(acc / bend)))
    for i in range(1, len(v)):
        v[i] = min(v[i], math.sqrt(v[i - 1] ** 2 + 2 * acc * seg[i - 1]))
    for i in range(len(v) - 2, -1, -1):
        v[i] = min(v[i], math.sqrt(v[i + 1] ** 2 + 2 * acc * seg[i]))
    at, t = [0.0], 0.0                  # time at which each point is reached
    for i, d in enumerate(seg):
        t += 2 * d / (v[i] + v[i + 1])
        at.append(t)
    n, out, k = max(1, round(t * hz)), [], 0
    for i in range(1, n):
        now = t * i / n
        while at[k + 1] < now:
            k += 1
        f = (now - at[k]) / max(1e-9, at[k + 1] - at[k])
        out.append((way[k][0] + (way[k + 1][0] - way[k][0]) * f, way[k][1] + (way[k + 1][1] - way[k][1]) * f))
    return out + [p[-1]]


class Motor:
    def __init__(self, hz: float = 120.0, takeover_px: float = 12.0, guard: Optional[Callable[[], Optional[str]]] = None):
        self.hz = hz
        self.dt = 1.0 / hz
        self.takeover_px = takeover_px
        self.guard = guard
        self.stats = {"ticks": 0, "late": 0, "max_gap_ms": 0.0}
        self._last: Optional[Point] = None
        self._down = 0               # flag that releases the button we hold
        self._keys: List[str] = []   # modifier keys we hold
        self._next = 0.0
        self._prev_tick = None
        self._vx, self._vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
        self._vw, self._vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)

    # ---------------------------------------------------------------- low level
    def __enter__(self):
        winmm.timeBeginPeriod(1)
        return self

    def __exit__(self, *exc):
        self.release()
        winmm.timeEndPeriod(1)

    def _send(self, x: float, y: float, flags: int = 0) -> None:
        nx = int(round((x - self._vx) * 65535 / (self._vw - 1)))
        ny = int(round((y - self._vy) * 65535 / (self._vh - 1)))
        inp = INPUT(type=0)
        inp.mi = MOUSEINPUT(nx, ny, 0, MOVE | ABSOLUTE | VIRTUALDESK | flags, 0, 0)
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        self._last = (x, y)

    def _key(self, name: str, up: bool) -> None:
        inp = INPUT(type=1)
        vk = HOLD_KEYS[name]
        inp.ki = KEYBDINPUT(vk, user32.MapVirtualKeyW(vk, 0), 2 if up else 0, 0, 0)
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def _hold(self, keys) -> None:
        for k in hold_keys(keys):
            self._keys.append(k)
            self._key(k, False)
        if self._keys:
            time.sleep(0.03)

    def _check(self) -> None:
        if user32.GetAsyncKeyState(0x1B) & 0x8000:
            self.release()
            raise Takeover("Esc pressed")
        if self._last is not None:
            cx, cy = cursor()
            if math.hypot(cx - self._last[0], cy - self._last[1]) > self.takeover_px:
                self.release()
                raise Takeover(f"user moved the mouse ({cx:.0f},{cy:.0f} vs {self._last[0]:.0f},{self._last[1]:.0f})")

    def _guard(self) -> None:
        if self.guard:
            why = self.guard()
            if why:
                self.release()
                raise Refused(why)

    def _tick(self) -> None:
        """Wait for the next tick on a fixed clock (coarse sleep, fine spin)."""
        now = time.perf_counter()
        if self._next == 0.0 or now - self._next > 0.25:
            self._next = now
        while True:
            rem = self._next - time.perf_counter()
            if rem <= 0:
                break
            if rem > 0.002:
                time.sleep(rem - 0.0015)
        now = time.perf_counter()
        if now - self._next > self.dt * 0.5:
            self.stats["late"] += 1
        if self._prev_tick is not None:
            self.stats["max_gap_ms"] = max(self.stats["max_gap_ms"], (now - self._prev_tick) * 1000)
        self._prev_tick = now
        self._next = max(self._next + self.dt, now - self.dt)
        self.stats["ticks"] += 1

    def _begin(self) -> None:
        """New motion: restart the tick clock so pauses between motions don't count as jitter."""
        self._next = 0.0
        self._prev_tick = None

    def release(self) -> None:
        if self._down and self._last:
            self._send(*self._last, self._down)
        self._down = 0
        while self._keys:
            self._key(self._keys.pop(), True)

    # ---------------------------------------------------------------- moves
    def move_to(self, x: float, y: float, duration: Optional[float] = None) -> None:
        self._guard()
        self._begin()
        if not self._down:  # the user may have moved the mouse since the last motion (e.g. during a pause)
            self._last = cursor()
        start = self._last
        dist = math.hypot(x - start[0], y - start[1])
        if duration is None:  # Fitts-like: 120 ms + distance term, capped
            duration = min(0.45, 0.12 + 0.00018 * dist)
        n = max(1, int(round(duration * self.hz)))
        for i in range(1, n + 1):
            self._tick()
            self._check()
            s = min_jerk(i / n)
            self._send(start[0] + (x - start[0]) * s, start[1] + (y - start[1]) * s)

    def click(self, x: float, y: float, button: str = "left", double: bool = False, keys=None) -> None:
        hold_keys(keys)
        self.move_to(x, y)
        self._check()
        self._guard()
        down, up = BUTTONS[button]
        try:
            self._hold(keys)
            for _ in range(2 if double else 1):
                self._send(x, y, down)
                time.sleep(0.02)
                self._send(x, y, up)
                time.sleep(0.04)
        finally:
            self.release()

    def path(self, pts: Sequence[Point], speed: float = 1200.0, hold: bool = True, smooth: Optional[bool] = None,
             button: str = "left", keys=None) -> None:
        """One stroke through `pts` at up to `speed` px/s (see stroke()), with the button and modifier keys held."""
        if not pts:
            return
        down, up = BUTTONS[button]
        hold_keys(keys)
        way = stroke(pts, max(20.0, float(speed)), self.hz, smooth)
        self.move_to(*pts[0])
        self._guard()
        try:
            self._hold(keys)
            if hold:
                self._send(*pts[0], down)
                self._down = up
                time.sleep(0.03)
            self._begin()
            for x, y in way:
                self._tick()
                self._check()
                self._send(x, y)
            if hold:
                time.sleep(0.03)
        finally:
            self.release()

    def drag(self, a: Point, b: Point, speed: float = 900.0, button: str = "left", keys=None) -> None:
        self.path([a, b], speed=speed, hold=True, button=button, keys=keys)

    def track(self, get_target: Callable[[], Optional[Point]], duration: float, gain: float = 0.35) -> List[float]:
        """Follow a moving target for `duration` s. Returns per-tick distance to the target (px)."""
        self._guard()
        if self._last is None:
            self._last = cursor()
        errs = []
        self._begin()
        t_end = time.perf_counter() + duration
        while time.perf_counter() < t_end:
            self._tick()
            self._check()
            tgt = get_target()
            if tgt is None:
                continue
            x, y = self._last
            errs.append(math.hypot(tgt[0] - x, tgt[1] - y))
            self._send(x + (tgt[0] - x) * gain, y + (tgt[1] - y) * gain)
        return errs


# ---------------------------------------------------------------- motor in its own process
# Measured (bench/motor_jitter.py): in-process, a screen-grab thread holds the GIL for 30-90 ms and the
# 120 Hz clock stalls (24 % late ticks, gaps up to 99 ms; thread priority doesn't help). In its own process
# the motor keeps 8.33 ms ticks (max 8.35 ms) with the same grab load. So the hub should drive this.

def _boost() -> None:
    k32 = ctypes.windll.kernel32
    k32.SetPriorityClass(k32.GetCurrentProcess(), 0x00008000)  # ABOVE_NORMAL_PRIORITY_CLASS
    k32.SetThreadPriority(k32.GetCurrentThread(), 15)          # THREAD_PRIORITY_TIME_CRITICAL


def _worker(conn, target, hz, takeover_px, fg_hwnd) -> None:
    _boost()

    def guard():
        if fg_hwnd.value and user32.GetForegroundWindow() != fg_hwnd.value:
            return "target window not in front"
        return None

    def get_target():
        with target.get_lock():
            return (target[0], target[1]) if target[2] > 0 else None

    with Motor(hz=hz, takeover_px=takeover_px, guard=guard) as m:
        while True:
            msg = conn.recv()
            if msg is None:
                break
            op, args, kw = msg
            try:
                if op == "track":
                    out = m.track(get_target, *args, **kw)
                elif op == "stats":
                    out = dict(m.stats)
                else:
                    out = getattr(m, op)(*args, **kw)
                conn.send(("ok", out))
            except (Takeover, Refused) as e:
                m._last = None  # next command starts from the real cursor
                conn.send((type(e).__name__, str(e)))
            except Exception as e:  # pragma: no cover
                conn.send(("error", repr(e)))


class MotorProcess:
    """Same API as Motor (move_to/click/drag/path/track/stats), running in a boosted child process.

    guard: only `hwnd` (input allowed only while that window is in front) - set via .require_foreground(hwnd).
    track(): feed the moving target with .set_target(x, y) / .set_target(None) from any thread.
    """

    def __init__(self, hz: float = 120.0, takeover_px: float = 12.0):
        import multiprocessing as mp
        ctx = mp.get_context("spawn")
        self._target = ctx.Array("d", [0.0, 0.0, 0.0])
        self._fg = ctx.Value("q", 0)
        self._conn, child = ctx.Pipe()
        self._p = ctx.Process(target=_worker, args=(child, self._target, hz, takeover_px, self._fg), daemon=True)
        self._p.start()
        self._lock = threading.Lock()

    def require_foreground(self, hwnd: Optional[int]) -> None:
        self._fg.value = int(hwnd or 0)

    def set_target(self, p: Optional[Point]) -> None:
        with self._target.get_lock():
            if p is None:
                self._target[2] = 0.0
            else:
                self._target[0], self._target[1], self._target[2] = p[0], p[1], 1.0

    def _call(self, op, *args, **kw):
        with self._lock:
            self._conn.send((op, args, kw))
            status, out = self._conn.recv()
        if status == "Takeover":
            raise Takeover(out)
        if status == "Refused":
            raise Refused(out)
        if status != "ok":
            raise RuntimeError(out)
        return out

    def __getattr__(self, op):
        if op in ("move_to", "click", "drag", "path", "track", "stats", "release"):
            return lambda *a, **k: self._call(op, *a, **k)
        raise AttributeError(op)

    def close(self) -> None:
        try:
            self._conn.send(None)
            self._p.join(timeout=2)
        finally:
            if self._p.is_alive():
                self._p.kill()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
