"""Instant commands: short spoken/typed requests that run without any model call.

    scroll down / nach unten scrollen / runterscrollen [3]   -> scroll (at the pointer)
    page down / seite runter                                  -> PageDown
    next tab / nächster tab, previous tab / vorheriger tab    -> ctrl+tab / ctrl+shift+tab
    zoom in / reinzoomen / vergrößern, zoom out / rauszoomen  -> ctrl+plus / ctrl+minus
    go back / zurück, go forward / vorwärts, reload / neu laden, new tab / neuer tab,
    find on page / auf der seite suchen                       -> browser shortcuts, only when a browser is in front
    undo / rückgängig                                         -> ctrl+z
    press ctrl+s / drücke strg s / taste enter                -> hotkey
    click / klick, double click / doppelklick, right click / rechtsklick -> at the pointer (it does not move)
    type hello / tippe "Hallo Anna"                           -> type into the window in front
    open paint / öffne den rechner / starte firefox           -> launch (Start menu)
    again / nochmal, a little more / noch ein bisschen        -> repeat the last scroll within 15 s

Anything else (also phrases that only look like these: "öffne Paint und male ein Haus", "schreib eine Mail an
Anna") returns None and goes to the model as before. A match becomes ordinary reflex_act calls, so the hub's
safety gate (stop, pause, risky-label confirmation) applies exactly as for model actions. Pure: no Windows calls
here except the optional foreground/pointer helpers at the bottom, so the grammar is unit-tested anywhere.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

BROWSERS = {"firefox.exe", "chrome.exe", "msedge.exe", "brave.exe", "opera.exe", "opera_gx.exe", "vivaldi.exe",
            "librewolf.exe", "waterfox.exe", "arc.exe", "zen.exe", "floorp.exe", "iexplore.exe"}
REPEAT_S = 15.0
DEFAULT_NOTCHES = 5

# filler that does not change the meaning: "bitte", "mal", "kannst du", "please", "could you" ...
_LEAD = re.compile(r"^(?:(?:hey|ok|okay|also|so|bitte|please|kannst du|könntest du|can you|could you|"
                   r"jetzt|now|und|and|dann|then|mal|einfach|just)\s+)+")
_TAIL = re.compile(r"(?:\s+(?:bitte|please|mal|jetzt|now|danke|thanks|thank you))+$")
_ARTICLE = re.compile(r"^(?:den|die|das|dem|der|ein|eine|einen|the|a|an|my|meinen|meine|mein)\s+")
_COMPOUND = re.compile(r"\b(?:und|and|dann|then|danach|after|anschließend|sowie|also|plus)\b|[,;]")
_TASKISH = re.compile(r"\b(?:an|einen?|eine|mail|e-mail|email|nachricht|antwort|brief|reply|message|to|for|für|"
                      r"something|etwas|irgendwas|about|über|auf|in|ins|into|den|die|das|dem|der|feld|field|"
                      r"button|knopf|zahl|number)\b")

_DOWN = {"down", "unten", "runter", "herunter", "abwärts", "nach-unten"}
_UP = {"up", "oben", "hoch", "rauf", "herauf", "aufwärts", "nach-oben"}
_BIT = re.compile(r"\b(?:ein bisschen|ein wenig|etwas|bisschen|a bit|a little|slightly|leicht)\b")
_NUMBERS = {"eins": 1, "einmal": 1, "once": 1, "zwei": 2, "two": 2, "twice": 2, "drei": 3,
            "three": 3, "vier": 4, "four": 4, "fünf": 5, "five": 5, "sechs": 6, "six": 6, "sieben": 7, "seven": 7,
            "acht": 8, "eight": 8, "neun": 9, "nine": 9, "zehn": 10, "ten": 10}

# spoken key names -> reflex_act hotkey names
_KEYS = {
    "strg": "ctrl", "steuerung": "ctrl", "control": "ctrl", "ctrl": "ctrl", "umschalt": "shift", "shift": "shift",
    "hochstelltaste": "shift", "alt": "alt", "alt gr": "altgr",
    "enter": "enter", "eingabe": "enter", "eingabetaste": "enter", "return": "enter", "zeilenumbruch": "enter",
    "escape": "esc", "esc": "esc", "leertaste": "space", "leerzeichen": "space", "space": "space", "tab": "tab",
    "tabulator": "tab", "rücktaste": "backspace", "backspace": "backspace", "entf": "delete", "entfernen": "delete",
    "löschen": "delete", "delete": "delete", "del": "delete", "einfg": "insert", "insert": "insert", "pos1": "home",
    "home": "home", "ende": "end", "end": "end", "bild hoch": "pageup", "bild auf": "pageup", "page up": "pageup",
    "bild runter": "pagedown", "bild ab": "pagedown", "page down": "pagedown",
    "pfeil hoch": "up", "pfeil nach oben": "up", "pfeil oben": "up", "arrow up": "up", "up": "up",
    "pfeil runter": "down", "pfeil nach unten": "down", "pfeil unten": "down", "arrow down": "down", "down": "down",
    "pfeil links": "left", "pfeil nach links": "left", "arrow left": "left", "left": "left",
    "pfeil rechts": "right", "pfeil nach rechts": "right", "arrow right": "right", "right": "right",
    "plus": "plus", "minus": "minus", "komma": "comma", "punkt": "period",
}
for _i in range(1, 13):
    _KEYS[f"f{_i}"] = f"f{_i}"
_KEY_NAMES = sorted(_KEYS, key=len, reverse=True)
_MODS = {"ctrl", "shift", "alt"}


@dataclass
class Instant:
    kind: str                       # scroll | hotkey | click | type | launch
    steps: List[Dict[str, Any]]     # reflex_act argument objects, run in order
    reply: str                      # short answer in the user's language
    lang: str = "de"
    detail: Dict[str, Any] = field(default_factory=dict)


def normalize(text: str) -> str:
    t = (text or "").strip().lower()
    t = t.replace("„", '"').replace("“", '"').replace("”", '"').replace("«", '"').replace("»", '"')
    t = re.sub(r"[.!?…]+$", "", t).strip()
    t = re.sub(r"\s+", " ", t)
    t = _LEAD.sub("", t)
    return _TAIL.sub("", t).strip()


def _lang(t: str) -> str:
    de = re.search(r"\b(?:nach|unten|oben|runter|hoch|nächste[rn]?|vorherige[rn]?|zurück|vorwärts|neu|neuer|laden|"
                   r"seite|drücke?|taste|klick|klicke|doppelklick|rechtsklick|tippe?|schreib|öffne|starte|"
                   r"nochmal|noch|bisschen|rückgängig|scrolle|vergrößern|verkleinern|rein|raus|suchen|strg|runterscrollen|"
                   r"hochscrollen|raufscrollen|mach|auf|bitte|hier|reinzoomen|rauszoomen)\b", t)
    return "de" if de else "en"


def _count(t: str) -> Optional[int]:
    m = re.search(r"\b(\d{1,2})\b", t)
    if m:
        return max(1, min(int(m.group(1)), 30))
    for w, n in _NUMBERS.items():
        if re.search(r"\b" + w + r"\b", t):
            return n
    return None


def _keys_from(spoken: str) -> Optional[str]:
    """'strg s' / 'ctrl+shift+t' / 'enter' / 'alt f4' -> 'ctrl+s' ...; None if anything is not a key."""
    s = spoken.strip().replace("+", " ").replace("-", " ")
    s = re.sub(r"\b(?:und|and|die|the|taste|key|plus)\b(?=\s)", " ", s)  # 'strg plus s' -> 'strg s'
    s = re.sub(r"\s+", " ", s).strip()
    out: List[str] = []
    while s:
        for name in _KEY_NAMES:
            if s == name or s.startswith(name + " "):
                out.append(_KEYS[name])
                s = s[len(name):].strip()
                break
        else:
            tok, _, rest = s.partition(" ")
            if len(tok) == 1 and (tok.isalnum()):
                out.append(tok)
                s = rest.strip()
            else:
                return None
    if not out or len(out) > 4 or "altgr" in out:
        return None
    if len([k for k in out if k not in _MODS]) != 1:  # exactly one non-modifier key
        return None
    mods = [k for k in out if k in _MODS]
    if len(set(mods)) != len(mods):
        return None
    return "+".join(mods + [k for k in out if k not in _MODS])


class Matcher:
    """Matches one utterance. Keeps the last scroll for 'again' / 'a little more'."""

    def __init__(self, apps: Any = None) -> None:
        self.apps = apps if apps is not None else start_menu_apps  # list of names, or a callable returning one
        self._last_scroll: Optional[Dict[str, Any]] = None
        self._last_scroll_t = 0.0

    def match(self, text: str, fg_exe: str = "", pointer: Optional[List[int]] = None,
              now: Optional[float] = None) -> Optional[Instant]:
        now = time.time() if now is None else now
        raw = (text or "").strip()
        if not raw or len(raw) > 120:
            return None
        quoted = re.findall(r'["„“”«»]([^"„“”«»]+)["„“”«»]', raw)
        t = normalize(raw)
        if not t:
            return None
        lang = _lang(t)
        browser = (fg_exe or "").lower() in BROWSERS
        for fn in (self._repeat, self._scroll, self._tabs_zoom, self._press, self._click):
            r = fn(t, lang, browser, pointer, now)
            if r is not None:
                return r
        r = self._type(t, raw, quoted, lang)
        if r is not None:
            return r
        return self._launch(t, lang)

    # -- scrolling --------------------------------------------------------------------------------------------
    def _remember_scroll(self, r: Instant, now: float) -> Instant:
        self._last_scroll = dict(r.steps[0])
        self._last_scroll_t = now
        return r

    def _repeat(self, t, lang, browser, pointer, now):
        if not re.fullmatch(r"(?:noch ?mal|nochmal|noch einmal|wieder|again|once more|more|mehr|weiter so|"
                            r"noch (?:ein )?(?:bisschen|wenig|stück)(?: mehr)?|a (?:little|bit) more|"
                            r"(?:ein )?bisschen mehr|little more|a bit further|noch etwas)", t):
            return None
        if not self._last_scroll or now - self._last_scroll_t > REPEAT_S:
            return None
        step = dict(self._last_scroll)
        if re.search(r"bisschen|wenig|little|bit|stück|etwas", t):
            step["amount"] = max(1, int(step.get("amount", DEFAULT_NOTCHES)) // 2)
        self._last_scroll_t = now
        return Instant("scroll", [step], "Okay." if lang == "de" else "Okay.", lang)

    def _scroll(self, t, lang, browser, pointer, now):
        page = re.fullmatch(r"(?:(?:eine |one )?seite (?:nach )?(runter|unten|hoch|oben|rauf|weiter|zurück)|"
                            r"page (up|down)|bild (hoch|runter|auf|ab))", t)
        if page:
            word = next(g for g in page.groups() if g)
            down = word in ("runter", "unten", "weiter", "down", "ab")
            key = "pagedown" if down else "pageup"
            return Instant("hotkey", [{"action": "hotkey", "keys": key}],
                           ("Eine Seite runter." if down else "Eine Seite hoch.") if lang == "de"
                           else ("Page down." if down else "Page up."), lang)
        words = t.replace("nach unten", "nach-unten").replace("nach oben", "nach-oben").split()
        has_scroll = any(w.startswith("scroll") or w in ("runterscrollen", "hochscrollen", "raufscrollen")
                         for w in words)
        if not has_scroll:
            return None
        direction = None
        if any(w in _DOWN for w in words) or "runterscrollen" in words:
            direction = "down"
        if any(w in _UP for w in words) or "hochscrollen" in words:
            direction = "up" if direction is None else "conflict"
        if direction in (None, "conflict"):
            return None
        rest = re.sub(r"\b(?:scroll\w*|runterscrollen|hochscrollen|nach-unten|nach-oben|nach|down|up|unten|oben|"
                      r"runter|hoch|rauf|herunter|herauf|abwärts|aufwärts|ein|bisschen|wenig|etwas|a|bit|little|"
                      r"slightly|leicht|mal|\d{1,2}|" + "|".join(_NUMBERS) + r"|mal|times|schritte?|steps?|zeilen|"
                      r"lines|weiter|further|more|mehr|the page|die seite|seite|page)\b", " ", t)
        if rest.strip():
            return None  # "scroll down to the comments and like it" -> model
        n = _count(t)
        amount = n if n is not None else (2 if _BIT.search(t) else DEFAULT_NOTCHES)
        step: Dict[str, Any] = {"action": "scroll", "direction": direction, "amount": amount}
        reply = ("Nach unten gescrollt." if direction == "down" else "Nach oben gescrollt.") if lang == "de" \
            else ("Scrolled down." if direction == "down" else "Scrolled up.")
        return self._remember_scroll(Instant("scroll", [step], reply, lang), now)

    # -- tabs, zoom, browser and edit shortcuts ---------------------------------------------------------------
    _ANY_APP = [
        (r"(?:(?:zum |go to (?:the )?)?nächste[nr]? tab|(?:switch to (?:the )?)?next tab|tab weiter)", "ctrl+tab",
         "Nächster Tab.", "Next tab."),
        (r"(?:(?:zum |go to (?:the )?)?vorherige[nr]? tab|(?:zum )?letzte[nr]? tab|previous tab|tab zurück)",
         "ctrl+shift+tab", "Vorheriger Tab.", "Previous tab."),
        (r"(?:zoom in|reinzoomen|hineinzoomen|zoom rein|vergrößern|größer|näher ran)", "ctrl+plus",
         "Vergrößert.", "Zoomed in."),
        (r"(?:zoom out|rauszoomen|herauszoomen|zoom raus|verkleinern|kleiner)", "ctrl+minus",
         "Verkleinert.", "Zoomed out."),
        (r"(?:rückgängig(?: machen)?|mach(?:e)? das rückgängig|undo(?: that)?)", "ctrl+z", "Rückgängig gemacht.",
         "Undone."),
    ]
    _BROWSER_ONLY = [
        (r"(?:zurück|geh zurück|eine seite zurück|go back|back)", "alt+left", "Zurück.", "Went back."),
        (r"(?:vorwärts|geh vorwärts|go forward|forward)", "alt+right", "Vorwärts.", "Went forward."),
        (r"(?:neu laden|seite neu laden|aktualisieren|seite aktualisieren|reload(?: the page)?|refresh(?: the page)?)",
         "f5", "Neu geladen.", "Reloaded."),
        (r"(?:(?:öffne )?(?:einen )?neuen tab(?: öffnen)?|neuer tab|(?:open (?:a )?)?new tab)", "ctrl+t",
         "Neuer Tab.", "New tab."),
        (r"(?:(?:auf der |in der )?seite suchen|suche auf der seite|suchleiste|find(?: on (?:the|this) page)?|"
         r"open the find bar)", "ctrl+f", "Suche geöffnet.", "Find bar open."),
    ]

    def _tabs_zoom(self, t, lang, browser, pointer, now):
        for pat, keys, de, en in self._ANY_APP + (self._BROWSER_ONLY if browser else []):
            if re.fullmatch(pat, t):
                return Instant("hotkey", [{"action": "hotkey", "keys": keys}], de if lang == "de" else en, lang)
        return None

    def _press(self, t, lang, browser, pointer, now):
        m = re.fullmatch(r"(?:drück(?:e)?|drücken|tippe? auf|taste|press|hit|tap)\s+(?:die |the )?(?:taste |key )?(.+?)"
                         r"(?:\s+(?:taste|key|drücken))?", t)
        if not m:
            return None
        keys = _keys_from(m.group(1))
        if keys is None:
            return None
        return Instant("hotkey", [{"action": "hotkey", "keys": keys}],
                       f"{keys} gedrückt." if lang == "de" else f"Pressed {keys}.", lang)

    def _click(self, t, lang, browser, pointer, now):
        kinds = {"klick": "click", "klicke": "click", "klicken": "click", "click": "click", "linksklick": "click",
                 "left click": "click", "doppelklick": "double_click", "double click": "double_click",
                 "doppelt klicken": "double_click", "rechtsklick": "right_click", "right click": "right_click"}
        m = re.fullmatch(r"(?:mach(?:e)? (?:einen |ein )?)?(" + "|".join(sorted(kinds, key=len, reverse=True)) +
                         r")(?: (?:hier|da|dort|here|there|drauf|darauf))?", t)
        if not m or not pointer:
            return None
        action = kinds[m.group(1)]
        names = {"click": ("Geklickt.", "Clicked."), "double_click": ("Doppelgeklickt.", "Double-clicked."),
                 "right_click": ("Rechtsklick.", "Right-clicked.")}[action]
        return Instant("click", [{"action": action, "x": int(pointer[0]), "y": int(pointer[1]),
                                  "label": "instant click at pointer"}],
                       names[0] if lang == "de" else names[1], lang)

    # -- typing ------------------------------------------------------------------------------------------------
    def _type(self, t, raw, quoted, lang):
        m = re.fullmatch(r"(?:tippe?|tippen|type|schreib(?:e)?|write)\s+(.+)", t)
        if not m:
            return None
        verb = t.split()[0]
        if quoted:
            text = quoted[0]
        else:
            if verb.startswith("schreib") or verb == "write":
                return None  # "schreib eine Mail an Anna" is a task, not dictation; needs quotes
            text = m.group(1)
            if _TASKISH.search(text) or _COMPOUND.search(text):
                return None
            # take the original casing from the raw utterance
            pos = raw.lower().find(text)
            if pos >= 0:
                text = raw[pos:pos + len(text)]
        text = text.strip()
        if not text or len(text) > 200:
            return None
        return Instant("type", [{"action": "type", "text": text}],
                       "Getippt." if lang == "de" else "Typed.", lang, {"text": text})

    # -- launching apps ----------------------------------------------------------------------------------------
    def _launch(self, t, lang):
        m = (re.fullmatch(r"(?:öffne|öffnen|starte|starten|open|start|launch)\s+(.+?)(?:\s+(?:app|programm|"
                          r"anwendung))?", t)
             or re.fullmatch(r"(?:mach(?:e)?)\s+(.+?)\s+(?:auf|an)", t))
        if not m:
            return None
        spoken = _ARTICLE.sub("", m.group(1).strip())
        if not spoken or _COMPOUND.search(spoken) or len(spoken.split()) > 4 or re.search(r"[/:\\@]", spoken):
            return None
        app = self._installed(spoken)
        if app is None:  # not an app in the Start menu ("starte den Computer neu", "open the settings page") -> model
            return None
        return Instant("launch", [{"action": "launch", "app": app}],
                       f"{app} ist offen." if lang == "de" else f"{app} is open.", lang, {"app": app})

    def _installed(self, spoken: str) -> Optional[str]:
        """The Start-menu name for a spoken app name: exact (case-insensitive) or the one app whose name starts with
        it as whole words ('visual studio code', 'firefox' -> 'Firefox'). None when unknown or ambiguous."""
        apps = self.apps() if callable(self.apps) else self.apps
        if not apps:
            return None
        s = spoken.lower().strip()
        exact = [a for a in apps if a.lower() == s]
        if exact:
            return exact[0]
        pref = {a for a in apps if a.lower().startswith(s + " ")}
        return next(iter(pref)) if len(pref) == 1 else None


# --------------------------------------------------------------------------------------------- Windows helpers
def foreground_exe() -> str:
    try:
        import ctypes
        from ctypes import wintypes
        u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
        h = int(u32.GetForegroundWindow() or 0)
        if not h:
            return ""
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(ctypes.c_void_p(h), ctypes.byref(pid))
        hp = k32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not hp:
            return ""
        try:
            n = wintypes.DWORD(512)
            buf = ctypes.create_unicode_buffer(512)
            if k32.QueryFullProcessImageNameW(hp, 0, buf, ctypes.byref(n)):
                return buf.value.rsplit("\\", 1)[-1].lower()
        finally:
            k32.CloseHandle(hp)
    except Exception:
        pass
    return ""


def pointer() -> Optional[List[int]]:
    try:
        import ctypes
        from ctypes import wintypes
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2, physical px
        p = wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(p)):
            return [int(p.x), int(p.y)]
    except Exception:
        pass
    return None


_APPS: Optional[List[str]] = None
_APPS_T = 0.0


def start_menu_apps(max_age_s: float = 600.0) -> List[str]:
    """Names of the apps in the Start menu (Get-StartApps: classic and Store apps, in the system language), cached.
    Only names; nothing leaves the PC. Empty on failure (then 'open X' goes to the model)."""
    global _APPS, _APPS_T
    if _APPS is not None and time.time() - _APPS_T < max_age_s:
        return _APPS
    names: List[str] = []
    try:
        import subprocess
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                              "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ForEach-Object Name"],
                             capture_output=True, timeout=15, creationflags=0x08000000)  # CREATE_NO_WINDOW
        names = sorted({ln.strip() for ln in out.stdout.decode("utf-8", "replace").splitlines() if ln.strip()})
    except Exception:
        names = []
    _APPS, _APPS_T = names, time.time()
    return names


def warm_apps() -> None:
    """Fill the Start-menu cache in the background (Get-StartApps takes ~1 s)."""
    import threading
    threading.Thread(target=start_menu_apps, daemon=True).start()


def scroll_point() -> Dict[str, int]:
    """Where an instant scroll goes: the pointer if it is over the foreground window (nothing moves), else the centre
    of the foreground window (the wheel scrolls the window under the mouse, which could be another app). {} = as is."""
    try:
        import ctypes
        from ctypes import wintypes
        u32 = ctypes.windll.user32
        u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        root = lambda h: int(u32.GetAncestor(ctypes.c_void_p(h), 2) or h)
        fg = root(int(u32.GetForegroundWindow() or 0))
        if not fg:
            return {}
        p = wintypes.POINT()
        u32.GetCursorPos(ctypes.byref(p))
        under = int(u32.WindowFromPoint(p) or 0)
        if under and root(under) == fg:
            return {}
        r = wintypes.RECT()
        if not u32.GetWindowRect(ctypes.c_void_p(fg), ctypes.byref(r)) or r.right - r.left < 20:
            return {}
        return {"x": (r.left + r.right) // 2, "y": (r.top + r.bottom) // 2}
    except Exception:
        return {}
