"""stormrider-mcp tree — compact UI Automation dump (visible elements, stable ids).

Uses the ``uiautomation`` package (comtypes based). Returns a small JSON-ready
tree for the given window:

    {"ok": true, "window": {"title": "...", "hwnd": 123},
     "count": 42, "elapsed_ms": 85, "truncated": false,
     "nodes": [{"id": "e3", "role": "Button", "name": "Senden", "value": "",
                "bbox": [x, y, w, h], "enabled": true, "focused": false}, ...],
     "password_rects": [[x, y, w, h], ...]}

The hub keeps the COM control objects behind the ids so reflex_act(id=...)
can use UIA patterns (Invoke / Value.SetValue / Toggle / SelectionItem)
before falling back to synthetic clicks at the bbox centre.
"""

from __future__ import annotations

import re
import time
import unicodedata
from collections import deque
from typing import Any, Dict, List, Optional, Tuple

_SKIP_IF_NAMELESS = {"Pane", "Group", "Custom", "Unknown", "Image", "Thumb", "Text"}
# Long lists (mail inboxes, file lists, feeds) would fill the whole budget before the fields after them: keep the
# first MAX_LIST_ITEMS items of each container and count the rest.
_LIST_ITEMS = {"ListItem", "DataItem", "TreeItem", "TabItem"}
MAX_LIST_ITEMS = 30


def available() -> bool:
    try:
        import uiautomation  # noqa: F401
        return True
    except Exception:
        return False


def _role(ctrl) -> str:
    try:
        r = ctrl.ControlTypeName or ""
        if r.endswith("Control"):
            r = r[: -len("Control")]
        return r or "Unknown"
    except Exception:
        return "Unknown"


def _bbox(ctrl):
    try:
        r = ctrl.BoundingRectangle
        x, y = int(r.left), int(r.top)
        w, h = int(r.right) - x, int(r.bottom) - y
        if w <= 0 or h <= 0:
            return None
        return [x, y, w, h]
    except Exception:
        return None


def norm_title(title: str) -> str:
    """Lower case, without invisible characters (Edge writes "Microsoft\u200b Edge"), every dash as '-'."""
    t = "".join(c for c in (title or "") if unicodedata.category(c) != "Cf")
    return " ".join(re.sub(r"[\u2010-\u2015\u2212]", "-", t).lower().split())


def title_rank(needle: str, title: str) -> Optional[int]:
    """0 = exact title, 1 = the title ends with the app name, 2 = contained, None = no match. needle: norm_title()"""
    t = norm_title(title)
    if not needle or needle not in t:
        return None
    return 0 if t == needle else 1 if t.endswith("- " + needle) else 2


def is_program(needle: str, exe: str) -> bool:
    """'Edge', 'msedge' or 'msedge.exe' name the program msedge.exe; parts of a name do not."""
    n, e = (x[:-4] if x.endswith(".exe") else x for x in (needle.replace(" ", ""), (exe or "").lower()))
    return len(n) >= 3 and e in (n, "ms" + n)


def _exe_name(hwnd: int) -> str:
    """File name of the program a window belongs to, '' if unknown."""
    import ctypes
    from ctypes import wintypes
    k32, pid = ctypes.windll.kernel32, wintypes.DWORD(0)
    ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    k32.OpenProcess.restype = ctypes.c_void_p
    handle = k32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        ok = k32.QueryFullProcessImageNameW(ctypes.c_void_p(handle), 0, buf, ctypes.byref(size))
        return buf.value.rsplit("\\", 1)[-1] if ok else ""
    finally:
        k32.CloseHandle(ctypes.c_void_p(handle))


