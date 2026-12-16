"""UIA layer of reflex_vision.find: exact name ties go to the element you can operate."""
from PIL import Image

import reflex_vision as rv


def _find(nodes, query="Pinsel"):
    return rv.find(Image.new("RGB", (400, 300)), query, uia_nodes=nodes, use="uia")


def test_tie_prefers_control_over_group_and_label():
    nodes = [
        {"name": "Pinsel", "role": "Group", "bbox": [10, 10, 80, 120]},
        {"name": "Pinsel", "role": "RadioButton", "bbox": [20, 20, 50, 60]},
        {"name": "Pinsel", "role": "Text", "bbox": [25, 110, 40, 20]},
    ]
    r = _find(nodes)
    assert r["ok"] and r["source"] == "uia"
    assert r["detail"]["role"] == "RadioButton"


def test_better_name_still_wins_over_role():
    nodes = [
        {"name": "Pinsel", "role": "Text", "bbox": [25, 110, 40, 20]},
        {"name": "Pinselspitze ändern", "role": "Button", "bbox": [20, 20, 50, 60]},
    ]
    assert _find(nodes)["detail"]["role"] == "Text"
