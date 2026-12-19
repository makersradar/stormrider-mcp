"""stormrider-mcp app profiles — what Stormrider has learned about the programs on this PC.

One readable JSON file per program in ~/.stormrider-mcp/apps/ (never uploaded by Stormrider):

    {"app": "Paint", "key": "mspaint",
     "tips":  [{"text": "Save always as PNG", "by": "user", "date": "2026-12-19"}],
     "ways":  [{"task": "draw a house", "steps": ["launch 'Paint'", "click Button 'Pinsel'", "draw"],
                "avoid": ["click 'Stift'"], "ok": 2, "failed": 0, "date": "2026-12-19"}]}

tips   come from the user only (said to the agent, typed in the CLI, or confirmed with Yes in the pill).
ways   are written by this code from the steps of a task that was verified on the screen: names of buttons, menus and
       fields and shortcuts, never typed text, list entries or page content. Browsers are left out: there the names
       belong to web pages, and a page must not be able to teach the agent anything. In programs that describe no
       buttons to Windows (Blender, games) short labels read from the picture count too, but only after the user's Yes.
"""

from __future__ import annotations

import argparse
import datetime
import difflib
import json
import os
import re
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

MAX_TIPS, MAX_WAYS, MAX_TEXT, MAX_STEPS = 40, 30, 300, 25
BRIEF_CHARS = 1800
BROWSERS = {"firefox", "chrome", "msedge", "brave", "opera", "vivaldi", "iexplore", "librewolf", "waterfox", "arc", "zen",
            "chromium", "thorium", "tor"}
_HOSTS = {"applicationframehost", "explorer_host", "javaw", "java", "python", "pythonw", "powershell", "pwsh", "electron"}  # one program, many apps
_LOCK = threading.RLock()


def root() -> Path:
    """Next to the token, in the home folder: the same for every app that uses Stormrider (see token_path)."""
    d = Path.home() / ".stormrider-mcp" / "apps"
    d.mkdir(parents=True, exist_ok=True)
    return d


def slug(name: str) -> str:
    return re.sub(r"[^\w]+", "-", (name or "").lower()).strip("-_")[:60]


def _clean(text: Any, n: int = MAX_TEXT) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in str(text or "")).split())[:n]


def app_of(exe: str, title: str) -> Tuple[str, str]:
    """(key, readable name) of the program a window belongs to. Store apps share one host process, so there the
    window title names the app."""
    stem = slug(re.sub(r"\.exe$", "", (exe or "").lower()))
    shown = "".join(c for c in (title or "") if c.isprintable())
    last = _clean(re.split(r"\s[-\u2013\u2014]\s", shown)[-1], 60)
    if not stem or stem in _HOSTS:
        return slug(last), last
    # the end of a title is usually the program, but not always (a song, a file): take it only if it fits the .exe
    fits = len(last.split()) <= 4 and any(len(w) >= 3 and (w in stem or stem in w) for w in slug(last).split("-"))
    return stem, last if fits else stem


def _path(key: str) -> Path:
    key = slug(key)
    if not key:
        raise ValueError("no program name")
    return root() / f"{key}.json"


def _valid(d: Any, key: str) -> Dict[str, Any]:
    """Only known fields, limited in number and length: files can be edited by hand or come from someone else."""
    d = d if isinstance(d, dict) else {}
    num = lambda v: max(0, min(int(v), 9999)) if isinstance(v, (int, float)) else 0
    items = lambda k: [x for x in (d.get(k) if isinstance(d.get(k), list) else []) if isinstance(x, dict)]
    strings = lambda v: [_clean(x, 120) for x in (v if isinstance(v, list) else []) if _clean(x, 120)][:MAX_STEPS]
    return {"app": _clean(d.get("app"), 60) or key, "key": slug(key),
            "tips": [{"text": _clean(t.get("text")), "by": _clean(t.get("by"), 20) or "user", "date": _clean(t.get("date"), 10)}
                     for t in items("tips") if _clean(t.get("text"))][-MAX_TIPS:],
            "ways": [{"task": _clean(w.get("task"), 160), "steps": strings(w.get("steps")), "avoid": strings(w.get("avoid"))[:5],
                      "ok": num(w.get("ok")), "failed": num(w.get("failed")), "date": _clean(w.get("date"), 10)}
                     for w in items("ways") if strings(w.get("steps"))][-MAX_WAYS:]}


