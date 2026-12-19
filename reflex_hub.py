"""stormrider-mcp hub — the ONE watcher process + local HTTP API.

Runs as its own detached process (started on demand by reflex_client.ensure_hub).
Binds 127.0.0.1 only and requires the per-user token from
~/.stormrider-mcp/token on every request.

Endpoints (all need X-Reflex-Token or ?token=):
    GET  /health
    GET  /state                                watcher state + hub block (mode, confirms…)
    GET  /wait_settled?timeout_ms=&stable_ms=
    GET  /wait_change?timeout_ms=
    GET  /look?fresh=1&region=changed&b64=1    JSON meta (+ image_b64)
    GET  /look.jpg?fresh=1                     raw JPEG
    GET  /events
    GET  /confirm/pending
    POST /event        {"kind": "action", "text": "…"}
    POST /control      {"action": "stop" | "resume"}
    POST /confirm      {"id": "c1", "allow": true}
    POST /widget_rect  {"x":0,"y":0,"w":0,"h":0}
    POST /find         {"query": "Speichern", "window": "foreground", "mode": "precise"}
    POST /read         {"window": "foreground"} | {"region": [x, y, w, h]}
    POST /describe     {"question": "…", "window": …}
    POST /check        {"statement": "…", "window": …}
    GET  /vision       vision/motor status
    POST /shutdown
"""

from __future__ import annotations

import argparse
import base64
import collections
import io
import json
import os
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlparse

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import reflex_client  # noqa: E402
import reflex_core  # noqa: E402

VERSION = reflex_client.VERSION
USER_IDLE_FOR_RESUME_MS = 1500


def safe_jpeg_path(path: str) -> str:
    """save_path hardening: only *.jpg/*.jpeg, never overwrite a file that is not a JPEG (an agent misled by
    on-screen prompt injection must not be able to clobber arbitrary files)."""
    p = os.path.abspath(os.path.expanduser(str(path)))
    if os.path.splitext(p)[1].lower() not in (".jpg", ".jpeg"):
        raise ValueError(f"save_path must end in .jpg or .jpeg: {path!r}")
    if os.path.exists(p):
        if os.path.isdir(p):
            raise ValueError(f"save_path is a directory: {path!r}")
        with open(p, "rb") as fh:
            if fh.read(3) != b"\xff\xd8\xff":
                raise ValueError(f"refusing to overwrite a non-JPEG file: {path!r}")
    return p


def reflex_tree_check(rec):
    import reflex_tree
    return reflex_tree.check_current(rec)


