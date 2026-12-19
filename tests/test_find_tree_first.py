"""find(): a hit in a fresh UI tree needs no picture; everything else still falls back to the picture."""
import collections
import sys
import threading
import time
import types

import pytest

pytest.importorskip("PIL")
if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

from PIL import Image

import reflex_hub_vision as hv
import reflex_tree
import reflex_vision

BOX = (100, 100, 600, 500)


@pytest.fixture
def v(monkeypatch):
    rec = {"ctrl": object(), "node": {"id": "e7", "name": "Speichern", "role": "Button", "bbox": [150, 150, 80, 20]}}
    hub = types.SimpleNamespace(lock=threading.RLock(), password_rects=[], event=lambda *a: None,
                                tree_by_hwnd=collections.OrderedDict({42: (time.time(), {"e7": rec})}))
    v = hv.HubVision(hub)
    v.grabs, v.model = 0, []
    monkeypatch.setattr(v, "_locate", lambda window, region: (BOX, "App", 42, None))
    monkeypatch.setattr(v, "_hidden_behind", lambda hwnd, box: False)

    def grab(window, region, where=None):
        v.grabs += 1
        return Image.new("RGB", (500, 400)), BOX[:2], {"window": {"hwnd": 42}, "grab_ms": 1.0}
    monkeypatch.setattr(v, "grab", grab)

    def model_find(img, query, use="", mode="", **kw):
        v.model.append(use)
        return {"ok": True, "bbox": [10, 10, 20, 20], "point": [20, 20], "conf": 1.0, "source": "ocr", "detail": {}}
    monkeypatch.setattr(reflex_vision, "find", model_find)
    monkeypatch.setattr(reflex_tree, "check_current", lambda rec: (None, rec["node"]["bbox"]))
    return v


def test_tree_hit_takes_no_picture(v):
    r = v.find("speichern")
    assert r["ok"] and r["source"] == "uia" and r["detail"]["id"] == "e7"
    assert r["bbox"] == [150, 150, 80, 20] and r["point"] == [190, 160]
    assert v.grabs == 0 and v.model == []


def test_tree_hit_does_not_wait_for_a_running_model_query(v):
    with v._lock:
        out = {}
        t = threading.Thread(target=lambda: out.update(v.find("Speichern")), daemon=True)
        t.start()
        t.join(2)
        assert out.get("source") == "uia"


def test_moved_element_is_reported_where_it_is_now(v, monkeypatch):
    monkeypatch.setattr(reflex_tree, "check_current", lambda rec: (None, [300, 300, 80, 20]))
    assert v.find("Speichern")["point"] == [340, 310]


@pytest.mark.parametrize("now", [("the element is gone", None), (None, [150, 900, 80, 20])])
def test_gone_or_scrolled_out_falls_back_to_the_picture(v, monkeypatch, now):
    monkeypatch.setattr(reflex_tree, "check_current", lambda rec: now)
    r = v.find("Speichern")
    assert r["source"] == "ocr" and r["point"] == [120, 120]
    assert v.grabs == 1 and v.model == ["ocr,vlm"]


def test_miss_and_old_tree_use_the_picture(v):
    assert v.find("Drucken")["source"] == "ocr"
    v.hub.tree_by_hwnd[42] = (time.time() - 60, v.hub.tree_by_hwnd[42][1])
    assert v.find("Speichern")["source"] == "ocr"


def test_only_tree_never_takes_a_picture(v):
    assert v.find("Drucken", use="uia")["ok"] is False
    assert v.grabs == 0 and v.model == []


def test_hidden_window_must_render_itself_first(v, monkeypatch):
    monkeypatch.setattr(v, "_hidden_behind", lambda hwnd, box: True)
    assert v.find("Speichern")["source"] == "uia" and v.grabs == 1
    monkeypatch.setattr(v, "grab", lambda *a, **k: (None, None, {"ok": False, "blocked": "window_covered"}))
    assert v.find("Speichern")["blocked"] == "window_covered"
    assert v.find("Speichern", use="uia")["source"] == "uia"  # background mode acts without the mouse