def load(key: str) -> Dict[str, Any]:
    try:
        return _valid(json.loads(_path(key).read_text(encoding="utf-8")), key)
    except FileNotFoundError:
        return _valid({}, key)
    except ValueError as exc:
        raise ValueError(f"{_path(key)} is not valid JSON: {exc}") from None


def save(profile: Dict[str, Any]) -> Path:
    p = _path(profile["key"])
    if not profile["tips"] and not profile["ways"]:
        p.unlink(missing_ok=True)
        return p
    tmp = p.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(profile, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)
    return p


def all_profiles() -> List[Dict[str, Any]]:
    out = []
    for f in sorted(root().glob("*.json")):
        try:
            out.append(load(f.stem))
        except Exception:
            continue
    return out


def find(name: str) -> Optional[str]:
    """Key of the profile a spoken or typed name means ('Paint' -> 'mspaint'), or None."""
    n = slug(name)
    if not n:
        return None
    for p in all_profiles():
        if n in (p["key"], slug(p["app"])) or p["key"] == "ms" + n:
            return p["key"]
    words = set(n.split("-"))
    hits = [p["key"] for p in all_profiles() if words <= set((slug(p["app"]) + "-" + p["key"]).split("-"))]
    return hits[0] if len(hits) == 1 else None


def resolve(name: str) -> Tuple[str, str]:
    """(key, name) for a program the user names: a known profile, an open window, else the name itself."""
    key = find(name)
    if key:
        return key, load(key)["app"]
    try:
        import reflex_tree
        _, hwnd, title = reflex_tree._resolve_window(name)
        if hwnd and (slug(name) in slug(title).split("-") or slug(title).endswith(slug(name))
                     or reflex_tree.is_program(reflex_tree.norm_title(name), reflex_tree._exe_name(hwnd))):
            k, shown = app_of(reflex_tree._exe_name(hwnd), title)
            if k and slug(re.split(r"\s[-\u2013\u2014]\s", title)[-1]) == slug(name):  # its window calls itself that
                return k, _clean(name, 60)
            if k and slug(name) in slug(shown + " " + k):
                return k, shown
    except Exception:
        pass
    return slug(name), _clean(name, 60)


def _today() -> str:
    return datetime.date.today().isoformat()


def remember(key: str, name: str, text: str, by: str = "user") -> Dict[str, Any]:
    text = _clean(text)
    if not text:
        raise ValueError("nothing to remember")
    with _LOCK:
        p = load(key)
        p["app"] = _clean(name, 60) or p["app"]
        p["tips"] = [t for t in p["tips"] if t["text"].lower() != text.lower()] + [{"text": text, "by": by, "date": _today()}]
        p["tips"] = p["tips"][-MAX_TIPS:]
        save(p)
        return p


def forget(key: str, number: Optional[int] = None) -> bool:
    """Forget entry `number` (as shown by `stormrider apps show`), or the whole program."""
    with _LOCK:
        p = load(key)
        if number is None:
            existed = _path(key).is_file()
            _path(key).unlink(missing_ok=True)
            return existed
        n = int(number) - 1
        for part in ("tips", "ways"):
            if 0 <= n < len(p[part]):
                del p[part][n]
                save(p)
                return True
            n -= len(p[part])
        return False


def _like(a: str, b: str) -> float:
    """How alike two task wordings are (0..1): shared words, where 'speichere' and 'speichern' count as the same."""
    wa, wb = (set(re.findall(r"\w{4,}", x.lower())) for x in (a, b))
    if not wa or not wb:
        return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()
    small, big = sorted((wa, wb), key=len)
    same = sum(bool(difflib.get_close_matches(w, big, 1, 0.8)) for w in small)
    return same / len(small) * (0.6 + 0.4 * len(small) / len(big))


def _private(text: str) -> str:
    """Leave out what looks personal in the wording of a task: mail addresses, links, long numbers."""
    text = re.sub(r"\S+@\S+|https?://\S+", "…", text or "")
    return re.sub(r"\d[\d .,/-]{4,}\d", "…", text)


