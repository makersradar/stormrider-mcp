"""Instant commands: matched without a model; anything task-like must go to the model."""
import pytest

import reflex_agent as ra
import reflex_instant as ri

APPS = ["Rechner", "Paint", "Firefox", "Einstellungen", "Editor", "Visual Studio Code", "Visual Studio 2022"]


@pytest.fixture
def m():
    return ri.Matcher(apps=APPS)


def one(m, text, exe="firefox.exe", ptr=(100, 200), now=1000.0):
    r = m.match(text, exe, list(ptr) if ptr else None, now=now)
    return (r.kind, r.steps[0]) if r else None


@pytest.mark.parametrize("text,direction,amount", [
    ("Scroll nach unten.", "down", 5), ("Bitte runterscrollen", "down", 5), ("scroll down 3", "down", 3),
    ("scroll ein bisschen nach oben", "up", 2), ("Kannst du bitte nach unten scrollen?", "down", 5),
    ("scroll up two times", "up", 2),
])
def test_scroll(m, text, direction, amount):
    kind, step = one(m, text)
    assert kind == "scroll" and step["direction"] == direction and step["amount"] == amount


def test_again_repeats_last_scroll_only_shortly_after(m):
    one(m, "scroll nach unten", now=1000.0)
    assert one(m, "nochmal", now=1005.0)[1]["direction"] == "down"
    assert one(m, "noch ein bisschen", now=1006.0)[1]["amount"] == 2
    assert one(m, "nochmal", now=1100.0) is None


@pytest.mark.parametrize("text,keys", [
    ("Seite runter", "pagedown"), ("Nächster Tab", "ctrl+tab"), ("vorheriger Tab", "ctrl+shift+tab"),
    ("zoom in", "ctrl+plus"), ("rauszoomen", "ctrl+minus"), ("Rückgängig", "ctrl+z"),
    ("Drücke Strg S", "ctrl+s"), ("drück strg plus shift plus t", "ctrl+shift+t"), ("Taste Enter", "enter"),
    ("press alt+f4", "alt+f4"), ("Zurück", "alt+left"), ("Neu laden", "f5"), ("Neuer Tab", "ctrl+t"),
])
def test_hotkeys(m, text, keys):
    assert one(m, text) == ("hotkey", {"action": "hotkey", "keys": keys})


def test_browser_shortcuts_only_in_a_browser(m):
    assert one(m, "Zurück", exe="explorer.exe") is None
    assert one(m, "Neu laden", exe="explorer.exe") is None
    assert one(m, "Nächster Tab", exe="explorer.exe") is not None  # works in many apps


def test_clicks_at_the_pointer(m):
    assert one(m, "Klick") == ("click", {"action": "click", "x": 100, "y": 200, "label": "instant click at pointer"})
    assert one(m, "Doppelklick")[1]["action"] == "double_click"
    assert one(m, "Rechtsklick hier")[1]["action"] == "right_click"
    assert one(m, "Klick", ptr=None) is None


def test_typing_keeps_case_and_refuses_tasks(m):
    assert one(m, "Tippe Hallo Welt") == ("type", {"action": "type", "text": "Hallo Welt"})
    assert one(m, 'schreib "Bis später"') == ("type", {"action": "type", "text": "Bis später"})
    for task in ("Schreib eine Mail an Anna", "tippe auf den Button", "type a reply to Anna",
                 "tippe in das Suchfeld Katzen", "schreib hallo"):
        assert one(m, task) is None, task


def test_launch_only_known_apps(m):
    assert one(m, "Öffne den Rechner") == ("launch", {"action": "launch", "app": "Rechner"})
    assert one(m, "starte Firefox")[1]["app"] == "Firefox"
    assert one(m, "mach Paint auf")[1]["app"] == "Paint"
    assert one(m, "open visual studio code")[1]["app"] == "Visual Studio Code"
    for task in ("open visual studio",            # ambiguous
                 "Öffne Paint und male ein Haus",  # a task
                 "starte den Computer neu", "öffne google.com", "öffne die Datei bericht.docx"):
        assert one(m, task) is None, task


@pytest.mark.parametrize("text", ["Wie spät ist es?", "Rechne 23 mal 47", "scroll down to the comments and like it",
                                  "drücke den Button", "Klick auf Senden", "", "x" * 200])
def test_everything_else_goes_to_the_model(m, text):
    assert one(m, text) is None


def test_no_app_list_means_no_instant_launch():
    assert ri.Matcher(apps=[]).match("öffne den Rechner", "", None) is None


def test_format_elements_lists_useful_elements_only():
    tree = {"window": {"title": "Rechner"}, "nodes": [
        {"id": "e5", "role": "Button", "name": "Sieben", "enabled": True},
        {"id": "e6", "role": "Pane", "name": "", "enabled": True},
        {"id": "e7", "role": "Edit", "name": "Suche", "value": "abc", "enabled": True, "focused": True},
        {"id": "e8", "role": "Button", "name": "Gleich", "enabled": False},
    ]}
    text = ra.format_elements(tree, "Rechner")
    assert text.splitlines() == ['Elements of "Rechner" (use with reflex_act id=…):', 'e5 Button "Sieben"',
                                 'e7 Edit "Suche" = "abc" (focused)', 'e8 Button "Gleich" (disabled)']


def test_format_elements_puts_content_first_and_hides_the_user_name(monkeypatch):
    monkeypatch.setenv("USERNAME", "maxmuster")
    monkeypatch.setattr(ra.os.path, "expanduser", lambda p: r"C:\Users\maxmuster")
    nodes = [{"id": f"e{i}", "role": "TreeItem", "name": f"Nav {i}", "enabled": True} for i in range(100)]
    nodes += [{"id": "e500", "role": "ListItem", "name": "Unterordner", "enabled": True},
              {"id": "e501", "role": "Edit", "name": "Adresse", "value": r"C:\Users\maxmuster\Fotos", "enabled": True},
              {"id": "e502", "role": "Button", "name": "OneDrive - maxmuster", "enabled": True}]
    text = ra.format_elements({"nodes": nodes}, "Fotos")
    assert 'e500 ListItem "Unterordner"' in text and "e501" in text and "e502" in text
    assert "maxmuster" not in text and '"<user>\\Fotos"' in text and "OneDrive - <user>" in text
    assert "more (reflex_tree)" in text
