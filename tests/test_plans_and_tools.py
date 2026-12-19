"""reflex_do plan flow, multi-stroke paths and the MCP tool schemas."""
import json

import reflex_hub
import reflex_mcp
import reflex_schemas


def test_do_plan_stops_at_the_first_failed_step(monkeypatch):
    seen = []

    def act(body):
        seen.append(body)
        return {"ok": len(seen) < 2, "error": None if len(seen) < 2 else "target not found"}

    monkeypatch.setattr(reflex_mcp.reflex_client, "act", act)
    r = reflex_mcp.do_plan([{"click": "A"}, {"click": "B"}, {"click": "C"}])
    assert r["ok"] is False and r["failed_step"] == 2 and len(seen) == 2


def test_do_plan_rejects_bad_input():
    assert reflex_mcp.do_plan([])["ok"] is False
    assert reflex_mcp.do_plan([{"wait_ms": 1}] * 41)["ok"] is False


def _hub_with_fake_motor():
    hub_cls = next(v for v in vars(reflex_hub).values() if isinstance(v, type) and hasattr(v, "do_act"))
    h = hub_cls.__new__(hub_cls)
    drawn = []

    class Motor:
        def path(self, pts, speed, hold, smooth=None):
            drawn.append(pts)

    h._motor = lambda: Motor()
    h._motor_call = lambda fn, *a, **k: (fn(*a, **k), {"ok": True})[1]
    return h, drawn


def test_path_draws_several_strokes_in_one_call():
    h, drawn = _hub_with_fake_motor()
    r = h._run_act(None, "path", {"strokes": [[[0, 0], [10, 10]], [[5, 0], [5, 10], [6, 12]]]}, None, None)
    assert r["ok"] and r["strokes"] == 2 and len(drawn) == 2 and len(drawn[1]) == 3


def test_path_without_points_is_refused():
    h, _ = _hub_with_fake_motor()
    assert h._run_act(None, "path", {"points": [[1, 2]]}, None, None)["ok"] is False


def test_tool_schemas_are_valid_and_unique():
    names = [s["name"] for s in reflex_schemas.SCHEMAS]
    assert len(names) == len(set(names)) and "reflex_do" in names and "reflex_act" in names
    for s in reflex_schemas.SCHEMAS:
        json.dumps(s)
        schema = s.get("inputSchema") or s.get("input_schema") or s.get("parameters")
        assert schema and schema.get("type") == "object", s["name"]
        for req in schema.get("required", []):
            assert req in schema.get("properties", {}), (s["name"], req)


def test_act_schema_lists_launch():
    act = next(s for s in reflex_schemas.SCHEMAS if s["name"] == "reflex_act")
    schema = act.get("inputSchema") or act.get("input_schema") or act.get("parameters")
    assert "launch" in schema["properties"]["action"]["enum"]


def test_plan_click_step_with_element_id_acts_by_id():
    import reflex_mcp
    assert reflex_mcp._step_to_act({"click": "e12"}, "foreground", None) == {"action": "click", "id": "e12"}
    assert reflex_mcp._step_to_act({"click": "#e3"}, "foreground", None)["id"] == "e3"
    assert reflex_mcp._step_to_act({"click": "Senden"}, "foreground", None)["target"] == "Senden"
    assert reflex_mcp._step_to_act({"click": "e12"}, "foreground", None, True)["background"] is True