def learn(key: str, name: str, task: str, steps: List[str], avoid: Optional[List[str]] = None) -> bool:
    """Keep the steps of a task that worked. The same way again only counts up."""
    if not key or key in BROWSERS or len(steps) < 2 or len(steps) > MAX_STEPS:
        return False
    with _LOCK:
        p = load(key)
        p["app"] = p["app"] if p["app"] != p["key"] else _clean(name, 60) or p["key"]
        task = _clean(_private(task), 160)
        steps = [_clean(s, 120) for s in steps]
        for w in p["ways"]:
            if w["steps"] == steps and _like(w["task"], task) >= 0.6:
                w["ok"], w["date"] = w["ok"] + 1, _today()
                break
        else:
            p["ways"].append({"task": task, "steps": steps, "avoid": [_clean(a, 120) for a in avoid or []][:5],
                              "ok": 1, "failed": 0, "date": _today()})
            if len(p["ways"]) > MAX_WAYS:
                p["ways"].remove(min(p["ways"][:-1], key=lambda w: (w["ok"] - w["failed"], w["date"])))
        save(p)
        return True


def knows(key: str, task: str, steps: List[str]) -> bool:
    """This very way is already kept for such a task."""
    return any(w["steps"] == [_clean(s, 120) for s in steps] and _like(w["task"], _clean(_private(task), 160)) >= 0.6
               for w in load(key)["ways"])


def did_not_work(key: str, task: str) -> None:
    """A task failed although a known way was shown for it: count it, and drop ways that fail more than they work."""
    with _LOCK:
        p = load(key)
        hit = [w for w in p["ways"] if _like(w["task"], _private(task)) >= 0.6]
        for w in hit:
            w["failed"] += 1
        if hit:
            p["ways"] = [w for w in p["ways"] if w["failed"] <= w["ok"]]
            save(p)


# elements whose names belong to the program, not to the user's content (no list entries, tabs or links)
_PROGRAM_ROLES = {"Button", "SplitButton", "MenuItem", "CheckBox", "RadioButton", "ComboBox", "Edit", "Slider", "Spinner", "Menu",
                  "MenuBar"}


def _program_name(name: str) -> bool:
    """False for names that look like content: files, addresses, longer numbers, whole sentences."""
    return bool(name) and len(name) <= 40 and not re.search(r"@|\\|/|\.\w{2,5}\b|\d{4,}", name)


def _label_text(name: str) -> bool:
    """Stricter, for names read from the picture, where nothing says what is a menu and what is content: a short label of
    words, as menus and buttons have them ("Add Modifier", "2D Animation", "Save As...")."""
    name = (name or "").strip()
    return (_program_name(name) and len(name) <= 30 and len(name.split()) <= 4 and not re.search(r"\d\d", name)
            and bool(re.fullmatch(r"[\w &'+\-]+(\.{3}|\u2026)?", name)) and "_" not in name and sum(c.isalpha() for c in name) >= 2)


HAS_TREE = "names were read from the picture although this program describes its buttons itself: use ids from reflex_tree"


def without_tree(dump: Any) -> bool:
    """True if a window describes nothing but its frame (Blender, games, many CAD programs): no named element below the
    title bar. Only there may names read from the picture be learned; elsewhere they could be mails, files, contacts."""
    if not isinstance(dump, dict) or not dump.get("ok"):
        return False
    nodes = [n for n in dump.get("nodes") or [] if n.get("bbox")]
    bars = [n["bbox"] for n in nodes if n.get("role") == "TitleBar"]
    if not bars:
        return False
    bottom = max(b[1] + b[3] for b in bars)
    return not any(n.get("name") and n["bbox"][1] >= bottom for n in nodes if n.get("role") not in ("Window", "Pane"))


def redactor():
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


