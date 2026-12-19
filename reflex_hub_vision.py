"""Hub side of the vision + motor layer (used by reflex_hub.Hub).

    find(query, window, mode)   -> screen-px bbox/point of a described element (UIA → OCR → MAI-UI + detector)
    read(window | region)       -> OCR text with screen-px line boxes
    describe(question, ...)     -> what the small VLM sees (picture content, text, state)
    check(statement, ...)       -> yes/no verification
    motor()                     -> MotorProcess (120 Hz moves in its own process, no GIL stalls)

Images are grabbed fresh at full resolution for the target window (or the whole virtual screen) and never
written to disk; password fields known from the last reflex_tree dump are blacked out before any model sees
them. Everything runs locally (Ollama on 127.0.0.1). Missing optional deps (winrt OCR, onnxruntime,
Ollama) only disable that layer; status() reports what is available.
"""

from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes
from typing import Any, Dict, List, Optional, Tuple

user32 = ctypes.windll.user32

MIN_PAGE_TEXT = 40   # a page with less own text than this is read with OCR (canvas, video, pictures)
TREE_FRESH_S = 3.0  # reuse the last reflex_tree dump as the UIA layer if it is this recent


def _dpi_aware() -> None:
    try:
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    except Exception:
        pass


def window_rect(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    r = wintypes.RECT()
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        if not user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r)):
            return None
    if r.right - r.left < 8 or r.bottom - r.top < 8:
        return None
    return r.left, r.top, r.right, r.bottom


def _covered(hwnd: int, box) -> bool:
    """True if another window lies over any of 9 sample points of the box (so a screen grab would show it)."""
    ga = lambda h: int(user32.GetAncestor(ctypes.c_void_p(h), 2) or h)  # GA_ROOT
    root = ga(hwnd)
    l, t, r, b = box
    for fx in (0.1, 0.5, 0.9):
        for fy in (0.15, 0.5, 0.9):
            pt = wintypes.POINT(int(l + (r - l) * fx), int(t + (b - t) * fy))
            h = int(user32.WindowFromPoint(pt) or 0)
            if h and ga(h) != root:
                return True
    return False


def _unscaled(img, k: float):
    """Programs that do not know about display scaling draw themselves smaller (by k) into the top left corner, the rest
    stays black. Stretch the picture to the size the window has on the screen, so that positions in it are right."""
    w, h = img.size
    kw, kh = round(w * k), round(h * k)
    if not 0.2 < k < 0.99 or any(img.crop(b).getbbox() for b in ((kw + 2, 0, w, h), (0, kh + 2, w, h))):
        return img
    return img.crop((0, 0, kw, kh)).resize((w, h))


def _drawn_scale(hwnd: int) -> float:
    """Scale a window draws itself in, relative to its monitor: 1.0, or e.g. 0.8 for an old program at 125 %."""
    try:
        user32.MonitorFromWindow.restype = wintypes.HANDLE
        x, y = wintypes.UINT(), wintypes.UINT()
        ctypes.windll.shcore.GetDpiForMonitor(wintypes.HANDLE(user32.MonitorFromWindow(ctypes.c_void_p(hwnd), 2)), 0,
                                              ctypes.byref(x), ctypes.byref(y))
        return user32.GetDpiForWindow(ctypes.c_void_p(hwnd)) / x.value
    except Exception:
        return 1.0


