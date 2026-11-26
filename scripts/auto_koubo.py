#!/usr/bin/env python3
"""
口播自动剪：去语气词、重复和改口 → 压短长停顿 → 降噪 → 响度标准化（声音加大）→ 变速。

原片 → Paraformer 逐字转写（字级时间准，会写出「嗯、呃」）→ AI 助手标出该删的字 → 刀口吸附到音量低谷
→ 剪辑（帧对齐、刀口淡入淡出）→ 剪完再转写一遍，自动修正没剪干净 / 切到字的刀口 → 成片 + 报告

「标出该删的字」由正在跑这个技能的 AI 助手自己做（WorkBuddy、Claude Code、Codex 都行），分两步：
  python auto_koubo.py 原片.MP4 --out-dir 输出目录 --dump
      → 写出 <名>-待标注.md（标注规则 + 逐字稿），AI 读完写 <名>-要剪的.json
  python auto_koubo.py 原片.MP4 --out-dir 输出目录 --spans 输出目录/<名>-要剪的.json [--speed 1.25] [--denoise 中] [--lufs -14]
  python auto_koubo.py 原片.MP4 --out-dir 输出目录 --plan <名>-剪辑方案.json     # 按改过的方案重剪
"""
import argparse, difflib, json, os, shutil, subprocess, sys, tempfile, unicodedata, wave
from pathlib import Path

import numpy as np

import prep_take as pt
from asr_paraformer import find_python

HERE = Path(__file__).resolve().parent
PROXY = {"https_proxy", "http_proxy", "all_proxy"}                  # 魔搭在国内，走代理反而慢
# anlmdn 非局部均值降噪的强度。实测 afftdn 在安静房间录的口播上反而会把静音抬高 6dB，不用它
DENOISE = {"关": 0, "轻": 0.0005, "中": 0.001, "强": 0.002}
REASONS = ("语气词", "重复", "改口", "填充词", "同义重复", "片尾")
FILLERS = {"嗯", "呃"}
NEAR = 0.4           # 复听差异离刀口这么近，才算这一刀的问题
MIN_CUT = 0.06       # 刀口吸附后短于这个就不剪
RULES = """你是短视频口播剪辑师。下面有两部分：
- 【对照稿】另一个识别模型转的整段文字，措辞更可靠，但没有逐字时间
- 【逐字转写】一个字一行：序号<TAB>字<TAB>开始-结束秒。没有标点，数字写成汉字，可能有识别错字
任务：找出应该剪掉的部分，让口播更干净利落，但不能改变说话人的意思和语气。
逐字转写和对照稿对不上的地方，以对照稿的意思为准。绝不能因为识别错字而删内容：比如逐字转写把「设置」错成了「社会」，看起来像多余的词，实际是正经内容。

按下面六类逐类检查全文，每一类都要找全：
1. 语气词：单独出现、不承担意思的「嗯、呃、额、哦、唔」；句尾的「啊」删了不生硬的也删
2. 填充词：卡壳时拖时间的「就是说」「然后这个」「那个」「就是」，前后挨着停顿、删了不影响意思的都删
3. 重复：同一个字或词紧挨着说了两遍（「所所以」「我们我们」），删前面那遍。「层层」「往往」「试试」「常常」这种本来就是叠词，不算重复
4. 改口：说了一半又换说法重说，删掉放弃的那一半，保留改正后的（「我们先打开⏸先点开右上角的设置」→ 删「我们先打开」，留「先点开右上角的设置」）
5. 同义重复：把刚说完的意思换个说法又说一遍、删了不丢信息的尾巴（「把文件都整理好了⏸整理干净」→ 删「整理干净」）
6. 片尾：录完以后说的「好」「OK」「行」

不剪：承担意思或语气的词；正常衔接句子、前后没有停顿的「然后」「就是」；拿不准的。

刀口要落在停顿上：「⏸ 停顿」行表示字与字之间的停顿（不是字，没有序号）。要删的部分如果紧贴着一个可有可无的连接词（然后、就是、那个、这个），中间又没有停顿，就把这个连接词一起删掉，让删除范围的两头尽量都挨着停顿或句子边界。

输出：把结果写成 JSON 文件 {"cuts": [{"from": 12, "to": 13, "reason": "重复", "text": "我们"}]}。
每一处给出要删掉的连续序号范围 from–to（含两端，from ≤ to），reason 选「语气词、重复、改口、填充词、同义重复、片尾」之一，text 抄写被删的原文。没有要删的就写 {"cuts": []}。
单独出现的「嗯、呃」不用标，脚本会自动剪。"""