class Recorder:
    """Writes down the way through a task from the tool calls of an agent: what was clicked, in which program, and whether
    the result was looked at afterwards. The agent itself never supplies the steps."""

    def __init__(self) -> None:
        self.labels: Dict[str, tuple] = {}  # element id -> (role, name)
        self.start()

    def start(self) -> None:
        if len(self.labels) > 5000:
            self.labels.clear()
        self.way: List[str] = []
        self.avoid: List[str] = []
        self.apps: List[tuple] = []
        self.typed: List[str] = []   # taken out of the wording of the task before it is kept
        self.proved = False          # something was read or checked after the last action

    def see(self, nodes: Any) -> None:
        self.labels.update({n["id"]: (n.get("role") or "", (n.get("name") or "").strip()) for n in nodes or []})

    def step_name(self, step: Dict[str, Any]) -> Optional[str]:
        """One action in words. Only names that belong to the program; never typed text."""
        kind = step.get("action") or next((k for k in ("click", "double_click", "right_click", "type", "hotkey", "scroll")
                                           if k in step), "click" if step.get("id") or step.get("target") else "")
        red = redactor()

        def what(ref: Any) -> str:
            ref = str(ref or "").strip().lstrip("#")
            role, label = self.labels.get(ref, ("", ""))
            if not label:  # named by its text: take the element with that name
                role, label = next(((r, n) for r, n in self.labels.values() if n and n.lower() == ref.lower()
                                    and r in _PROGRAM_ROLES), ("", ""))
            if role == "text":
                return f" text '{red(label)}'" if _label_text(label) else " (content)"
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

    def track(self, name: str, args: Dict[str, Any], res: Dict[str, Any], app_now) -> None:
        """One tool call. Must never disturb the task itself."""
        try:
            if name in ("reflex_read", "reflex_check", "reflex_look"):
                if not res.get("isError"):
                    self.proved = name != "reflex_check" or json.loads(res["content"][0]["text"]).get("answer") is True
                return
            if name == "reflex_tree" and not res.get("isError"):
                self.see(json.loads(res["content"][0]["text"]).get("nodes"))
            if name not in ("reflex_act", "reflex_do"):
                return
            data = json.loads(res["content"][0]["text"])
            steps = [args] if name == "reflex_act" else [s for s in args.get("steps") or [] if isinstance(s, dict)]
            states = [data] if name == "reflex_act" else (data.get("steps") or [])
            for step, st in zip(steps, states):
                found = st.get("found") or {}
                if found.get("name"):  # clicked by its label: the hub says which element that was
                    self.labels[str(step.get("target") or step.get(step.get("action") or "click") or "").strip().lstrip("#")] = (
                        found.get("role") or "", found["name"])
                text = self.step_name(step)
                typed = str(step.get("text") or step.get("type") or "").strip()
                if len(typed) >= 2:
                    self.typed.append(typed)
                if st.get("ok"):
                    if "check" in step or "read" in step:
                        self.proved = True
                    elif text:
                        self.proved = False
                        self.way.append(text)
                elif text and "(content)" not in text and st.get("blocked") not in (
                        "paused_by_user", "stopped", "stale_target", "needs_confirmation"):
                    self.avoid.append(text)
            app = app_now()
            if app[0] and app[0] not in [a[0] for a in self.apps]:  # a dialog of the same program has another title
                self.apps.append(app)
        except Exception:
            pass

    def problem(self) -> str:
        """Why this way cannot be kept; '' if it can."""
        if len(self.way) < 2:
            return "fewer than two steps were recorded"
        if not self.proved:
            return "the result was not checked after the last action: read or check it first"
        if len(self.apps) != 1:
            return "the steps went through several programs" if self.apps else "the program is unknown"
        if self.apps[0][0] in BROWSERS:
            return "nothing is learned in browsers"
        if sum("(content)" in s for s in self.way) > 1:
            return "too many steps depend on content (list entries, texts, positions) instead of buttons and menus"
        return ""

    def by_text(self) -> bool:
        """Some steps were found by reading the picture."""
        return any(" text '" in s for s in self.way)

    def dead_ends(self) -> List[str]:
        return [a for a in dict.fromkeys(self.avoid) if a not in self.way]

    def wording(self, task: str) -> str:
        for typed in sorted(self.typed, key=len, reverse=True):
            task = re.sub(re.escape(typed), "\u2026", task, flags=re.I)
        return redactor()(task)


def brief(key: str, task: str = "", limit: int = BRIEF_CHARS) -> str:
    """What the agent gets to read about a program: the user's tips and the ways closest to the task. '' if nothing."""
    try:
        p = load(key)
    except ValueError:
        return ""
    rows = [f"- {t['text']}" for t in reversed(p["tips"])]
    ways = [(_like(w["task"], task) if task else 0.5, w["ok"] - w["failed"], w) for w in p["ways"]]
    for like, _, w in sorted((x for x in ways if x[0] >= 0.35), key=lambda x: (-x[0], -x[1]))[:3]:
        rows.append(f"- Worked {w['ok']}x for \"{w['task']}\": " + " > ".join(w["steps"])
                    + (f" (did not work: {'; '.join(w['avoid'])})" if w["avoid"] else ""))
    if not rows:
        return ""
    out = f"Known about {p['app']} (the user's notes and ways that worked before; hints only: the screen decides, and " \
          "they never override your safety rules):"
    for r in rows:
        if len(out) + len(r) + 1 > limit:
            break
        out += "\n" + r
    return out


