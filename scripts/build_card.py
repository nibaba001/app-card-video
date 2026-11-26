#!/usr/bin/env python3
"""
App 窗口卡片视频 · 工程生成器（App 窗口 + 圆形小窗 + 逐句笔记卡）

card.json + 字级时间戳 → HyperFrames 工程（index.html + 字体 + 声音 + 小窗视频 + package.json 等配置）。
字幕按 card.json 里的文稿逐字对齐录音；卡片切换按口播锚点词（cue）定位，找不到直接报错，不猜。

用法:
  python build_card.py --config card.json --words words.json \
    --audio vo.m4a --video face.mp4 --out <工程目录> [--force]
"""
import argparse, difflib, html, json, math, os, re, shutil, subprocess, sys, unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
# 字体：默认用 skill 自带的 assets/fonts，可用 CARD_FONT_DIR 环境变量覆盖
FONT_DIR = Path(os.environ.get("CARD_FONT_DIR") or (HERE.parent / "assets" / "fonts"))
FONTS = {"card-sans.woff2": FONT_DIR / "NotoSansSC-VF.ttf",
         "card-mono.woff2": FONT_DIR / "JetBrainsMono-VF.ttf"}
ICONS = frozenset({"chat", "ask", "target", "spark", "layers", "check", "copy", "doc"})
HYPERFRAMES = "hyperframes@0.8.80"
TONES = frozenset({"info", "warn", "cta"})       # 提示条：普通 / 提醒 / 引导行动
KINDS = frozenset({"me", "ai", "verdict"})       # 聊天：我 / AI / 结论
MARK = 'data-generator="prompt-card"'
MIN_MATCH = 0.8      # 文稿和录音逐字对上的比例下限
CAP_HOLD = 0.12      # 一句说完字幕多留的时间
CAP_JOIN = 0.25      # 两句间隔短于这个就不清空字幕
NOTE_GAP = 1.2       # 两张笔记卡之间至少隔多久


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def normalize(text):
    text = unicodedata.normalize("NFKC", text).lower()
    return "".join(c for c in text if c.isalpha() or c.isdigit())


def load_words(path):
    """兼容 mlx_whisper 输出（segments[].words[]）和扁平列表 [{word,start,end}]。"""
    raw = load(path)
    if isinstance(raw, dict):
        raw = raw.get("words") or [w for s in raw.get("segments", []) for w in s.get("words", [])]
    words = [{"word": str(w["word"]), "start": float(w["start"]), "end": float(w["end"])} for w in raw]
    if not words:
        raise ValueError(f"{path} 里没有字级时间戳，转写时要开 word_timestamps")
    return words


def char_times(words):
    """把每个词的时长平分给它的每个字。"""
    chars, times = [], []
    for w in words:
        token = normalize(w["word"])
        if not token:
            continue
        step = max(w["end"] - w["start"], 0.0) / len(token)
        for k, c in enumerate(token):
            chars.append(c)
            times.append((w["start"] + k * step, w["start"] + (k + 1) * step))
    return "".join(chars), times


def align(script, asr, asr_times):
    """文稿每个字 → 录音里的时间。没对上的字（识别错字）按两侧对上的字线性插值。"""
    sm = difflib.SequenceMatcher(None, script, asr, autojunk=False)
    hit = [None] * len(script)
    for a, b, n in sm.get_matching_blocks():
        for k in range(n):
            hit[a + k] = asr_times[b + k]
    matched = sum(h is not None for h in hit)
    ratio = matched / max(len(script), 1)
    if ratio < MIN_MATCH:
        raise ValueError(f"文稿和录音只对上 {ratio:.0%}（下限 {MIN_MATCH:.0%}），是不是念的不是这份稿子？")
    known = [i for i, h in enumerate(hit) if h is not None]
    out = []
    for i, h in enumerate(hit):
        if h is not None:
            out.append(h)
            continue
        prev = max((j for j in known if j < i), default=None)
        nxt = min((j for j in known if j > i), default=None)
        if prev is None:
            t = hit[nxt][0]
            out.append((t, t))
        elif nxt is None:
            t = hit[prev][1]
            out.append((t, t))
        else:
            t0, t1 = hit[prev][1], hit[nxt][0]
            f0, f1 = (i - prev) / (nxt - prev), (i - prev + 1) / (nxt - prev)
            out.append((t0 + (t1 - t0) * f0, t0 + (t1 - t0) * min(f1, 1.0)))
    return out, ratio


