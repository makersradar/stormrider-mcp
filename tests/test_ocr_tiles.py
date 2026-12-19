"""Pictures with slanted edges (3D views, CAD) make Windows OCR "straighten" the window; they are read in tiles."""
import reflex_vision as rv


class Pic:
    """A picture that knows which part of the screen it shows."""
    def __init__(self, x0, y0, x1, y1):
        self.box, self.width, self.height = (x0, y0, x1, y1), x1 - x0, y1 - y0
        self.size = (self.width, self.height)

    def crop(self, b):
        x, y = self.box[:2]
        return Pic(x + b[0], y + b[1], x + b[2], y + b[3])


def reader(words, edge=None, angle=-15.0):
    """Fake OCR: every picture that contains the slanted edge is 'rotated' and loses its text."""
    def recognize(pic):
        x0, y0, x1, y1 = pic.box
        recognize.sizes.append(pic.size)
        if edge and x0 <= edge[0] < x1 and y0 <= edge[1] < y1:
            return {"text": "", "lines": [], "text_angle": angle}
        seen = [{"text": t, "bbox": [x - x0, y - y0, w, 12]} for t, x, y, w in words
                if x0 <= x and x + w <= x1 and y0 <= y and y + 12 <= y1]
        lines = [{"text": w["text"], "bbox": w["bbox"], "words": [w]} for w in seen]
        return {"text": " ".join(w["text"] for w in seen), "lines": lines, "text_angle": 0.0}
    recognize.sizes = []
    return recognize


def run(words, edge, size=(3840, 2060)):
    pic, rec = Pic(0, 0, *size), reader(words, edge)
    return rv.ocr_tiled(rec, pic, rec(pic))


def test_text_is_found_at_its_place_and_only_once():
    words = [("File", 40, 48, 22), ("Generate", 3386, 577, 60), ("Border", 1260, 300, 50), ("Low", 2000, 1025, 30)]
    r = run(words, edge=(1400, 1900))
    assert sorted((ln["text"], ln["bbox"][0], ln["bbox"][1]) for ln in r["lines"]) == \
        sorted((t, x, y) for t, x, y, _w in words)
    assert rv.ocr_match(r, "Generate")[0] == [3386, 577, 60, 12]


def test_rotated_tile_is_read_again_in_quarters():
    r = run([("Near", 1400, 1950, 40)], edge=(2300, 1200))  # same tile as the edge, another quarter
    assert rv.ocr_match(r, "Near")[0] == [1400, 1950, 40, 12]


def test_label_across_a_tile_border_stays_one_label():
    r = run([("Add", 930, 500, 24), ("Modifier", 959, 500, 50)], edge=(1900, 1500))
    assert rv.ocr_match(r, "Add Modifier")[0] == [930, 500, 79, 12]


def test_a_really_rotated_page_keeps_the_first_result():
    full = {"text": "Seite", "lines": [{"text": "Seite", "bbox": [0, 0, 9, 9], "words": [{"text": "Seite", "bbox": [0, 0, 9, 9]}]}],
            "text_angle": 4.0}
    rec = reader([], edge=None)
    assert rv.ocr_tiled(rec, Pic(0, 0, 3000, 2000), full) is full


class CuttingReader:
    """Fake OCR that also reads the visible rest of a word at the edge of the picture."""
    def __init__(self, text, x, y, w):
        self.word = (text, x, y, w)

    def __call__(self, pic):
        (t, x, y, w), (x0, y0, x1, y1) = self.word, pic.box
        a, b = max(x, x0), min(x + w, x1)
        if b - a < 10 or not (y0 <= y and y + 60 <= y1):
            return {"text": "", "lines": [], "text_angle": 0.0}
        n = len(t)
        part = t[round((a - x) / w * n):round((b - x) / w * n)]
        word = {"text": part, "bbox": [a - x0, y - y0, b - a, 60]}
        return {"text": part, "lines": [dict(word, words=[word])], "text_angle": 0.0}


def test_headline_longer_than_the_overlap_is_read_in_one_piece():
    r = rv.ocr_tiled(CuttingReader("Benutzereinstellungen", 700, 480, 900), Pic(0, 0, 3840, 2060))
    assert [(ln["text"], ln["bbox"]) for ln in r["lines"]] == [("Benutzereinstellungen", [700, 480, 900, 60])]


def _ocr(rec):
    ocr = rv.Ocr.__new__(rv.Ocr)
    ocr._recognize, ocr._pool = rec, rv._POOL
    return ocr


def test_small_straight_pictures_are_read_once():
    rec = reader([("OK", 10, 10, 20)])
    assert _ocr(rec)(Pic(0, 0, 1500, 900))["text"] == "OK" and len(rec.sizes) == 1


def test_large_pictures_go_straight_to_tiles():
    rec = reader([("OK", 10, 10, 20)])
    assert _ocr(rec)(Pic(0, 0, 3840, 2060))["text"] == "OK" and (3840, 2060) not in rec.sizes
