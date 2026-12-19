"""Strokes: soft, even, round where meant, sharp where meant; buttons and keys are always released; no click on a guess."""
import math
import sys
import time
import types

import pytest

if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

import reflex_hub
import reflex_motor as rm

CIRCLE = [(400 + 200 * math.cos(k * math.pi / 6), 400 + 200 * math.sin(k * math.pi / 6)) for k in range(13)]


def speeds(pts, way):
    return [math.dist(a, b) * 120 for a, b in zip([pts[0]] + way, way)]


def test_starts_and_ends_softly_and_arrives_exactly():
    pts = [(100, 100), (700, 100)]
    way = rm.stroke(pts, 1200, 120)
    v = speeds(pts, way)
    assert way[-1] == (700, 100) and v[0] < 400 and v[-1] < 400 and 1100 < max(v) < 1260 and all(y == 100 for _, y in way)


def test_dense_points_do_not_slow_it_down():
    dense = [(400 + 200 * math.cos(k * math.pi / 199), 400 + 200 * math.sin(k * math.pi / 199)) for k in range(200)]
    assert len(rm.stroke(dense, 1200, 120)) < 80


def test_gentle_bends_become_round_and_corners_stay():
    assert max(abs(math.dist(q, (400, 400)) - 200) for q in rm.stroke(CIRCLE, 1200, 120)) < 1
    square = [(100, 100), (500, 100), (500, 400), (100, 400), (100, 100)]
    way = rm.stroke(square, 1200, 120)
    on_edge = lambda q: min(abs(q[0] - 100), abs(q[0] - 500), abs(q[1] - 100), abs(q[1] - 400)) < 1e-6
    assert all(on_edge(q) for q in way) and min(math.dist(q, (500, 100)) for q in way) < 2


def test_a_wave_from_few_points_has_no_kinks():
    wave = [(x, 900 + 120 * math.sin(x / 60)) for x in range(0, 560, 40)]
    way = [wave[0]] + rm.stroke(wave, 1200, 120)
    assert max(rm._turn(a, b, c) for a, b, c in zip(way, way[1:], way[2:])) < 25
    roof = [(0, 0), (100, 0), (200, 0), (250, 87), (300, 174)]  # a single turn of 60 degrees between straight lines
    assert min(math.dist(q, (200, 0)) for q in rm.stroke(roof, 1200, 120)) < 2 and all(
        abs(y) < 1e-6 or x > 199.9 for x, y in rm.stroke(roof, 1200, 120))


def test_smooth_can_be_forced_or_switched_off():
    bend = [(0, 0), (200, 0), (390, 60)]  # 17 degrees
    off = lambda way: max(min(abs(y), abs((y * 190 - (x - 200) * 60) / 199)) for x, y in way)
    assert off(rm.stroke(bend, 600, 120, smooth=False)) < 1e-6 < 0.5 < off(rm.stroke(bend, 600, 120))
    zigzag = [(0, 0), (200, 200), (400, 0)]
    assert max(y for _, y in rm.stroke(zigzag, 600, 120, smooth=True)) <= 201  # through the point, not past it


@pytest.mark.parametrize("pts", [[(5, 5)], [(5, 5), (5, 5)], []])
def test_no_way_to_go(pts):
    assert rm.stroke(pts, 1200, 120) == []


class Fake(rm.Motor):
    def __init__(self):
        super().__init__(hz=2000)
        self.log, self.stop_at = [], None

    def _send(self, x, y, flags=0):
        self._last = (x, y)
        if flags:
            self.log.append(flags)

    def _key(self, name, up):
        self.log.append(("up " if up else "down ") + name)

    def _check(self):
        if self.stop_at and self._down:
            self.release()
            raise rm.Takeover("user")


def test_keys_and_button_are_held_and_released(monkeypatch):
    m = Fake()
    m.path([(0, 0), (50, 0)], button="middle", keys="shift+ctrl")
    assert m.log == ["down shift", "down ctrl", rm.MDOWN, rm.MUP, "up ctrl", "up shift"]
    m.log, m.stop_at = [], True
    with pytest.raises(rm.Takeover):
        m.path([(0, 0), (50, 0)], keys="alt")
    assert m.log == ["down alt", rm.LDOWN, rm.LUP, "up alt"]


def test_only_modifiers_can_be_held():
    assert rm.hold_keys("Strg + shift") == ["ctrl", "shift"] and rm.hold_keys(None) == []
    with pytest.raises(ValueError):
        rm.hold_keys("win")


def test_a_motion_starts_where_the_mouse_is_now(monkeypatch):
    monkeypatch.setattr(rm, "cursor", lambda: (300.0, 300.0))
    m = rm.Motor(hz=2000)
    sent = []
    m._send = lambda x, y, flags=0: (sent.append((x, y)), setattr(m, "_last", (x, y)))
    m._check, m._last = lambda: None, (10.0, 10.0)
    m.move_to(310, 300, duration=0.01)
    assert all(299 <= x <= 311 and y == 300 for x, y in sent)


# ---------------------------------------------------------------- no click on a guess
def _hub(press, again):
    h = reflex_hub.Hub.__new__(reflex_hub.Hub)
    h._last_press = press
    h.vision = types.SimpleNamespace(find=lambda *a, **k: again)
    return h


def _guess(w=40, h=20):
    return {"ok": True, "source": "vlm+det", "conf": 0.75, "bbox": [0, 0, w, h], "window": {"hwnd": 7, "rect": [0, 0, 1000, 1000]}}


def test_a_menu_that_did_not_open_is_not_guessed(monkeypatch):
    monkeypatch.setattr(reflex_hub.time, "sleep", lambda s: None)
    gone, late = {"ok": False}, {"ok": True, "source": "ocr", "conf": 1.0}
    nothing = (time.time(), 7, False)
    assert _hub(nothing, gone)._doubt("click", "Mesh", _guess(), {})[1]
    assert _hub(nothing, late)._doubt("click", "Mesh", _guess(), {}) == (late, None)  # it only opened late
    assert _hub((time.time(), 7, True), gone)._doubt("click", "Lupe", _guess(), {})[1] is None
    assert _hub((time.time(), 8, False), gone)._doubt("click", "Lupe", _guess(), {})[1] is None  # another window


def test_no_click_into_the_middle_of_a_large_area():
    assert _hub(None, None)._doubt("click", "Mesh", _guess(700, 400), {})[1]
    assert _hub(None, None)._doubt("path", "Zeichenfläche", _guess(700, 400), {})[1] is None
    assert _hub(None, None)._doubt("click", "Mesh", dict(_guess(700, 400), source="ocr"), {})[1] is None