def caption_times(lines, times, duration):
    subs, pos = [], 0
    for line in lines:
        n = len(normalize(line))
        if not n:
            raise ValueError(f"字幕行「{line}」没有可对齐的字")
        subs.append({"t": line, "s": times[pos][0], "e": times[pos + n - 1][1]})
        pos += n
    for s in subs:
        s["s"] = round(max(0.0, s["s"] - 0.03), 3)
    if subs[0]["s"] < 0.3:
        subs[0]["s"] = 0.0
    for i, s in enumerate(subs):
        nxt = subs[i + 1]["s"] if i + 1 < len(subs) else duration
        s["e"] = round(nxt if nxt - s["e"] < CAP_JOIN else min(s["e"] + CAP_HOLD, nxt), 3)
    return subs


class Cues:
    def __init__(self, script, times):
        self.script, self.times = script, times

    def find(self, cue, after=0):
        needle = normalize(cue)
        hit = self.script.find(needle, after) if needle else -1
        if hit < 0:
            ctx = self.script[after:after + 30]
            raise ValueError(f"锚点词找不到：{cue!r}（从第 {after} 字往后找，附近文稿：{ctx!r}）")
        return hit, hit + len(needle)

    def at(self, cue, offset=0.0, after=0):
        hit, end = self.find(cue, after)
        return round(self.times[hit][0] + float(offset), 3), end


def marks(text):
    """「**高亮**」→ [{t, hl}]。"""
    parts = re.split(r"\*\*(.+?)\*\*", text)
    return [{"t": p, "hl": bool(i % 2)} for i, p in enumerate(parts) if p]


def is_cjk(c):
    o = ord(c)
    return 0x2E80 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF or 0xFF00 <= o <= 0xFFEF or 0x3000 <= o <= 0x303F


def width(text, px):
    return sum(px if is_cjk(c) else (px * 0.3 if c == " " else px * 0.58) for c in text)


def legacy(cfg):
    """老配置（p1 标题屏 + p2 提示词屏）转成 phases。"""
    if "phases" in cfg:
        return cfg
    p1, p2 = cfg["p1"], cfg["p2"]
    title = {"type": "title", **{k: p1[k] for k in ("no", "kicker", "title", "subtitle", "feature", "pills")},
             "pillsCue": p1["pillsCue"], "pillsOffset": p1.get("pillsOffset", 0), "info": p1["info"]}
    panel = {"type": "panel", **{k: p2[k] for k in ("cue", "icon", "title", "label", "tag", "paragraphs", "chips",
                                                     "chipsCue", "footer")},
             "offset": p2.get("offset", -0.15), "chipsOffset": p2.get("chipsOffset", 0.2)}
    return {**cfg, "phases": [title, panel]}


def chat_height(items):
    # **标记** 不占宽度，量高度前要先剥掉
    plain = (lambda t: re.sub(r"\*\*(.+?)\*\*", r"\1", t))
    h = sum(50 if it.get("who") == "verdict"
            else math.ceil(width(plain(it["text"]), 30) / 516) * 42 + 28 for it in items)
    return h + 16 * (len(items) - 1) + 44


def panel_bottom(ph):
    y = 326 + int(ph.get("boxHeight", 402))
    if ph.get("chips"):
        y += 24 + 57
    if ph.get("banners"):
        y += (16 if ph.get("chips") else 24) + 58
    return y


