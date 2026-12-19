"""Pausing: talking is not working at the PC, a new task takes over once the user is idle, Esc Esc always wins."""
import collections
import sys
import threading
import time

import pytest

import reflex_agent
import reflex_hub
import reflex_safety
import reflex_voice

F9, VK_A = reflex_safety.TALK_KEYS["f9"], 0x41


def _hub():
    h = reflex_hub.Hub.__new__(reflex_hub.Hub)
    h.lock, h.events = threading.RLock(), collections.deque(maxlen=80)
    h.mode, h.last_user_input, h.talk_key, h.confirms = "running", 0.0, 0, {}
    return h


@pytest.mark.skipif(sys.platform != "win32", reason="Windows hooks")
def test_talk_key_does_not_pause_but_other_keys_do():
    h = _hub()
    m = reflex_safety.InputMonitor(h)
    assert h.set_talk_key(F9)["ok"]
    m.simulate_key_event(F9)
    assert h.mode == "running"
    m.simulate_key_event(VK_A)
    assert h.mode == "paused_by_user"


def test_escape_can_never_be_the_talk_key():
    h = _hub()
    assert not h.set_talk_key(reflex_safety.VK_ESCAPE)["ok"] and h.talk_key == 0
    assert not h.set_talk_key(VK_A)["ok"]


def test_esc_esc_while_waiting_to_resume_stays_stopped():
    h = _hub()
    h.note_user_input()
    out = {}
    t = threading.Thread(target=lambda: out.update(h.control("resume", wait_ms=5000)))
    t.start()
    time.sleep(0.3)
    h.kill_switch()
    t.join(5)
    assert h.mode == "stopped" and out["ok"] is False
    assert h.control("resume", source="user")["ok"] and h.mode == "running"


def _agent(monkeypatch, mode):
    monkeypatch.setattr(reflex_agent.reflex_client, "ensure_hub", lambda *a, **k: 0)
    monkeypatch.setattr(reflex_agent, "_hub_mode", lambda: mode["v"])
    monkeypatch.setattr(reflex_agent, "LLM", lambda model: None)
    return reflex_agent.Agent("x", instant=False, elements=False)


def test_new_task_resumes_before_the_first_action(monkeypatch):
    mode, order = {"v": "paused_by_user"}, []
    a = _agent(monkeypatch, mode)

    def control(action, **kw):
        assert action == "resume" and kw.get("source", "agent") == "agent"  # the hub's idle rule applies
        time.sleep(0.2)
        mode["v"] = "running"
        order.append("resumed")
    monkeypatch.setattr(reflex_agent.reflex_client, "control", control)
    monkeypatch.setattr(reflex_agent.reflex_mcp, "call_tool", lambda n, args: order.append(n) or {
        "content": [{"type": "text", "text": "{\"ok\": true}"}]})
    say = lambda t, calls: {"assistant": {"role": "assistant", "content": t}, "text": t, "tool_calls": calls}
    script = [say("", [{"id": "1", "name": "reflex_act", "arguments": {"action": "launch", "app": "Rechner"}}]),
              say("Fertig.", []), say("Fertig.", [])]

    class FakeLLM:
        name = "fake"

        def chat(self, msgs, tools):
            return script.pop(0)
    a.llm = FakeLLM()
    assert a.run("öffne den rechner")["ok"]
    assert order[:2] == ["resumed", "reflex_act"]


@pytest.mark.parametrize("mode", ["running", "stopped"])
def test_take_over_only_after_a_pause(monkeypatch, mode):
    a = _agent(monkeypatch, {"v": mode})
    monkeypatch.setattr(reflex_agent.reflex_client, "control", lambda *x, **k: pytest.fail("must not resume"))
    a._take_over()
    a._wait_take_over()


def test_answers_are_spoken_without_markdown():
    f = reflex_voice.spoken
    assert f("Von **Shop** ([www.example.com](https://www.example.com)) ist da.") == "Von Shop (www.example.com) ist da."
    assert f("Offen: https://www.example.com/a?b=1 jetzt") == "Offen: example.com jetzt"
    assert f("- `Rechner` geöffnet") == "Rechner geöffnet"
    assert f("3 * 4 = 12") == "3 * 4 = 12"
