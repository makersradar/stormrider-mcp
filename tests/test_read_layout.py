"""reflex_read: page text in page order, OCR in blocks, so a price stays with its title and a mail with itself."""
import json

import reflex_agent
import reflex_tree as t


def L(text, x, y, w=100, h=20):
    return {"text": text, "bbox": [x, y, w, h]}


def P(text, *rects):
    return {"text": text, "rects": [list(r) for r in rects]}


def test_page_cards_lines_and_columns():
    text = t.join_page([P("90 €", (0, 0, 40, 20)), P("Satz A", (0, 21, 60, 20)),
                        P("125 €", (200, 0, 40, 20)), P("Satz B", (200, 21, 60, 20)),
                        P("Preis", (0, 100, 40, 20)), P("12,50 €", (80, 100, 60, 20)),
                        P("Ein ", (0, 160, 30, 20)), P("fett", (30, 160, 30, 20)), P("er", (60, 160, 20, 20))])
    assert text == "90 €\nSatz A\n\n125 €\nSatz B\n\nPreis | 12,50 €\n\nEin fetter"


def test_page_without_boxes_keeps_order():
    assert t.join_page([P("a"), P("b", (0, 0, 9, 9)), P("c")]) == "a\nb\nc"


def test_ocr_grid_keeps_cards_together():
    # Windows OCR reports the grid column by column
    lines = [L(f, 300 * c, 200 * r + 21 * i) for c in range(3) for r in range(3)
             for i, f in enumerate((f"{r}{c} €", f"Titel {r}{c}"))]
    blocks = t.join_ocr(lines).split("\n\n")
    assert blocks == [f"{r}{c} €\nTitel {r}{c}" for r in range(3) for c in range(3)]


def test_ocr_mail_list_does_not_mix_with_the_mail():
    lines = [L(f"Absender {i}", 0, 60 * i) for i in range(8)] + [L(f"Vorschau {i}", 0, 60 * i + 21) for i in range(8)]
    lines += [L(f"Satz {i}", 400, 47 * i + 9, 300) for i in range(8)]
    text = t.join_ocr(lines)
    assert text.index("Vorschau 7") < text.index("Satz 0") and text.index("Absender 0") == 0


def test_ocr_label_value_rows_stay_rows():
    lines = [L(f"Feld {i}", 0, 60 * i) for i in range(5)] + [L(f"Wert {i}", 300, 60 * i) for i in range(5)]
    assert t.join_ocr(lines).split() == " ".join(f"Feld {i} Wert {i}" for i in range(5)).split()


def test_ocr_empty():
    assert t.join_ocr([]) == ""


def test_agent_gets_plain_text_not_boxes():
    body = {"ok": True, "text": "x" * 6000 + " ENDE", "source": "page", "window": {"title": "Seite"},
            "lines": [{"text": "x", "bbox": [0, 0, 1, 1]}] * 500}
    res = {"content": [{"type": "text", "text": json.dumps(body)}]}
    text = reflex_agent._result_text(res, "reflex_read")
    assert text.startswith('Visible text of "Seite" (page):') and text.endswith("ENDE") and "bbox" not in text
    body["text"] = "y" * 20000
    long = reflex_agent._result_text({"content": [{"type": "text", "text": json.dumps(body)}]}, "reflex_read")
    assert "truncated" in long[-60:] and len(long) < reflex_agent.MAX_READ_CHARS + 200


def test_numbers_in_neighbouring_lines_are_found(monkeypatch):
    a = reflex_agent.Agent.__new__(reflex_agent.Agent)
    a._last_window, a.background, a._task, a.history, a._read_numbers = "x", False, "", [], set()
    monkeypatch.setattr(reflex_agent.reflex_client, "read", lambda w: {"lines": [{"text": "14"}, {"text": "1.081"}, {"text": "315 €"}]})
    assert a._numbers_not_on_screen("Es sind 1081, also 315 €.") == []
    assert a._numbers_not_on_screen("Es sind 999.") == ["999"]
