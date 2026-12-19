"""The status in the taskbar: what is shown, where it sits, and what other agents get to see of it."""
import collections
import threading

import reflex_hub
import reflex_widget as rw


def hub():
    h = reflex_hub.Hub.__new__(reflex_hub.Hub)
    h.lock, h._status, h._task, h._answer, h._acted = threading.RLock(), {}, "", "", 0.0
    h.mode, h.confirms, h.events = "running", {}, collections.deque()
    return h


def test_the_most_important_status_wins(monkeypatch):
    h = hub()
    assert h.status_kind() == "idle"
    h.set_status("agent", "working", task="mail lesen")
    h.set_status("speech", "speaking")
    assert h.status_kind() == "working"
    h.set_status("voice", "listening")  # the user speaks while it works
    assert h.status_kind() == "listening"
    h.set_status("voice", "idle")
    h.set_status("agent", "idle", answer="fertig")
    assert h.status_kind() == "speaking" and (h._task, h._answer) == ("mail lesen", "fertig")
    h.set_status("speech", "nonsense")
    assert h.status_kind() == "idle"
    h._acted = reflex_hub.time.time()  # another MCP client clicked
    assert h.status_kind() == "working"


def test_a_process_that_died_does_not_think_forever():
    h = hub()
    h.set_status("agent", "thinking")
    h._status["agent"]["ts"] -= 200
    assert h.status_kind() == "idle"


def test_stop_and_questions_come_first():
    assert rw.shown_kind({"mode": "stopped", "kind": "working", "pending": [1]}) == "stopped"
    assert rw.shown_kind({"mode": "running", "kind": "working", "pending": [1]}) == "confirm"
    assert rw.shown_kind({"mode": "paused_by_user", "kind": "working"}) == "paused"
    assert rw.shown_kind({"mode": "paused_by_user", "kind": "idle"}) == "idle"  # the user just works, nothing waits
    assert rw.shown_kind({}, True) == rw.shown_kind({"kind": "idle"}, False) == "offline"


def test_strip_sits_left_of_the_clock_and_stays_in_the_taskbar():
    bar = (0, 2100, 3840, 2160)
    assert rw.strip_place(bar, 3619, (165, 42), 0, 10) == (3444, 2109, 0)
    assert rw.strip_place(bar, 3619, (165, 42), 99999, 10)[0] == 0
    assert rw.strip_place(bar, 3619, (165, 42), -50, 10)[2] == 0


def test_every_status_has_words_in_both_languages():
    assert all(k in rw.KINDS for k in reflex_hub.Hub.STATUS_ORDER)
    assert all(v[0] and v[1] for v in list(rw.KINDS.values()) + list(rw.WORDS.values()))
