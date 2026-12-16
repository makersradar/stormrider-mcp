"""An element id is re-checked right before acting: a changed or vanished element is refused."""
import reflex_tree


class Rect:
    def __init__(self, x, y, w, h):
        self.left, self.top, self.right, self.bottom = x, y, x + w, y + h


class Ctrl:
    def __init__(self, name="Senden", role="ButtonControl", rect=(10, 10, 80, 30), exists=True, offscreen=False):
        self.Name, self.ControlTypeName, self.BoundingRectangle = name, role, Rect(*rect)
        self._exists, self.IsOffscreen = exists, offscreen

    def Exists(self, *_a):
        return self._exists


def rec(ctrl):
    return {"ctrl": ctrl, "node": {"id": "e3", "role": "Button", "name": "Senden", "bbox": [10, 10, 80, 30]}}


def test_same_element_passes_and_reports_where_it_is_now():
    assert reflex_tree.check_current(rec(Ctrl(rect=(10, 60, 80, 30)))) == (None, [10, 60, 80, 30])


def test_renamed_gone_or_hidden_element_is_refused():
    assert "changed" in reflex_tree.check_current(rec(Ctrl(name="Löschen")))[0]
    assert "changed" in reflex_tree.check_current(rec(Ctrl(role="EditControl")))[0]
    assert "gone" in reflex_tree.check_current(rec(Ctrl(exists=False)))[0]
    assert "visible" in reflex_tree.check_current(rec(Ctrl(offscreen=True)))[0]
