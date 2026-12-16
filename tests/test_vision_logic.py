"""Pure vision helpers and the eco/performance find order, with fake engines."""
import reflex_vision as rv


def ocr_of(*words):
    return {"lines": [{"words": [{"text": t, "bbox": [i * 100, 10, 80, 20]} for i, t in enumerate(words)]}]}


def test_ocr_match_finds_multi_word_labels():
    bbox, s = rv.ocr_match(ocr_of("Datei", "Nicht", "speichern"), "Nicht speichern")
    assert bbox == [100, 10, 180, 20] and s > 0.95


def test_ocr_match_rejects_near_misses():
    bbox, _ = rv.ocr_match(ocr_of("Speichern"), "Senden")
    assert bbox is None


def test_snap_prefers_the_smallest_box_containing_the_point():
    big, small = [0, 0, 100, 100, 0.9], [40, 40, 20, 20, 0.9]
    assert rv.snap((50, 50), [big, small]) == (small, True)
    assert rv.snap((130, 50), [big], max_dist=40) == (big, False)
    assert rv.snap((300, 300), [big]) == (None, False)


class FakeVlm:
    def __init__(self):
        self.calls = 0

    def point(self, img, query, zoom=0.0, first=None):
        self.calls += 1
        return [5.0, 5.0]


def _engines(monkeypatch, ocr_words):
    vlm = FakeVlm()
    fake = {"vlm": vlm, "ocr": lambda img: ocr_of(*ocr_words), "det": None}
    monkeypatch.setattr(rv, "engine", lambda n: fake.get(n))
    return vlm


def test_eco_does_not_run_the_vlm_when_ocr_finds_the_target(monkeypatch):
    vlm = _engines(monkeypatch, ["Speichern"])
    r = rv.find(None, "Speichern", use="ocr,vlm", profile="eco")
    assert r["source"] == "ocr" and vlm.calls == 0


def test_performance_starts_the_vlm_in_parallel(monkeypatch):
    vlm = _engines(monkeypatch, ["Speichern"])
    r = rv.find(None, "Speichern", use="ocr,vlm", profile="performance")
    rv._POOL.submit(lambda: None).result()  # let the pool run
    assert r["source"] == "ocr" and vlm.calls >= 1


def test_eco_falls_back_to_the_vlm(monkeypatch):
    vlm = _engines(monkeypatch, ["Etwas", "anderes"])
    r = rv.find(None, "Papierkorb-Symbol", use="ocr,vlm", profile="eco", mode="fast")
    assert r["ok"] and r["source"] == "vlm" and vlm.calls == 1
