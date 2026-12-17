"""Tree cache: ids stay unique across parallel dumps, and find() only uses a tree of the window it looks at."""
import collections
import sys
import threading
import time
import types

import pytest

import reflex_hub


def _hub():
    h = reflex_hub.Hub.__new__(reflex_hub.Hub)  # no watcher, no server: only the tree bookkeeping
    h.lock = threading.RLock()
    h.events = collections.deque(maxlen=80)
    h.tree_records, h.tree_ts, h._tree_seq = {}, 0.0, 1
    h.tree_by_hwnd, h.tree_all = collections.OrderedDict(), collections.OrderedDict()
    h.password_rects = []
    return h


def _fake_tree(monkeypatch, hwnd_for, delay=0.0):
    gate = threading.Barrier(2) if delay else None

    def dump(window="foreground", max_depth=6, max_nodes=200, id_start=1):
        if gate:
            gate.wait(2)  # both dumps run at the same time
        time.sleep(delay)
        hwnd = hwnd_for(window)
        recs = {f"e{id_start + i}": {"ctrl": None, "node": {"id": f"e{id_start + i}", "name": n, "role": "Button",
                                                             "bbox": [10 + 40 * i, 10, 30, 20]}}
                for i, n in enumerate(["Pinsel", "Radierer"])}
        return {"ok": True, "window": {"hwnd": hwnd, "title": str(window)}, "count": 2, "nodes": []}, recs
    monkeypatch.setitem(sys.modules, "reflex_tree", types.SimpleNamespace(dump=dump))


def test_parallel_dumps_get_distinct_ids(monkeypatch):
    h = _hub()
    _fake_tree(monkeypatch, lambda w: 111 if w == "A" else 222, delay=0.05)
    out = {}
    ts = [threading.Thread(target=lambda w=w: out.__setitem__(w, h.tree_dump(w))) for w in ("A", "B")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    ids_a = set(h.tree_by_hwnd[111][1])
    ids_b = set(h.tree_by_hwnd[222][1])
    assert ids_a and ids_b and not (ids_a & ids_b)
    assert len(h.tree_all) == 4  # nothing overwritten


def test_find_ignores_tree_of_another_window(monkeypatch):
    pytest.importorskip("PIL")
    import reflex_hub_vision as hv
    h = _hub()
    _fake_tree(monkeypatch, lambda w: 111 if w == "A" else 222)
    h.tree_dump("A")  # Paint's tree ...
    v = hv.HubVision(h)
    assert v._uia_nodes((0, 0), (500, 500), 222) is None  # ... is not used for another window at the same place
    nodes = v._uia_nodes((0, 0), (500, 500), 111)
    assert [n["name"] for n in nodes] == ["Pinsel", "Radierer"]
    h.tree_dump("B")
    assert v._uia_nodes((0, 0), (500, 500), 111)  # switching windows keeps A's fresh tree usable
