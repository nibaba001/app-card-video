#!/usr/bin/env python3
"""
人像圆框定位：抽几帧做肤色检测，算出人脸重心，给出正方形裁切参数。

竖屏自拍视频要挖 Ø358 的圆形小窗，硬裁容易把脸切掉。这个脚本按肤色分布
自动定裁切框（避开底部烧录字幕），输出可直接喂给 prep_take.py 的 --crop。

用法:
  python find_face.py 原片.mp4                 # 打印建议的 --crop 参数
  python find_face.py 原片.mp4 --size 960      # 指定正方形边长（默认 960）
  python find_face.py 原片.mp4 --bottom 1400   # 底部烧录字幕起始 y，裁切区不越过它

原理: ffmpeg 抽帧缩到 216×384 → RGB 肤色掩码 → 按命中次数加权求重心
"""
import argparse, json, subprocess, sys
import numpy as np


def sample(video, t, w=216, h=384):
    r = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(t), "-i", video, "-frames:v", "1",
         "-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True)
    if not r.stdout:
        return None
    a = np.frombuffer(r.stdout, np.uint8).reshape(h, w, 3).astype(int)
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    mx, mn = a.max(2), a.min(2)
    skin = (R > 95) & (G > 40) & (B > 20) & ((mx - mn) > 15) & (np.abs(R - G) > 15) & (R > G) & (R > B)
    return skin.astype(float)


def main():
    ap = argparse.ArgumentParser(description="肤色检测定位人脸 → 正方形裁切参数")
    ap.add_argument("video")
    ap.add_argument("--size", type=int, default=960, help="正方形边长（默认 960）")
    ap.add_argument("--bottom", type=int, default=0, help="底部烧录字幕起始 y，原图坐标")
    ap.add_argument("--samples", type=int, default=4, help="抽几帧取平均（默认 4）")
    a = ap.parse_args()

    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
         "-of", "json", a.video], capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        info = json.loads(r.stdout)
        dur = float(info["format"]["duration"])
        a.w, a.h = int(info["streams"][0]["width"]), int(info["streams"][0]["height"])
    except (ValueError, KeyError, IndexError):
        sys.exit("✗ 读不出时长和画面尺寸，检查文件")
    if a.size > min(a.w, a.h):
        sys.exit(f"✗ --size {a.size} 比画面 {a.w}×{a.h} 还大，改小一点")

    W, H = 216, 384
    acc = np.zeros((H, W))
    for k in range(a.samples):
        t = dur * (k + 0.5) / a.samples
        m = sample(a.video, t)
        if m is not None:
            acc += m
    ys, xs = np.where(acc > 0)
    if not len(ys):
        sys.exit("✗ 没检测到肤色，确认是真人出镜的自拍素材")

    cx = int(np.average(xs, weights=acc[ys, xs]))
    up = ys < H * 0.55                      # 人脸通常在上半部
    if up.sum():
        cy = int(np.average(ys[up], weights=acc[ys[up], xs[up]]))
    else:
        cy = int(np.average(ys, weights=acc[ys, xs]))
    fx, fy = cx * a.w // W, cy * a.h // H

    lo, hi = 0, a.h - a.size               # 裁切框 y 的合法范围
    if a.bottom:
        hi = min(hi, max(a.size, a.bottom - a.size))
    s = a.size
    x0 = min(max(0, fx - s // 2), a.w - s)
    y0 = min(max(lo, fy - s // 2), hi)
    print(f"人脸重心 (原图): x={fx} y={fy}")
    print(f"--crop {x0},{y0},{s}    # {s}×{s} 居中于人脸，越界已自动收")
    for i in range(8):
        band = acc[i * H // 8:(i + 1) * H // 8, :].sum() / max(acc.sum(), 1)
        if band > 0.01:
            print(f"   肤色带 {i}  y {i * a.h // 8}–{(i + 1) * a.h // 8}: {band:.0%}")


if __name__ == "__main__":
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    main()
