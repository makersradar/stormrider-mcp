"""stormrider-mcp widget — shows what Stormrider is doing, in the Windows taskbar next to the clock.

A small strip (dot + one word: ready, listening, thinking, working, speaking, paused, stopped) sits in the empty part of
the taskbar. Windows 11 has no official way to add something there, so the strip is a window of its own that is kept on
top of the taskbar; it hides with the taskbar and in full-screen programs. Click: panel with the task, the answer,
Stop / Resume, and Yes / No for risky actions. Drag: move it along the taskbar.

REFLEX_WIDGET_STYLE=float puts the strip anywhere on the screen instead (also used if there is no taskbar at the bottom).

It is only a client of the hub (127.0.0.1, token): one request five times a second, and it draws only what changed.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import threading
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import reflex_client  # noqa: E402

VERSION = reflex_client.VERSION
DEFAULT_PORT = reflex_client.DEFAULT_PORT

KEY_BG = "#010203"      # transparent key colour on Windows
SURFACE, SURFACE_ALT = "#202020", "#2b2b2b"
BORDER, DIVIDER = "#3a3a3a", "#343434"
TEXT, MUTED, FAINT, ACCENT = "#ffffff", "#a0a0a0", "#6e6e6e", "#60cdff"
BTN_FILL, BTN_BORDER = "#323232", "#474747"
FONTS = ("Segoe UI Variable Text", "Segoe UI")

STRIP = (132, 34)       # logical px (96 dpi)
PANEL = (340, 270)
BTN_H = 28

#        kind: (German, English, colour, colour while pulsing)
KINDS = {
    "idle": ("Bereit", "Ready", "#6ccb5f", None),
    "listening": ("Hört zu", "Listening", "#ff5d73", "#ffa3af"),
    "transcribing": ("Versteht", "Understanding", "#c58fff", "#e2c9ff"),
    "thinking": ("Denkt nach", "Thinking", "#60cdff", "#b5e7ff"),
    "working": ("Arbeitet", "Working", "#f7b955", "#ffe0ac"),
    "speaking": ("Spricht", "Speaking", "#5fd6b4", "#b4f0df"),
    "confirm": ("Ja oder Nein?", "Yes or no?", "#f7b955", "#ffffff"),
    "paused": ("Pause", "Paused", "#f7b955", None),
    "stopped": ("Gestoppt", "Stopped", "#ff6b6b", None),
    "offline": ("Kein Hub", "No hub", "#8a8a8a", None),
}
WORDS = {
    "task": ("Aufgabe", "Task"), "answer": ("Antwort", "Answer"), "stop": ("Stopp", "Stop"), "resume": ("Weiter", "Resume"),
    "hide": ("Ausblenden", "Hide"), "yes": ("Ja", "Yes"), "no": ("Nein", "No"), "may": ("Darf ich das?", "May I do this?"),
    "nothing": ("Noch keine Aufgabe.", "No task yet."),
}


def is_german() -> bool:
    try:
        return ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x07
    except Exception:
        return False


def shown_kind(st: dict, hub_ok: bool = True) -> str:
    """The one thing to show. What needs the user comes first."""
    if not hub_ok or not st:
        return "offline"
    if st.get("mode") == "stopped":
        return "stopped"
    if st.get("pending"):
        return "confirm"
    kind = st.get("kind") or "idle"
    if st.get("mode") == "paused_by_user" and kind in ("thinking", "working"):
        return "paused"  # it waits for the user to leave mouse and keyboard alone
    return kind if kind in KINDS else "idle"


def strip_place(bar, tray_left, size, offset, margin):
    """(x, y, offset) of the strip in a taskbar at the bottom: left of the clock area, moved left by `offset` px."""
    w, h = size
    right = (tray_left if bar[0] < tray_left <= bar[2] else bar[2]) - margin
    offset = max(0, min(int(offset), right - w - bar[0]))
    return right - w - offset, bar[1] + (bar[3] - bar[1] - h) // 2, offset


class _Win:
    """The few window calls the strip needs. Empty results on other systems."""

    def __init__(self) -> None:
        self.u = None
        if os.name != "nt":
            return
        from ctypes import wintypes as w
        self.w = w
        u = self.u = ctypes.WinDLL("user32")
        H, B, I = w.HWND, w.BOOL, ctypes.c_int
        for name, res, args in (
                ("FindWindowW", H, [w.LPCWSTR, w.LPCWSTR]), ("FindWindowExW", H, [H, H, w.LPCWSTR, w.LPCWSTR]),
                ("GetWindowRect", B, [H, ctypes.POINTER(w.RECT)]), ("GetForegroundWindow", H, []), ("GetAncestor", H, [H, w.UINT]),
                ("GetClassNameW", I, [H, w.LPWSTR, I]), ("SetWindowPos", B, [H, H, I, I, I, I, w.UINT]),
                ("GetWindowLongW", ctypes.c_long, [H, I]), ("SetWindowLongW", ctypes.c_long, [H, I, ctypes.c_long])):
            f = getattr(u, name)
            f.restype, f.argtypes = res, args

    def rect(self, h):
        r = self.w.RECT()
        return (r.left, r.top, r.right, r.bottom) if h and self.u.GetWindowRect(h, ctypes.byref(r)) else None

    def taskbar(self):
        """(rect, left edge of the clock area) of a taskbar at the bottom of the main screen, else None."""
        if self.u is None:
            return None
        h = self.u.FindWindowW("Shell_TrayWnd", None)
        bar = self.rect(h)
        if not bar or bar[2] - bar[0] < 3 * (bar[3] - bar[1]) or bar[1] <= 0:
            return None  # no taskbar, or one at the side or the top (Windows 10)
        tray = self.rect(self.u.FindWindowExW(h, None, "TrayNotifyWnd", None))
        return bar, tray[0] if tray else bar[2]

    def fullscreen(self, screen) -> bool:
        """A full-screen program is in front: the taskbar is not visible then, so the strip should not be either."""
        h = self.u.GetForegroundWindow() if self.u else None
        r = self.rect(h)
        if not r:
            return False
        name = ctypes.create_unicode_buffer(64)
        self.u.GetClassNameW(h, name, 64)
        return (name.value not in ("Progman", "WorkerW", "Shell_TrayWnd", "XamlExplorerHostIslandWindow",
                                   "Windows.UI.Core.CoreWindow")
                and r[0] <= 0 and r[1] <= 0 and r[2] >= screen[0] and r[3] >= screen[1]
                and self.u.GetWindowLongW(h, -16) & 0x00C00000 != 0x00C00000)  # with a title bar: only maximised

    def no_focus(self, h) -> None:
        """A click on the strip must not take the keyboard away from the program in front."""
        if self.u:
            self.u.SetWindowLongW(h, -20, self.u.GetWindowLongW(h, -20) | 0x08000000 | 0x80)  # NOACTIVATE | TOOLWINDOW

    def on_top(self, h) -> None:
        if self.u:
            self.u.SetWindowPos(h, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # TOPMOST; NOSIZE | NOMOVE | NOACTIVATE


class ReflexWidget:
    HUB_GONE_S = float(os.environ.get("REFLEX_WIDGET_HUB_GONE_S", "8"))

    def __init__(self, port: int = DEFAULT_PORT) -> None:
        self.port = int(port)
        self.win = _Win()
        self.docked = os.environ.get("REFLEX_WIDGET_STYLE", "taskbar").lower() != "float" and self.win.taskbar() is not None
        self.de = is_german()
        self.state: dict = {}
        self.open = self.hidden = False
        self.opened_for = None                 # id of the confirmation the panel opened for
        self.buttons: list = []                # (x1, y1, x2, y2, action) in panel px
        self.drag = None
        self.last_ok = time.time()             # last answer of the hub; the widget ends itself when its hub is gone
        self.snap = None
        self.lock = threading.Lock()
        self.alive = True
        self.drawn = self.sent_rects = self.at = self.panel_at = None
        self.raised = 0.0
        self.cfg_path = Path.home() / ".stormrider-mcp" / "widget.json"
        try:
            self.cfg = {k: int(v) for k, v in json.loads(self.cfg_path.read_text(encoding="utf-8")).items()}
        except Exception:
            self.cfg = {}

    def word(self, key: str) -> str:
        return (KINDS.get(key) or WORDS[key])[0 if self.de else 1]

    # -- windows -------------------------------------------------------------
    def run(self) -> int:
        reflex_client.CLIENT = "widget"
        try:
            if not reflex_client.port_taken(self.port):  # the user started the widget: the hub lives as long as it does
                os.environ["REFLEX_HUB_OWNER_PID"] = str(os.getpid())
            reflex_client.ensure_hub(self.port)
        except Exception as exc:
            print(f"[stormrider-mcp] hub not reachable/startable: {exc}", file=sys.stderr)
            return 2
        self.build()
        threading.Thread(target=self._poll_loop, daemon=True, name="hub-poll").start()
        self.root.after(60, self._tick)
        self.root.mainloop()
        return 0

    def build(self) -> None:
        import tkinter as tk
        import tkinter.font as tkfont
        self.root = tk.Tk()
        self.s = self.root.winfo_fpixels("1i") / 96.0 if os.name == "nt" else 1.0
        self.font = next((f for f in FONTS if f in set(tkfont.families())), "TkDefaultFont")
        self.panel = tk.Toplevel(self.root)
        self.canvas, self.pcanvas = self._window(self.root, STRIP, tk), self._window(self.panel, PANEL, tk)
        self.canvas.bind("<Button-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._motion)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<Button-3>", lambda _e: self._show_panel(not self.open))
        self.pcanvas.bind("<ButtonRelease-1>", self._panel_click)
        self.root.update_idletasks()
        self.hwnds = [self.win.u.GetAncestor(w.winfo_id(), 2) if self.win.u else 0 for w in (self.root, self.panel)]
        for h in self.hwnds:
            self.win.no_focus(h)
        self.panel.withdraw()
        self._place()

    def _window(self, win, size, tk):
        win.title("stormrider-mcp")
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=KEY_BG)
        try:
            win.attributes("-transparentcolor", KEY_BG)
        except Exception:
            pass  # not Windows: dark corners
        c = tk.Canvas(win, width=self.px(size[0]), height=self.px(size[1]), bg=KEY_BG, highlightthickness=0, bd=0, cursor="hand2")
        c.pack()
        return c

    def px(self, v) -> int:
        return int(round(v * self.s))

    def _place(self) -> None:
        w, h = self.px(STRIP[0]), self.px(STRIP[1])
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        bar = self.win.taskbar() if self.docked else None
        if bar:
            x, y, _ = strip_place(bar[0], bar[1], (w, h), self.px(self.cfg.get("offset", 0)), self.px(8))
        else:
            x = max(0, min(self.cfg.get("x", sw // 2 - w // 2), sw - w))
            y = max(0, min(self.cfg.get("y", 24), sh - h))
        hide = self.docked and self.win.fullscreen((sw, sh))
        if hide != self.hidden:
            self.hidden = hide
            (self.root.withdraw if hide else self.root.deiconify)()
        if (x, y) != self.at:
            self.at = (x, y)
            self.root.geometry(f"{w}x{h}+{x}+{y}")
        pw, ph, gap = self.px(PANEL[0]), self.px(PANEL[1]), self.px(10)
        if bar:
            top = min(bar[0][1], sh) - ph - gap
        else:
            top = y - ph - gap if y - ph - gap >= 0 else y + h + gap
        pos = (max(gap, min(x + w - pw, sw - pw - gap)), top)
        if pos != self.panel_at:
            self.panel_at = pos
            self.panel.geometry(f"{pw}x{ph}+{pos[0]}+{pos[1]}")
        rects = ([] if hide else [[x, y, w, h]]) + ([[*pos, pw, ph]] if self.open else [])
        if rects != self.sent_rects:  # the hub leaves these out when it watches the screen for changes
            self.sent_rects = rects
            self._bg("/widget_rect", {"rects": rects})

    def _show_panel(self, show: bool) -> None:
        self.open = bool(show)
        self.drawn = None
        self._draw()
        self._place()
        (self.panel.deiconify if show else self.panel.withdraw)()

    # -- mouse ---------------------------------------------------------------
    def _press(self, ev) -> None:
        self.drag = [ev.x_root, ev.y_root, dict(self.cfg), self.at, False]

    def _motion(self, ev) -> None:
        if not self.drag:
            return
        x0, y0, cfg, at, moved = self.drag
        dx, dy = ev.x_root - x0, ev.y_root - y0
        if not moved and abs(dx) + abs(dy) < 5:
            return
        self.drag[4] = True
        bar = self.win.taskbar() if self.docked else None
        if bar:
            size = (self.px(STRIP[0]), self.px(STRIP[1]))
            off = strip_place(bar[0], bar[1], size, self.px(cfg.get("offset", 0)) - dx, self.px(8))[2]
            self.cfg["offset"] = round(off / self.s)
        elif not self.docked:
            self.cfg.update(x=at[0] + dx, y=at[1] + dy)
        self._place()

    def _release(self, _ev) -> None:
        moved, self.drag = bool(self.drag and self.drag[4]), None
        if not moved:
            self._show_panel(not self.open)
            return
        try:
            self.cfg_path.parent.mkdir(parents=True, exist_ok=True)
            self.cfg_path.write_text(json.dumps(self.cfg), encoding="utf-8")
        except OSError:
            pass

    def _panel_click(self, ev) -> None:
        action = next((b[4] for b in self.buttons if b[0] <= ev.x <= b[2] and b[1] <= ev.y <= b[3]), None)
        if action in ("stop", "resume"):
            self._bg("/control", {"action": action, "source": "user"})
        elif action == "hide":
            self._quit()
        elif action:
            self._bg("/confirm", {"id": action[1], "allow": action[0] == "yes"})
            self._show_panel(False)
        elif not self.state.get("pending"):
            self._show_panel(False)

    def _bg(self, path: str, body: dict) -> None:
        """Requests from clicks run in a thread: the widget never waits for the hub."""
        def go():
            try:
                reflex_client._json("POST", path, port=self.port, timeout=2.0, body=body)
            except Exception:
                pass
        threading.Thread(target=go, daemon=True).start()

    def _quit(self) -> None:
        self.alive = False
        try:
            self.root.destroy()
        except Exception:
            pass

    # -- drawing: in logical px, scaled at the end; font sizes are points and scale by themselves -----------
    @staticmethod
    def _rr(c, x1, y1, x2, y2, r, **kw):
        r = min(r, (x2 - x1) / 2, (y2 - y1) / 2)
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
               x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return c.create_polygon(pts, smooth=True, splinesteps=24, **kw)

    def _draw(self) -> None:
        st = self.state
        kind = shown_kind(st, time.time() - self.last_ok < 1.5)
        color, pulse = KINDS[kind][2:]
        if pulse and int(time.time() * 2) % 2:
            color = pulse
        what = [kind, color, self.open]
        if self.open:
            what += [st.get(k) for k in ("task", "answer", "pending", "error", "events", "mode")]
        if what == self.drawn:
            return
        self.drawn = what
        c, (w, h), f = self.canvas, STRIP, self.font
        c.delete("all")
        self._rr(c, 1, 1, w - 1, h - 1, 8, fill=SURFACE_ALT, outline=BORDER, width=1)
        c.create_oval(12, h / 2 - 5, 22, h / 2 + 5, fill=color, outline="")
        c.create_text(31, h / 2, anchor="w", text=self.word(kind), fill=TEXT, font=(f, 9))
        c.scale("all", 0, 0, self.s, self.s)
        if self.open:
            self._draw_panel(kind, color)

    def _text(self, y, text, height, fill=TEXT, size=9) -> None:
        """Wrapped text that ends with … when it needs more than `height` logical px."""
        c, text = self.pcanvas, " ".join(str(text).split())
        item = c.create_text(18, y, anchor="nw", text=text, fill=fill, font=(self.font, size), width=self.px(PANEL[0] - 36))
        while len(text) > 10 and c.bbox(item)[3] - c.bbox(item)[1] > self.px(height):
            text = text[:int(len(text) * 0.93)].rstrip()
            c.itemconfigure(item, text=text + " …")

    def _button(self, x, y, w, label, action, main=False) -> None:
        c = self.pcanvas
        self._rr(c, x, y, x + w, y + BTN_H, 6, fill=ACCENT if main else BTN_FILL, outline=ACCENT if main else BTN_BORDER, width=1)
        c.create_text(x + w / 2, y + BTN_H / 2, text=label, fill="#0b1220" if main else TEXT,
                      font=(self.font, 9, "bold" if main else "normal"))
        self.buttons.append((self.px(x), self.px(y), self.px(x + w), self.px(y + BTN_H), action))

    def _draw_panel(self, kind, color) -> None:
        c, (w, h), f, st = self.pcanvas, PANEL, self.font, self.state
        c.delete("all")
        self.buttons = []
        self._rr(c, 1, 1, w - 1, h - 1, 12, fill=SURFACE, outline=BORDER, width=1)
        c.create_oval(18, 17, 30, 29, fill=color, outline="")
        c.create_text(40, 23, anchor="w", text=self.word(kind), fill=TEXT, font=(f, 11, "bold"))
        c.create_text(w - 18, 23, anchor="e", text=f"Stormrider {VERSION}", fill=FAINT, font=(f, 8))
        c.create_line(18, 44, w - 18, 44, fill=DIVIDER)
        by, bw = h - 16 - BTN_H, 148
        if st.get("pending"):
            p = st["pending"][0]
            c.create_text(18, 54, anchor="nw", text=self.word("may"), fill=TEXT, font=(f, 10, "bold"))
            self._text(76, p.get("text", ""), by - 82)
            self._button(18, by, bw, self.word("no"), ("no", p["id"]))
            self._button(w - 18 - bw, by, bw, self.word("yes"), ("yes", p["id"]), main=True)
        else:
            events = [e for e in st.get("events") or [] if e.get("text") and e.get("kind") not in ("hub", "safety", "vision", "confirm")]
            if st.get("task"):
                c.create_text(18, 52, anchor="nw", text=self.word("task"), fill=MUTED, font=(f, 8))
                self._text(67, st["task"], 38)
                if st.get("answer"):
                    c.create_text(18, 110, anchor="nw", text=self.word("answer"), fill=MUTED, font=(f, 8))
                    self._text(125, st["answer"], by - 131)
            else:
                self._text(54, events[-1]["text"] if events else self.word("nothing"), 100, MUTED)
            if st.get("error"):
                self._text(by - 34, st["error"], 30, KINDS["stopped"][2], 8)
            on = st.get("mode") == "running"
            self._button(18, by, bw, self.word("stop" if on else "resume"), "stop" if on else "resume", main=not on)
            self._button(w - 18 - bw, by, bw, self.word("hide"), "hide")
        c.scale("all", 0, 0, self.s, self.s)

    # -- hub -----------------------------------------------------------------
    def _poll_loop(self) -> None:
        """Background thread: the window never waits for the network."""
        while self.alive:
            try:
                st = reflex_client._json("GET", "/status", port=self.port, timeout=1.0)
                with self.lock:
                    self.snap, self.last_ok = st, time.time()
            except Exception:
                pass
            time.sleep(0.2)

    def _tick(self) -> None:
        try:
            with self.lock:
                snap, self.snap = self.snap, None
            if time.time() - self.last_ok > self.HUB_GONE_S:
                self._quit()  # the hub is gone: do not leave an orphan behind
                return
            if snap is not None:
                self.state = snap
                ids = [p["id"] for p in snap.get("pending") or []]
                if ids and ids[0] != self.opened_for:  # a question to the user: show it at once
                    self.opened_for = ids[0]
                    self._show_panel(True)
                elif not ids and self.opened_for:
                    self.opened_for = None
                    self._show_panel(False)
            self._draw()
            if time.time() - self.raised > 0.4 and not self.drag:  # a click on the taskbar puts it above the strip
                self.raised = time.time()
                self._place()
                if not self.hidden:
                    self.win.on_top(self.hwnds[0])
                if self.open:
                    self.win.on_top(self.hwnds[1])
        except Exception as exc:  # a drawing error must not end the widget: it has the stop button
            print(f"[stormrider-mcp] widget: {exc!r}", file=sys.stderr)
        if self.alive:
            self.root.after(130, self._tick)


def main(argv=None) -> int:
    import argparse

    p = argparse.ArgumentParser(prog="stormrider-mcp-widget", description="Status of Stormrider in the Windows taskbar")
    p.add_argument("--port", type=int, default=int(os.environ.get("REFLEX_HUB_PORT", DEFAULT_PORT)))
    args = p.parse_args(argv)
    if os.name == "nt":  # one widget per hub port: a second start (manual or by the hub) just exits
        _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, f"Local\\stormrider-widget-{args.port}")
        if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return 0
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text, and real px like the taskbar's
        except Exception:
            pass
    return ReflexWidget(port=args.port).run()


if __name__ == "__main__":
    raise SystemExit(main())