def _resolve_window(window: Any):
    """Return (root_control, hwnd, title) for 'foreground' or an hwnd."""
    import ctypes

    import uiautomation as auto

    if window in (None, "foreground"):
        try:
            hwnd = int(ctypes.windll.user32.GetForegroundWindow())
        except Exception:
            hwnd = 0
        if not hwnd:
            return None, None, ""
        root = auto.ControlFromHandle(hwnd)
        if root is None:
            return None, hwnd, ""
        try:
            title = (root.Name or "").strip()
        except Exception:
            title = ""
        return root, hwnd, title

    try:
        hwnd = int(str(window), 0)
    except Exception:
        hwnd = None
    if hwnd is None:
        # title substring, e.g. "Paint" / "*Paint*" -> first visible top-level window whose name contains it
        needle = norm_title(str(window).strip().strip("*"))
        try:
            import ctypes
            from ctypes import wintypes

            found, others = [], []
            u32 = ctypes.windll.user32

            @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
            def _cb(h, _lp):
                if not u32.IsWindowVisible(h) or u32.IsIconic(h):
                    return True
                cloaked = ctypes.c_int(0)  # hidden UWP / other-desktop windows report visible but are cloaked
                ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
                if cloaked.value:
                    return True
                buf = ctypes.create_unicode_buffer(512)
                u32.GetWindowTextW(h, buf, 512)
                rank = title_rank(needle, buf.value)
                if rank is not None:  # exact title > title ends with the app name > other; z-order breaks ties
                    found.append((rank, len(found), int(h), buf.value))
                elif buf.value.strip():
                    others.append(int(h))
                return True

            u32.EnumWindows(_cb, 0)  # top-most first, so len(found) keeps z-order
            if found:
                hwnd = min(found)[2]
            else:  # no title says so: a window of the program with that name ("Edge" -> msedge.exe)
                hwnd = next((h for h in others if is_program(needle, _exe_name(h))), None)
                if hwnd is None:
                    return None, None, ""
        except Exception:
            return None, None, ""
    root = auto.ControlFromHandle(hwnd)
    if root is None:
        return None, hwnd, ""
    try:
        title = (root.Name or "").strip()
    except Exception:
        title = ""
    return root, hwnd, title