class Hub:
    def __init__(self, port: int) -> None:
        self.port = int(port)
        self.lock = threading.RLock()
        self.events = deque(maxlen=80)
        self.mode = "running"            # running | paused_by_user | stopped
        self.last_user_input = 0.0
        self.talk_key = 0                # push-to-talk key of voice mode (does not count as user input)
        self.talk_pid, self.talk_signal = 0, None
        self.confirms = {}
        self._confirm_seq = 0
        self.widget_rects = []           # [[x, y, w, h], ...] physical px: strip and panel of the widget
        self._status = {}                # who -> {"kind", "ts"}: what voice mode and the agent are doing
        self._task = self._answer = ""   # for the widget only, never in /state (other agents read that)
        self._acted = 0.0                # last action or look of any client
        self.on_demand = False           # started by a program, not by the user: ends when nobody needs it
        self.last_use = time.time()
        self._clients, self._unknown_client = set(), False
        self.excludes = []               # extra exclusion rects [x, y, w, h]
        self.started = time.time()
        self.server = None
        self.monitor = None              # safety input monitor (low-level hooks)
        self.safety = None
        self.password_rects = []         # [[x, y, w, h], ...] physical px, masked in look
        self.tree_records = {}           # id -> {"ctrl", "node", "is_password"} from last tree dump
        self.tree_ts = 0.0
        self.tree_by_hwnd = collections.OrderedDict()  # hwnd -> (ts, records): find() only uses a tree of the window it looks at
        self.tree_all = collections.OrderedDict()  # id -> record of recent dumps (ids keep counting up), capped
        self._tree_seq = 1
        self.background = os.environ.get("REFLEX_BACKGROUND", "0") == "1"  # default for acts without background=
        try:
            import reflex_hub_vision

            self.vision = reflex_hub_vision.HubVision(self)
        except Exception as exc:  # non-Windows / missing deps: hub works without vision
            self.vision = None
            self._vision_err = repr(exc)
        self.watcher = reflex_core.ScreenWatcher(
            fps=float(os.environ.get("REFLEX_FPS", reflex_core.DEFAULT_FPS)),
            stable_ms=int(os.environ.get("REFLEX_STABLE_MS", reflex_core.DEFAULT_STABLE_MS)),
            idle_fps=float(os.environ.get("REFLEX_IDLE_FPS", reflex_core.IDLE_FPS)),
            capture=(os.environ.get("REFLEX_CAPTURE", "auto").strip().lower() or "auto"),
        )

    # -- events ------------------------------------------------------------

    def event(self, kind: str, text: str) -> None:
        with self.lock:
            self.events.append({"ts": round(time.time(), 3), "kind": str(kind)[:24], "text": str(text)[:240]})

    # -- control (kill switch / resume) -------------------------------------

    def control(self, action: str, source: str = "agent", wait_ms: int = 0) -> dict:
        """stop: anyone. resume: from paused_by_user after the user is idle 1.5 s (agent may wait up to wait_ms);
        from stopped (kill switch: 2x Esc / widget Stop) ONLY source="user" (widget Start, /reflex resume) -
        an agent must never lift the user's emergency stop itself."""
        act = (action or "").lower()
        if act == "stop":
            with self.lock:
                self.mode = "stopped"
            self.deny_all_confirms()
            self.event("safety", f"kill switch: stopped ({source})")
            return {"ok": True, "mode": "stopped"}
        if act in ("resume", "start"):
            with self.lock:
                mode = self.mode
            if mode == "running":
                return {"ok": True, "mode": "running"}
            if mode == "stopped" and source != "user":
                return {"ok": False, "mode": "stopped", "error": "the user stopped the agent (kill switch) - only the user "
                        "can resume (widget Start or /reflex resume). Do not retry; tell the user and wait."}
            deadline = time.time() + max(0, min(int(wait_ms or 0), 30000)) / 1000.0
            while True:
                idle_ms = (time.time() - self.last_user_input) * 1000.0 if self.last_user_input else 10**9
                if mode != "paused_by_user" or idle_ms >= USER_IDLE_FOR_RESUME_MS:
                    break
                if time.time() >= deadline:
                    return {"ok": False, "mode": mode, "idle_ms": round(idle_ms),
                            "error": "user is still using mouse/keyboard - wait for them; do not loop on resume "
                                     "(call again with wait_ms up to 30000, at most a few times, or ask the user)"}
                time.sleep(0.1)
                with self.lock:
                    mode = self.mode
            with self.lock:
                if self.mode == "stopped" and source != "user":  # Esc Esc while we waited: the stop wins
                    return {"ok": False, "mode": "stopped", "error": "the user stopped the agent (kill switch) while "
                            "waiting - only the user can resume. Do not retry; tell the user and wait."}
                self.mode = "running"
            self.event("safety", f"resumed ({source})")
            return {"ok": True, "mode": "running"}
        return {"ok": False, "error": f"unknown action {action!r}"}

    def set_talk_key(self, vk: int, pid: int = 0) -> dict:
        """Voice mode's push-to-talk key: holding it is talking to the agent, not working at the PC, so it does not
        pause the agent and other programs do not get it. Only keys from the push-to-talk list (never Esc); 0 = none.
        pid: the voice process; when it ends, however it ends, the key is a normal key again."""
        from reflex_safety import TALK_KEYS, TalkSignal
        if vk and vk not in TALK_KEYS.values():
            return {"ok": False, "error": "not a push-to-talk key"}
        if vk and pid and self.talk_signal is None:
            try:
                self.talk_signal = TalkSignal()
            except Exception:
                pass  # then the key works as before: not kept from other programs
        if not vk and self.talk_signal is not None:
            self.talk_signal.set(False)
        if vk and pid and pid != self.talk_pid:
            import reflex_proc
            if not reflex_proc.when_gone(pid, lambda: self._talk_owner_gone(pid)):
                return {"ok": False, "error": "voice process not found"}
        self.talk_key, self.talk_pid = int(vk), int(pid)
        return {"ok": True, "exclusive": self.talk_signal is not None}

    def _talk_owner_gone(self, pid: int) -> None:
        if self.talk_pid == pid:
            self.set_talk_key(0)

    def note_user_input(self) -> None:
        """Called by the low-level input hooks on REAL (non-injected) input."""
        self.last_user_input = time.time()
        with self.lock:
            if self.mode == "running":
                self.mode = "paused_by_user"

    def kill_switch(self) -> None:
        with self.lock:
            self.mode = "stopped"
        self.deny_all_confirms()
        self.event("safety", "2x Esc: stopped")

    def action_gate(self, background: bool = False):
        """Return None when agent actions are allowed, else an error dict. Background acts (UI Automation only,
        the user's mouse and keyboard untouched) also run while the user works; only the kill switch stops them."""
        with self.lock:
            mode = self.mode
        if mode == "running" or (background and mode == "paused_by_user"):
            return None
        if mode == "paused_by_user":
            return {"ok": False, "blocked": "paused_by_user",
                    "error": "user is using mouse/keyboard — call reflex_control action=resume wait_ms=10000 "
                             "(returns once the user has been idle 1.5 s); don't loop on it"}
        return {"ok": False, "blocked": "stopped",
                "error": "the user hit the kill switch — stop and tell the user; only they can resume (widget Start)"}

    # -- confirmations (risky actions) --------------------------------------

    def request_confirmation(self, text: str, timeout_s: float = 20.0, background: bool = False) -> bool:
        if self.action_gate(background) is not None:
            return False
        with self.lock:
            self._confirm_seq += 1
            cid = f"c{self._confirm_seq}"
            ev = threading.Event()
            self.confirms[cid] = {"id": cid, "text": str(text)[:300], "created": time.time(), "event": ev, "allow": False}
        self.event("confirm", f"waiting: {str(text)[:80]}")
        got = ev.wait(max(0.5, float(timeout_s)))
        with self.lock:
            rec = self.confirms.pop(cid, None)
        allowed = bool(got and rec and rec.get("allow"))
        self.event("confirm", "allowed" if allowed else "denied/timeout")
        return allowed

    def app(self, action: str, name: str, task: str = "", text: str = "") -> dict:
        """App profiles for MCP clients. Remembering asks the user: a client may have the text from a web page."""
        import reflex_apps
        try:
            if name.strip().lower() in ("", "foreground"):
                import reflex_tree
                _, hwnd, title = reflex_tree._resolve_window("foreground")
                key, shown = reflex_apps.app_of(reflex_tree._exe_name(int(hwnd or 0)), title)
            else:
                key, shown = reflex_apps.resolve(name)
            if not key:
                return {"ok": False, "error": "which program? pass app"}
            if action == "get":
                known = reflex_apps.brief(key, task)
                return {"ok": True, "app": shown, "known": known or f"nothing known about {shown} yet"}
            if action != "remember":
                return {"ok": False, "error": "action must be get or remember"}
            text = reflex_apps._clean(text)
            if not text:
                return {"ok": False, "error": "text is empty"}
            from reflex_widget import is_german
            ask = f"Für {shown} merken: {text}" if is_german() else f"Remember for {shown}: {text}"
            if not self.request_confirmation(ask, timeout_s=30.0, background=True):
                return {"ok": False, "blocked": "needs_confirmation", "error": "the user did not confirm it; do not retry"}
            reflex_apps.remember(key, shown, text)
            return {"ok": True, "app": shown, "remembered": text}
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}

    def learn_way(self, body: dict) -> dict:
        """A way an MCP client went (recorded by the MCP server). The client chose the wording, maybe after reading
        a page, so a new way needs the user's Yes. Asked in the background: the client does not wait for it."""
        import reflex_apps
        from reflex_widget import is_german
        try:
            key, name, task = (str(body.get(k) or "") for k in ("key", "app", "task"))
            steps, avoid = ([str(s) for s in body.get(k) or []] for k in ("steps", "avoid"))
            if reflex_apps.knows(key, task, steps):
                reflex_apps.learn(key, name, task, steps, avoid)
                return {"ok": True, "app": name, "learned": True, "note": "known way, it worked once more"}
            if self.action_gate(True) is not None:
                return self.action_gate(True)
            way = " > ".join(steps)
            ask = (f"Diesen Weg für {name} merken? \u201e{task}\u201c: {way}" if is_german()
                   else f"Remember this way for {name}? \"{task}\": {way}")

            def wait():
                if self.request_confirmation(ask, timeout_s=60.0, background=True):
                    reflex_apps.learn(key, name, task, steps, avoid)
            threading.Thread(target=wait, daemon=True, name="learn").start()
            return {"ok": True, "app": name, "asked": "the user decides in the widget whether to keep it; nothing more to do"}
        except (OSError, ValueError, TypeError) as exc:
            return {"ok": False, "error": str(exc)}

    def answer_confirm(self, cid: str, allow: bool) -> bool:
        with self.lock:
            rec = self.confirms.get(cid)
            if not rec:
                return False
            rec["allow"] = bool(allow)
            rec["event"].set()
            return True

    def deny_all_confirms(self) -> None:
        with self.lock:
            for rec in self.confirms.values():
                rec["allow"] = False
                rec["event"].set()

    def pending_confirms(self):
        with self.lock:
            now = time.time()
            return [{"id": r["id"], "text": r["text"], "age_ms": round((now - r["created"]) * 1000.0)}
                    for r in self.confirms.values()]

    # -- who needs this hub ----------------------------------------------------
    IDLE_S = float(os.environ.get("REFLEX_HUB_IDLE_S", "900"))        # nobody used it for this long; 0 = never end
    CLIENTS_GONE_S = float(os.environ.get("REFLEX_HUB_GONE_S", "60"))  # shorter when all programs that used it have ended
    NO_USE = ("/health", "/widget_rect", "/confirm", "/confirm/pending")

    def used(self, path: str, client: str) -> None:
        if client == "widget" or path in self.NO_USE:
            return
        self.last_use = time.time()
        if client in self._clients:
            return
        import reflex_proc
        self._clients.add(client)
        if not (client.isdigit() and reflex_proc.when_gone(int(client), lambda: self._clients.discard(client))):
            self._unknown_client = True  # e.g. curl, a script: nobody can tell when it is gone, so only the time counts

    def needed(self) -> bool:
        """False once a hub that a program started by the way may end. Never while the user's stop (Esc Esc) holds: it
        must not get lost through a restart."""
        if not self.on_demand or self.IDLE_S <= 0 or self.mode == "stopped" or self.talk_pid or self.confirms:
            return True
        if self.status_kind() != "idle":
            return True
        gone = not self._clients and not self._unknown_client
        return time.time() - self.last_use < (self.CLIENTS_GONE_S if gone else self.IDLE_S)

    def end_when_unused(self, every_s: float = 5.0) -> None:
        def watch():
            while self.needed():
                time.sleep(every_s)
            self.event("hub", "nobody needs the hub any more, ending")
            self.server.shutdown()
        threading.Thread(target=watch, daemon=True, name="unused").start()

    # -- what Stormrider is doing, for the widget ------------------------------
    STATUS_ORDER = ("listening", "transcribing", "working", "thinking", "speaking")

    def set_status(self, who: str, kind: str, task=None, answer=None) -> None:
        with self.lock:
            if kind in self.STATUS_ORDER:
                self._status[str(who)[:20]] = {"kind": kind, "ts": time.time()}
            else:
                self._status.pop(str(who)[:20], None)
            if task is not None:
                self._task, self._answer = str(task)[:400], ""
            if answer is not None:
                self._answer = str(answer)[:1000]

    def status_kind(self) -> str:
        """The most important thing going on. Entries of a process that died without a word expire."""
        now = time.time()
        with self.lock:
            kinds = {s["kind"] for s in self._status.values() if now - s["ts"] < 120.0}
            if now - self._acted < 2.5 and not kinds:  # other MCP clients do not report, their actions show it
                kinds.add("working")
        return next((k for k in self.STATUS_ORDER if k in kinds), "idle")

    def status(self) -> dict:
        """Everything the widget shows, in one request."""
        st, pending, kind = self.snapshot(), self.pending_confirms(), self.status_kind()
        with self.lock:
            return {"ok": True, "mode": self.mode, "kind": kind, "task": self._task, "answer": self._answer,
                    "pending": pending, "error": st.get("error"), "events": list(self.events)[-2:]}

    # -- state -------------------------------------------------------------

    def snapshot(self) -> dict:
        now_ts = time.time()
        if now_ts - getattr(self, "_excl_ts", 0.0) > 3.0:
            self._excl_ts = now_ts
            try:
                self.refresh_excludes()
            except Exception:
                pass
        st = self.watcher.state()
        with self.lock:
            st["hub"] = {
                "mode": self.mode,
                "pid": os.getpid(),
                "uptime_s": round(time.time() - self.started, 1),
                "pending_confirms": len(self.confirms),
                "widget_rects": self.widget_rects,
                "input_monitor": bool(self.monitor is not None and getattr(self.monitor, "installed", False)),
                "last_user_input_age_ms": round((time.time() - self.last_user_input) * 1000.0) if self.last_user_input else None,
            }
            st["events_tail"] = list(self.events)[-3:]
        return st

    # -- tree (UI Automation) ------------------------------------------------

    def tree_dump(self, window: str = "foreground", max_depth: int = 6, max_nodes: int = 200) -> dict:
        try:
            import reflex_tree
        except Exception as exc:
            return {"ok": False, "error": f"tree unavailable: {exc!r}", "nodes": []}
        with self.lock:  # reserve the whole id range now: parallel dumps (MCP clients, voice) never share ids
            start = self._tree_seq
            self._tree_seq += max(10, min(int(max_nodes), 1000))
        res, records = reflex_tree.dump(window=window, max_depth=max_depth, max_nodes=max_nodes, id_start=start)
        if res.get("ok"):
            with self.lock:
                self.tree_records = records
                self.tree_ts = time.time()
                hwnd = int((res.get("window") or {}).get("hwnd") or 0)
                if hwnd:
                    self.tree_by_hwnd[hwnd] = (self.tree_ts, records)
                    self.tree_by_hwnd.move_to_end(hwnd)
                    while len(self.tree_by_hwnd) > 16:
                        self.tree_by_hwnd.popitem(last=False)
                self.tree_all.update(records)
                while len(self.tree_all) > 4000:
                    self.tree_all.popitem(last=False)
                self.password_rects = list(res.get("password_rects") or [])
            win = res.get("window") or {}
            self.event("tree", f"{res.get('count')} nodes · {res.get('elapsed_ms')} ms · {str(win.get('title', ''))[:40]}")
        return res

    # -- act (hands: UIA patterns first, SendInput fallback) -----------------

    def tiles_bbox(self, tiles):
        """Screen-px bbox [x,y,w,h] covering the given (tx,ty) tiles, or None."""
        if not tiles:
            return None
        scr = self.watcher.state().get("screen", [0, 0])
        if scr[0] <= 0 or scr[1] <= 0:
            return None
        txs = [t[0] for t in tiles]
        tys = [t[1] for t in tiles]
        x0 = int(min(txs) * scr[0] / reflex_core.TILE_COLS)
        x1 = int((max(txs) + 1) * scr[0] / reflex_core.TILE_COLS)
        y0 = int(min(tys) * scr[1] / reflex_core.TILE_ROWS)
        y1 = int((max(tys) + 1) * scr[1] / reflex_core.TILE_ROWS)
        return [x0, y0, max(1, x1 - x0), max(1, y1 - y0)]

    def do_act(self, body: dict) -> dict:
        background = bool(body.get("background")) if body.get("background") is not None else self.background
        gate = self.action_gate(background)
        if gate is not None:
            return gate
        try:
            self.refresh_excludes()
        except Exception:
            pass
        try:
            import reflex_act
        except Exception as exc:
            return {"ok": False, "error": f"act unavailable: {exc!r}"}
        action = str(body.get("action") or "").lower()
        if not action:
            return {"ok": False, "error": "missing action"}
        if background and action not in self._BACKGROUND_OK:
            return {"ok": False, "blocked": "needs_foreground",
                    "error": f"{action} needs the real mouse/keyboard; background mode only clicks and types into "
                             "elements (id or target found in the UI tree). Ask the user or run without background."}
        found = None
        target = str(body.get("target") or "").strip()
        if target and not body.get("id") and body.get("x") is None and action in (
                "click", "double_click", "right_click", "type", "move", "scroll", "path"):
            if self.vision is None:
                return {"ok": False, "error": "target needs the vision layer (unavailable)"}
            if background:  # only the UI tree can act without the mouse: look there, fresh
                self.tree_dump(str(body.get("window") or "foreground"), max_depth=12, max_nodes=400)
            found = self.vision.find(target, window=body.get("window", "foreground"),
                                     mode=str(body.get("find_mode") or "precise"),
                                     use="uia" if background else "uia,ocr,vlm")
            if not found.get("ok"):
                return {"ok": False, "error": f"target not found: {target!r}", "found": found}
            found, doubt = self._doubt(action, target, found, body)
            if doubt:
                found["conf"] = min(float(found.get("conf") or 0), 0.3)
            min_conf = float(body.get("min_conf", 0.6) if body.get("min_conf") is not None else 0.6)
            if float(found.get("conf") or 0) < min_conf:
                return {"ok": False, "blocked": "low_confidence",
                        "error": f"found {target!r} only with conf {found.get('conf')} < {min_conf}: verify "
                                 "(reflex_look / reflex_check) or pass min_conf lower / x,y explicitly"
                                 + (f". Reason: {doubt}" if doubt else ""),
                        "found": found}
            if action == "path":  # points/strokes are fractions 0..1 of the target's box (e.g. a canvas)
                bx, by, bw, bh = [float(v) for v in found["bbox"]]
                rel = lambda pl: [[bx + float(q[0]) * bw, by + float(q[1]) * bh] for q in pl]
                body = dict(body, points=rel(body.get("points") or []) if body.get("points") else None,
                            strokes=[rel(st) for st in body.get("strokes") or []] or None)
            elif (found.get("source") == "uia" and (found.get("detail") or {}).get("id")
                  and action in ("click", "double_click", "type")):  # a UI element: act through it (no mouse needed)
                body = dict(body, id=found["detail"]["id"], label=body.get("label") or target)
            else:
                body = dict(body, x=found["point"][0], y=found["point"][1], label=body.get("label") or target)
        node_id = body.get("id")
        rec = self.tree_all.get(str(node_id)) if node_id else None
        if node_id and rec is None:
            return {"ok": False, "blocked": "unknown_id",
                    "error": f"no element {node_id!r} (ids come from reflex_tree; read the tree again)"}
        if rec is not None:
            problem, bbox_now = reflex_tree_check(rec)
            if problem:
                return {"ok": False, "blocked": "stale_target",
                        "error": f"{node_id}: {problem}; nothing was done. Read the tree again (reflex_tree) and "
                                 "use the new id."}
            rec = dict(rec, node=dict(rec["node"], bbox=bbox_now))  # it may have scrolled: act where it is now
        if background and rec is None:
            return {"ok": False, "blocked": "needs_foreground",
                    "error": "background mode acts only on UI elements (id, or a target the UI tree has); this one "
                             "would need the real mouse/keyboard."}
        node = rec["node"] if rec else None
        label = str(body.get("label") or (node.get("name") if node else "") or "")
        text = body.get("text")
        if action == "type" and text:
            label = (label + " " + str(text)).strip() if label else str(text)
        try:
            import reflex_safety

            risky = reflex_safety.is_risky(label, bool(body.get("risky")))
        except Exception:
            risky = bool(body.get("risky"))
        if risky:
            ok = self.request_confirmation(
                f"{action}: {label[:120] or f'{body.get(chr(120))},{body.get(chr(121))}'}",
                timeout_s=float(body.get("confirm_timeout_s", 20) or 20), background=background,
            )
            if not ok:
                return {"ok": False, "blocked": "needs_confirmation",
                        "error": "risky action not confirmed (denied or timeout)"}
        if action in ("type", "hotkey") and not node_id:
            guard = self._ensure_key_window(reflex_act, body.get("window"))
            if guard is not None:
                return guard
        win_before = reflex_act.foreground_title()
        self.watcher.changed_tiles_since_reset(reset=True)
        t0 = time.perf_counter()
        try:
            res = (self._run_background(reflex_act, action, rec, text) if background
                   else self._run_act(reflex_act, action, body, rec, text))
        except Exception as exc:
            res = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        acted_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        self.event("act", f"{action} {label[:50]} — {'ok' if res.get('ok') else 'FAIL'}")
        settle_timeout = int(body.get("settle_timeout_ms", 2000) or 2000)
        try:
            settled = self.watcher.wait_settled(settle_timeout, None)
        except Exception as exc:
            settled = {"result": "error", "error": repr(exc)}
        tiles = self.watcher.changed_tiles_since_reset(reset=False)
        diff = {
            "changed": bool(tiles),
            "tiles": len(tiles),
            "bbox": self.tiles_bbox(tiles),
            "ratio": settled.get("last_change_ratio"),
        }
        win_after = reflex_act.foreground_title()
        self._last_press = None
        if self.vision is not None and hasattr(self.vision, "note_action"):
            self.vision.note_action((found or {}).get("point"))
        if res.get("ok") and action in ("click", "double_click", "right_click", "hotkey"):
            self._last_press = (time.time(), ((found or {}).get("window") or {}).get("hwnd"),
                                bool(tiles) or win_after != win_before)
        if found is not None:
            res["found"] = {k: found.get(k) for k in ("bbox", "point", "conf", "source", "total_ms")}
            res["found"].update({k: v for k, v in (found.get("detail") or {}).items()
                                 if k in ("role", "name") and found.get("source") == "uia"})
            if found.get("source") == "ocr" and (found.get("detail") or {}).get("text_score") == 1.0:
                res["found"].update(role="text", name=target)  # read on the screen exactly like this
            if (found.get("detail") or {}).get("also_at"):
                res["found"]["also_at"] = found["detail"]["also_at"]  # the same text is there too: was it the right one?
        res["acted_ms"] = acted_ms
        res["settled"] = {"result": settled.get("result"), "waited_ms": settled.get("waited_ms"),
                          "ui_state": settled.get("ui_state")}
        res["diff"] = diff
        res["window"] = {"before": win_before, "after": win_after, "new_window": win_after != win_before}
        return res

    @staticmethod
    def _fg_info():
        import ctypes
        from ctypes import wintypes
        u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
        h = int(u32.GetForegroundWindow() or 0)
        if not h:
            return 0, "", ""
        h = int(u32.GetAncestor(ctypes.c_void_p(h), 2) or h)
        buf = ctypes.create_unicode_buffer(512)
        u32.GetWindowTextW(ctypes.c_void_p(h), buf, 512)
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(ctypes.c_void_p(h), ctypes.byref(pid))
        exe = ""
        hp = k32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if hp:
            n = wintypes.DWORD(512)
            pbuf = ctypes.create_unicode_buffer(512)
            if k32.QueryFullProcessImageNameW(hp, 0, pbuf, ctypes.byref(n)):
                exe = pbuf.value.rsplit("\\", 1)[-1].lower()
            k32.CloseHandle(hp)
        return h, buf.value, exe

    _SHELL_EXES = {"searchhost.exe", "startmenuexperiencehost.exe", "searchapp.exe", "shellexperiencehost.exe",
                   "explorer.exe"}

    def _launch(self, act, app: str, timeout_s: float) -> dict:
        """Start an app the way a person does (Windows key, type its name, Enter) and wait until its window is in
        front. One call instead of four model steps; the keys only ever go to the Start menu / search."""
        if not app:
            return {"ok": False, "error": "launch needs app=<name as in the Start menu>"}
        before, _t, _e = self._fg_info()
        act.hotkey("win")
        t = time.time()
        while time.time() - t < 3:  # wait for the Start menu / search to be in front
            time.sleep(0.1)
            _h, _ti, exe = self._fg_info()
            if exe in self._SHELL_EXES and _h != before:
                break
        else:
            return {"ok": False, "error": "the Start menu did not open; nothing was typed"}
        time.sleep(0.25)
        act.type_text(app)
        time.sleep(0.8)  # search results
        if self._fg_info()[2] not in self._SHELL_EXES:
            return {"ok": False, "error": "the Start menu closed before Enter; not pressing Enter"}
        act.hotkey("enter")
        t = time.time()
        while time.time() - t < timeout_s:
            time.sleep(0.15)
            h, title, exe = self._fg_info()
            if h and h != before and exe not in self._SHELL_EXES and title:
                return {"ok": True, "app": app, "hwnd": h, "title": title, "exe": exe,
                        "launch_ms": round((time.time() - t) * 1000)}
        return {"ok": False, "error": f"no new window in front {timeout_s:.0f} s after launching {app!r}"}

    def _ensure_key_window(self, reflex_act, window) -> Optional[dict]:
        """type/hotkey with window=<title|hwnd>: keystrokes go to the foreground window, so make sure it is that
        window (focus it if needed) or refuse. Without window the keys go to whatever is in front (old behaviour)."""
        w = str(window or "").strip()
        if not w or w.lower() in ("foreground", "screen"):
            return None
        try:
            import ctypes
            import reflex_tree
            _root, hwnd, title = reflex_tree._resolve_window(w)
            if not hwnd:
                return {"ok": False, "blocked": "window_not_found",
                        "error": f"no visible window matches {w!r}; keys were not sent"}
            u32 = ctypes.windll.user32
            root_of = lambda h: int(u32.GetAncestor(ctypes.c_void_p(h), 2) or h)  # GA_ROOT
            if root_of(int(u32.GetForegroundWindow() or 0)) != root_of(int(hwnd)):
                reflex_act.focus_window(int(hwnd))
                time.sleep(0.15)
            if root_of(int(u32.GetForegroundWindow() or 0)) != root_of(int(hwnd)):
                return {"ok": False, "blocked": "wrong_window",
                        "error": f"could not bring {title or w!r} to the front; keys were not sent",
                        "foreground": reflex_act.foreground_title()}
        except Exception as exc:
            return {"ok": False, "blocked": "wrong_window", "error": f"window check failed: {exc!r}; keys were not sent"}
        return None

    _SELECT_ROLES = ("RadioButton", "ListItem", "TabItem", "TreeItem", "DataItem")
    _BACKGROUND_OK = ("click", "double_click", "type")

    @staticmethod
    def _run_background(act, action: str, rec, text) -> dict:
        """Background mode: UI Automation patterns only; the user's mouse and keyboard are never touched."""
        ctrl = rec["ctrl"]
        m = (act.try_uia_set_value(ctrl, str(text or "")) if action == "type"
             else act.try_uia_click(ctrl, double=(action == "double_click")))
        if m:
            return {"ok": True, "method": "uia_" + m, "background": True}
        return {"ok": False, "blocked": "needs_foreground", "background": True,
                "error": f"this {rec['node'].get('role')} offers no UI Automation "
                         f"{'value' if action == 'type' else action.replace('_', ' ')} pattern; it would need the "
                         f"real {'keyboard' if action == 'type' else 'mouse'}. Nothing was done."}

    @staticmethod
    def _coords(body, node):
        x = body.get("x")
        y = body.get("y")
        if x is not None and y is not None:
            return float(x), float(y)
        if node and node.get("bbox"):
            bx, by, bw, bh = node["bbox"]
            return bx + bw / 2.0, by + bh / 2.0
        raise ValueError("no coordinates: pass x,y or an id from reflex_tree")

    def _motor(self):
        """MotorProcess (smooth 120 Hz moves in its own process) or None -> reflex_act fallback."""
        if self.vision is None or os.environ.get("REFLEX_MOTOR", "1") == "0":
            return None
        try:
            return self.vision.motor()
        except Exception as exc:
            self.event("motor", f"unavailable: {exc!r}")
            return None

    def _motor_call(self, fn, *args, **kw):
        import reflex_motor
        try:
            fn(*args, **kw)
            return {"ok": True, "method": "motor"}
        except reflex_motor.Takeover as exc:
            self.note_user_input()
            return {"ok": False, "blocked": "paused_by_user", "error": f"user took over: {exc}"}
        except reflex_motor.Refused as exc:
            return {"ok": False, "error": f"motor refused: {exc}"}

    _last_press = None  # (time, window, did anything change) of the last click or hotkey

    def _doubt(self, action: str, target: str, found: dict, body: dict) -> tuple:
        """(found, reason to doubt it or None) for a target that was not read as text but guessed from the picture.
        Two cases where such a guess is mostly wrong: the click before changed nothing (the menu did not open, so its
        entry cannot be there), and a click into the middle of something that fills much of the window."""
        if not str(found.get("source") or "").startswith("vlm") or action not in (
                "click", "double_click", "right_click", "type"):
            return found, None
        win = found.get("window") or {}
        at, hwnd, changed = self._last_press or (0.0, None, True)
        if not changed and time.time() - at < 5.0 and hwnd in (None, win.get("hwnd")):
            time.sleep(0.25)  # maybe it only opened late: read once more, as text only
            again = self.vision.find(target, window=body.get("window", "foreground"), use="uia,ocr")
            if again.get("ok"):
                return again, None
            return found, "the click or key press before changed nothing (did a menu not open?) and this text is not there"
        (_, _, w, h), rect = found.get("bbox") or (0, 0, 0, 0), win.get("rect") or (0, 0, 0, 0)
        if w * h > 0.15 * max(1, (rect[2] - rect[0]) * (rect[3] - rect[1])):
            return found, "only a large area was found, not an element with this name"
        return found, None

    def _run_act(self, act, action: str, body: dict, rec, text):
        ctrl = rec["ctrl"] if rec else None
        node = rec["node"] if rec else None
        held = {"keys": body["hold_keys"]} if body.get("hold_keys") else {}
        if held:
            import reflex_motor
            held["keys"] = reflex_motor.hold_keys(held["keys"])
            if action not in ("click", "double_click", "right_click", "path", "drag") or self._motor() is None:
                return {"ok": False, "error": "hold_keys works with click, path and drag on the motor process"}
        if body.get("button"):
            if body["button"] not in ("left", "right", "middle"):
                return {"ok": False, "error": "button is left, right or middle"}
            if action not in ("path", "drag"):
                return {"ok": False, "error": "button is for path and drag; use right_click for a right click"}
            held["button"] = body["button"]
        if action in ("click", "double_click", "right_click"):
            # Foreground: items UIA can only "select" (tool radio buttons, list/tab items) get a real click,
            # because apps such as Paint report Select as done and ignore it. Background mode keeps the pattern.
            if (ctrl is not None and not held and action in ("click", "double_click") and body.get("x") is None
                    and (node or {}).get("role") not in self._SELECT_ROLES):
                m = act.try_uia_click(ctrl, double=(action == "double_click"))
                if m:
                    return {"ok": True, "method": "uia_" + m}
            x, y = self._coords(body, node)
            motor = self._motor()
            if motor is not None:
                return self._motor_call(motor.click, x, y, "right" if action == "right_click" else "left",
                                        double=(action == "double_click"), **held)
            return act.click(x, y, "right" if action == "right_click" else "left", double=(action == "double_click"))
        if action == "move":
            x, y = self._coords(body, node)
            motor = self._motor()
            if motor is None:
                return {"ok": False, "error": "move needs the motor process"}
            return self._motor_call(motor.move_to, x, y)
        if action == "path":
            strokes = [st for st in (body.get("strokes") or ([body["points"]] if body.get("points") else [])) if st]
            if not strokes or any(len(st) < 2 for st in strokes):
                return {"ok": False, "error": "path needs points: [[x,y], ...] (≥2) or strokes: [[[x,y],…], …]"}
            motor = self._motor()
            if motor is None:
                return {"ok": False, "error": "path needs the motor process"}
            for st in strokes:  # several strokes in one call: a whole drawing without one model step per line
                res = self._motor_call(motor.path, [(float(q[0]), float(q[1])) for q in st],
                                       speed=float(body.get("speed") or 1200), hold=bool(body.get("hold", True)),
                                       smooth=body.get("smooth"), **held)
                if not res.get("ok"):
                    return res
            return {"ok": True, "method": "motor", "strokes": len(strokes)}
        if action == "launch":
            return self._launch(act, str(body.get("app") or body.get("text") or "").strip(),
                                float(body.get("timeout_s") or 12))
        if action == "type":
            if ctrl is not None and body.get("x") is None:
                m = act.try_uia_set_value(ctrl, str(text or ""))
                if m:
                    return {"ok": True, "method": "uia_" + m}
                x, y = self._coords(body, node)
                act.click(x, y)
                time.sleep(0.05)
            return act.type_text(str(text or ""))
        if action == "hotkey":
            return act.hotkey(body.get("keys") or body.get("text") or "")
        if action == "scroll":
            return act.scroll(str(body.get("direction") or "down"), int(body.get("amount") or 3),
                              body.get("x"), body.get("y"))
        if action == "drag":
            frm = body.get("from") or []
            to = body.get("to") or []
            if len(frm) != 2 or len(to) != 2:
                return {"ok": False, "error": "drag needs from:[x,y], to:[x,y]"}
            motor = self._motor()
            if motor is not None:
                dist = ((float(to[0]) - float(frm[0])) ** 2 + (float(to[1]) - float(frm[1])) ** 2) ** 0.5
                speed = max(200.0, dist / max(0.12, int(body.get("duration_ms") or 500) / 1000.0))
                return self._motor_call(motor.drag, (float(frm[0]), float(frm[1])), (float(to[0]), float(to[1])),
                                        speed=speed, **held)
            if held:
                return {"ok": False, "error": "drag with another button needs the motor process"}
            return act.drag(float(frm[0]), float(frm[1]), float(to[0]), float(to[1]),
                            int(body.get("duration_ms") or 500))
        if action == "focus_window":
            hwnd = body.get("hwnd")
            if hwnd is None and str(body.get("window") or "").strip() not in ("", "foreground", "screen"):
                import reflex_tree
                _root, hwnd, _title = reflex_tree._resolve_window(str(body["window"]))
                if not hwnd:
                    return {"ok": False, "error": f"no visible window matches {body['window']!r}"}
            if hwnd is None:
                return {"ok": False, "error": "focus_window needs hwnd or window=<title>"}
            return act.focus_window(int(hwnd))
        return {"ok": False, "error": f"unknown action {action!r}"}

    # -- look --------------------------------------------------------------

    def redact(self, data: bytes | None) -> bytes | None:
        """Black out known password-field rectangles (from reflex_tree) in a JPEG keyframe."""
        if not data:
            return data
        with self.lock:
            rects = list(self.password_rects)
        if not rects:
            return data
        try:
            import io as _io

            from PIL import ImageDraw
            from reflex_core import Image

            img = Image.open(_io.BytesIO(data)).convert("RGB")
            scr = self.watcher.state().get("screen", [1, 1])
            sx = img.width / max(1, scr[0])
            sy = img.height / max(1, scr[1])
            draw = ImageDraw.Draw(img)
            for (x, y, w, h) in rects:
                draw.rectangle([x * sx - 3, y * sy - 3, (x + w) * sx + 3, (y + h) * sy + 3], fill=(0, 0, 0))
            buf = _io.BytesIO()
            img.save(buf, format="JPEG", quality=72)
            return buf.getvalue()
        except Exception:
            return data

    def refresh_excludes(self) -> None:
        """Mask widget rect + taskbar clock + user exclude.json list out of the diff."""
        rects = []
        with self.lock:
            rects.extend(self.widget_rects)
            rects.extend(self.excludes)
        try:
            import ctypes

            u32 = ctypes.windll.user32
            hwnd = u32.FindWindowW("Shell_TrayWnd", None)
            if hwnd:
                class _RECT(ctypes.Structure):
                    _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
                tr = _RECT()
                u32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(tr))
                tw, th = tr.r - tr.l, tr.b - tr.t
                scr = self.watcher.state().get("screen", [0, 0])
                if 0 < th < tw and tr.t > scr[1] / 2.0:  # bottom taskbar
                    cw = int(th * 4.6)
                    rects.append([tr.r - cw, tr.t, cw, th])
        except Exception:
            pass
        try:
            cfg = reflex_client.config_dir() / "exclude.json"
            if cfg.exists():
                data = json.loads(cfg.read_text(encoding="utf-8"))
                for r in (data if isinstance(data, list) else data.get("rects", [])):
                    rects.append(r)
        except Exception:
            pass
        self.watcher.set_excludes(rects)
        self.excludes_active = rects

    def _crop_region(self, data, region):
        """Crop a keyframe to a screen-px bbox (changed / x,y,w,h); fall back to full."""
        if not data:
            return data, "full"
        reg = (region or "changed").strip().lower()
        scr = self.watcher.state().get("screen", [0, 0])
        bbox = None
        if reg in ("changed", "auto", ""):
            tiles = self.watcher.changed_tiles_since_reset(False)
            bbox = self.tiles_bbox(tiles)
            if bbox is None or scr[0] <= 0:
                return data, "full"
            mx = int(scr[0] / reflex_core.TILE_COLS)
            my = int(scr[1] / reflex_core.TILE_ROWS)
            bbox = [max(0, bbox[0] - mx), max(0, bbox[1] - my),
                    min(scr[0], bbox[2] + 2 * mx), min(scr[1], bbox[3] + 2 * my)]
        elif reg == "full":
            return data, "full"
        else:
            try:
                parts = [int(float(v)) for v in reg.replace(" ", "").split(",")]
                if len(parts) != 4:
                    raise ValueError
                bbox = parts
            except Exception:
                return data, "full"
        try:
            import io as _io

            from reflex_core import Image

            img = Image.open(_io.BytesIO(data)).convert("RGB")
            sw, sh = scr if scr[0] > 0 else (img.width, img.height)
            sx = img.width / float(sw)
            sy = img.height / float(sh)
            x, y, w, h = bbox
            box = (max(0, int(x * sx)), max(0, int(y * sy)),
                   min(img.width, int((x + w) * sx)), min(img.height, int((y + h) * sy)))
            if box[2] - box[0] < 24 or box[3] - box[1] < 24:
                return data, "full"
            buf = _io.BytesIO()
            img.crop(box).save(buf, format="JPEG", quality=80)
            return buf.getvalue(), [int(x), int(y), int(w), int(h)]
        except Exception:
            return data, "full"

    def look(self, fresh: bool = True, save_path: str | None = None, region: str | None = None,
             include_b64: bool = True) -> dict:
        meta = self.watcher.look(save_path=None, fresh=fresh)
        data = meta.pop("image_bytes", None)
        data = self.redact(data)
        if (region or "changed").strip().lower() != "full":
            data, used = self._crop_region(data, region)
            meta["region"] = used
        else:
            meta["region"] = "full"
        st = self.watcher.state()
        meta["covers"] = st.get("covers")
        meta["monitors"] = st.get("monitors")
        if save_path and data:
            save_path = safe_jpeg_path(save_path)
            os.makedirs(os.path.dirname(os.path.abspath(save_path)), exist_ok=True)
            with open(save_path, "wb") as fh:
                fh.write(data)
            meta["saved_to"] = os.path.abspath(save_path)
        if include_b64 and data is not None:
            meta["image_b64"] = base64.b64encode(data).decode("ascii")
        with self.lock:
            meta["hub_mode"] = self.mode
        return meta

    def look_jpeg(self, fresh: bool = True) -> bytes | None:
        meta = self.watcher.look(fresh=fresh)
        return self.redact(meta.get("image_bytes"))

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> None:
        self.watcher.start()
        self.refresh_excludes()
        try:
            import reflex_safety

            self.safety = reflex_safety
            self.monitor = reflex_safety.InputMonitor(self)
            ok = self.monitor.start()
            self.event("safety", "input monitor installed" if ok else "input monitor NOT installed")
        except Exception as exc:
            self.event("safety", f"input monitor error: {exc!r}")
        if self.vision is not None:  # hub, widget and Ollama are one unit: start Ollama now if it is not running
            def _ollama():
                try:
                    import reflex_vision
                    st = reflex_vision.ensure_ollama()
                    self.event("vision", "Ollama started" if st.get("started") else
                               ("Ollama running" if st.get("ok") else st.get("error", "Ollama unavailable")))
                except Exception as exc:
                    self.event("vision", f"Ollama check failed: {exc!r}")
            threading.Thread(target=_ollama, daemon=True, name="ollama").start()
        if self.vision is not None and os.environ.get("REFLEX_VISION_WARMUP", "1") != "0":
            self.vision.warmup_async()
        self.event("hub", f"started pid {os.getpid()} on :{self.port}")
        if os.environ.get("REFLEX_WIDGET", "1") != "0":
            self._spawn_widget()

    def _spawn_widget(self) -> None:
        """Show the pill (status, pause/stop/resume, confirmations). The widget itself refuses to run twice."""
        try:
            import subprocess
            from pathlib import Path as _P
            exe = sys.executable
            if os.name == "nt":
                w = _P(exe).with_name("pythonw.exe")
                exe = str(w) if w.is_file() else exe
            script = str(_P(__file__).resolve().with_name("reflex_widget.py"))
            flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0  # DETACHED_PROCESS | NEW_PROCESS_GROUP
            kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
            try:
                self._widget_proc = subprocess.Popen([exe, script, "--port", str(self.port)],
                                                     creationflags=flags | 0x01000000, **kw)
            except OSError:
                self._widget_proc = subprocess.Popen([exe, script, "--port", str(self.port)], creationflags=flags, **kw)
            self.event("hub", "widget started")
        except Exception as exc:
            self.event("hub", f"widget not started: {exc!r}")

    def shutdown(self) -> None:
        try:  # the pill belongs to this hub (it also closes itself a few seconds after the hub is gone)
            wp = getattr(self, "_widget_proc", None)
            if wp is not None and wp.poll() is None:
                wp.terminate()
        except Exception:
            pass
        try:
            if self.vision is not None:
                self.vision.close()
        except Exception:
            pass
        try:  # only an Ollama this hub started itself
            if "reflex_vision" in sys.modules:
                sys.modules["reflex_vision"].stop_ollama()
        except Exception:
            pass
        try:
            if self.monitor is not None:
                self.monitor.stop()
        except Exception:
            pass
        try:
            self.watcher.stop()
        except Exception:
            pass
        self.deny_all_confirms()