def print_window(hwnd: int, box):
    """The window's own pixels via PrintWindow(PW_RENDERFULLCONTENT), even if other windows cover it. PIL image of
    `box` (screen px) or None when the window cannot render itself (then it is all black)."""
    from PIL import Image
    gdi = ctypes.windll.gdi32
    # Handles are 64-bit: without these signatures ctypes passes them as 32-bit ints ("int too long to convert",
    # or a truncated handle). windll objects are shared process-wide, so this also matches reflex_gdi's signatures.
    gdi.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi.CreateCompatibleDC.restype = wintypes.HDC
    gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi.SelectObject.restype = wintypes.HGDIOBJ
    gdi.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi.DeleteDC.argtypes = [wintypes.HDC]
    gdi.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                              ctypes.c_void_p, wintypes.UINT]
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    user32.PrintWindow.restype = wintypes.BOOL
    wr = wintypes.RECT()
    if not user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(wr)):
        return None
    w, h = wr.right - wr.left, wr.bottom - wr.top
    if w < 8 or h < 8:
        return None
    hdc_screen = user32.GetDC(None)
    hdc = gdi.CreateCompatibleDC(hdc_screen)
    bmp = gdi.CreateCompatibleBitmap(hdc_screen, w, h)
    old = gdi.SelectObject(hdc, bmp)
    try:
        if not user32.PrintWindow(ctypes.c_void_p(hwnd), hdc, 2):  # PW_RENDERFULLCONTENT
            return None

        class BMI(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                        ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                        ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]
        bmi = BMI(ctypes.sizeof(BMI), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        if not gdi.GetDIBits(hdc, bmp, 0, h, buf, ctypes.byref(bmi), 0):
            return None
        img = Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1)
    finally:
        gdi.SelectObject(hdc, old)
        gdi.DeleteObject(bmp)
        gdi.DeleteDC(hdc)
        user32.ReleaseDC(None, hdc_screen)
    if img.getbbox() is None:  # all black: the app cannot render off-screen
        return None
    img = _unscaled(img, _drawn_scale(hwnd))
    l, t, r, b = box
    return img.crop((l - wr.left, t - wr.top, r - wr.left, b - wr.top)).copy()


def virtual_screen() -> Tuple[int, int, int, int]:
    x, y = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    return x, y, x + user32.GetSystemMetrics(78), y + user32.GetSystemMetrics(79)


def resolve_window(window: Any) -> Tuple[Optional[int], str]:
    """'foreground' | 'screen' | hwnd | title substring -> (hwnd or None for screen, title)."""
    w = "foreground" if window in (None, "") else window
    if str(w).lower() == "screen":
        return None, "screen"
    if str(w).lower() == "foreground":
        h = int(user32.GetForegroundWindow() or 0)
    else:
        try:
            h = int(str(w), 0)
        except Exception:
            h = 0
            try:
                import reflex_tree
                _, h, _ = reflex_tree._resolve_window(w)
                h = int(h or 0)
            except Exception:
                h = 0
    if not h:
        return 0, ""
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(ctypes.c_void_p(h), buf, 256)
    return h, buf.value