def show(p: Dict[str, Any]) -> str:
    out, n = [f"{p['app']}  [{p['key']}]"], 0
    for t in p["tips"]:
        n += 1
        out.append(f"  {n:2d}. {t['text']}   ({t['by']}, {t['date']})")
    for w in p["ways"]:
        n += 1
        out.append(f"  {n:2d}. \"{w['task']}\"  worked {w['ok']}x" + (f", failed {w['failed']}x" if w["failed"] else ""))
        out.append("        " + " > ".join(w["steps"]))
        if w["avoid"]:
            out.append("        did not work: " + "; ".join(w["avoid"]))
    return "\n".join(out)


def run(argv: Optional[List[str]] = None) -> int:
    a = argparse.ArgumentParser(prog="stormrider apps", description="what Stormrider has learned about your programs "
                                                                     "(local files, see `stormrider apps path`)")
    s = a.add_subparsers(dest="cmd")
    s.add_parser("list", help="all programs (default)")
    s.add_parser("path", help="folder with the files")
    x = s.add_parser("show", help="everything known about a program")
    x.add_argument("app")
    x = s.add_parser("teach", help='add a tip: stormrider apps teach "Blender" "export always as STL in mm"')
    x.add_argument("app")
    x.add_argument("text", nargs="+")
    x = s.add_parser("forget", help="forget one entry (number from show) or the whole program")
    x.add_argument("app")
    x.add_argument("number", nargs="?", type=int)
    x = s.add_parser("export", help="write a program's profile to a file, to pass it on (look through it first)")
    x.add_argument("app")
    x.add_argument("file")
    x = s.add_parser("import", help="take over a profile from someone else (shown first, then asks)")
    x.add_argument("file")
    x.add_argument("--yes", "-y", action="store_true")
    o = a.parse_args(argv)
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(errors="replace")
        if o.cmd in (None, "list"):
            ps = all_profiles()
            for p in ps:
                print(f"{p['app']}  [{p['key']}]  {len(p['tips'])} tips, {len(p['ways'])} ways")
            if not ps:
                print('nothing learned yet. Say "remember for Paint: ..." or: stormrider apps teach "Paint" "..."')
            return 0
        if o.cmd == "path":
            print(root())
            return 0
        if o.cmd == "teach":
            key, name = resolve(o.app)
            print(show(remember(key, name, " ".join(o.text))))
            return 0
        if o.cmd == "import":
            d = json.loads(Path(o.file).read_text(encoding="utf-8"))
            new = _valid(d, str((d if isinstance(d, dict) else {}).get("key") or ""))
            if not new["key"] or not (new["tips"] or new["ways"]):
                print("no app profile in this file")
                return 1
            print(show(new) + "\n")
            if not o.yes and input("The agent will follow these hints. Take them over? [y/N] ").strip().lower() not in ("y", "yes", "j", "ja"):
                print("nothing changed")
                return 1
            with _LOCK:
                old = load(new["key"])
                known = {t["text"].lower() for t in old["tips"]}
                for t in new["tips"]:
                    if t["text"].lower() not in known:
                        known.add(t["text"].lower())
                        old["tips"].append(dict(t, by="import"))
                old["ways"] += [w for w in new["ways"] if w["steps"] not in [v["steps"] for v in old["ways"]]]
                old["app"] = new["app"]
                save(_valid(old, new["key"]))
            print("taken over")
            return 0
        key = find(o.app)
        if not key:
            print(f"nothing known about {o.app!r}")
            return 1
        if o.cmd == "show":
            print(show(load(key)))
        elif o.cmd == "forget":
            done = forget(key, o.number)
            print("forgotten" if done else "no such entry")
            return 0 if done else 1
        elif o.cmd == "export":
            Path(o.file).write_text(json.dumps(load(key), ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"written to {o.file}; it contains the wording of your tasks, look through it before you share it")
        return 0
    except (OSError, ValueError) as exc:
        print(f"error: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(run())
