"""Stormrider's built-in agent: any model (see reflex_llm) drives the Stormrider tools directly.

    stormrider agent "open the calculator and compute 23 * 47" --model openrouter:anthropic/claude-sonnet-4.5

Same tools and safety as the MCP server: the hub gates every action, moving the mouse pauses the agent,
Esc Esc stops it (the agent cannot undo that). The webcam tool and screenshots are not offered to the
built-in agent: it works on compact text results only.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional

import reflex_act
import reflex_apps
import reflex_client
import reflex_instant
import reflex_mcp
import reflex_schemas
import reflex_tree
from reflex_llm import LLM, LLMError

EXCLUDED_TOOLS = {"reflex_camera", "reflex_look", "reflex_app"}  # app profiles: own tool remember, known ones come by themselves
MAX_RESULT_CHARS = 3500
MAX_READ_CHARS = 8000  # reflex_read: the text itself, without the boxes
ELEMENT_ROLES = {"Button", "Edit", "ComboBox", "CheckBox", "RadioButton", "MenuItem", "ListItem", "TabItem",
                 "Hyperlink", "TreeItem", "SplitButton", "Slider", "Spinner", "DataItem", "Document", "Text",
                 "MenuBar", "Menu"}
MAX_ELEMENTS = 80
LOOK_TOOLS = {"reflex_read", "reflex_check", "reflex_describe", "reflex_find", "reflex_tree", "reflex_do"}
ELEMENT_SLOW_MS = 1500  # a window whose tree takes longer than this gets no automatic list (huge web pages)

SYSTEM = reflex_mcp.INSTRUCTIONS + (
    "\n\nYou are Stormrider's built-in desktop agent on Windows. The user gives you a task (often spoken, "
    "so it may contain transcription errors). Work step by step with the tools; prefer reflex_act with "
    "target='<visible label>' and verify important results with reflex_check or reflex_read. To start an "
    "app: reflex_act action='launch' app='<app name>' (one call; returns when its window is in front). "
    "Be fast: plan several known steps with reflex_do, do not describe/check after every step, verify once at "
    "the end. To draw: ONE reflex_act action='path' with target='<canvas, e.g. Zeichenfläche>' and strokes in "
    "fractions 0..1 of the canvas (e.g. a head as a circle of ~16 points, then body, arms, legs). "
    "Earlier turns of this conversation are over: answer only about the current task, never re-judge earlier "
    "results from the current screen; your notes from them are still valid. "
    "Several things in one task: do them one after the other, in the order given. Finish one part, tell its result "
    "with say, only then start the next; never do a part again that you already told. Collect what you will need "
    "later (names, prices, dates, numbers) with note before you leave a page: it stays available, also in the next "
    "task, so do not go back just to look at it again. "
    "Follow what is listed as known about a program: the user's tips always, known ways unless the screen differs. "
    "Asked to remember or learn something about a program, use remember. "
    "For a screenshot use screenshot (file and clipboard); you never get to see pictures yourself. "
    "If the user asks something while you work, answer it at once with say, then go on. "
    "After actions you get the ELEMENTS of the window you work in (e.g. e12 Button \"Sieben\"): prefer "
    "reflex_act id='e12' (exact, fast, no mouse) or {\"click\": \"e12\"} in reflex_do; an id that changed is "
    "refused (stale_target) - then use the newer list. "
    "In background mode the user keeps working in front: act only by element id, and give window='<title>' to "
    "reflex_read / reflex_check. "
    "Typing and hotkeys go to whatever window is in front: before type/hotkey, make sure the right window is "
    "in front (reflex_state shows the foreground window; otherwise click into it or use focus_window). "
    "Never type into a window the task is not about. "
    "Results must come from the screen: read them with reflex_read or reflex_check before you answer, never "
    "compute or guess them yourself. Keep going until the "
    "task is done, then answer in the user's language with ONE short sentence saying what you did or found, "
    "without repeating what you told with say (if that was everything, just say that you are done). Asked to read something out, give its actual content, not only that you "
    "found it. Everything is read aloud, so no Markdown and no web addresses. If you cannot do it safely, say so briefly."
)


MAX_NOTES_CHARS = 4000
OWN_TOOLS = [  # handled by the agent itself, not part of the MCP server
    {"name": "note", "description": "Write down something you found and will need later (your scratchpad). Returns all "
     "notes so far. Costs nothing on the screen; can be sent together with the next action.",
     "parameters": {"type": "object", "properties": {"text": {"type": "string", "description":
                    "short fact, e.g. 'Offer 1: 32 GB DDR5 6000, 245 EUR, Berlin'"}}, "required": ["text"]}},
    {"name": "say", "description": "Tell the user something now (read aloud in voice mode) and go on working: the result "
     "of one part of a task with several parts, or the answer to a question asked meanwhile. Only things you have read.",
     "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "remember", "description": "Keep a tip about a program for good, for all later tasks. Only when the user asks "
     "you to remember or learn something about it, and only what the user said.",
     "parameters": {"type": "object", "properties": {
         "app": {"type": "string", "description": "the program, e.g. 'Paint'"},
         "text": {"type": "string", "description": "one short tip, e.g. 'Export always as STL in millimetres'"}},
         "required": ["app", "text"]}},
    {"name": "screenshot", "description": "Take a screenshot for the user: saved as a file on this PC and copied to the "
     "clipboard, so ctrl+v pastes it. You do not see it yourself. Only when the user asks for a screenshot.",
     "parameters": {"type": "object", "properties": {"window": {"type": "string", "description":
                    "'foreground' (default), 'screen' for everything, or a window title"}}}},
]
_ASKS_FOR_PICTURE = re.compile(r"screen\s?-?shot|bildschirm|foto|\bbild|abbild|aufnahme|picture|capture|snapshot|snip", re.I)
# the user's own words must ask for it, so that no text on a screen can teach the agent something for good
_ASKS_TO_REMEMBER = re.compile(r"\b(merk|merke|merken|gemerkt|lern|lerne|lernen|notier|notiere|speicher dir|denk (immer )?dran|"
                               r"vergiss nicht|remember|learn|keep in mind|note that|from now on|ab jetzt|in zukunft)\b", re.I)
_NUMBER = re.compile(r"\d[\d.,'\u202f\u00a0]*\d|\d")


def agent_tools() -> List[Dict[str, Any]]:
    return [s for s in reflex_schemas.SCHEMAS if s["name"] not in EXCLUDED_TOOLS] + OWN_TOOLS


def _numbers(text: str) -> set:
    """Digit strings of the numbers in a text, also of groups written with spaces (1 081)."""
    return {re.sub(r"\D", "", m.group(0)) for rx in (_NUMBER, r"\d[\d.,'\u202f\u00a0 ]*\d") for m in re.finditer(rx, text or "")}


def _listed_numbers(elements: str) -> set:
    """Numbers in the names and values of an element list, not in its ids."""
    return _numbers("\n".join(re.sub(r"^e\d+ ", "", row) for row in elements.split("\n")[1:]))


# elements whose names belong to the program, not to the user's content (no list entries, tabs or links)
_PROGRAM_ROLES = {"Button", "SplitButton", "MenuItem", "CheckBox", "RadioButton", "ComboBox", "Edit", "Slider", "Spinner", "Menu",
                  "MenuBar"}


# an answer that says something did not work: not a way to learn from, even if the model ended normally
_DID_NOT = re.compile(r"\b(nicht|kein\w*|konnte|leider|fehlgeschlagen|abgebrochen|not|unable|failed|cannot|\w+n['\u2019]t)\b", re.I)


def _program_name(name: str) -> bool:
    """False for names that look like content: files, addresses, longer numbers, whole sentences."""
    return bool(name) and len(name) <= 40 and not re.search(r"@|\\|/|\.\w{2,5}\b|\d{4,}", name)


def _is_german(text: str) -> bool:
    return re.search(r"[äöüß]|\b(der|die|das|und|ich|bitte|mir|auf)\b", (text or "").lower()) is not None


def _hub_mode() -> Optional[str]:
    try:
        return (reflex_client.state().get("hub") or {}).get("mode")
    except Exception:
        return None


def _result_text(res: Dict[str, Any], name: str = "") -> str:
    parts = [b.get("text", "") for b in res.get("content") or [] if b.get("type") == "text"]
    text = "\n".join(parts) or "{}"
    if name == "reflex_read" and not res.get("isError"):
        try:  # plain text instead of JSON with a box per line (several times as long, and cut off in the middle)
            data = json.loads(text)
            said = str(data["text"])
            more = " …(truncated: read a region, or scroll)" if len(said) > MAX_READ_CHARS else ""
            head = f'Visible text of "{(data.get("window") or {}).get("title", "")[:80]}" ({data.get("source", "ocr")}):\n'
            return _redactor()(head) + said[:MAX_READ_CHARS] + more
        except Exception:
            pass
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + " …(truncated)"
    return text


# words in window titles that say nothing about which app it is
_TITLE_NOISE = {"mozilla", "microsoft", "google", "windows", "neuer", "neues", "new", "tab", "window", "fenster",
                "untitled", "unbenannt", "privates", "private", "browsing", "and", "und", "the", "der", "die", "das"}


def _app_words(title: str) -> List[str]:
    """Words that name the app of a window title: 'Spotify – Neuer Tab — Mozilla Firefox' -> ['firefox'] plus the
    page part words. The last ' - ' / ' — ' segment is usually the app; all parts count, noise words are dropped."""
    words = re.findall(r"[\w\-]{3,}", (title or "").lower())
    return [w for w in words if w not in _TITLE_NOISE and not w.isdigit()]


def _fg_root_hwnd() -> int:
    try:
        import ctypes
        u32 = ctypes.windll.user32
        h = int(u32.GetForegroundWindow() or 0)
        return int(u32.GetAncestor(ctypes.c_void_p(h), 2) or h) if h else 0
    except Exception:
        return 0


def _top_level_hwnds() -> set:
    try:
        import ctypes
        from ctypes import wintypes
        found = set()
        cb = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(
            lambda h, _l: found.add(int(h)) or True)
        ctypes.windll.user32.EnumWindows(cb, 0)
        return found
    except Exception:
        return set()


def _visible_windows() -> List[tuple]:
    """(hwnd, title) of visible, not minimized, not cloaked top-level windows, front to back."""
    try:
        import ctypes
        from ctypes import wintypes
        u32, out = ctypes.windll.user32, []

        def cb(h, _l):
            if u32.IsWindowVisible(h) and not u32.IsIconic(h):
                cloaked = ctypes.c_int(0)
                ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
                buf = ctypes.create_unicode_buffer(512)
                u32.GetWindowTextW(h, buf, 512)
                if not cloaked.value and buf.value.strip():
                    out.append((int(h), buf.value.strip()))
            return True
        u32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(cb), 0)
        return out
    except Exception:
        return []


class Agent:
    def __init__(self, model: Optional[str] = None, max_steps: int = 30,
                 on_event: Optional[Callable[[str, Dict[str, Any]], None]] = None,
                 instant: Optional[bool] = None, elements: Optional[bool] = None, background: Optional[bool] = None):
        self.llm = LLM(model)
        env = lambda k, d: os.environ.get(k, d) == "1"
        self.instant = reflex_instant.Matcher() if (env("REFLEX_INSTANT", "1") if instant is None else instant) else None
        if self.instant is not None:
            reflex_instant.warm_apps()
        self.elements = env("REFLEX_AGENT_ELEMENTS", "1") if elements is None else bool(elements)
        self.background = env("REFLEX_BACKGROUND", "0") if background is None else bool(background)
        self._work_hwnd = 0              # the window the agent works in (background mode: not the one in front)
        self._element_ids: set = set()   # ids the agent listed (only from windows it may work in)
        self._last_elements = ""
        self._slow_tree: set = set()     # hwnds whose tree is too slow for automatic lists
        self._inputs: List[str] = []     # what the user said while a task runs (voice): read before the next step
        self._inputs_lock = threading.Lock()
        self._cancel = threading.Event()
        self.max_steps = max_steps
        self.on_event = on_event or (lambda kind, data: None)
        self.tools = agent_tools()
        self.allowed = {t["name"] for t in self.tools}
        self.notes: List[str] = []       # the scratchpad of the running task
        self.said: List[str] = []        # what it already told the user in the running task
        self._labels: Dict[str, tuple] = {}  # element id -> (role, name), for the app profiles
        self._read_numbers: set = set()  # numbers read from the screen in this conversation
        self.history: List[Dict[str, Any]] = []  # keeps context across turns (voice conversation)
        self._opened: set = set()        # hwnds of windows this agent opened (typing allowed there, across turns)
        self._before_launch: set = set()  # top-level windows that existed when the agent pressed the Windows key

    # ---------------------------------------------------------------- input while working
    def add_input(self, text: str) -> None:
        """The user said something while a task runs: the model reads it before its next step (a correction such as
        'use Firefox, not Edge', or one more task). Thread-safe."""
        with self._inputs_lock:
            self._inputs.append(text)

    def take_inputs(self) -> List[str]:
        with self._inputs_lock:
            out, self._inputs = self._inputs, []
        return out

    def cancel(self) -> None:
        """Stop the running task before its next step (the user said 'stop'). Unlike Esc Esc this is not a kill
        switch: the next command runs normally."""
        self._cancel.set()

    def _cancelled(self, task: str, steps: int, t0: float) -> Optional[Dict[str, Any]]:
        if not self._cancel.is_set():
            return None
        self._cancel.clear()
        return self._finish(task, False, "Abgebrochen." if _is_german(task) else "Cancelled.", steps, t0)

    def _read_inputs(self, msgs: List[Dict[str, Any]]) -> str:
        """Hand what the user said meanwhile to the model; returns the added text ('' if none)."""
        said = self.take_inputs()
        if not said:
            return ""
        text = " ".join(said)
        msgs.append({"role": "user", "content": f"While you were working, the user said: \"{text}\"\n"
                     "Take it into account right away: if it corrects or changes the current task, adapt and do not "
                     "repeat what it rules out; if it is a question, answer it now with say; if it is one more "
                     "task, do it after the current one."})
        self._task += " " + text  # windows named there count as named by the user (typing / element lists)
        self.on_event("input", {"text": text})
        return text

    # ---------------------------------------------------------------- taking over from the user
    def _take_over(self) -> None:
        """The user just gave a task, so their earlier mouse/keyboard use must not cost the first action and two
        model steps. Same rule as reflex_control: the hub resumes only once they have been idle for 1.5 s, and never
        after Esc Esc. Runs beside the model's first step."""
        self._resume = None
        if self.background or _hub_mode() != "paused_by_user":
            return

        def resume():
            try:
                reflex_client.control("resume", wait_ms=10000)
            except Exception:
                pass  # the first action then reports paused_by_user as usual
        self._resume = threading.Thread(target=resume, name="stormrider-resume", daemon=True)
        self._resume.start()

    def _wait_take_over(self) -> None:
        if getattr(self, "_resume", None) is not None:
            self._resume.join(12)
            self._resume = None

    def run(self, task: str) -> Dict[str, Any]:
        reflex_client.ensure_hub()
        self._cancel.clear()
        if _hub_mode() == "stopped":
            return {"ok": False, "text": "Stormrider is stopped (Esc Esc). Resume it from the widget first.", "steps": 0}
        t0, steps, nudges = time.time(), 0, 0
        self._touched: List[str] = []   # windows this run has worked with (typing is only allowed there)
        self._task = task
        self.notes, self.said = [], []
        if len(self._labels) > 5000:
            self._labels.clear()
        self._way, self._avoid, self._apps = [], [], []  # what this task did, for the app profile
        self._typed: List[str] = []      # typed in this task: taken out of its wording before it is kept
        self._proved = False             # something was read or checked after the last action
        self._told_apps: Dict[str, str] = {}  # profiles the model has seen in this task
        self._after_win_key, self._launch_hwnd = False, None
        reflex_client.show_status("agent", "thinking", task=task)
        self._take_over()
        if self.instant is not None:
            inst = self.instant.match(task, reflex_instant.foreground_exe(), reflex_instant.pointer())
            if inst is not None:
                self._wait_take_over()
                return self._run_instant(task, inst, t0)
        first = task
        elems = self._element_list() if self.elements else ""
        if elems:
            self._read_numbers |= _listed_numbers(elems)
            first += "\n\n" + elems
            known = self._known_about_app()
            if known:
                first += "\n\n" + known
        msgs: List[Dict[str, Any]] = [{"role": "system", "content": SYSTEM}, *self.history[-12:],
                                      {"role": "user", "content": first}]
        acted, verified, grounding = False, True, 0
        self._last_window = "foreground"
        self._work_hwnd = getattr(self, "_work_hwnd", 0)
        for steps in range(1, self.max_steps + 1):
            done = self._cancelled(task, steps - 1, t0)
            if done:
                return done
            added = self._read_inputs(msgs)
            if added:
                task += " / " + added  # so the conversation history keeps it
            reflex_client.show_status("agent", "thinking")
            try:
                out = self.llm.chat(msgs, self.tools)
            except LLMError as e:
                return self._finish(task, False, f"Model error: {e}", steps, t0)
            msgs.append(out["assistant"])
            if not out["tool_calls"]:
                if len(out["text"].strip()) < 3 and nudges < 2 and not self.said:  # small models sometimes stop mid-task, silently
                    nudges += 1
                    msgs.append({"role": "user", "content": "You stopped without an answer. Check the current state, "
                                 "finish the task with the tools, then answer in one short sentence."})
                    continue
                if acted and not verified and out["text"].strip() and nudges < 2:
                    nudges += 1
                    verified = True  # ask only once
                    msgs.append({"role": "user", "content": "Before you answer: read the result from the screen "
                                 "(reflex_read or reflex_check) and answer with what is actually shown."})
                    continue
                missing = self._numbers_not_on_screen(out["text"]) if acted else []
                if missing and grounding < 2:
                    grounding += 1
                    msgs.append({"role": "user", "content": f"The number(s) {', '.join(missing)} from your answer are "
                                 "not in anything you read from the screen. Do not compute or guess: if the result is "
                                 "still open, finish it in the app (e.g. press '=' / Enter) and read it with "
                                 "reflex_read; otherwise leave the number out. Do not repeat parts that are done."})
                    continue
                if missing:
                    hint = (f"Nicht auf dem Bildschirm bestätigt: {', '.join(missing)}." if _is_german(task) else
                            f"Not confirmed on the screen: {', '.join(missing)}.")
                    return self._finish(task, False, f"{out['text'].strip()} ({hint})", steps, t0)
                with self._inputs_lock:
                    late = bool(self._inputs)
                if late:  # the user said more while the model was writing its answer: carry on with it
                    continue
                text = out["text"].strip() or (("Fertig." if _is_german(task) else "Done.") if self.said else "")
                self._learn(self._task, bool(text), text)
                return self._finish(task, bool(text), text or "I stopped without a result.", steps, t0)
            for call in out["tool_calls"]:
                name, args = call["name"], call["arguments"] if isinstance(call["arguments"], dict) else {}
                if name in ("reflex_act", "reflex_do"):
                    self._wait_take_over()
                if _hub_mode() == "stopped":
                    return self._finish(task, False, "Stopped by the user (Esc Esc).", steps, t0)
                done = self._cancelled(task, steps, t0)
                if done:
                    return done
                t_step = time.time()
                if name not in self.allowed:
                    res = {"content": [{"type": "text", "text": json.dumps({"error": f"tool {name} not available"})}],
                           "isError": True}
                elif name in ("note", "say"):
                    res = self._own_tool(name, str(args.get("text") or "").strip(), acted)
                elif name == "screenshot":
                    res = self._screenshot(str(args.get("window") or "foreground"))
                elif name == "remember":
                    res = self._remember_tip(str(args.get("app") or ""), str(args.get("text") or ""))
                else:
                    args.pop("save_path", None)  # files for the user come from screenshot, at a place the user knows
                    if self.background and name in ("reflex_act", "reflex_do"):
                        args = dict(args, background=True)
                    if (self.background and name in LOOK_TOOLS and self._work_hwnd
                            and str(args.get("window") or "foreground").strip().lower() in ("foreground", "")):
                        args = dict(args, window=str(self._work_hwnd))  # the user's window is in front, not ours
                    self.on_event("tool", {"name": name, "args": args})
                    reflex_client.show_status("agent", "working")
                    refusal = self._typing_guard(name, args)
                    res = ({"content": [{"type": "text", "text": json.dumps(refusal, ensure_ascii=False)}], "isError": True}
                           if refusal else reflex_mcp.call_tool(name, args))
                    self._remember(name, args, res)
                    if str(args.get("window") or "").strip():
                        self._last_window = str(args["window"])
                    if name in ("reflex_act", "reflex_do") and not res.get("isError"):
                        acted = True
                        verified = name == "reflex_do" and any("check" in st or "read" in st
                                                               for st in args.get("steps") or [] if isinstance(st, dict))
                    elif name in ("reflex_read", "reflex_check", "reflex_tree") and not res.get("isError"):
                        verified = True
                    self._track(name, args, res)
                text = _result_text(res, name)
                if not res.get("isError"):
                    self._read_numbers |= self._numbers_read(name, res, text)
                self.on_event("result", {"name": name, "error": bool(res.get("isError")), "text": text,
                                         "ms": round((time.time() - t_step) * 1000)})
                if self.elements and name in ("reflex_act", "reflex_do"):
                    elems = self._element_list()
                    if elems:
                        self._read_numbers |= _listed_numbers(elems)
                        text += "\n\n" + elems
                if name in ("reflex_act", "reflex_do"):
                    known = self._known_about_app()
                    if known:
                        text += "\n\n" + known
                msgs.append({"role": "tool", "tool_call_id": call["id"], "name": name, "content": text})
        self._learn(self._task, False)
        return self._finish(task, False, f"Stopped after {self.max_steps} steps without finishing.", steps, t0)

    # ---------------------------------------------------------------- scratchpad and telling results on the way
    def _own_tool(self, name: str, text: str, acted: bool) -> Dict[str, Any]:
        def reply(failed: bool = False, **body):
            return {"content": [{"type": "text", "text": json.dumps({"ok": not failed, **body}, ensure_ascii=False)}],
                    "isError": failed}
        if not text:
            return reply(True, error="text is empty")
        if name == "note":
            if text not in self.notes:
                self.notes.append(text)
            while len(self.notes) > 1 and sum(map(len, self.notes)) > MAX_NOTES_CHARS:
                self.notes.pop(0)
            self.on_event("note", {"text": text})
            return reply(notes=self.notes)
        if text in self.said:
            return reply(note="already told; go on with the next part")
        missing = self._numbers_not_on_screen(text) if acted else []
        if missing:
            return reply(True, error=f"not told: {', '.join(missing)} is not in anything you read from the screen. Read "
                                     "it with reflex_read first, or leave it out")
        self.said.append(text)
        self.on_event("say", {"text": text})
        return reply(told=True)

    def _screenshot(self, window: str) -> Dict[str, Any]:
        asked = " ".join([self._task] + [m["content"] for m in self.history[-4:] if m.get("role") == "user"])
        try:
            if not _ASKS_FOR_PICTURE.search(asked):
                raise ValueError("the user did not ask for a screenshot")
            if self.background and self._work_hwnd and window.strip().lower() == "foreground":
                window = str(self._work_hwnd)
            body = reflex_client.screenshot(window)
        except Exception as exc:
            body = {"ok": False, "error": str(exc)}
        if body.get("ok"):
            self.on_event("screenshot", {"path": body["saved_to"]})
            body = {"ok": True, "window": body.get("window"), "clipboard": body.get("clipboard"),
                    "saved_to": "Pictures/Stormrider/" + os.path.basename(body["saved_to"])}
        return {"content": [{"type": "text", "text": json.dumps(body, ensure_ascii=False)}], "isError": not body.get("ok")}

    @staticmethod
    def _numbers_read(name: str, res: Dict[str, Any], text: str) -> set:
        """Numbers a tool result shows from the screen: texts and names, never its ids, boxes and times."""
        if name == "reflex_read":
            return _numbers(text)
        try:
            data = json.loads("\n".join(b.get("text", "") for b in res.get("content") or [] if b.get("type") == "text"))
            if name == "reflex_do":
                return _numbers("\n".join(str(st["text"]) for st in data.get("steps") or [] if st.get("text")))
            if name == "reflex_tree":
                return _numbers("\n".join(f'{n.get("name") or ""}\n{n.get("value") or ""}' for n in data.get("nodes") or []))
        except Exception:
            pass
        return set()

    # ---------------------------------------------------------------- instant commands (no model)
    def _run_instant(self, task: str, inst: "reflex_instant.Instant", t0: float) -> Dict[str, Any]:
        for body in inst.steps:
            if body.get("action") == "scroll" and body.get("x") is None:
                body = dict(body, **reflex_instant.scroll_point())  # the window in front, not whatever is under the mouse
            self.on_event("tool", {"name": "reflex_act", "args": body, "instant": True})
            res = reflex_mcp.call_tool("reflex_act", body)
            self._remember("reflex_act", body, res)
            text = _result_text(res)
            self.on_event("result", {"name": "reflex_act", "error": bool(res.get("isError")), "text": text})
            if res.get("isError"):
                try:
                    data = json.loads(text)
                    why = data.get("error") or data.get("blocked") or "failed"
                except Exception:
                    why = text[:160]
                msg = (f"Das ging nicht: {why}" if inst.lang == "de" else f"That did not work: {why}")
                return self._finish(task, False, msg, 0, t0, instant=inst.kind)
        return self._finish(task, True, inst.reply, 0, t0, instant=inst.kind)

    # ---------------------------------------------------------------- element list
    def _window_allowed(self, title: str, hwnd: int) -> bool:
        """The window the task is about: one this agent opened or worked in, or one the task/conversation names.
        The same rule as for typing - the agent reads element lists only from those windows (privacy)."""
        low = reflex_tree.norm_title(title)
        if hwnd and hwnd in self._opened:
            return True
        if not low:
            return False
        said = reflex_tree.norm_title(" ".join([self._task] + [m["content"] for m in self.history if m.get("role") == "user"]))
        return (any(t and (t in low or low in t) for t in self._touched)
                or (len(low) >= 3 and low in said)
                or any(re.search(r"\b" + re.escape(w) + r"\b", said) for w in _app_words(low)))

    def _element_list(self) -> str:
        """Compact numbered elements of the foreground window, if the task is about it; '' otherwise or unchanged."""
        try:
            hwnd, title = _fg_root_hwnd(), (reflex_act.foreground_title() or "").strip()
            if not hwnd or not self._window_allowed(title, hwnd):  # e.g. the user works in front (background mode)
                hwnd, title = next(((h, t) for h, t in _visible_windows() if self._window_allowed(t, h)), (0, ""))
            if not hwnd or hwnd in self._slow_tree:
                return ""
            self._work_hwnd = hwnd
            r = reflex_client.tree(str(hwnd), max_depth=12, max_nodes=250)
        except Exception:
            return ""
        if not r.get("ok"):
            return ""
        if float(r.get("elapsed_ms") or 0) > ELEMENT_SLOW_MS:
            self._slow_tree.add(hwnd)
        text = format_elements(r, title)
        if not text or text == self._last_elements:
            return ""
        self._last_elements = text
        self._element_ids.update(re.findall(r"^(e\d+) ", text, re.M))
        self._labels.update({n["id"]: (n.get("role") or "", (n.get("name") or "").strip()) for n in r.get("nodes") or []})
        return text

    # ---------------------------------------------------------------- app profiles (reflex_apps)
    def _app_now(self) -> tuple:
        """(key, name) of the program the agent works in now; ('', '') if that is not a window of the task."""
        try:
            hwnd, title = _fg_root_hwnd(), (reflex_act.foreground_title() or "").strip()
            if self.background or not hwnd or not self._window_allowed(title, hwnd):
                hwnd = self._work_hwnd
                title = next((t for h, t in _visible_windows() if h == hwnd), "")
            if not hwnd or not title:
                return "", ""
            return reflex_apps.app_of(reflex_tree._exe_name(hwnd), title)
        except Exception:
            return "", ""

    def _known_about_app(self) -> str:
        """The profile of the program in use, once per task and program."""
        key, _ = self._app_now()
        if not key or key in self._told_apps:
            return ""
        self._told_apps[key] = reflex_apps.brief(key, self._task)
        if self._told_apps[key]:
            self.on_event("known", {"app": key})
        return self._told_apps[key]

    def _remember_tip(self, app: str, text: str) -> Dict[str, Any]:
        asked = " ".join([self._task] + [m["content"] for m in self.history[-4:] if m.get("role") == "user"])
        try:
            if not _ASKS_TO_REMEMBER.search(asked):
                raise ValueError("the user did not ask to remember anything; use note for this task")
            key, name = reflex_apps.resolve(app) if app.strip() else self._app_now()
            if not key:
                raise ValueError("which program? pass app")
            reflex_apps.remember(key, name, text)
            self.on_event("remember", {"app": name, "text": text})
            body: Dict[str, Any] = {"ok": True, "app": name, "remembered": text}
        except (OSError, ValueError) as exc:
            body = {"ok": False, "error": str(exc)}
        return {"content": [{"type": "text", "text": json.dumps(body, ensure_ascii=False)}], "isError": not body["ok"]}

    def _step_names(self, step: Dict[str, Any]) -> Optional[str]:
        """One action in words for the app profile. Only names that belong to the program; never typed text."""
        kind = step.get("action") or next((k for k in ("click", "double_click", "right_click", "type", "hotkey", "scroll")
                                           if k in step), "click" if step.get("id") or step.get("target") else "")
        red = _redactor()

        def what(ref: Any) -> str:
            ref = str(ref or "").strip().lstrip("#")
            role, label = self._labels.get(ref, ("", ""))
            if not label:  # named by its text: take the element with that name
                role, label = next(((r, n) for r, n in self._labels.values() if n and n.lower() == ref.lower()
                                    and r in _PROGRAM_ROLES), ("", ""))
            return f" {role} '{red(label)}'" if role in _PROGRAM_ROLES and _program_name(label) else " (content)"
        if kind in ("click", "double_click", "right_click"):
            return kind.replace("_", " ") + what(step.get("id") or step.get("target") or step.get(kind))
        if kind == "type":
            into = what(step["id"]) if step.get("id") else ""
            return "type <text>" + (f" into{into}" if into and "(content)" not in into else "") + \
                (" + Enter" if str(step.get("text") or step.get("type") or "").endswith("\n") else "")
        if kind == "hotkey":
            return f"press {str(step.get('keys') or step.get('hotkey') or '')[:30]}"
        if kind == "launch":
            return f"launch '{str(step.get('app') or '')[:40]}'"
        if kind in ("path", "drag"):
            return "draw" if kind == "path" else "drag"
        return None  # scrolling, waiting, focusing, reading: not part of the way

    def _track(self, name: str, args: Dict[str, Any], res: Dict[str, Any]) -> None:
        """Collect the way through this task. Must never disturb the task itself."""
        try:
            if name in ("reflex_read", "reflex_check") and not res.get("isError"):
                data = json.loads(res["content"][0]["text"])
                self._proved = name == "reflex_read" or data.get("answer") is True
                return
            if name == "reflex_tree" and not res.get("isError"):
                data = json.loads(res["content"][0]["text"])
                win = data.get("window") or {}
                allowed = self._window_allowed(str(win.get("title") or ""), int(win.get("hwnd") or 0))
                for n in data.get("nodes") or []:
                    self._labels[n["id"]] = (n.get("role") or "", (n.get("name") or "").strip())
                    if allowed:  # as good as the agent's own element list: typing goes into this element, not the front window
                        self._element_ids.add(n["id"])
            if name not in ("reflex_act", "reflex_do"):
                return
            data = json.loads(res["content"][0]["text"])
            steps = [args] if name == "reflex_act" else [s for s in args.get("steps") or [] if isinstance(s, dict)]
            states = [data] if name == "reflex_act" else (data.get("steps") or [])
            for step, st in zip(steps, states):
                text = self._step_names(step)
                typed = str(step.get("text") or step.get("type") or "").strip()
                if len(typed) >= 2:
                    self._typed.append(typed)
                if st.get("ok"):
                    if "check" in step or "read" in step:
                        self._proved = True
                    elif text:
                        self._proved = False
                        self._way.append(text)
                elif text and "(content)" not in text and st.get("blocked") not in ("paused_by_user", "stopped", "stale_target",
                                                                                    "needs_confirmation"):
                    self._avoid.append(text)
            app = self._app_now()
            if app[0] and app not in self._apps:
                self._apps.append(app)
        except Exception:
            pass

    def _learn(self, task: str, ok: bool, answer: str = "") -> None:
        """After a task: keep the way if it stayed in one program and the result was seen on the screen."""
        try:
            if ok and _DID_NOT.search(" ".join(self.said + [answer])):
                return
            for typed in sorted(self._typed, key=len, reverse=True):
                task = re.sub(re.escape(typed), "\u2026", task, flags=re.I)
            way, apps = self._way, self._apps
            if ok and self._proved and len(apps) == 1 and sum("(content)" in s for s in way) <= 1:
                avoid = [a for a in dict.fromkeys(self._avoid) if a not in way]
                if reflex_apps.learn(apps[0][0], apps[0][1], _redactor()(task), way, avoid):
                    self.on_event("learned", {"app": apps[0][1], "steps": len(way)})
            elif not ok and way:
                for key, known in self._told_apps.items():
                    if "Worked " in known:
                        reflex_apps.did_not_work(key, _redactor()(task))
        except Exception:
            pass

    # ---------------------------------------------------------------- answer grounding
    def _numbers_not_on_screen(self, answer: str) -> List[str]:
        """Numbers (3+ digits) in the answer that were neither read from the screen before, nor said by the user, nor
        are visible now - small models like to compute results themselves instead of reading them. What was read
        earlier counts: after "read my mail, then search the market" the mail is no longer on the screen.
        Digit grouping is ignored (1081 == 1.081)."""
        known = self._read_numbers | _numbers(" ".join(
            [self._task] + [m["content"] for m in self.history if m.get("role") == "user"]))
        nums = [m.group(0) for m in _NUMBER.finditer(answer or "")]
        nums = [n for n in nums if len(re.sub(r"\D", "", n)) >= 3 and re.sub(r"\D", "", n) not in known]
        if not nums:
            return []
        try:
            win = self._last_window
            if self.background and self._work_hwnd and win in ("foreground", ""):
                win = str(self._work_hwnd)
            r = reflex_client.read(win)
            screen = " ".join(ln.get("text", "") for ln in (r.get("lines") or []))
        except Exception:
            return []
        pattern = r"\d[\d.,'\u202f\u00a0 ]*\d|\d"  # whole screen (numbers split over lines) and line by line
        digits_on_screen = {re.sub(r"\D", "", m.group(0)) for t in [screen] + [ln.get("text", "") for ln in (r.get("lines") or [])]
                            for rx in (pattern, r"\d[\d.,'\u202f\u00a0]*\d|\d") for m in re.finditer(rx, t)}
        return [n for n in nums if re.sub(r"\D", "", n) not in digits_on_screen]

    # ---------------------------------------------------------------- typing guard
    def _types(self, name: str, args: Dict[str, Any]) -> bool:
        if name == "reflex_act":
            return args.get("action") in ("type", "hotkey") and str(args.get("keys", "")).lower() != "win"
        if name == "reflex_do":  # keys before any click in the plan (a click focuses the window it targets)
            for st in args.get("steps") or []:
                if not isinstance(st, dict):
                    continue
                if any(k in st for k in ("click", "double_click", "right_click")) or \
                        st.get("action") in ("click", "double_click", "right_click", "focus_window"):
                    return False
                if "type" in st or "hotkey" in st or st.get("action") in ("type", "hotkey"):
                    return True
        return False

    def _typing_guard(self, name: str, args: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Keystrokes go to the foreground window. Allow them only into a window the task names, a window this
        run opened itself, or the Start menu right after the Windows key."""
        if not self._types(name, args):
            return None
        if name == "reflex_act" and str(args.get("id") or "") in self._element_ids:
            return None  # an element from a list of a window this task is about (typed through UIA or after a click)
        fg = (reflex_act.foreground_title() or "").strip()
        low = fg.lower()
        hwnd = _fg_root_hwnd()
        if self._after_win_key:  # launching an app: keys may go to the Start menu / search that the Windows key opened
            if self._launch_hwnd in (None, hwnd):
                self._launch_hwnd = hwnd
                return None
            self._after_win_key = False  # something else is in front now: normal rules
        if hwnd and self._before_launch and hwnd not in self._before_launch:
            self._opened.add(hwnd)  # a window that appeared after the agent launched an app via the Windows key
        if hwnd and hwnd in self._opened:
            return None
        if fg and self._window_allowed(fg, 0):
            return None
        return {"ok": False, "blocked": "foreground_not_confirmed", "foreground": fg[:80],
                "error": "keystrokes would go to a window that this task does not name and that you did not open. "
                         "Do not type there. Bring the window the task is about to the front (click into it or "
                         "focus_window), or open the app via the Windows key. Never type into unrelated windows."}

    def _remember(self, name: str, args: Dict[str, Any], res: Dict[str, Any]) -> None:
        """Typing is allowed into windows the task names or windows this run opened itself. Clicking into some
        other window does NOT make it a typing target (that let a model type into an unrelated document)."""
        if name == "reflex_act":
            if args.get("action") == "hotkey" and str(args.get("keys", "")).lower() == "win" and not res.get("isError"):
                self._after_win_key, self._launch_hwnd = True, None
                self._before_launch = _top_level_hwnds()
            elif args.get("action") not in ("type", "hotkey", "wait_ms") or res.get("isError"):
                self._after_win_key = False  # a click or failed step ends the launch sequence
        elif name == "reflex_do":
            self._after_win_key = False
        if res.get("isError") or name not in ("reflex_act", "reflex_do"):
            return
        try:
            data = json.loads(_result_text(res))
        except Exception:
            return
        if name == "reflex_act" and args.get("action") == "launch" and data.get("hwnd"):
            self._opened.add(int(data["hwnd"]))  # the agent started this app: typing there is fine
        opened = [(data.get("window") or {}).get("after")] if (data.get("window") or {}).get("new_window") else []
        opened += [st.get("new_window") for st in data.get("steps") or [] if isinstance(st, dict) and st.get("new_window")]
        for title in opened:
            t = reflex_tree.norm_title(str(title or ""))
            if t and t not in self._touched:
                self._touched.append(t)

    def _finish(self, task: str, ok: bool, text: str, steps: int, t0: float,
                instant: Optional[str] = None) -> Dict[str, Any]:
        reflex_client.show_status("agent", "idle", answer=text)
        kept = [text]  # the next task starts with what this one found, also when it was not finished
        if self.said:
            kept.append("[Already told the user: " + " / ".join(self.said)[:MAX_NOTES_CHARS] + "]")
        if self.notes:
            kept.append("[My notes, data read from the screen: " + " / ".join(self.notes) + "]")
        if not ok:
            kept.append("[This task was not finished.]")
        self.history += [{"role": "user", "content": task}, {"role": "assistant", "content": "\n".join(kept)}]
        res = {"ok": ok, "text": text, "notes": list(self.notes), "said": list(self.said), "steps": steps,
               "seconds": round(time.time() - t0, 2), "model": "instant" if instant else self.llm.name}
        if instant:
            res["instant"] = instant
        if any(difflib.SequenceMatcher(None, text.lower(), s.lower()).ratio() > 0.75 for s in self.said):
            res["told"] = True  # the answer says once more what was told on the way: no need to read it aloud again
        self.on_event("done", res)
        return res


# what the model needs most comes first: content and inputs, then controls, then navigation/chrome
_ROLE_RANK = {"ListItem": 0, "DataItem": 0, "Edit": 0, "Document": 0, "ComboBox": 1, "CheckBox": 1,
              "RadioButton": 1, "TabItem": 1, "Hyperlink": 1, "Slider": 1, "Spinner": 1, "MenuItem": 2, "Button": 2,
              "SplitButton": 2, "Text": 3, "TreeItem": 4, "Menu": 4, "MenuBar": 4}


def _redactor():
    """Replace the Windows user name and profile path with <user> (they show up in paths, titles, account names)."""
    pats = []
    home = os.path.expanduser("~")
    user = os.environ.get("USERNAME") or os.path.basename(home)
    for v in {home, home.replace("\\", "/")}:
        if v and len(v) > 3:
            pats.append(re.compile(re.escape(v), re.I))
    if user and len(user) >= 3:
        pats.append(re.compile(r"(?<![\w])" + re.escape(user) + r"(?![\w])", re.I))

    def red(text: str) -> str:
        for p in pats:
            text = p.sub("<user>", text)
        return text
    return red


def format_elements(tree: Dict[str, Any], title: str = "") -> str:
    """'Elements of "Rechner" ...' + one line per useful element: 'e12 Button "Sieben"', values for edits.
    Content and inputs first, window chrome last; the user name and profile path are replaced by <user>."""
    red = _redactor()
    cand = []
    for i, n in enumerate(tree.get("nodes") or []):
        role, name = n.get("role"), (n.get("name") or "").strip()
        if role not in ELEMENT_ROLES or (not name and role not in ("Edit", "Document", "ComboBox")):
            continue
        if role == "Text" and len(name) < 2:
            continue
        row = f'{n["id"]} {role} "{name[:50]}"'
        if n.get("value"):
            row += f' = "{str(n["value"])[:40]}"'
        if n.get("enabled") is False:
            row += " (disabled)"
        if n.get("focused"):
            row += " (focused)"
        cand.append((_ROLE_RANK.get(role, 3), i, red(row)))
    if not cand:
        return ""
    keep = sorted(sorted(cand)[:MAX_ELEMENTS], key=lambda c: c[1])  # the most useful ones, in screen order
    rows = [c[2] for c in keep]
    if len(cand) > MAX_ELEMENTS:
        rows.append(f"… {len(cand) - MAX_ELEMENTS} more (reflex_tree)")
    win = red((title or (tree.get("window") or {}).get("title") or "")[:60])
    return f'Elements of "{win}" (use with reflex_act id=…):\n' + "\n".join(rows)


def print_events(kind: str, data: Dict[str, Any]) -> None:
    if kind == "tool":
        if data["name"] in ("say", "note", "remember"):
            return
        args = json.dumps(data["args"], ensure_ascii=False)
        print(f"  → {data['name']} {args[:160]}", flush=True)
    elif kind == "input":
        print(f"  + you meanwhile: {data['text']}", flush=True)
    elif kind == "say":
        print(f"[stormrider] {data['text']}", flush=True)
    elif kind in ("known", "learned", "remember"):
        print({"known": f"    ★ using what it knows about {data['app']}",
               "learned": f"    ★ learned a way for {data['app']} ({data.get('steps')} steps)",
               "remember": f"    ★ remembered for {data['app']}: {str(data.get('text'))[:160]}"}[kind], flush=True)
    elif kind == "screenshot":
        print(f"    ▣ screenshot: {data['path']}", flush=True)
    elif kind == "note":
        print(f"    ✎ {data['text'][:200]}", flush=True)
    elif kind == "result" and data["name"] in ("say", "note", "remember") and not data["error"]:
        pass
    elif kind == "result":
        took = f"{data['ms'] / 1000:.1f} s" if data.get("ms") is not None else ""
        if data["error"]:
            print(f"    ✗ {took + '  ' if took else ''}{data['text'][:200]}", flush=True)
        elif took:
            print(f"    ✓ {took}", flush=True)


def run(argv: Optional[List[str]] = None) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="stormrider agent", description="let a model of your choice do a desktop task")
    p.add_argument("task", nargs="+", help="what to do, in plain words")
    p.add_argument("--model", "-m", default=None, help="provider:model (default: env STORMRIDER_MODEL or "
                                                         "ollama:qwen3-vl:4b-instruct), e.g. openrouter:anthropic/claude-sonnet-4.5")
    p.add_argument("--max-steps", type=int, default=30)
    p.add_argument("--background", action="store_true", help="never touch your mouse/keyboard: act only through "
                                                              "UI Automation (refuses what needs the real mouse)")
    p.add_argument("--no-instant", action="store_true", help="send everything to the model (no instant commands)")
    p.add_argument("--json", action="store_true", help="print only the result as JSON, with the notes it collected "
                                                        "(for scripts and other agents)")
    a = p.parse_args(argv)
    try:
        agent = Agent(a.model, a.max_steps, None if a.json else print_events, instant=False if a.no_instant else None,
                      background=True if a.background else None)
    except LLMError as e:
        print(json.dumps({"ok": False, "error": str(e)}) if a.json else f"error: {e}")
        return 2
    if a.json:
        res = agent.run(" ".join(a.task))
        sys.stdout.buffer.write((json.dumps(res, ensure_ascii=False) + "\n").encode("utf-8"))
        return 0 if res["ok"] else 1
    print(f"[agent] {agent.llm.name}")
    res = agent.run(" ".join(a.task))
    how = "instant, no model" if res.get("instant") else f"{res['steps']} steps"
    print(f"[agent] {res['text']}  ({how}, {res.get('seconds')} s)")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(run())
