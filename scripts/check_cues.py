#!/usr/bin/env python3
"""
渲染前先查 card.json 的锚点词（cue）：每个 cue 都要在字幕稿里逐字存在、顺序对。
能省掉一轮几分钟的渲染。phases 和 notes 是两条独立序列，分开查。

用法: python check_cues.py job/card.json
"""
import json, sys
from pathlib import Path


def norm(s):
    return "".join(c for c in s if c.isalpha() or c.isdigit())


def check(d):
    script = norm("".join(d["captions"]))
    errs = []

    def find(cue, after, tag):
        n = norm(cue)
        hit = script.find(n, after) if n else -1
        if hit < 0:
            errs.append((tag, cue, "顺序错" if n and script.find(n) >= 0 else "字幕稿里没这个说法"))
            return after
        return hit + len(n)

    pos = 0
    for i, p in enumerate(d["phases"]):
        if i:
            pos = find(p["cue"], pos, f"phases[{i}].cue")
        base = 0 if i == 0 else max(script.find(norm(p["cue"])), 0)
        if p["type"] == "title":
            if p.get("pills"):
                find(p["pillsCue"], base, f"phases[{i}].pillsCue")
            if p.get("info"):
                find(p["info"]["cue"], base, f"phases[{i}].info")
            continue
        for key, items in (("para", p.get("paragraphCues", [])),
                           ("chat", [it["cue"] for it in p.get("chat", [])]),
                           ("banner", [b["cue"] for b in p.get("banners", [])])):
            cur = base
            for k, c in enumerate(items):
                cur = find(c, cur, f"phases[{i}].{key}{k}")
        if p.get("chips"):
            find(p["chipsCue"], base, f"phases[{i}].chipsCue")
        for k, f in enumerate(p.get("focus", [])):
            find(f["cue"], base, f"phases[{i}].focus{k}")
            if f.get("untilCue"):
                find(f["untilCue"], base, f"phases[{i}].focus{k}.until")

    pos = 0
    for i, n in enumerate(d["notes"]):
        if n.get("cue"):
            pos = find(n["cue"], pos, f"notes[{i}]")
    return errs


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__.strip().splitlines()[-1])
    errs = check(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    for tag, cue, why in errs:
        print(f"✗ {tag:22s} 「{cue}」 → {why}")
    print(f"锚点问题 {len(errs)} 个" if errs else "✓ 锚点全部能在字幕稿里按顺序找到")
    return 1 if errs else 0


if __name__ == "__main__":
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
