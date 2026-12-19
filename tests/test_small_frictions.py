"""Status without model loading, window titles with invisible characters, program names, default click."""
import pytest

import reflex_mcp
import reflex_tree as t
import reflex_vision as rv


def test_status_loads_nothing(monkeypatch):
    monkeypatch.setattr(rv, "_ENGINES", {"vlm": RuntimeError("no ollama")})
    monkeypatch.setattr(rv, "engine", lambda n: pytest.fail("status must not load " + n))
    s = rv.status()
    assert s["ocr"].startswith("not loaded") and "no ollama" in s["vlm"] and rv._ENGINES.keys() == {"vlm"}


def test_titles_ignore_invisible_characters_and_dash_kinds():
    n = t.norm_title
    assert t.title_rank(n("Microsoft Edge"), "Seite - Microsoft\u200b Edge") == 1
    assert t.title_rank(n("Mozilla Firefox"), "Seite \u2014 Mozilla Firefox") == 1
    assert t.title_rank(n("paint"), "Paint") == 0 and t.title_rank(n("paint"), "Paint tips - Editor") == 2
    assert t.title_rank(n("paint"), "Rechner") is None and t.title_rank("", "Rechner") is None


def test_program_name_is_exact():
    assert t.is_program("edge", "msedge.exe") and t.is_program("firefox", "Firefox.exe") and t.is_program("msedge.exe", "msedge.exe")
    assert not t.is_program("fire", "firefox.exe") and not t.is_program("ed", "msed.exe") and not t.is_program("edge", "")


def test_click_is_the_default_only_when_unambiguous():
    w = reflex_mcp._with_action
    assert w({"target": "Suche", "window": "Edge"})["action"] == "click" and w({"id": "e4"})["action"] == "click"
    for body in ({"target": "Suche", "text": "hallo"}, {"x": 1, "y": 2}, {"target": "a", "points": [[0, 0]]}, {}):
        assert "action" not in w(body)
    assert w({"target": "a", "action": "right_click"})["action"] == "right_click"
    assert reflex_mcp._step_to_act({"target": "Weiter"}, "Edge", None)["action"] == "click"


def test_agent_accepts_its_own_window_with_invisible_characters():
    import reflex_agent
    a = reflex_agent.Agent.__new__(reflex_agent.Agent)
    a._opened, a._touched, a._task, a.history = set(), [], "schreibe in Microsoft Edge", []
    assert a._window_allowed("Microsoft\u200b Edge", 0)
    assert not a._window_allowed("Tagebuch - Editor", 0)