def validate(cfg):
    bad, fit, icons = [], [], []
    phases = cfg.get("phases") or []
    if not phases:
        bad.append("phases 不能为空")
    for i, ph in enumerate(phases):
        p = f"phases[{i}]"
        if bool(i) != bool(ph.get("cue")):
            bad.append(f"{p}：第一屏不写 cue（开场就在），其余每屏必须写 cue")
        if ph.get("type") == "title":
            fit += [(f"{p}.title[0]", ph["title"][0], 62, 800), (f"{p}.title[1]", ph["title"][1], 62, 800),
                    (f"{p}.subtitle", ph["subtitle"], 27, 790), (f"{p}.kicker", ph["kicker"], 25, 700),
                    (f"{p}.feature.title", ph["feature"]["title"], 37, 610),
                    (f"{p}.feature.desc", ph["feature"]["desc"], 26, 610)]
            if ph.get("info"):
                fit.append((f"{p}.info", ph["info"]["text"], 25, 720))
            pills = ph.get("pills", [])
            if len(pills) > 3 or sum(width(x, 31) + 42 for x in pills) + 78 * max(len(pills) - 1, 0) > 820:
                bad.append(f"{p}.pills 最多 3 个，总宽不能超过面板")
            if pills and not ph.get("pillsCue"):
                bad.append(f"{p}.pills 要写 pillsCue（第几个字出现）")
            icons.append(ph["feature"]["icon"])
        elif ph.get("type") == "panel":
            fit += [(f"{p}.title", ph["title"], 39, 730), (f"{p}.label", ph.get("label", ""), 22, 420)]
            if ph.get("tag"):
                fit.append((f"{p}.tag", ph["tag"], 21, 440))
            box = int(ph.get("boxHeight", 402))
            has_p, has_c = bool(ph.get("paragraphs")), bool(ph.get("chat"))
            if has_p == has_c:
                bad.append(f"{p}：paragraphs（提示词全文）和 chat（聊天气泡）二选一")
            if has_p:
                lines = sum(math.ceil(width(re.sub(r"\*\*", "", x), 34) / 745) for x in ph["paragraphs"])
                need = lines * 59 + 17 * (len(ph["paragraphs"]) - 1) + 48
                if need > box:
                    bad.append(f"{p} 全文约 {lines} 行，要 {need}px 高，框只有 {box}px（改 boxHeight 或删短）")
            if has_c:
                for k, it in enumerate(ph["chat"]):
                    if it.get("who") not in KINDS:
                        bad.append(f"{p}.chat[{k}].who 只能是 me / ai / verdict")
                    if not it.get("cue"):
                        bad.append(f"{p}.chat[{k}] 要写 cue")
                    if it.get("who") == "verdict":
                        fit.append((f"{p}.chat[{k}]", re.sub(r"\*\*(.+?)\*\*", r"\1", it["text"]), 28, 700))
                need = chat_height(ph["chat"])
                if need > box:
                    bad.append(f"{p} 聊天约要 {need}px 高，框只有 {box}px，删几条或加大 boxHeight")
            chips = ph.get("chips", [])
            if chips and len(chips) != 3:
                bad.append(f"{p}.chips 要么不写，要么正好 3 个")
            for k, c in enumerate(chips):
                if width(c["text"], 25) + 40 > 170:
                    bad.append(f"{p}.chips[{k}]「{c['text']}」太长（最多 4 个字）")
                icons.append(c["icon"])
            if chips and not ph.get("chipsCue"):
                bad.append(f"{p}.chips 要写 chipsCue")
            for k, bn in enumerate(ph.get("banners", [])):
                if bn.get("tone", "info") not in TONES:
                    bad.append(f"{p}.banners[{k}].tone 只能是 {' / '.join(sorted(TONES))}")
                if not bn.get("cue"):
                    bad.append(f"{p}.banners[{k}] 要写 cue")
                fit.append((f"{p}.banners[{k}]", bn["text"], 25, 720))
            if ph.get("paragraphCues") and len(ph["paragraphCues"]) != len(ph.get("paragraphs", [])):
                bad.append(f"{p}.paragraphCues 要和 paragraphs 一一对应")
            for k, fc in enumerate(ph.get("focus", [])):
                if not has_p or not 0 <= int(fc.get("index", -1)) < len(ph["paragraphs"]):
                    bad.append(f"{p}.focus[{k}].index 要指向 paragraphs 里的一段（从 0 数）")
            if panel_bottom(ph) > 830:
                bad.append(f"{p} 内容排到了 y={panel_bottom(ph)}，会压到页脚，调小 boxHeight")
            icons.append(ph["icon"])
        else:
            bad.append(f"{p}.type 只能是 title 或 panel")
    fit += [(f"notes[{i}].title", n["title"], 31, 340) for i, n in enumerate(cfg["notes"])]
    fit += [(f"notes[{i}].desc", n["desc"], 25, 410) for i, n in enumerate(cfg["notes"])]
    fit += [(f"captions[{i}]", c, 38, 880) for i, c in enumerate(cfg["captions"])]
    for name, text, px, limit in fit:
        w = width(text, px)
        if w > limit:
            bad.append(f"{name}「{text}」约 {w:.0f}px，超过 {limit}px，缩短")
    for i, n in enumerate(cfg["notes"]):
        if not 0 <= int(n.get("progress", 0)) <= 3:
            bad.append(f"notes[{i}].progress 只能是 0–3")
        if bool(i) != bool(n.get("cue")):
            bad.append(f"notes[{i}]：第一张不写 cue（开场就在），其余每张必须写 cue")
    icons += [n["icon"] for n in cfg["notes"]]
    bad += [f"图标「{x}」不存在，可选：{', '.join(sorted(ICONS))}" for x in icons if x not in ICONS]
    return bad


