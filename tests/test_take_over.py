"""Pausing: talking is not working at the PC, a new task takes over once the user is idle, Esc Esc always wins."""
import collections
import ctypes
import subprocess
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
    h.talk_pid, h.talk_signal = 0, None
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


class _Signal:
    held = False

    def set(self, held):
        self.held = held


def _talking_hub(vk, monkeypatch, modifiers=()):
    h = _hub()
    h.talk_key, h.talk_signal, h.talk_pid = vk, _Signal(), 1

    class U32:
        GetAsyncKeyState = staticmethod(lambda m: 0x8000 if m in modifiers else 0)
        CallNextHookEx = staticmethod(lambda *a: 0)
    monkeypatch.setattr(reflex_safety, "_user32", U32)
    return h, reflex_safety.InputMonitor(h)


def _key(m, vk, down=True, flags=0):
    i = reflex_safety.KBDLLHOOKSTRUCT(vkCode=vk, flags=flags)
    return m._on_kbd(0, 0x0100 if down else 0x0101, ctypes.addressof(i))


def _mouse(m, message, data=0):
    i = reflex_safety.MSLLHOOKSTRUCT(mouseData=data)
    return m._on_mouse(0, message, ctypes.addressof(i))


win = pytest.mark.skipif(sys.platform != "win32", reason="Windows hooks")


@win
def test_talk_key_is_kept_from_other_programs(monkeypatch):
    h, m = _talking_hub(F9, monkeypatch)
    assert _key(m, F9) == 1 and _key(m, F9) == 1 and h.talk_signal.held  # auto-repeat too
    assert _key(m, F9, down=False) == 1 and not h.talk_signal.held and h.mode == "running"
    assert _key(m, F9, flags=reflex_safety.LLKHF_INJECTED) == 0 and not h.talk_signal.held  # the agent presses F9
    assert _key(m, VK_A) == 0 and h.mode == "paused_by_user"


@win
def test_shortcuts_and_altgr_pass(monkeypatch):
    h, m = _talking_hub(F9, monkeypatch, modifiers=(0x11,))
    assert _key(m, F9) == 0 and _key(m, F9, down=False) == 0 and not h.talk_signal.held
    h, m = _talking_hub(0xA5, monkeypatch)
    assert _key(m, 0xA5) == 0 and h.talk_signal.held and _key(m, 0xA5, down=False) == 0 and not h.talk_signal.held


@win
def test_esc_esc_still_stops_while_talking(monkeypatch):
    h, m = _talking_hub(F9, monkeypatch)
    stopped = []
    h.kill_switch = lambda: stopped.append(1)
    _key(m, F9)
    assert _key(m, 0x1B) == 0 and _key(m, 0x1B) == 0 and stopped == [1]


@win
def test_mouse_button_as_talk_key(monkeypatch):
    h, m = _talking_hub(0x05, monkeypatch)
    assert _mouse(m, 0x020B, 1 << 16) == 1 and h.talk_signal.held
    assert _mouse(m, 0x0200) == 0 and h.mode == "running"  # moving while talking
    assert _mouse(m, 0x020C, 1 << 16) == 1 and not h.talk_signal.held
    assert _mouse(m, 0x020B, 2 << 16) == 0 and h.mode == "paused_by_user"  # the other side button is normal


@win
def test_key_is_normal_again_when_voice_is_gone():
    h = _hub()
    h.talk_pid, h.talk_signal = 0, None
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    assert h.set_talk_key(F9, p.pid) == {"ok": True, "exclusive": True} and h.talk_key == F9
    p.kill()
    for _ in range(100):
        if not h.talk_key:
            break
        time.sleep(0.05)
    assert h.talk_key == 0


@win
def test_numpad_zero_works_with_and_without_num_lock(monkeypatch):
    h, m = _talking_hub(reflex_safety.TALK_KEYS["num0"], monkeypatch)

    def press(vk, scan, flags, down):
        i = reflex_safety.KBDLLHOOKSTRUCT(vkCode=vk, scanCode=scan, flags=flags)
        return m._on_kbd(0, 0x0100 if down else 0x0101, ctypes.addressof(i))
    for vk in (0x60, 0x2D):  # Num Lock on / off
        assert press(vk, 0x52, 0, True) == 1 and h.talk_signal.held
        assert press(vk, 0x52, 0x80, False) == 1 and not h.talk_signal.held
    assert h.mode == "running"
    assert press(0x2D, 0x52, 1, True) == 0 and not h.talk_signal.held  # the real Insert key
    assert press(0x30, 0x0B, 0, True) == 0 and not h.talk_signal.held  # the 0 in the number row


@win
def test_default_key_is_right_ctrl_and_left_ctrl_stays_free(monkeypatch):
    vk = reflex_safety.TALK_KEYS[reflex_safety.DEFAULT_TALK_KEY]
    h, m = _talking_hub(vk, monkeypatch, modifiers=(0x11,))  # Windows may already report Ctrl as held
    assert vk == 0xA3 and _key(m, vk) == 1 and h.talk_signal.held and _key(m, vk, down=False) == 1
    assert _key(m, 0xA2) == 0 and not h.talk_signal.held