TOKEN = reflex_client.get_or_create_token()


def make_handler(hub: Hub):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _authed(self) -> bool:
            tok = self.headers.get("X-Reflex-Token")
            if not tok:
                tok = (parse_qs(urlparse(self.path).query).get("token") or [""])[0]
            if not TOKEN or tok != TOKEN:
                self._json({"error": "unauthorized"}, 401)
                return False
            hub.used(urlparse(self.path).path, self.headers.get("X-Reflex-Client") or "")
            return True

        def _json(self, obj, code: int = 200) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _read_body(self) -> dict:
            try:
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                return {}

        def do_GET(self):  # noqa: N802
            if not self._authed():
                return
            u = urlparse(self.path)
            q = parse_qs(u.query)
            p = u.path
            if p == "/health":
                return self._json({"ok": True, "name": "stormrider-mcp", "version": VERSION,
                                   "pid": os.getpid(), "port": hub.port})
            if p == "/state":
                return self._json(hub.snapshot())
            if p == "/wait_settled":
                timeout = int((q.get("timeout_ms") or ["4000"])[0])
                stable = (q.get("stable_ms") or [None])[0]
                return self._json(hub.watcher.wait_settled(timeout, int(stable) if stable else None))
            if p == "/wait_change":
                return self._json(hub.watcher.wait_change(int((q.get("timeout_ms") or ["3000"])[0])))
            if p == "/look":
                fresh = (q.get("fresh") or ["1"])[0] not in ("0", "false", "no")
                save = (q.get("save_path") or [None])[0]
                region = (q.get("region") or [None])[0]
                b64 = (q.get("b64") or ["1"])[0] not in ("0", "false", "no")
                try:
                    return self._json(hub.look(fresh=fresh, save_path=save, region=region, include_b64=b64))
                except ValueError as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if p == "/look.jpg":
                fresh = (q.get("fresh") or ["1"])[0] not in ("0", "false", "no")
                data = hub.look_jpeg(fresh=fresh)
                if not data:
                    return self._json({"error": "no keyframe yet"}, 404)
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return
            if p == "/events":
                with hub.lock:
                    return self._json({"events": list(hub.events)})
            if p == "/status":
                return self._json(hub.status())
            if p == "/confirm/pending":
                return self._json({"pending": hub.pending_confirms()})
            if p == "/vision":
                if hub.vision is None:
                    return self._json({"ok": False, "error": getattr(hub, "_vision_err", "unavailable")})
                return self._json({"ok": True, **hub.vision.status()})
            if p == "/tree":
                window = (q.get("window") or ["foreground"])[0]
                max_depth = int((q.get("max_depth") or ["6"])[0])
                max_nodes = int((q.get("max_nodes") or ["200"])[0])
                return self._json(hub.tree_dump(window, max_depth, max_nodes))
            return self._json({"error": "not found"}, 404)

        def do_POST(self):  # noqa: N802
            if not self._authed():
                return
            u = urlparse(self.path)
            body = self._read_body()
            if u.path == "/event":
                text = str(body.get("text") or "").strip()
                if text:
                    hub.event(str(body.get("kind") or "info"), text)
                return self._json({"ok": True})
            if u.path == "/control":
                return self._json(hub.control(str(body.get("action") or ""),
                                              source=str(body.get("source") or "agent"),
                                              wait_ms=int(body.get("wait_ms") or 0)))
            if u.path == "/status":
                hub.set_status(str(body.get("who") or "?"), str(body.get("kind") or "idle"), body.get("task"), body.get("answer"))
                return self._json({"ok": True})
            if u.path in ("/act", "/find", "/read", "/describe", "/check"):
                hub._acted = time.time()
            if u.path == "/app":
                if body.get("action") == "learn":
                    return self._json(hub.learn_way(body))
                return self._json(hub.app(str(body.get("action") or "get"), str(body.get("app") or ""),
                                          str(body.get("task") or ""), str(body.get("text") or "")))
            if u.path == "/talk_key":
                return self._json(hub.set_talk_key(int(body.get("vk") or 0), int(body.get("pid") or 0)))
            if u.path == "/confirm":
                ok = hub.answer_confirm(str(body.get("id") or ""), bool(body.get("allow")))
                return self._json({"ok": ok})
            if u.path == "/act":
                return self._json(hub.do_act(body))
            if u.path in ("/find", "/read", "/describe", "/check"):
                if hub.vision is None:
                    return self._json({"ok": False, "error": getattr(hub, "_vision_err", "vision unavailable")})
                win = body.get("window", "foreground")
                region = body.get("region")
                try:
                    if u.path == "/find":
                        return self._json(hub.vision.find(str(body.get("query") or ""), win,
                                                          str(body.get("mode") or "precise"),
                                                          str(body.get("use") or "uia,ocr,vlm"), region))
                    if u.path == "/read":
                        return self._json(hub.vision.read(win, region, str(body.get("source") or "auto")))
                    if u.path == "/describe":
                        return self._json(hub.vision.describe(str(body.get("question") or ""), win, region))
                    return self._json(hub.vision.check(str(body.get("statement") or ""), win, region))
                except Exception as exc:
                    return self._json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            if u.path == "/screenshot":  # for the user: the caller gets the path, not the picture
                try:
                    import reflex_screenshot
                    if hub.vision is None:
                        return self._json({"ok": False, "error": "no screen capture available"})
                    img, _, info = hub.vision.grab(str(body.get("window") or "foreground"))
                    return self._json(info if img is None else {**reflex_screenshot.save(img), "window": info["window"]["title"]})
                except Exception as exc:
                    return self._json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            if u.path == "/widget_rect":
                try:
                    rects = body["rects"] if "rects" in body else [[body.get(k, 0) for k in "xywh"]]
                    hub.widget_rects = [[int(v) for v in r][:4] for r in rects[:4] if len(r) >= 4]
                except Exception:
                    hub.widget_rects = []
                try:
                    hub.refresh_excludes()
                except Exception:
                    pass
                return self._json({"ok": True})
            if u.path == "/test/input" and os.environ.get("REFLEX_TEST_HOOKS") == "1":
                # test-only: feed a synthetic hook event through the real callback
                kind = str(body.get("kind") or "mouse")
                flags = int(body.get("flags") or 0)
                if hub.monitor is not None:
                    if kind == "mouse":
                        hub.monitor.simulate_mouse_event(flags=flags)
                    elif kind == "esc":
                        hub.monitor.simulate_key_event(flags=flags)
                return self._json({"ok": True, "mode": hub.mode})
            if u.path == "/keep":  # `stormrider hub` while a program already started one: the user wants it to stay
                hub.on_demand = False
                return self._json({"ok": True})
            if u.path == "/shutdown":
                self._json({"ok": True})
                if hub.server is not None:
                    threading.Thread(target=hub.server.shutdown, daemon=True).start()
                return
            return self._json({"error": "not found"}, 404)

    return Handler


