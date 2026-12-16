"""The built-in agent may type only into windows the user named or the agent opened itself."""
import pytest

import reflex_agent as ra


class FakeAgent(ra.Agent):
    def __init__(self, task="", history=None):  # no LLM, no hub
        self.history = history or []
        self._opened, self._before_launch, self._touched = set(), set(), []
        self._after_win_key, self._launch_hwnd = False, None
        self._task = task


@pytest.fixture
def screen(monkeypatch):
    state = {"title": "", "hwnd": 0, "all": set()}
    monkeypatch.setattr(ra.reflex_act, "foreground_title", lambda: state["title"])
    monkeypatch.setattr(ra, "_fg_root_hwnd", lambda: state["hwnd"])
    monkeypatch.setattr(ra, "_top_level_hwnds", lambda: set(state["all"]))
    return state


def typed(agent, text="x"):
    return agent._typing_guard("reflex_act", {"action": "type", "text": text}) is None


def done(agent, args, ok=True):
    agent._remember("reflex_act", args, {"content": [{"type": "text", "text": "{}"}], "isError": not ok})


def test_app_named_in_task_unlocks_its_window(screen):
    screen.update(title="Neuer Tab — Mozilla Firefox", hwnd=11)
    assert typed(FakeAgent("öffne Spotify im Firefox"))


def test_unrelated_document_stays_blocked(screen):
    screen.update(title="Notizen.txt - Editor", hwnd=12)
    assert not typed(FakeAgent("öffne Spotify im Firefox"))


def test_follow_up_turn_keeps_the_app_from_earlier_turns(screen):
    screen.update(title="Mozilla Firefox", hwnd=13)
    a = FakeAgent("Spotify.com", history=[{"role": "user", "content": "öffne Spotify im Firefox"},
                                          {"role": "assistant", "content": "ok"}])
    assert typed(a, "spotify.com\n")


def test_launch_via_windows_key_allows_start_menu_then_new_window(screen):
    a = FakeAgent("berechne 2 mal 3")
    screen.update(all={11, 12, 50}, title="Suche", hwnd=50)
    done(a, {"action": "hotkey", "keys": "win"})
    assert typed(a, "Rechner")
    done(a, {"action": "type", "text": "Rechner"})
    assert a._typing_guard("reflex_act", {"action": "hotkey", "keys": "enter"}) is None
    done(a, {"action": "hotkey", "keys": "enter"})
    screen.update(title="Rechner", hwnd=60)
    assert typed(a, "2*3=")
    screen.update(title="Notizen.txt - Editor", hwnd=12)  # an old window comes to the front
    assert not typed(a)


def test_old_window_popping_up_during_launch_is_blocked(screen):
    a = FakeAgent("öffne den Rechner")
    screen.update(all={12, 50}, title="Suche", hwnd=50)
    done(a, {"action": "hotkey", "keys": "win"})
    assert typed(a, "Rechner")
    screen.update(title="Notizen.txt - Editor", hwnd=12)
    assert not typed(a)


def test_launch_action_registers_the_opened_window(screen):
    a = FakeAgent("male etwas")
    a._remember("reflex_act", {"action": "launch", "app": "Paint"},
                {"content": [{"type": "text", "text": '{"ok": true, "hwnd": 77, "title": "Unbenannt - Paint"}'}],
                 "isError": False})
    screen.update(title="Unbenannt - Paint", hwnd=77)
    assert typed(a)


def test_click_in_a_plan_before_keys_is_not_typing():
    a = FakeAgent()
    assert not a._types("reflex_do", {"steps": [{"click": "Adressleiste"}, {"type": "x"}]})
    assert a._types("reflex_do", {"steps": [{"type": "x"}]})
    assert not a._types("reflex_act", {"action": "hotkey", "keys": "win"})