def dump(window: Any = "foreground", max_depth: int = 6, max_nodes: int = 200,
         include_values: bool = True, id_start: int = 1) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Return (public_result, records) where records maps id -> {"ctrl", "node"}. Ids are e<id_start>, e<id_start+1>,
    ...: the hub numbers dumps on, so an id from an older dump never silently names a different element."""
    t0 = time.perf_counter()
    if not available():
        return {"ok": False, "error": "uiautomation not installed", "nodes": [], "password_rects": []}, {}
    import uiautomation as auto

    try:
        root, hwnd, title = _resolve_window(window)
    except Exception as exc:
        return {"ok": False, "error": f"window resolve failed: {exc!r}", "nodes": [], "password_rects": []}, {}
    if root is None:
        return {"ok": False, "error": "no window found", "nodes": [], "password_rects": []}, {}

    max_depth = max(1, min(int(max_depth), 20))
    max_nodes = max(10, min(int(max_nodes), 1000))

    nodes: List[Dict[str, Any]] = []
    records: Dict[str, Any] = {}
    password_rects: List[List[int]] = []
    truncated = False
    queue: deque = deque([(root, 0, "")])  # (control, depth, name of the nearest named ancestor)
    list_skipped = 0
    seen_handles = set()

    while queue:
        ctrl, depth, parent_name = queue.popleft()
        name = parent_name
        if depth > 0 and len(nodes) >= max_nodes:
            truncated = True
            break
        if depth > 0:
            try:
                offscreen = bool(ctrl.IsOffscreen)
            except Exception:
                offscreen = False
            if not offscreen:
                role = _role(ctrl)
                name = ""
                try:
                    name = (ctrl.Name or "").strip()
                except Exception:
                    pass
                name = name[:120]
                bbox = _bbox(ctrl)
                # web pages repeat every item's text as Text children: skip text its named ancestor already says
                dup_text = role == "Text" and bool(name) and bool(parent_name) and name in parent_name
                add = bool(bbox) and not (role in _SKIP_IF_NAMELESS and not name) and not dup_text
                if add:
                    is_pwd = False
                    if role in ("Edit", "Document"):
                        try:
                            is_pwd = bool(ctrl.IsPassword())
                        except Exception:
                            is_pwd = False
                    value = ""
                    if include_values and role in ("Edit", "Document", "ComboBox", "Spinner", "Slider"):
                        try:
                            v = ctrl.GetValuePattern().Value
                            if v:
                                value = "••••••" if is_pwd else str(v).strip()[:160]
                        except Exception:
                            pass
                    enabled = True
                    focused = False
                    try:
                        enabled = bool(ctrl.IsEnabled)
                    except Exception:
                        pass
                    try:
                        focused = bool(ctrl.HasKeyboardFocus())
                    except Exception:
                        pass
                    nid = f"e{id_start + len(nodes)}"
                    node: Dict[str, Any] = {
                        "id": nid, "role": role, "name": name, "bbox": bbox,
                        "enabled": enabled, "focused": focused,
                    }
                    if value:
                        node["value"] = value
                    nodes.append(node)
                    records[nid] = {"ctrl": ctrl, "node": node, "is_password": is_pwd}
                    if is_pwd and bbox:
                        password_rects.append(bbox)
        if depth < max_depth:
            try:
                kids = ctrl.GetChildren()
            except Exception:
                kids = []
            n_items = 0
            for k in kids:
                if n_items >= MAX_LIST_ITEMS:
                    try:
                        if _role(k) in _LIST_ITEMS:
                            list_skipped += 1
                            continue
                    except Exception:
                        pass
                else:
                    try:
                        if _role(k) in _LIST_ITEMS:
                            n_items += 1
                    except Exception:
                        pass
                queue.append((k, depth + 1, (name or parent_name) if depth > 0 else ""))

    elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
    result = {
        "ok": True,
        "window": {"title": title[:120], "hwnd": hwnd},
        "count": len(nodes),
        "truncated": truncated,
        "list_items_skipped": list_skipped,  # items beyond the first MAX_LIST_ITEMS of a list (scroll or find them)
        "elapsed_ms": elapsed,
        "nodes": nodes,
        "password_rects": password_rects,
    }
    return result, records


def check_current(rec: Dict[str, Any]) -> Tuple[Optional[str], Optional[List[int]]]:
    """Re-read an element right before acting on it. Returns (problem, bbox_now): problem is None when it is still
    the same element (same role and name, on screen); bbox_now is where it is now (it may have moved/scrolled)."""
    ctrl, node = rec.get("ctrl"), rec.get("node") or {}
    if ctrl is None:
        return "no element", None
    try:
        exists = bool(ctrl.Exists(0, 0))
    except Exception:
        exists = False
    if not exists:
        return "the element is gone (the window changed)", None
    try:
        name = (ctrl.Name or "").strip()[:120]
    except Exception:
        return "the element is gone (the window changed)", None
    role = _role(ctrl)
    if role != node.get("role") or name != node.get("name", ""):
        return f"the element changed: was {node.get('role')} {node.get('name')!r}, now {role} {name!r}", None
    try:
        if bool(ctrl.IsOffscreen):
            return "the element is no longer visible", None
    except Exception:
        pass
    bbox = _bbox(ctrl)
    if bbox is None:
        return "the element is no longer visible", None
    return None, bbox


# ---------------------------------------------------------------- page text (browsers, editors, Word ...)
DOC_MIN_SHARE = 0.25   # a document must fill at least this share of the window to stand for its content


def _clean(text: str) -> str:
    return (text or "").replace("\ufffc", "").replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")


def page_text(hwnd: int, box, budget_s: float = 1.5) -> Optional[List[Dict[str, Any]]]:
    """Visible text of the web page / document in a window, from the app itself (UI Automation TextPattern) instead
    of from a picture: exact characters, in the page's own order, also when the window is covered.
    [{"text", "rects": [[x, y, w, h], ...]}] or None if the window has no such document (then use OCR).
    Passwords come as bullets; text scrolled out of view is not included."""
    if not available():
        return None
    import uiautomation as auto
    t_end = time.perf_counter() + budget_s
    win_area = max(1, (box[2] - box[0]) * (box[3] - box[1]))
    root = auto.ControlFromHandle(int(hwnd))
    if root is None:
        return None
    docs, queue = [], deque([(root, 0)])
    while queue and time.perf_counter() < t_end:
        ctrl, depth = queue.popleft()
        if depth > 0 and _role(ctrl) == "Document":
            b = _bbox(ctrl)
            try:
                if b and b[2] * b[3] >= DOC_MIN_SHARE * win_area and not ctrl.IsOffscreen:
                    pattern = ctrl.GetTextPattern()
                    if pattern:
                        docs.append((b, pattern))
                        continue  # its inner documents (frames) are part of its text
            except Exception:
                pass
        if depth < 14:
            try:
                queue.extend((k, depth + 1) for k in ctrl.GetChildren())
            except Exception:
                pass
    out: List[Dict[str, Any]] = []
    for b, pattern in docs:
        try:
            ranges = pattern.GetVisibleRanges()
        except Exception:
            continue
        for r in ranges:
            try:
                text = _clean(r.GetText(-1))
            except Exception:
                continue
            if not text.strip():
                continue
            rects = []
            if time.perf_counter() < t_end:  # huge pages: text matters more than its boxes
                try:
                    rects = [[int(q.left), int(q.top), int(q.right - q.left), int(q.bottom - q.top)]
                             for q in r.GetBoundingRectangles() if q.right > q.left and q.bottom > q.top]
                except Exception:
                    pass
            out.append({"text": text, "rects": rects})
    return out or None


def union(rects: List[List[int]]) -> List[int]:
    x, y = min(r[0] for r in rects), min(r[1] for r in rects)
    return [x, y, max(r[0] + r[2] for r in rects) - x, max(r[1] + r[3] for r in rects) - y]


def join_page(pieces: List[Dict[str, Any]]) -> str:
    """Page pieces in page order -> text. A new line where the page starts one, ' | ' between columns of a row and an
    empty line between separate blocks (cards, messages, paragraphs), so a price stays with its own title."""
    out, prev = "", None
    for p in pieces:
        text, rects = p["text"], p.get("rects") or []
        if not out:
            sep = ""
        elif not prev or not rects:
            sep = "\n"
        else:
            px, py, pw, ph = prev
            x, y, w, h = rects[0]
            line = max(1, min(ph, h))
            if min(py + ph, y + h) - max(py, y) > 0.5 * line and x >= px + pw - 2:      # same line, further right
                gap = x - (px + pw)
                sep = "" if gap < 0.12 * line else " " if gap < 0.8 * line else " | "
            elif 0 <= y - py and y - (py + ph) < 0.5 * line and x < px + pw + line and x + w > px - 12 * line:
                sep = "\n"
            else:
                sep = "\n\n"
        if sep and (out.endswith("\n") or text.startswith("\n")):
            sep = sep[1:] if sep.startswith("\n") else ""
        out += sep + text
        prev = rects[-1] if rects else None
    return out.strip()


def join_ocr(lines: List[Dict[str, Any]]) -> str:
    """OCR lines -> text in blocks. Windows OCR reads grids column by column; lines that stand close below each other
    (a card, a paragraph, a list) are kept together, and the blocks are put in reading order, row by row."""
    lines = [ln for ln in lines if ln.get("text") and ln.get("bbox")]
    blocks: List[List[Dict[str, Any]]] = []
    for ln in sorted(lines, key=lambda l: (l["bbox"][1], l["bbox"][0])):
        x, y, w, h = ln["bbox"]
        best, best_gap = None, None
        for b in blocks:
            bx, by, bw, bh = b[-1]["bbox"]
            gap, small = y - (by + bh), max(1.0, min(h, bh))
            shared = min(x + w, bx + bw) - max(x, bx)
            if -0.5 * small <= gap < 0.8 * small and max(h, bh) < 1.8 * small and shared > 0.3 * min(w, bw):
                if best is None or gap < best_gap:
                    best, best_gap = b, gap
        if best is None:
            blocks.append([ln])
        else:
            best.append(ln)
    return "\n\n".join("\n".join(ln["text"] for ln in b) for b in _reading_order(blocks))


def _cut(blocks: list, axis: int, min_gap: float) -> Optional[Tuple[list, list]]:
    """Split blocks at the widest empty stripe (axis 0 = left/right, 1 = top/bottom), or None."""
    spans = sorted(((u := union([ln["bbox"] for ln in b]))[axis], u[axis] + u[axis + 2], i) for i, b in enumerate(blocks))
    best, end = None, spans[0][1]
    for start, stop, _ in spans[1:]:
        if start - end >= min_gap and (best is None or start - end > best[0]):
            best = (start - end, start)
        end = max(end, stop)
    if best is None:
        return None
    first = {i for start, _, i in spans if start < best[1]}
    return [b for i, b in enumerate(blocks) if i in first], [b for i, b in enumerate(blocks) if i not in first]


def _reading_order(blocks: list, depth: int = 0) -> list:
    """Panes side by side (mail list | mail) are read one after the other; rows that line up across the gap
    (label | value, a grid of cards) are read row by row."""
    if len(blocks) < 2 or depth > 12:
        return blocks
    heights = sorted(ln["bbox"][3] for b in blocks for ln in b)
    line = max(1.0, heights[len(heights) // 2])
    sides = _cut(blocks, 0, 1.2 * line)
    if sides:
        tops = [[ln["bbox"][1] + ln["bbox"][3] / 2 for b in side for ln in b] for side in sides]
        small, big = sorted(tops, key=len)
        aligned = sum(any(abs(a - b) < 0.35 * line for b in big) for a in small) / len(small)
        if aligned < 0.7 and len(small) > 1:
            return _reading_order(sides[0], depth + 1) + _reading_order(sides[1], depth + 1)
    parts = _cut(blocks, 1, 0.8 * line)
    if parts:
        return _reading_order(parts[0], depth + 1) + _reading_order(parts[1], depth + 1)
    rows: list = []
    for b in blocks:  # sorted by their top
        y, h = b[0]["bbox"][1], b[0]["bbox"][3]
        if rows and y - rows[-1][0][0]["bbox"][1] < 0.6 * max(1.0, min(h, rows[-1][0][0]["bbox"][3])):
            rows[-1].append(b)
        else:
            rows.append([b])
    return [b for row in rows for b in sorted(row, key=lambda b: b[0]["bbox"][0])]
