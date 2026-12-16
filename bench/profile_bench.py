"""Accuracy, latency and VLM work per hardware setting, on the 90 saved targets (vision only, no UIA).

    .venv/Scripts/python bench/profile_bench.py --profile eco --side 1024 [--model maternion/mai-ui:2b] [--mode precise]

Counts how many VLM passes really ran (performance starts one for every query, even when OCR wins) and
reports accuracy per scene. Images stay local; private scenes are reported by role only.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="eco", choices=["eco", "performance"])
    ap.add_argument("--side", type=int, default=1280, help="max image side sent to the VLM")
    ap.add_argument("--model", default=None)
    ap.add_argument("--mode", default="precise", choices=["fast", "precise"])
    ap.add_argument("--out", default=None)
    ap.add_argument("--cpu", action="store_true", help="run the VLM on the CPU only (Ollama num_gpu=0)")
    ap.add_argument("--limit", type=int, default=15, help="targets per scene")
    a = ap.parse_args(argv)

    import os
    os.environ["REFLEX_VLM_SIDE"] = str(a.side)
    if a.cpu:
        os.environ["REFLEX_VLM_CPU"] = "1"
    if a.model:
        os.environ["REFLEX_VLM_MODEL"] = a.model
    import reflex_vision as rv
    from run_bench import SCENES, hit, load, targets

    vlm = rv.engine("vlm")
    if a.model:
        vlm.model = a.model
    vlm.max_side = a.side
    calls = {"n": 0}
    orig = vlm._point_once

    def counted(*args, **kw):
        calls["n"] += 1
        return orig(*args, **kw)

    vlm._point_once = counted
    vlm.point(load("calculator")[0], "warm-up")  # load the model once, not counted below
    calls["n"] = 0

    rows = []
    for scene in SCENES:
        img, meta = load(scene)
        ocr = rv.engine("ocr")(img)
        for node in targets(meta, a.limit):
            before = calls["n"]
            t = time.perf_counter()
            r = rv.find(img, node["name"], use="ocr,vlm", ocr_cache=ocr, mode=a.mode, profile=a.profile)
            ms = (time.perf_counter() - t) * 1000
            if a.profile == "performance" and r.get("source") == "ocr":
                time.sleep(0.6)  # let the dropped VLM pass finish so it is counted and does not overlap the next
            ok = bool(r.get("ok") and hit([r["point"][0] / meta["size"][0], r["point"][1] / meta["size"][1]],
                                          node["bbox"], meta["size"]))
            rows.append({"scene": scene, "ok": ok, "source": r.get("source"), "ms": round(ms, 1),
                         "vlm_passes": calls["n"] - before})
    n = len(rows)
    by_scene = {s: f'{sum(r["ok"] for r in rows if r["scene"] == s)}/{sum(1 for r in rows if r["scene"] == s)}'
                for s in SCENES}
    summary = {
        "model": vlm.model, "cpu": a.cpu, "profile": a.profile, "side": a.side, "mode": a.mode, "n": n,
        "accuracy": round(sum(r["ok"] for r in rows) / n, 3),
        "median_ms": round(statistics.median(r["ms"] for r in rows)),
        "p90_ms": round(sorted(r["ms"] for r in rows)[int(n * 0.9) - 1]),
        "vlm_passes": sum(r["vlm_passes"] for r in rows),
        "ocr_answers": sum(r["source"] == "ocr" for r in rows),
        "by_scene": by_scene,
    }
    print(json.dumps(summary, ensure_ascii=False))
    if a.out:
        Path(a.out).write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1),
                               encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