class HubVision:
    def __init__(self, hub) -> None:
        self.hub = hub
        self._rv = None
        self._rv_err = None
        self._motor = None
        self._motor_lock = threading.Lock()
        self._lock = threading.Lock()

    # -------------------------------------------------------------- engines
    def rv(self):
        if self._rv is None and self._rv_err is None:
            try:
                import reflex_vision
                self._rv = reflex_vision
            except Exception as exc:
                self._rv_err = repr(exc)
        return self._rv

    def status(self) -> Dict[str, Any]:
        rv = self.rv()
        out: Dict[str, Any] = {"vision": rv.status() if rv else f"unavailable: {self._rv_err}"}
        out["motor"] = "running" if self._motor is not None else "idle (starts on first move)"
        return out

    def warmup_async(self) -> None:
        def run():
            rv = self.rv()
            if rv:
                try:
                    res = rv.warmup()
                    self.hub.event("vision", f"warm: ocr={res.get('ocr')} det={res.get('det')} vlm={res.get('vlm')} · {res.get('ms')} ms")
                except Exception as exc:
                    self.hub.event("vision", f"warmup error: {exc!r}")
        threading.Thread(target=run, name="reflex-vision-warmup", daemon=True).start()

    def motor(self):
        with self._motor_lock:
            if self._motor is None:
                import reflex_motor
                self._motor = reflex_motor.MotorProcess(hz=120.0)
                self.hub.event("motor", "motor process started (120 Hz)")
            return self._motor

    def close(self) -> None:
        with self._motor_lock:
            if self._motor is not None:
                try:
                    self._motor.close()
                except Exception:
                    pass
                self._motor = None

    # -------------------------------------------------------------- capture
    @staticmethod
    def _locate(window: Any, region: Optional[List[int]]):
        """Where to look, without taking a picture: (box (l, t, r, b), title, hwnd, None) or (.., error dict)."""
        _dpi_aware()
        if region:
            x, y, w, h = [int(v) for v in region]
            return (x, y, x + w, y + h), "region", None, None
        hwnd, title = resolve_window(window)
        if hwnd == 0:
            return None, "", 0, {"ok": False, "error": f"window not found: {window!r}"}
        if hwnd is None:
            return virtual_screen(), title, None, None
        if user32.IsIconic(ctypes.c_void_p(hwnd)):
            return None, title, hwnd, {"ok": False, "error": f"window is minimized: {title!r}"}
        box = window_rect(hwnd)
        if not box:
            return None, title, hwnd, {"ok": False, "error": f"no rect for window {title!r}"}
        return box, title, hwnd, None

    @staticmethod
    def _hidden_behind(hwnd: Optional[int], box) -> bool:
        """True if `hwnd` is not in front and another window lies over it."""
        if not hwnd:
            return False
        fg_root = int(user32.GetAncestor(ctypes.c_void_p(int(user32.GetForegroundWindow() or 0)), 2) or 0)
        return int(user32.GetAncestor(ctypes.c_void_p(hwnd), 2) or hwnd) != fg_root and _covered(hwnd, box)

    def grab(self, window: Any = "foreground", region: Optional[List[int]] = None, where=None):
        """Fresh full-res capture. Returns (PIL image, origin(x,y), info) or (None, None, error dict).
        where: a _locate() result to reuse."""
        from PIL import ImageDraw, ImageGrab
        t0 = time.perf_counter()
        box, title, hwnd, err = where or self._locate(window, region)
        if err:
            return None, None, err
        img = None
        if self._hidden_behind(hwnd, box):
            # another window (usually the user's, e.g. in background mode) lies over this one: a screen grab would
            # show and send THAT window. Let the window render itself instead, or refuse.
            img = print_window(hwnd, box)
            if img is None:
                return None, None, {"ok": False, "blocked": "window_covered",
                                    "error": f"{title!r} is covered by another window and cannot render itself "
                                             "off-screen; bring it to the front to read it"}
        if img is None:
            img = ImageGrab.grab(bbox=box, all_screens=True).convert("RGB")
        # black out password fields known from the last tree dump (screen px)
        with self.hub.lock:
            prects = list(self.hub.password_rects or [])
        if prects:
            d = ImageDraw.Draw(img)
            for px, py, pw, ph in prects:
                d.rectangle([px - box[0], py - box[1], px - box[0] + pw, py - box[1] + ph], fill=(0, 0, 0))
        info = {"window": {"title": title[:120], "hwnd": hwnd, "rect": list(box)},
                "grab_ms": round((time.perf_counter() - t0) * 1000, 1)}
        return img, (box[0], box[1]), info

    def _uia_nodes(self, origin, size, hwnd: Optional[int]) -> Optional[List[Dict[str, Any]]]:
        """Nodes of a fresh tree dump OF THIS WINDOW in image coordinates (a tree of another window could name an
        element that only lies at the same place). Screen grabs use the tree of the window in front."""
        if not hwnd:
            try:
                hwnd = int(user32.GetForegroundWindow() or 0)
            except Exception:
                hwnd = 0
        with self.hub.lock:
            ts, records = self.hub.tree_by_hwnd.get(int(hwnd or 0), (0.0, {}))
            if not records or time.time() - ts > TREE_FRESH_S:
                return None
            recs = list(records.values())
        out = []
        for r in recs:
            n = r.get("node") or {}
            if not n.get("name") or not n.get("bbox"):
                continue
            x, y, w, h = n["bbox"]
            ix, iy = x - origin[0], y - origin[1]
            if ix < 0 or iy < 0 or ix + w > size[0] or iy + h > size[1]:
                continue
            out.append({"name": n["name"], "role": n.get("role"), "bbox": [ix, iy, w, h], "id": n.get("id"), "rec": r})
        return out or None

    def _find_uia(self, rv, query: str, box, hwnd: Optional[int]) -> Optional[Dict[str, Any]]:
        """The element from a fresh UI tree, re-read live (it may have moved or gone); None = look at the picture."""
        t0 = time.perf_counter()
        node, score = rv.uia_match(query, self._uia_nodes(box[:2], (box[2] - box[0], box[3] - box[1]), hwnd))
        if node is None:
            return None
        import reflex_tree
        problem, now = reflex_tree.check_current(node["rec"])
        if problem:
            return None
        x, y, w, h = now
        if x < box[0] or y < box[1] or x + w > box[2] or y + h > box[3]:
            return None  # scrolled out of what we look at
        return {"ok": True, "bbox": [x, y, w, h], "point": [round(x + w / 2), round(y + h / 2)],
                "conf": round(score, 3), "source": "uia", "ms": round((time.perf_counter() - t0) * 1000, 1),
                "detail": {"role": node.get("role"), "name": node["name"], "id": node.get("id")}}

    # -------------------------------------------------------------- the same text several times
    _seen = _before = None  # (time, window, where its words begin): last reading / last one before an action
    _pressed_at = None

    def note_action(self, point=None) -> None:
        """Something was clicked or pressed: what was read before it is the 'before' picture from now on."""
        self._before, self._pressed_at = self._seen, point

    def _choose(self, where, origin, region, ocr, boxes):
        """Of several places with the same text, take one that appeared after the last action: it belongs to the menu or
        dialog that was just opened. Of several new ones the nearest to the last click. None = no reason to choose."""
        box, _, hwnd, _ = where
        place = lambda b: (b[0] + origin[0] + b[2] / 2, b[1] + origin[1] + b[3] / 2)
        new = []
        if len(boxes) > 1 and self._before and time.time() - self._before[0] < 60 and self._before[1] == (hwnd, tuple(box)):
            old = self._before[2]
            for b in boxes:
                x, y = b[0] + origin[0], b[1] + origin[1]
                if not any(abs(x - ox) < 6 and abs(y - oy) < 6 for ox, oy in old):  # no word began here before
                    new.append(b)
            if len(new) == len(boxes):  # all moved, e.g. the window was scrolled: says nothing
                new = []
        if not region:
            self._seen = (time.time(), (hwnd, tuple(box)), [(w["bbox"][0] + origin[0], w["bbox"][1] + origin[1])
                                                            for ln in ocr.get("lines") or [] for w in ln.get("words") or []])
        if not new:
            return None
        if self._pressed_at:
            px, py = self._pressed_at
            new.sort(key=lambda b: (place(b)[0] - px) ** 2 + (place(b)[1] - py) ** 2)
        return new[0]

    # -------------------------------------------------------------- API
    def find(self, query: str, window: Any = "foreground", mode: str = "precise",
             use: str = "uia,ocr,vlm", region: Optional[List[int]] = None) -> Dict[str, Any]:
        rv = self.rv()
        if not rv:
            return {"ok": False, "error": f"vision unavailable: {self._rv_err}"}
        if not str(query or "").strip():
            return {"ok": False, "error": "missing query"}
        t0 = time.perf_counter()
        where = self._locate(window, region)
        box, title, hwnd, err = where
        if err:
            return err
        layers = [s.strip() for s in use.split(",") if s.strip()]
        only_uia = layers == ["uia"]
        res = None
        # UI tree first: a hit needs no picture and does not wait for a running model query. Exception: a window
        # behind others must first show that it can render itself (grab refuses otherwise), because a mouse click at
        # the element's position would land in the window on top. Background mode (only the tree) never clicks there.
        hidden = not only_uia and self._hidden_behind(hwnd, box)
        if "uia" in layers and not hidden:
            res = self._find_uia(rv, query, box, hwnd)
        if res is not None or only_uia:
            res = res or {"ok": False, "error": "not found"}
            info = {"window": {"title": title[:120], "hwnd": hwnd, "rect": list(box)}, "grab_ms": 0.0}
            return self._found(query, res, info, t0)
        img, origin, info = self.grab(window, region, where)
        if img is None:
            return info
        if "uia" in layers and hidden:
            res = self._find_uia(rv, query, box, hwnd)
            if res is not None:
                return self._found(query, res, info, t0)
        with self._lock:  # one model query at a time (Ollama serializes anyway)
            res = rv.find(img, query, use=",".join(s for s in layers if s != "uia"), mode=mode,
                          choose=lambda ocr, boxes: self._choose(where, origin, region, ocr, boxes))
        if res.get("ok"):
            bx, by, bw, bh = res["bbox"]
            res["bbox"] = [bx + origin[0], by + origin[1], bw, bh]
            res["point"] = [res["point"][0] + origin[0], res["point"][1] + origin[1]]
            if res.get("detail", {}).get("also_at"):
                res["detail"]["also_at"] = [[x + origin[0], y + origin[1]] for x, y in res["detail"]["also_at"]]
            if "vlm_point" in res.get("detail", {}):
                vp = res["detail"]["vlm_point"]
                res["detail"]["vlm_point"] = [vp[0] + origin[0], vp[1] + origin[1]]
        return self._found(query, res, info, t0)

    def _found(self, query: str, res: Dict[str, Any], info: Dict[str, Any], t0: float) -> Dict[str, Any]:
        res.update(info)
        res["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        self.hub.event("find", f"{query[:40]} → {res.get('source', 'miss')} {res.get('conf', '')} · {res['total_ms']} ms")
        return res

    def _read_page(self, where, t0: float) -> Optional[Dict[str, Any]]:
        """The text a browser page or document reports about itself, or None (no such document: use OCR)."""
        import reflex_tree
        box, title, hwnd, _ = where
        try:
            pieces = reflex_tree.page_text(hwnd, box)
        except Exception:
            return None
        text = reflex_tree.join_page(pieces or [])
        if len(text) < MIN_PAGE_TEXT:  # e.g. a canvas app or a video: the picture says more
            return None
        lines = [{"text": p["text"], "bbox": reflex_tree.union(p["rects"])} for p in pieces if p["rects"]]
        return {"ok": True, "text": text, "lines": lines, "source": "page",
                "ms": round((time.perf_counter() - t0) * 1000, 1),
                "window": {"title": title[:120], "hwnd": hwnd, "rect": list(box)}, "grab_ms": 0.0}

    def read(self, window: Any = "foreground", region: Optional[List[int]] = None,
             source: str = "auto") -> Dict[str, Any]:
        """source: auto = the page's own text if the window shows a page/document, else OCR; ocr = always OCR."""
        t0 = time.perf_counter()
        if region and len(region) == 4 and max(region[2], region[3]) <= 1:
            region = None  # models mean "the whole window" with [0, 0, 1, 1]; a single pixel has no text
        where = self._locate(window, region)
        if where[3]:
            return where[3]
        if source != "ocr" and where[2] and not region:
            res = self._read_page(where, t0)
            if res is not None:
                return res
        rv = self.rv()
        if not rv:
            return {"ok": False, "error": f"vision unavailable: {self._rv_err}"}
        img, origin, info = self.grab(window, region, where)
        if img is None:
            return info
        res = rv.read(img)
        for ln in res.get("lines", []):
            ln["bbox"] = [ln["bbox"][0] + origin[0], ln["bbox"][1] + origin[1], ln["bbox"][2], ln["bbox"][3]]
        if res.get("ok"):
            import reflex_tree
            res["text"] = reflex_tree.join_ocr(res["lines"]) or res["text"]
            res["source"] = "ocr"
        res.update(info)
        return res

    def describe(self, question: str = "", window: Any = "foreground", region: Optional[List[int]] = None) -> Dict[str, Any]:
        rv = self.rv()
        if not rv:
            return {"ok": False, "error": f"vision unavailable: {self._rv_err}"}
        img, origin, info = self.grab(window, region)
        if img is None:
            return info
        with self._lock:
            res = rv.describe(img, question) if question else rv.describe(img)
        res.update(info)
        return res

    def check(self, statement: str, window: Any = "foreground", region: Optional[List[int]] = None) -> Dict[str, Any]:
        rv = self.rv()
        if not rv:
            return {"ok": False, "error": f"vision unavailable: {self._rv_err}"}
        img, origin, info = self.grab(window, region)
        if img is None:
            return info
        with self._lock:
            res = rv.check(img, statement)
        res.update(info)
        return res