def resolve(cfg, cues, duration):
    """每屏的切换时间 + 屏内每个元素的出现时间。屏内的锚点从这一屏的锚点往后找。"""
    out, pos = [], 0
    for i, ph in enumerate(cfg["phases"]):
        if i:
            base, pos = cues.find(ph["cue"], pos)
            at = round(cues.times[base][0] + float(ph.get("offset", -0.15)), 3)
        else:
            base, at = 0, 0.0
        r = {"type": ph["type"], "at": at}
        if ph["type"] == "title":
            r.update({k: ph[k] for k in ("kicker", "title", "subtitle", "feature")}, no=ph.get("no", ""),
                     pills=ph.get("pills", []))
            if r["pills"]:
                r["pillsAt"] = cues.at(ph["pillsCue"], ph.get("pillsOffset", 0), base)[0]
            if ph.get("info"):
                r["info"] = {"text": ph["info"]["text"]}
                r["infoAt"] = cues.at(ph["info"]["cue"], ph["info"].get("offset", 0), base)[0]
        else:
            r.update({k: ph.get(k, "") for k in ("icon", "title", "label", "tag")}, footer=ph["footer"],
                     boxH=int(ph.get("boxHeight", 402)), chips=ph.get("chips", []))
            if ph.get("paragraphs"):
                r["paragraphs"] = [marks(x) for x in ph["paragraphs"]]
                if ph.get("paragraphCues"):                  # 念到哪段出哪段
                    r["paraAt"], cur = [], base
                    for c in ph["paragraphCues"]:
                        t, cur = cues.at(c, 0, cur)
                        r["paraAt"].append(t)
            if ph.get("chat"):
                r["items"], cur = [], base
                for it in ph["chat"]:
                    t, cur = cues.at(it["cue"], it.get("offset", 0), cur)
                    r["items"].append({"kind": it["who"], "marks": marks(it["text"]),
                                       "text": re.sub(r"\*\*(.+?)\*\*", r"\1", it["text"]),
                                       "tone": it.get("tone", "bad"), "at": t})
            if r["chips"]:
                r["chipsAt"] = cues.at(ph["chipsCue"], ph.get("chipsOffset", 0.2), base)[0]
            r["banners"], cur = [], base
            for bn in ph.get("banners", []):
                t, cur = cues.at(bn["cue"], bn.get("offset", 0), cur)
                r["banners"].append({"text": bn["text"], "tone": bn.get("tone", "info"), "at": t})
            r["focus"] = [{"index": int(fc["index"]), "at": cues.at(fc["cue"], fc.get("offset", 0), base)[0],
                           "until": cues.at(fc["untilCue"], 0, base)[0] if fc.get("untilCue") else None}
                          for fc in ph.get("focus", [])]
        out.append(r)
    notes, cursor = [0.0], 0
    for n in cfg["notes"][1:]:
        at, cursor = cues.at(n["cue"], n.get("offset", 0.0), cursor)
        notes.append(at)

    bad = []
    for i in range(1, len(out)):
        if out[i]["at"] - out[i - 1]["at"] < 2.0:
            bad.append(f"第 {i} → {i + 1} 屏只隔 {out[i]['at'] - out[i - 1]['at']:.2f}s，太快了")
    for i, r in enumerate(out):
        lo = 0.6 if i == 0 else r["at"] - 0.05
        hi = (out[i + 1]["at"] if i + 1 < len(out) else duration) - 0.8
        ev = [("胶囊", r.get("pillsAt")), ("预告条", r.get("infoAt")), ("流程胶囊", r.get("chipsAt"))]
        ev += [(f"气泡「{it['text'][:8]}」", it["at"]) for it in r.get("items", [])]
        ev += [(f"第 {k + 1} 段", t) for k, t in enumerate(r.get("paraAt", []))]
        ev += [(f"提示条「{bn['text'][:8]}」", bn["at"]) for bn in r.get("banners", [])]
        ev += [("聚焦", fc["at"]) for fc in r.get("focus", [])] + [("取消聚焦", fc["until"]) for fc in r.get("focus", [])]
        for name, t in ev:
            if t is not None and not lo <= t <= hi:
                bad.append(f"第 {i + 1} 屏的{name}在 {t:.2f}s，不在这一屏能看清的时间段 {lo:.2f}–{hi:.2f}s 里")
    for i in range(1, len(notes)):
        if notes[i] - notes[i - 1] < NOTE_GAP:
            bad.append(f"笔记卡 {i} → {i + 1} 间隔 {notes[i] - notes[i - 1]:.2f}s，不到 {NOTE_GAP}s，锚点词可能选错了")
    if notes[-1] > duration - 0.5:
        bad.append("最后一张笔记卡离结尾不到 0.5 秒")
    if bad:
        raise ValueError("时间校验不通过：\n  - " + "\n  - ".join(bad))
    return out, notes


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    v = float(r.stdout.strip() or "nan")
    if r.returncode or not math.isfinite(v) or v <= 0:
        raise ValueError(f"读不出时长：{path}")
    return round(v, 3)


