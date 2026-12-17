"""Voice: commands while the agent works reach the running task; 'stop' cancels it."""
import reflex_agent
import reflex_voice


def test_cancel_words():
    for t in ["Stopp.", "stop", "Abbrechen!", "brich ab", "Halt", "vergiss es", "cancel"]:
        assert reflex_voice.is_cancel(t), t
    for t in ["Stopp die Musik bei Spotify", "Benutz bitte Firefox", "halte das Fenster offen", ""]:
        assert not reflex_voice.is_cancel(t), t


class FakeLLM:
    name = "fake"

    def __init__(self, agent, script):
        self.agent, self.script, self.seen = agent, list(script), []

    def chat(self, msgs, tools):
        self.seen.append([m.get("content") for m in msgs if m.get("role") == "user"])
        step = self.script.pop(0)
        if callable(step):
            step = step()
        return step


def _agent(monkeypatch):
    monkeypatch.setattr(reflex_agent.reflex_client, "ensure_hub", lambda *a, **k: 0)
    monkeypatch.setattr(reflex_agent, "_hub_mode", lambda: "active")
    monkeypatch.setattr(reflex_agent, "LLM", lambda model: None)
    a = reflex_agent.Agent("x", instant=False, elements=False)
    return a


def test_input_while_working_reaches_the_next_step(monkeypatch):
    a = _agent(monkeypatch)
    monkeypatch.setattr(reflex_agent.reflex_mcp, "call_tool",
                        lambda name, args: {"content": [{"type": "text", "text": "{\"ok\": true}"}]})

    def tool_call():
        a.add_input("benutz Firefox, nicht Edge")  # said while the first tool runs
        return {"assistant": {"role": "assistant", "content": ""}, "text": "",
                "tool_calls": [{"id": "1", "name": "reflex_state", "arguments": {}}]}
    a.llm = FakeLLM(a, [tool_call, {"assistant": {"role": "assistant", "content": "ok"}, "text": "Erledigt in Firefox.",
                                    "tool_calls": []}])
    res = a.run("öffne outlook im browser")
    assert res["ok"] and res["text"] == "Erledigt in Firefox."
    assert any("benutz Firefox, nicht Edge" in (c or "") for c in a.llm.seen[1])
    assert "firefox" in a._task.lower()  # named windows count as named by the user
    assert "Firefox" in a.history[-2]["content"]


def test_input_during_final_answer_continues(monkeypatch):
    a = _agent(monkeypatch)

    def answer():
        a.add_input("und danach Spotify öffnen")
        return {"assistant": {"role": "assistant", "content": "x"}, "text": "Erste Aufgabe erledigt.", "tool_calls": []}
    a.llm = FakeLLM(a, [answer, {"assistant": {"role": "assistant", "content": "y"}, "text": "Beides erledigt.",
                                 "tool_calls": []}])
    res = a.run("öffne den rechner")
    assert res["text"] == "Beides erledigt." and a.take_inputs() == []


def test_cancel_stops_before_next_step(monkeypatch):
    a = _agent(monkeypatch)
    monkeypatch.setattr(reflex_agent.reflex_mcp, "call_tool",
                        lambda name, args: {"content": [{"type": "text", "text": "{\"ok\": true}"}]})

    def tool_call():
        a.cancel()
        return {"assistant": {"role": "assistant", "content": ""}, "text": "",
                "tool_calls": [{"id": "1", "name": "reflex_state", "arguments": {}},
                               {"id": "2", "name": "reflex_state", "arguments": {}}]}
    a.llm = FakeLLM(a, [tool_call])
    res = a.run("öffne bitte outlook")
    assert not res["ok"] and res["text"] == "Abgebrochen."
    # the next command runs normally
    a.llm = FakeLLM(a, [{"assistant": {"role": "assistant", "content": "z"}, "text": "Fertig.", "tool_calls": []}])
    assert a.run("öffne den rechner")["ok"]


class SlowAgent:
    """Stands in for the agent: each run waits until released, like a task with several steps."""
    def __init__(self):
        import threading
        self.runs, self.inputs, self.cancelled = [], [], False
        self.release = threading.Event()

    def run(self, text):
        self.runs.append(text)
        self.release.wait(5)
        self.release.clear()
        return {"ok": True, "text": f"done: {text}", "steps": 1, "seconds": 0}

    def add_input(self, t): self.inputs.append(t)
    def take_inputs(self):
        out, self.inputs = self.inputs, []
        return out
    def cancel(self): self.cancelled = True


def test_runner_keeps_listening_while_busy():
    ag, results = SlowAgent(), []
    r = reflex_voice.TaskRunner(ag, results.append)
    assert r.accept("stopp") == "ignored"          # nothing running
    assert r.accept("öffne outlook") == "started"
    assert r.accept("benutz Firefox") == "added"   # goes to the running task
    ag.release.set()                               # first run ends; "benutz Firefox" was not read by it ...
    import time
    t0 = time.time()
    while len(ag.runs) < 2 and time.time() - t0 < 5:
        time.sleep(0.01)
    assert ag.runs == ["öffne outlook", "benutz Firefox"]  # ... so it becomes the next task, nothing is lost
    ag.release.set()
    assert r.wait_idle(5) and [x["text"] for x in results] == ["done: öffne outlook", "done: benutz Firefox"]
    assert r.accept("öffne den rechner") == "started"
    ag.release.set()
    assert r.wait_idle(5)
    r.close()


def test_cancel_drops_what_was_said_before():
    ag = SlowAgent()
    r = reflex_voice.TaskRunner(ag, lambda res: None)
    r.accept("öffne outlook")
    r.accept("benutz Firefox")
    assert r.accept("Stopp!") == "cancel" and ag.cancelled
    ag.release.set()
    assert r.wait_idle(5) and ag.runs == ["öffne outlook"]
    r.close()
