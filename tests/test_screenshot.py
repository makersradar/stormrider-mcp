"""Screenshots are for the user: local file, only on request, and the model gets the path, never the picture."""
import json

from PIL import Image

import reflex_agent as ra
import reflex_screenshot as shot
from test_agent_notes import LLM, answer, call
from test_app_profiles import agent  # noqa: F401


def test_files_stay_local_and_never_overwrite(tmp_path, monkeypatch):
    monkeypatch.setattr(shot.Path, "home", classmethod(lambda c: tmp_path))
    monkeypatch.setattr(shot, "to_clipboard", lambda img: True)
    monkeypatch.setattr(shot.time, "strftime", lambda f: "x")
    a, b = shot.save(Image.new("RGB", (4, 3))), shot.save(Image.new("RGB", (4, 3)))
    assert a["saved_to"] != b["saved_to"] and len(list((tmp_path / "Pictures" / "Stormrider").glob("*.png"))) == 2


def test_only_when_the_user_asks(agent, monkeypatch):  # noqa: F811
    taken = []
    monkeypatch.setattr(ra.reflex_client, "screenshot", lambda w: taken.append(w) or
                        {"ok": True, "saved_to": "C:/Users/someone/Pictures/Stormrider/a.png", "clipboard": True})
    agent.llm = LLM(call("screenshot"), answer("Ok."))
    agent.run("lies die Seite vor")
    assert taken == []
    agent.llm = LLM(call("screenshot", window="screen"), answer("Gemacht."))
    agent.run("mach bitte einen Screenshot")
    got = agent.llm.seen[1][-1]["content"]
    assert taken == ["screen"] and json.loads(got)["ok"] and "someone" not in got


def test_the_model_cannot_choose_where_files_go(agent, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(ra.reflex_mcp, "call_tool", lambda n, a: seen.append(a) or {"content": [{"type": "text", "text": "{}"}]})
    agent.llm = LLM(call("reflex_wait_change", save_path="C:/x.jpg", timeout_ms=5), answer("Ok."))
    agent.run("warte kurz")
    assert seen == [{"timeout_ms": 5}]


def test_an_answer_that_was_already_told_is_marked(agent):  # noqa: F811
    told = "Ich habe den Text in das Eingabefeld geschrieben, aber noch nicht abgeschickt."
    agent.llm = LLM(call("say", text=told), answer(told.replace("Text", "Satz")))
    assert agent.run("schreib etwas")["told"]
    agent.llm = LLM(call("say", text=told), answer("Auf YouTube laeuft jetzt das erste Video."))
    assert "told" not in agent.run("schreib etwas")


def test_windows_that_ignore_display_scaling_are_stretched():
    import reflex_hub_vision as hv
    img = Image.new("RGB", (100, 50))
    img.paste((255, 255, 255), (0, 0, 80, 40))
    assert hv._unscaled(img, 0.8).getpixel((97, 47)) == (255, 255, 255)
    img.putpixel((95, 5), (9, 9, 9))  # something is drawn there: it was not scaled, leave it alone
    assert hv._unscaled(img, 0.8) is img and hv._unscaled(img, 1.0) is img
