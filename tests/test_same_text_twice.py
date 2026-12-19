"""The same text several times on the screen: what appeared after the last click (the opened menu) comes first."""
import sys
import types

import pytest

pytest.importorskip("PIL")
if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

import reflex_hub_vision as hv
import reflex_vision as rv

WHERE = ((0, 0, 1000, 1000), "App", 7, None)


def page(*words):
    """words: (text, x, y); words on the same y form a line."""
    lines = {}
    for t, x, y in words:
        lines.setdefault(y, []).append({"text": t, "bbox": [x, y, 9 * len(t), 12]})
    return {"lines": [{"text": " ".join(w["text"] for w in ws), "words": ws, "bbox": ws[0]["bbox"]} for ws in lines.values()]}


def vision():
    v = hv.HubVision(types.SimpleNamespace())
    v.look = lambda ocr, query, region=None, origin=(0, 0): v._choose(WHERE, origin, region, ocr, rv.ocr_matches(ocr, query)[0])
    return v


OUTLINER = [("Cylinder", 20, 40), ("Cylinder", 900, 200), ("Add", 300, 10)]
MENU = [("Mesh", 310, 30), ("Cylinder", 500, 120)]


def test_the_entry_of_the_opened_menu_wins():
    v = vision()
    assert v.look(page(*OUTLINER), "Add") is None  # only there once
    v.note_action((310, 16))
    assert v.look(page(*OUTLINER, *MENU), "Cylinder")[:2] == [500, 120]
    assert v.look(page(*OUTLINER, *MENU), "Cylinder")[:2] == [500, 120]  # looking again changes nothing


def test_labels_of_several_words():
    v, old = vision(), [("Add", 20, 40), ("Modifier", 60, 40)]
    v.look(page(*old), "x")
    v.note_action()
    assert v.look(page(*old, ("Add", 400, 300), ("Modifier", 440, 300)), "Add Modifier")[:2] == [400, 300]


def test_of_several_new_ones_the_nearest_to_the_click():
    v = vision()
    v.look(page(*OUTLINER), "Add")
    v.note_action((310, 16))
    assert v.look(page(*OUTLINER, ("Cylinder", 950, 900), *MENU), "Cylinder")[:2] == [500, 120]


def test_no_reason_to_choose():
    v = vision()
    assert v.look(page(*OUTLINER), "Cylinder") is None  # nothing was done before
    v.note_action()
    moved = [(t, x, y + 50) for t, x, y in OUTLINER]
    assert v.look(page(*moved), "Cylinder") is None  # everything moved: scrolled


def test_find_lists_the_other_places(monkeypatch):
    monkeypatch.setattr(rv, "engine", lambda name: (lambda img: page(*OUTLINER)) if name == "ocr" else None)
    r = rv.find(None, "Cylinder", use="ocr")
    assert r["bbox"][:2] == [20, 40] and r["detail"]["also_at"] == [[936, 206]]
    assert "also_at" not in rv.find(None, "Add", use="ocr")["detail"]
    r = rv.find(None, "Cylinder", use="ocr", choose=lambda ocr, boxes: boxes[1])
    assert r["bbox"][:2] == [900, 200] and r["detail"]["also_at"] == [[56, 46]]