class HubServer(ThreadingHTTPServer):
    """One hub per port. Python's HTTP server sets SO_REUSEADDR, which on Windows lets a second process listen on the
    same port: requests (also pause and stop) then reach one of the hubs at random."""
    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def server_bind(self) -> None:
        if os.name == "nt":
            import socket
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="stormrider-mcp-hub", description="stormrider-mcp local hub (watcher + HTTP API)")
    ap.add_argument("--port", type=int, default=reflex_client.DEFAULT_PORT)
    args = ap.parse_args(argv)

    hub = Hub(args.port)
    try:
        server = HubServer(("127.0.0.1", args.port), make_handler(hub))
    except OSError as exc:
        if reflex_client.hub_alive(args.port):
            stays = ""
            if not os.environ.get("REFLEX_HUB_ON_DEMAND"):
                try:
                    reflex_client._json("POST", "/keep", port=args.port, body={})
                    stays = " and stays on"
                except reflex_client.HubError:  # an older hub: it stays anyway
                    pass
            print(f"[hub] already running on :{args.port}{stays}")
            return 0
        print(f"[hub] cannot bind 127.0.0.1:{args.port}: {exc}", file=sys.stderr)
        return 1
    hub.server = server
    owner = os.environ.pop("REFLEX_HUB_OWNER_PID", "")  # e.g. voice mode: its window closed -> hub, pill, Ollama end
    if owner.isdigit():
        import reflex_proc
        reflex_proc.when_gone(int(owner), server.shutdown)
    hub.on_demand = os.environ.pop("REFLEX_HUB_ON_DEMAND", "") == "1"
    hub.start()
    if hub.on_demand:
        hub.end_when_unused()
    print(f"[hub] listening on 127.0.0.1:{args.port} (pid {os.getpid()})", flush=True)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        hub.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