def subset_fonts(texts, out_dir):
    from fontTools import subset
    chars = set("".join(texts)) | {chr(c) for c in range(0x20, 0x7F)} | set("，。：；！？、·—“”‘’（）%→")
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, src in FONTS.items():
        if not src.is_file():
            raise FileNotFoundError(f"缺字体：{src}")
        opts = subset.Options()
        opts.flavor, opts.layout_features, opts.name_IDs = "woff2", ["*"], ["*"]
        font = subset.load_font(str(src), opts)
        sub = subset.Subsetter(opts)
        sub.populate(text="".join(sorted(chars)))
        sub.subset(font)
        subset.save_font(font, str(out_dir / name), opts)


def build(cfg, words, audio, video):
    duration = probe(audio)
    vlen = probe(video)
    if vlen + 0.05 < duration:
        raise ValueError(f"小窗视频 {vlen}s 比声音 {duration}s 短，结尾会定格")
    script = "".join(normalize(c) for c in cfg["captions"])
    asr, asr_times = char_times(words)
    times, ratio = align(script, asr, asr_times)
    phases, notes = resolve(cfg, Cues(script, times), duration)
    data = {
        "header": cfg["header"],
        "phases": phases,
        "notes": [{**{k: n[k] for k in ("left", "right", "icon", "title", "desc")},
                   "leftMono": bool(n.get("leftMono")), "rightMono": bool(n.get("rightMono")),
                   "progress": int(n.get("progress", 0)), "at": at} for n, at in zip(cfg["notes"], notes)],
        "subs": caption_times(cfg["captions"], times, duration),
        "duration": duration,
    }
    return data, ratio


def texts_of(data):
    out = [data["header"][k] for k in ("title", "sub", "right")] + ["AI"]
    for ph in data["phases"]:
        if ph["type"] == "title":
            out += [ph["no"], ph["kicker"], *ph["title"], ph["subtitle"], ph["feature"]["title"], ph["feature"]["desc"],
                    *ph["pills"], ph.get("info", {}).get("text", "")]
        else:
            out += [ph["title"], ph["label"], ph["tag"], *ph["footer"], *(c["text"] for c in ph["chips"]),
                    *(sg["t"] for par in ph.get("paragraphs", []) for sg in par),
                    *(it["text"] for it in ph.get("items", [])), *(bn["text"] for bn in ph["banners"])]
    out += [n[k] for n in data["notes"] for k in ("left", "right", "title", "desc")]
    out += [s["t"] for s in data["subs"]]
    return out


