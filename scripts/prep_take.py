#!/usr/bin/env python3
"""
提示词卡片视频 · 口播素材预处理

手机口播原片 → 剪掉口误、压短长停顿 → 圆框人像（face.mp4）+ 响度标准化的声音（vo.m4a）。
刀口对齐到视频帧，声音每个刀口加 8ms 淡入淡出，防止爆音和音画漂移。

用法:
  python prep_take.py --video 原片.MP4 --crop 0,300,1080 --plan plan.json --out-dir job/

plan.json:
  {"cuts": [[7.67, 7.99], ...],        # 要删掉的区间（原片秒数）
   "pause_max": 0.35, "pause_keep": 0.24,  # 超过 pause_max 的静音压到 pause_keep
   "end": 53.1}                         # 可选：在这里结束
"""
import argparse, json, math, subprocess, sys, tempfile, wave
from pathlib import Path

import numpy as np

FADE = 0.008
SILENCE_DB = -45.0


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise RuntimeError(f"命令失败：{' '.join(cmd[:6])}…\n{r.stderr[-1500:]}")
    return r


def probe(video):
    r = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=r_frame_rate,width,height:format=duration", "-of", "json", str(video)])
    info = json.loads(r.stdout)
    num, den = map(int, info["streams"][0]["r_frame_rate"].split("/"))
    return num / den, float(info["format"]["duration"]), info["streams"][0]["width"], info["streams"][0]["height"]


def silences(video, tmp):
    """找出所有低于 SILENCE_DB 的静音段（20ms 分辨率）。"""
    wav = Path(tmp) / "mono.wav"
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", str(wav)])
    with wave.open(str(wav)) as w:
        sr = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    hop = int(0.02 * sr)
    n = len(x) // hop
    db = 20 * np.log10(np.sqrt((x[:n * hop].reshape(n, hop) ** 2).mean(1)) + 1e-9)
    spans, start = [], None
    for i, quiet in enumerate(db < SILENCE_DB):
        if quiet and start is None:
            start = i
        elif not quiet and start is not None:
            spans.append((start * 0.02, i * 0.02))
            start = None
    if start is not None:
        spans.append((start * 0.02, n * 0.02))
    return spans


def keep_segments(duration, plan, quiet, fps):
    end = min(float(plan.get("end", duration)), duration)
    drop = [tuple(map(float, c)) for c in plan.get("cuts", [])]
    pmax, pkeep = float(plan.get("pause_max", 0.35)), float(plan.get("pause_keep", 0.24))
    for a, b in quiet:
        if 0 < a and b < end and b - a > pmax:
            drop.append((a + pkeep / 2, b - pkeep / 2))
    snap = lambda t: round(round(t * fps) / fps, 6)
    drop = sorted((snap(a), snap(b)) for a, b in drop if b > a)
    merged = []
    for a, b in drop:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    keep, cur = [], 0.0
    for a, b in merged:
        if a > cur:
            keep.append((cur, a))
        cur = max(cur, b)
    if cur < snap(end):
        keep.append((cur, snap(end)))
    return [(a, b) for a, b in keep if b - a >= 1 / fps], merged


def concat(video, keep, fps, tmp, vf=""):
    """按保留段剪开再拼接：视频帧对齐，声音每个刀口淡入淡出。vf 是每段追加的视频滤镜。"""
    parts, labels = [], []
    for i, (a, b) in enumerate(keep):
        d = b - a
        parts.append(f"[0:v]trim=start={a}:end={b},setpts=PTS-STARTPTS{vf},fps={fps}[v{i}]")
        parts.append(f"[0:a]atrim=start={a}:end={b},asetpts=PTS-STARTPTS,"
                     f"afade=t=in:d={FADE},afade=t=out:st={max(d - FADE, 0):.6f}:d={FADE}[a{i}]")
        labels.append(f"[v{i}][a{i}]")
    parts.append("".join(labels) + f"concat=n={len(keep)}:v=1:a=1[v][a]")
    graph = Path(tmp) / "graph.txt"
    graph.write_text(";\n".join(parts), encoding="utf-8")
    raw = Path(tmp) / "cut.mov"
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-filter_complex_script", str(graph),
         "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p",
         "-c:a", "pcm_s16le", str(raw)])
    return raw


def loudnorm(src, pre="highpass=f=70", lufs=-14):
    """两遍 loudnorm：先测，再按测量值线性归一。返回（整条音频滤镜，测量值）。"""
    head = f"{pre}," if pre else ""
    r = run(["ffmpeg", "-y", "-hide_banner", "-i", str(src), "-vn", "-af",
             f"{head}loudnorm=I={lufs}:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"])
    m = json.loads(r.stderr[r.stderr.rindex("{"):r.stderr.rindex("}") + 1])
    return (f"{head}loudnorm=I={lufs}:TP=-1.5:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
            f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}"
            ":linear=true"), m


def render(video, keep, crop, size, fps, out_video, out_audio, tmp):
    x, y, s = crop
    raw = concat(video, keep, fps, tmp, f",crop={s}:{s}:{x}:{y},scale={size}:{size}:flags=lanczos")
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-an", "-c:v", "copy", str(out_video)])
    ln, m = loudnorm(raw)
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-vn", "-af", ln, "-ar", "44100",
         "-c:a", "aac", "-b:a", "192k", str(out_audio)])
    return m


def main(argv=None):
    ap = argparse.ArgumentParser(description="口播素材预处理")
    ap.add_argument("--video", required=True)
    ap.add_argument("--crop", required=True, help="x,y,边长（原片像素）")
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--size", type=int, default=720)
    a = ap.parse_args(argv)
    try:
        video, out = Path(a.video), Path(a.out_dir)
        crop = tuple(int(v) for v in a.crop.split(","))
        plan = json.loads(Path(a.plan).read_text(encoding="utf-8"))
        fps, duration, w, h = probe(video)
        if len(crop) != 3 or crop[0] < 0 or crop[1] < 0 or crop[0] + crop[2] > w or crop[1] + crop[2] > h:
            raise ValueError(f"裁切框 {crop} 超出画面 {w}×{h}")
        out.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            keep, dropped = keep_segments(duration, plan, silences(video, tmp), fps)
            m = render(video, keep, crop, a.size, fps, out / "face.mp4", out / "vo.m4a", tmp)
    except (OSError, ValueError, KeyError, RuntimeError, json.JSONDecodeError) as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    total = sum(b - a for a, b in keep)
    (out / "edl.json").write_text(json.dumps({"source": str(video), "crop": crop, "fps": fps,
                                               "keep": keep, "dropped": dropped}, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
    print(f"原片 {duration:.2f}s → 剪后 {total:.2f}s（删 {len(dropped)} 处，保留 {len(keep)} 段）· 原响度 {m['input_i']} LUFS → -14")
    for a, b in dropped:
        print(f"  删 {a:6.2f}–{b:6.2f}  ({b - a:.2f}s)")
    print(f"✓ {out / 'face.mp4'} · {out / 'vo.m4a'} · {out / 'edl.json'}")
    return 0


if __name__ == "__main__":
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
