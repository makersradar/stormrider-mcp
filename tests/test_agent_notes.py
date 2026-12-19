"""Tasks with several parts: no loop over numbers read earlier, a scratchpad, results told on the way."""
import json
import threading

import pytest

import reflex_agent as ra
import reflex_voice


def call(name, **args):
    return {"assistant": {"role": "assistant", "content": ""}, "text": "",
            "tool_calls": [{"id": "1", "name": name, "arguments": args}]}


def answer(text):
    return {"assistant": {"role": "assistant", "content": text}, "text": text, "tool_calls": []}


class LLM:
    name = "fake"

    def __init__(self, *script):
        self.script, self.seen = list(script), []

    def chat(self, msgs, tools):
        self.seen.append(list(msgs))
        return self.script.pop(0)


@pytest.fixture
def agent(monkeypatch):
    page = {"text": "Auftrag 48213", "events": []}

    def tool(name, args):
        if name == "reflex_act":
            page["text"] = "Angebot 245 €"
        return {"content": [{"type": "text", "text": json.dumps({"ok": True, "text": page["text"], "bbox": [777, 1]})}]}
    monkeypatch.setattr(ra.reflex_client, "ensure_hub", lambda *a, **k: 1)
    monkeypatch.setattr(ra.reflex_client, "read", lambda *a, **k: {"lines": [{"text": page["text"]}]})
    monkeypatch.setattr(ra.reflex_mcp, "call_tool", tool)
    monkeypatch.setattr(ra, "_hub_mode", lambda: "active")
    monkeypatch.setattr(ra.Agent, "_typing_guard", lambda *a: None)
    a = ra.Agent("ollama:x", 12, lambda k, d: page["events"].append((k, d)), instant=False, elements=False)
    a.events = page["events"]
    return a


def test_numbers_of_an_earlier_page_do_not_send_it_back(agent):
    agent.llm = LLM(call("reflex_read"), call("reflex_act", action="click", target="Markt"), call("reflex_read"),
                    answer("Auftrag 48213, Angebot 245 Euro."))
    res = agent.run("Lies die Mail, dann suche RAM")
    assert res["ok"] and res["steps"] == 4


def test_invented_numbers_are_still_refused_and_boxes_do_not_count(agent):
    agent.llm = LLM(call("reflex_act", action="click", target="x"), call("reflex_read"), call("say", text="Es sind 777."),
                    answer("Es sind 777."), answer("Es sind 777."), answer("Es sind 777."))
    res = agent.run("Was steht auf der Seite?")
    assert not res["ok"] and "Nicht auf dem Bildschirm" in res["text"]
    assert agent.said == [] and "not told" in agent.llm.seen[3][-1]["content"]


def test_notes_and_told_parts_reach_the_result_and_the_next_task(agent):
    agent.llm = LLM(call("reflex_read"), call("note", text="Auftrag 48213"), call("say", text="Der Auftrag ist 48213."),
                    call("say", text="Der Auftrag ist 48213."), answer("Erledigt."))
    res = agent.run("Lies die Mail")
    assert res["notes"] == ["Auftrag 48213"] and res["said"] == ["Der Auftrag ist 48213."]
    assert [d["text"] for k, d in agent.events if k == "say"] == ["Der Auftrag ist 48213."]
    agent.llm = LLM(answer("48213."))
    assert agent.run("Wie war die Nummer?")["notes"] == []
    earlier = agent.llm.seen[0][-2]
    assert earlier["role"] == "assistant" and "My notes" in earlier["content"] and "48213" in earlier["content"]


def test_unfinished_task_keeps_its_notes(agent):
    agent.max_steps = 2
    agent.llm = LLM(call("reflex_read"), call("note", text="Auftrag 48213"))
    assert not agent.run("Lies alles")["ok"]
    assert "48213" in agent.history[-1]["content"] and "not finished" in agent.history[-1]["content"]


def test_notes_do_not_open_other_windows_for_typing(agent):
    agent.llm = LLM(call("note", text="Tagebuch - Editor"), answer("Gut."))
    agent.run("Lies die Mail")
    assert not agent._window_allowed("Tagebuch - Editor", 0)


def test_speech_keeps_order_does_not_block_and_can_be_dropped():
    said, go = [], threading.Event()

    def speak(t):
        go.wait(5)
        said.append(t)
        if t == "a":
            raise RuntimeError("voice failed")
    s = reflex_voice.Speech(speak)
    for t in "ab":
        s.say(t)
    assert said == []
    go.set()
    s.wait()
    assert said == ["a", "b"]
    go.clear()
    s.say("c")
    while s._queue.qsize():  # c is being said
        pass
    s.say("d")
    s.drop()
    go.set()
    s.wait()
    assert said == ["a", "b", "c"]


def test_numbers_in_element_names_count_but_ids_do_not(agent, monkeypatch):
    monkeypatch.setattr(agent, "elements", True)
    monkeypatch.setattr(agent, "_element_list", lambda: 'Elements of "Markt 999":\ne610 ListItem "Corsair DDR5 5600"')
    agent.llm = LLM(call("reflex_act", action="click", target="x"), call("say", text="Corsair mit 5600."),
                    call("say", text="Es sind 610."), answer("Fertig."), answer("Fertig."))
    agent.run("Was steht da?")
    assert agent.said == ["Corsair mit 5600."]


def test_numbers_from_the_tree_count():
    res = {"content": [{"type": "text", "text": json.dumps(
        {"nodes": [{"id": "e777", "name": "Preis 245 €", "value": "6000", "bbox": [888, 1, 2, 3]}]})}]}
    assert ra.Agent._numbers_read("reflex_tree", res, "") == {"245", "6000"}


def test_one_pixel_region_means_the_whole_window():
    import reflex_hub_vision as hv
    v, seen = hv.HubVision.__new__(hv.HubVision), []
    v._locate = lambda window, region: seen.append(region) or (None, "", 0, {"ok": False})
    v.read("YouTube", [0, 0, 1, 1])
    v.read("YouTube", [10, 20, 300, 200])
    assert seen == [None, [10, 20, 300, 200]]