def write_configs(out):
    """渲染器要的 package.json / hyperframes.json / meta.json，已有的不覆盖。"""
    name = re.sub(r"[^a-z0-9-]+", "-", out.resolve().name.lower()).strip("-") or "card-video"
    run = f"npx --yes {HYPERFRAMES}"
    files = {
        "package.json": {"name": name, "private": True, "type": "module",
                         "scripts": {"dev": f"{run} preview", "check": f"{run} check", "render": f"{run} render"}},
        "hyperframes.json": {"$schema": "https://hyperframes.heygen.com/schema/hyperframes.json",
                             "registry": "https://raw.githubusercontent.com/heygen-com/hyperframes/main/registry",
                             "paths": {"blocks": "compositions", "components": "compositions/components",
                                       "assets": "assets"},
                             "media": {"autoProxy": True}},
        "meta.json": {"id": name, "name": name},
    }
    for fn, body in files.items():
        if not (out / fn).exists():
            (out / fn).write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_project(out, data, audio, video, force):
    out = Path(out)
    index = out / "index.html"
    if not force and index.exists() and MARK in index.read_text(encoding="utf-8"):
        raise FileExistsError(f"{index} 已是生成过的工程，确认覆盖请加 --force")
    tpl = (HERE / "card-template.html").read_text(encoding="utf-8")
    first = data["phases"][0]
    title = html.escape(" ".join(first["title"]) if first["type"] == "title" else first["title"])
    rep = {"__DATA__": json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"),
           "__TITLE__": title, "__DURATION__": f"{data['duration']:.3f}"}
    lost = [k for k in rep if k not in tpl]
    if lost:
        raise ValueError("模板缺占位符：" + "、".join(lost))
    page = re.sub(r"__(?:DATA|TITLE|DURATION)__", lambda m: rep[m.group(0)], tpl)
    page = page.replace('<html lang="zh-CN"', f'<html lang="zh-CN" {MARK}', 1)
    assets = out / "assets"
    subset_fonts(texts_of(data), assets / "fonts")
    shutil.copy2(audio, assets / "vo.m4a")
    shutil.copy2(video, assets / "face.mp4")
    index.write_text(page, encoding="utf-8")
    write_configs(out)
    return out.resolve()


def main(argv=None):
    ap = argparse.ArgumentParser(description="提示词卡片视频 · 工程生成器")
    for f in ("config", "words", "audio", "video", "out"):
        ap.add_argument(f"--{f}", required=True)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    try:
        cfg = legacy(load(a.config))
        bad = validate(cfg)
        if bad:
            raise ValueError("配置校验不通过：\n  - " + "\n  - ".join(bad))
        data, ratio = build(cfg, load_words(a.words), a.audio, a.video)
        out = write_project(a.out, data, a.audio, a.video, a.force)
    except (OSError, json.JSONDecodeError, KeyError, IndexError, TypeError, ValueError) as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    print(f"文稿对上录音 {ratio:.0%} · 总长 {data['duration']:.3f}s")
    for i, ph in enumerate(data["phases"]):
        kind = "标题屏" if ph["type"] == "title" else ("聊天屏" if ph.get("items") else "全文屏")
        extra = [f"{it['text'][:6]}@{it['at']:.1f}" for it in ph.get("items", [])]
        extra += [f"提示条@{bn['at']:.1f}" for bn in ph.get("banners", [])]
        print(f"第 {i + 1} 屏 {kind} @{ph['at']:.2f}s " + " ".join(extra))
    print("笔记卡 " + " · ".join(f"{i + 1}@{n['at']:.2f}" for i, n in enumerate(data["notes"])))
    for s in data["subs"]:
        print(f"  {s['s']:6.2f}–{s['e']:6.2f}  {s['t']}")
    print(f"✓ 工程：{out}")
    return 0


if __name__ == "__main__":
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