def norm(text):
    text = unicodedata.normalize("NFKC", text).lower()
    return "".join(c for c in text if c.isalpha() or c.isdigit())


def wav16(src, dst):
    pt.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", str(dst)])
    return dst


def whisper_text(wav, tmp):
    """whisper 整段转写，只给 AI 当措辞对照。没装 mlx_whisper 就跳过。"""
    if not shutil.which("mlx_whisper"):
        return ""
    out = Path(tmp) / "whisper"
    r = subprocess.run(["mlx_whisper", str(wav), "--model", "mlx-community/whisper-large-v3-turbo", "--language", "zh",
                        "--output-format", "txt", "--output-dir", str(out)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env={**os.environ, "HF_HUB_OFFLINE": "1"}, timeout=1800)
    f = out / f"{Path(wav).stem}.txt"
    return f.read_text(encoding="utf-8").strip() if r.returncode == 0 and f.is_file() else ""


def transcribe(wav, tmp):
    py = find_python()
    if not py:
        raise RuntimeError("找不到装了 funasr 的 Python：先按 README 装好 ~/.venvs/funasr，或用 FUNASR_PYTHON 环境变量指定")
    out = Path(tmp) / f"{Path(wav).stem}.asr.json"
    env = {k: v for k, v in os.environ.items() if k.lower() not in PROXY}
    r = subprocess.run([py, str(HERE / "asr_paraformer.py"), str(wav), str(out)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=1800)
    if r.returncode:
        raise RuntimeError(f"Paraformer 转写失败：{r.stderr.strip()[-600:]}")
    words = [{"w": w["word"], "s": float(w["start"]), "e": float(w["end"])}
             for w in json.loads(out.read_text(encoding="utf-8"))["words"] if w["word"].strip()]
    if not words:
        raise ValueError("没转写出任何字，确认视频里有人声")
    return words


def loudness(wav):
    """每 10ms 一个响度值（dB）。"""
    with wave.open(str(wav)) as w:
        sr = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    hop = sr // 100
    n = len(x) // hop
    return 20 * np.log10(np.sqrt((x[:n * hop].reshape(n, hop) ** 2).mean(1)) + 1e-9)


def valley(db, a, b, target):
    """[a, b] 秒里「又安静、又离 target 近」的时刻：每偏离 10ms 扣 1dB，免得为了找静音滑进保留的字里。"""
    i, j = max(int(a * 100), 0), min(int(b * 100), len(db) - 1)
    if j <= i:
        return round(a, 3)
    k = np.arange(i, j + 1)
    return round((i + int(np.argmin(db[i:j + 1] + np.abs(k / 100 - target) * 100))) / 100 + 0.005, 3)


def dump(words, reference, path):
    """写给 AI 助手看的待标注稿：标注规则 + 对照稿 + 逐字转写（带序号和停顿）。"""
    rows = []
    for i, w in enumerate(words):
        gap = w["s"] - words[i - 1]["e"] if i else 0
        if gap >= 0.15:
            rows.append(f"⏸ 停顿 {gap:.1f}s")
        rows.append(f"{i}\t{w['w']}\t{w['s']:.2f}-{w['e']:.2f}")
    path.write_text(f"# 待标注\n\n## 标注规则\n\n{RULES}\n\n## 对照稿\n\n{reference or '（无）'}\n\n## 逐字转写\n\n"
                    + "\n".join(rows) + "\n", encoding="utf-8")


def load_spans(path, words):
    """读 AI 写的要剪的.json：合并相邻范围，补上单独的嗯、呃，抄回原文。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    spans = sorted((int(c["from"]), int(c["to"]), c["reason"]) for c in data.get("cuts", [])
                   if isinstance(c, dict) and c.get("reason") in REASONS
                   and 0 <= int(c["from"]) <= int(c["to"]) < len(words))
    merged = []
    for a, b, why in spans:
        if merged and a <= merged[-1]["to"] + 1:
            merged[-1]["to"] = max(merged[-1]["to"], b)
            merged[-1]["reason"] += "" if why in merged[-1]["reason"] else f"+{why}"
        else:
            merged.append({"from": a, "to": b, "reason": why})
    covered = {i for sp in merged for i in range(sp["from"], sp["to"] + 1)}
    merged += [{"from": i, "to": i, "reason": "语气词"} for i, w in enumerate(words)
               if w["w"] in FILLERS and i not in covered]                  # 单独的嗯、呃不靠 AI，一律剪
    merged.sort(key=lambda sp: sp["from"])
    for sp in merged:
        sp["text"] = "".join(w["w"] for w in words[sp["from"]:sp["to"] + 1])
    return merged


def cached_words(video, src, cache, tmp):
    """原片逐字转写存一份：--dump 时的序号要和 --spans 时完全一致。原片换了（大小变了）就重新转写。"""
    size = Path(video).stat().st_size
    if cache.is_file():
        saved = json.loads(cache.read_text(encoding="utf-8"))
        if saved.get("size") == size:
            return [{"w": w["w"], "s": w["s"], "e": w["e"]} for w in saved["words"]]
    words = transcribe(src, tmp)
    cache.write_text(json.dumps({"size": size, "words": words}, ensure_ascii=False), encoding="utf-8")
    return words


def to_cuts(spans, words, db):
    cuts = []
    for sp in spans:
        s, e = words[sp["from"]]["s"], words[sp["to"]]["e"]
        a, b = valley(db, s - 0.12, s + 0.15, s), valley(db, e - 0.15, e + 0.12, e)
        if b - a >= MIN_CUT:
            cuts.append({**sp, "a": a, "b": b})
    return cuts


def kept_range(words, spans, duration):
    """头尾：第一个保留字前、最后一个保留字后多余的部分也剪掉。"""
    drop = {i for sp in spans for i in range(sp["from"], sp["to"] + 1)}
    kept = [w for i, w in enumerate(words) if i not in drop] or words
    return max(kept[0]["s"] - 0.15, 0.0), min(kept[-1]["e"] + 0.35, duration)


def src_time(t, keep):
    acc = 0.0
    for a, b in keep:
        if t <= acc + (b - a):
            return a + (t - acc)
        acc += b - a
    return keep[-1][1]


def out_time(t, keep):
    acc = 0.0
    for a, b in keep:
        if t < b:
            return acc + max(t - a, 0.0)
        acc += b - a
    return acc


def chars(words, shift=lambda t: t, index=None):
    out = []
    for n, w in enumerate(words):
        tok = norm(w["w"])
        step = (w["e"] - w["s"]) / max(len(tok), 1)
        out += [(c, shift(w["s"] + k * step), shift(w["s"] + (k + 1) * step), index[n] if index else n)
                for k, c in enumerate(tok)]
    return out


def verify(words, spans, got_words, keep, cuts):
    """剪后复听：和「原转写去掉要删的部分」逐字比，只追究离刀口近的差异。"""
    drop = {i for sp in spans for i in range(sp["from"], sp["to"] + 1)}
    kept = [i for i in range(len(words)) if i not in drop]
    exp = chars([words[i] for i in kept], index=kept)
    got = chars(got_words, lambda t: src_time(t, keep))
    sm = difflib.SequenceMatcher(None, "".join(x[0] for x in exp), "".join(x[0] for x in got), autojunk=False)
    issues = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "insert" or (op == "replace" and j2 - j1 >= i2 - i1 + 2):
            seg, kind = got[j1:j2], "没剪干净"
        elif op == "delete" or (op == "replace" and i2 - i1 >= j2 - j1 + 2):
            seg, kind = exp[i1:i2], "可能切到字"
        elif op == "replace":
            seg, kind = got[j1:j2], "字不一样"          # 可能剪错了字，只报告不自动改
        else:
            continue
        a, b = seg[0][1], seg[-1][2]
        text = "".join(x[0] for x in seg)
        reach = 0.15 if kind == "字不一样" else NEAR       # 同音字差异很常见，只追究紧挨刀口的
        near = [c for c in cuts if c["a"] - reach <= b and a <= c["b"] + reach]
        if not near:
            continue
        c = near[0]
        cut_text = norm(c["text"])
        if kind == "没剪干净":                            # 残留的是这一刀的后半截还是前半截
            side = "尾" if cut_text.endswith(text) else "头" if cut_text.startswith(text) else \
                ("尾" if a >= (c["a"] + c["b"]) / 2 else "头")
        else:                                              # 缺的字在这一刀后面还是前面
            side = "尾" if seg[0][3] > c["to"] else "头"
        issues.append({"kind": kind, "text": text, "a": a, "b": b, "cut": c, "side": side})
    return issues


def fix(issues, cuts, db):
    """没剪干净 → 刀口往外延一个低谷；切到字 → 刀口往回收一个低谷。头尾按文字判断，不按时间猜。"""
    notes = []
    for it in issues:
        c = it["cut"]
        if it["kind"] == "字不一样":
            continue
        before = (c["a"], c["b"])
        grow = it["kind"] == "没剪干净"
        if it["side"] == "尾":                    # 刀尾往后延 / 往回收，找下一个低谷
            c["b"] = valley(db, c["b"] + 0.03, c["b"] + 0.30, c["b"] + 0.15) if grow else \
                valley(db, c["b"] - 0.30, c["b"] - 0.03, c["b"] - 0.15)
        else:                                     # 刀头往前延 / 往回收
            c["a"] = valley(db, c["a"] - 0.30, c["a"] - 0.03, c["a"] - 0.15) if grow else \
                valley(db, c["a"] + 0.03, c["a"] + 0.30, c["a"] + 0.15)
        if (c["a"], c["b"]) != before:
            notes.append(f"「{c['text']}」这一刀：{it['kind']}「{it['text']}」，"
                         f"刀口 {before[0]:.2f}–{before[1]:.2f} → {c['a']:.2f}–{c['b']:.2f}")
    return [c for c in cuts if c["b"] - c["a"] >= MIN_CUT], notes


def cut_once(video, cuts, head, end, duration, quiet, fps, tmp):
    plan = {"cuts": [[c["a"], c["b"]] for c in cuts] + ([[0.0, head]] if head > 0.3 else []),
            "pause_max": 0.35, "pause_keep": 0.24, "end": end}
    keep, dropped = pt.keep_segments(duration, plan, quiet, fps)
    raw = pt.concat(video, keep, fps, tmp)
    got = transcribe(wav16(raw, Path(tmp) / "cut16k.wav"), tmp)
    return keep, dropped, raw, got


def channels(path):
    r = pt.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=channels",
                "-of", "csv=p=0", str(path)])
    return int(r.stdout.strip() or 2)


def finish(raw, out, speed, nr, lufs, fps):
    # 单声道先复制成双声道再标准化：播放器和渲染器都会把单声道铺到两个喇叭，不先铺好会比目标响 3dB
    mono = "pan=stereo|c0=c0|c1=c0" if channels(raw) == 1 else ""
    pre = ",".join(f for f in (mono, f"anlmdn=s={nr}" if nr else "", "highpass=f=70",
                               f"atempo={speed}" if speed != 1 else "") if f)
    ln, m = pt.loudnorm(raw, pre, lufs)
    vf = f"setpts=PTS/{speed},fps={fps}" if speed != 1 else "null"
    pt.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-filter_complex", f"[0:v]{vf}[v];[0:a]{ln}[a]",
            "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
            "-ar", "44100", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)])
    return m


def report(path, video, duration, final_len, m, a, spans, cuts, dropped, keep, notes, left, got, speed):
    pauses = [(x, y) for x, y in dropped if not any(c["a"] - 0.02 <= x and y <= c["b"] + 0.02 for c in cuts)]
    ratio = sum(sp["to"] - sp["from"] + 1 for sp in spans) / max(len(got), 1)
    L = [f"# 口播自动剪报告 · {Path(video).name}", "",
         "| | 剪前 | 剪后 |", "|---|---|---|",
         f"| 时长 | {duration:.1f}s | {final_len:.1f}s（{speed:g} 倍速） |",
         f"| 响度 | {m['input_i']} LUFS | {a.lufs:g} LUFS |",
         f"| 降噪 | — | {a.denoise}（anlmdn s={DENOISE[a.denoise]}） |", "",
         f"## 剪掉的口误（{len(cuts)} 处）", "", "| 成片位置 | 原片位置 | 原文 | 原因 |", "|---|---|---|---|"]
    L += [f"| {out_time(c['a'], keep) / speed:.1f}s | {c['a']:.2f}–{c['b']:.2f}s | {c['text']} | {c['reason']} |"
          for c in cuts]
    done = {(c["from"], c["to"]) for c in cuts}
    skipped = [sp for sp in spans if (sp["from"], sp["to"]) not in done]
    if skipped:
        L += ["", "标出了但没下刀（和前后的字粘得太紧，硬剪会切坏字）：" + "、".join(f"「{sp['text']}」" for sp in skipped)]
    if ratio > 0.15:
        L += ["", f"> ⚠️ 删掉的字占全文约 {ratio:.0%}，偏多，请重点听一遍是否删过头。"]
    L += ["", f"## 压短的停顿（{len(pauses)} 处，共 {sum(y - x for x, y in pauses):.1f}s）", "",
          "、".join(f"{x:.1f}s" for x, _ in pauses) or "无", "", "## 剪后复听", ""]
    L += [f"- 自动修正：{n}" for n in notes] or ["- 第一遍就没问题，没有自动修正"]
    L += [f"- ⚠️ 请听一下成片 {out_time(it['a'], keep) / speed:.1f}s 附近：{it['kind']}「{it['text']}」" for it in left]
    L += ["", "## 剪后逐字稿", "", "".join(w["w"] for w in got), "",
          "## 想改怎么办", "",
          "打开同目录的 `-剪辑方案.json`，删掉某一处就是不剪它，改 a/b 就是改刀口（原片秒数），然后：", "",
          f"`python auto_koubo.py {Path(video).name} --out-dir <输出目录> --plan <剪辑方案.json>`"]
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="口播自动剪")
    ap.add_argument("video")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--denoise", choices=list(DENOISE), default="中")
    ap.add_argument("--lufs", type=float, default=-14, help="目标响度，数字越大越响（默认 -14）")
    ap.add_argument("--speed", type=float, default=1.25, help="整体倍速，不变调（默认 1.25）")
    ap.add_argument("--dump", action="store_true", help="第一步：只转写，写出给 AI 标注的待标注稿")
    ap.add_argument("--spans", help="第二步：AI 写好的要剪的.json")
    ap.add_argument("--plan", help="用改过的剪辑方案重剪")
    a = ap.parse_args(argv)
    video, out = Path(a.video), Path(a.out_dir)
    try:
        if not 0.5 <= a.speed <= 2.0:
            raise ValueError("--speed 要在 0.5–2.0 之间")
        if sum(map(bool, (a.dump, a.spans, a.plan))) != 1:
            raise ValueError("--dump、--spans、--plan 三选一：先 --dump，AI 标完再 --spans")
        fps, duration, _, _ = pt.probe(video)
        out.mkdir(parents=True, exist_ok=True)
        stem = video.stem
        with tempfile.TemporaryDirectory() as tmp:
            src = wav16(video, Path(tmp) / "src16k.wav")
            db = loudness(src)
            words = cached_words(video, src, out / f"{stem}-原片转写.json", tmp)
            if a.dump:
                todo = out / f"{stem}-待标注.md"
                dump(words, whisper_text(src, tmp), todo)
                print(f"✓ {todo}\n  读完按里面的规则写 {out / f'{stem}-要剪的.json'}，再用 --spans 跑第二步")
                return 0
            if a.plan:
                saved = json.loads(Path(a.plan).read_text(encoding="utf-8"))
                spans = saved["spans"]
                cuts = [dict(c) for c in saved["cuts"]]
                print(f"按方案重剪：{len(cuts)} 处")
            else:
                spans = load_spans(a.spans, words)
                cuts = to_cuts(spans, words, db)
                print(f"标出 {len(spans)} 处口误：" + "、".join(f"「{s['text']}」" for s in spans))
            head, end = kept_range(words, spans, duration)
            quiet = pt.silences(video, tmp)
            keep, dropped, raw, got = cut_once(video, cuts, head, end, duration, quiet, fps, tmp)
            notes = []
            left = verify(words, spans, got, keep, cuts)
            if not a.plan:                              # 按方案重剪时只复听报告，不自动改刀口
                cuts, notes = fix(left, cuts, db)
                if notes:
                    keep, dropped, raw, got = cut_once(video, cuts, head, end, duration, quiet, fps, tmp)
                    left = verify(words, spans, got, keep, cuts)
            final = out / f"{stem}-剪好.mp4"
            m = finish(raw, final, a.speed, DENOISE[a.denoise], a.lufs, fps)
        final_len = sum(y - x for x, y in keep) / a.speed
        (out / f"{stem}-剪辑方案.json").write_text(json.dumps(
            {"source": str(video), "spans": spans, "cuts": [{k: c[k] for k in ("from", "to", "reason", "text", "a", "b")}
                                                           for c in cuts]}, ensure_ascii=False, indent=1), encoding="utf-8")
        (out / f"{stem}-字级时间轴.json").write_text(json.dumps(
            {"words": [{"word": w["w"], "start": round(w["s"] / a.speed, 3), "end": round(w["e"] / a.speed, 3)}
                       for w in got]}, ensure_ascii=False), encoding="utf-8")
        report(out / f"{stem}-剪辑报告.md", video, duration, final_len, m, a, spans, cuts, dropped, keep,
               notes, left, got, a.speed)
    except (OSError, ValueError, KeyError, RuntimeError, json.JSONDecodeError, subprocess.TimeoutExpired) as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    print(f"原片 {duration:.1f}s → 成片 {final_len:.1f}s · 剪口误 {len(cuts)} 处 · 自动修正 {len(notes)} 处"
          f" · 待人工听 {len(left)} 处 · 响度 {m['input_i']} → {a.lufs:g} LUFS")
    for n in notes:
        print("  修正：" + n)
    print(f"✓ {final}")
    return 0


if __name__ == "__main__":
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
