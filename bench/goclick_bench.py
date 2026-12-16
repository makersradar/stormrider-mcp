"""GoClick (Florence-2 based GUI grounder, MIT) on the 90 saved targets, same hit rule as the mai-ui bench.

Runs in its own environment (transformers==4.45, timm, torch; CPU is fine):
    <env>/python bench/goclick_bench.py --model <dir of HongxinLi/GoClick-Base> [--zoom] [--device cpu]

--zoom: second pass on a crop around the first guess (like reflex_vision's precise mode); Florence works on
768x768 inputs, so a crop gives small icons far more pixels. Images stay local; private scenes by role only.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--threads", type=int, default=0, help="torch CPU threads (0 = default)")
    ap.add_argument("--zoom", action="store_true")
    ap.add_argument("--limit", type=int, default=15)
    ap.add_argument("--out", default=None)
    ap.add_argument("--english", action="store_true",
                    help="query with English labels from bench/data/targets_en.json (GoClick is trained on English)")
    a = ap.parse_args(argv)

    import torch
    from PIL import Image
    from transformers import AutoModelForCausalLM, AutoProcessor
    from run_bench import SCENES, hit, load, targets

    if a.threads:
        torch.set_num_threads(a.threads)
    t = time.perf_counter()
    model = AutoModelForCausalLM.from_pretrained(a.model, trust_remote_code=True, use_safetensors=True,
                                                 torch_dtype=torch.float32).to(a.device).eval()
    proc = AutoProcessor.from_pretrained(a.model, trust_remote_code=True)
    load_s = time.perf_counter() - t
    params = sum(p.numel() for p in model.parameters())

    def ground(img: Image.Image, query: str):
        prompt = f"Where is the {query} element? (Output the center coordinates of the target)"
        inputs = proc(images=img.convert("RGB"), text=prompt, return_tensors="pt", do_resize=True).to(a.device)
        with torch.inference_mode():
            out = model.generate(**inputs, do_sample=False, max_new_tokens=16, num_beams=1, use_cache=True)
        text = proc.tokenizer.batch_decode(out, skip_special_tokens=False)[0]
        m = re.findall(r"<loc_(\d+)>,?\s*<loc_(\d+)>", text) or re.findall(r"\((\d+),\s*(\d+)\)", text)
        if not m:
            return None
        x, y = map(int, m[0])
        return [x / 1000.0 * img.width, y / 1000.0 * img.height]

    def point(img, query):
        p = ground(img, query)
        if p is None or not a.zoom:
            return p
        W, H = img.size
        cw, ch = max(320, int(W * 0.3)), max(240, int(H * 0.3))
        x0 = int(min(max(0, p[0] - cw / 2), W - cw))
        y0 = int(min(max(0, p[1] - ch / 2), H - ch))
        q = ground(img.crop((x0, y0, x0 + cw, y0 + ch)), query)
        return p if q is None else [x0 + q[0], y0 + q[1]]

    en = json.loads((HERE / "data" / "targets_en.json").read_text(encoding="utf-8")) if a.english else {}
    point(load("calculator")[0], "equals")  # warm-up
    rows = []
    for scene in SCENES:
        img, meta = load(scene)
        for node in targets(meta, a.limit):
            t = time.perf_counter()
            p = point(img, en.get(node["name"], node["name"]))
            ms = (time.perf_counter() - t) * 1000
            ok = bool(p and hit([p[0] / meta["size"][0], p[1] / meta["size"][1]], node["bbox"], meta["size"]))
            rows.append({"scene": scene, "ok": ok, "ms": round(ms, 1)})
    n = len(rows)
    summary = {
        "model": Path(a.model).name, "params_m": round(params / 1e6), "device": a.device, "zoom": a.zoom, "english": a.english,
        "threads": torch.get_num_threads(), "load_s": round(load_s, 1), "n": n,
        "accuracy": round(sum(r["ok"] for r in rows) / n, 3),
        "median_ms": round(statistics.median(r["ms"] for r in rows)),
        "p90_ms": round(sorted(r["ms"] for r in rows)[int(n * 0.9) - 1]),
        "by_scene": {s: f'{sum(r["ok"] for r in rows if r["scene"] == s)}/{sum(1 for r in rows if r["scene"] == s)}'
                     for s in SCENES},
    }
    print(json.dumps(summary))
    if a.out:
        Path(a.out).write_text(json.dumps({"summary": summary, "rows": rows}, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
