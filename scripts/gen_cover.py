#!/usr/bin/env python3
"""
封面生图：3D 黏土风竖版 / 横版封面，中文大字直接画进图里（阿里云百炼 qwen-image 直出）。

封面和正片分开做：正片是扁平 UI 窗口，封面是单独生成的黏土 3D 物件 + 两行大字。

用法:
  python gen_cover.py --out-dir cover --title "27 张发票" --subtitle "5 分钟一张没填" --scene 发票
  python gen_cover.py ... --scene "画面下方中央：一台复古打字机……"   # 自己写主体画面
  python gen_cover.py ... --print-prompt                            # 只打印提示词，拿去别的生图工具用

API Key：环境变量 DASHSCOPE_API_KEY，或 ~/.bailian/config.json 里的 {"api_key": "sk-..."}。
"""
import argparse, json, os, subprocess, sys, time, urllib.request
from pathlib import Path

API = "https://dashscope.aliyuncs.com/api/v1/services/aigc/text2image/image-synthesis"
TASK = "https://dashscope.aliyuncs.com/api/v1/tasks/"
RATIOS = {"3x4": (1080, 1440), "4x3": (1440, 1080), "9x16": (1080, 1920)}

STYLE = ("3D 黏土风格（claymation）{orient}封面插画，奶油米白色渐变背景，柔和摄影棚灯光，"
         "浅蓝与淡紫的柔和阴影。{scene}画面上方居中两行大标题文字："
         "第一行「{title}」，深蓝灰色超粗黑体 3D 立体字；"
         "第二行「{subtitle}」，芥黄色超粗黑体 3D 立体字。"
         "四周点缀淡粉色和淡紫色的小星形与圆点装饰。构图干净，留白充足，可爱高级感，高清细节。")
SCENES = {
    "发票": "画面下方中央：一摞整齐的杏黄色发票卡片用芥黄色纸带捆扎，旁边立着一个蓝色复古小闹钟和一枚金色硬币，放在浅蓝色圆形黏土底座上。",
    "文档": "画面下方中央：一摞整齐的米白色文档卡片用芥黄色纸带捆扎，旁边立着一个蓝色复古小闹钟和一支金色铅笔，放在浅蓝色圆形黏土底座上。",
    "通用": "画面下方中央：几个圆角立体卡片叠放成一摞，旁边立着一个蓝色复古小闹钟和一枚金色圆币，放在浅蓝色圆形黏土底座上。",
    "小程序": "画面下方中央：一块竖立的圆角智能手机屏幕，屏幕里浮出三个层层叠出的米白色应用窗口卡片，"
              "窗口上有蓝和芥黄的小方块按钮；手机旁边立着一个蓝色复古小闹钟和一枚金色圆币，"
              "一起放在浅蓝色圆形黏土底座上。",
    "对比": "画面下方中央：左右并排两个圆角立体物件，左边是厚厚一摞米白色卡片，右边是薄薄一张蓝色卡片，"
            "中间立着一个蓝色复古小闹钟，一起放在浅蓝色圆形黏土底座上。",
}


def prompt_for(ratio, scene, title, subtitle):
    scene = SCENES.get(scene, scene).strip()
    if not scene.endswith(("。", "！", "？")):
        scene += "。"
    return STYLE.format(orient="横版" if ratio == "4x3" else "竖版", scene=scene, title=title, subtitle=subtitle)


def api_key():
    key = os.environ.get("DASHSCOPE_API_KEY")
    cfg = Path.home() / ".bailian" / "config.json"
    if not key and cfg.is_file():
        key = json.loads(cfg.read_text(encoding="utf-8")).get("api_key")
    if not key:
        sys.exit("✗ 没有百炼 API Key：设置环境变量 DASHSCOPE_API_KEY，或用 --print-prompt 拿提示词去别的生图工具")
    return key


def fit(src, dst, size):
    """出图常差几个像素（如 1088×1440），等比铺满后居中裁到精确尺寸。"""
    w, h = size
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf",
                        f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}", "-q:v", "2", str(dst)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit(f"✗ 裁图失败：{r.stderr[-300:]}")


def main():
    ap = argparse.ArgumentParser(description="黏土风封面生图")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--title", required=True, help="第一行大字，和视频主标题一致，6 字左右")
    ap.add_argument("--subtitle", required=True, help="第二行大字，8 字以内")
    ap.add_argument("--scene", default="通用", help=f"预设（{' / '.join(SCENES)}）或自己写的一句主体画面描述")
    ap.add_argument("--ratios", default="3x4,4x3", help="要生成的画幅，逗号分隔（默认竖 + 横）")
    ap.add_argument("--print-prompt", action="store_true", help="只打印提示词，不调用生图")
    a = ap.parse_args()

    ratios = [r.strip() for r in a.ratios.split(",") if r.strip()]
    bad = [r for r in ratios if r not in RATIOS]
    if bad:
        sys.exit(f"✗ 画幅只能是 {list(RATIOS)}，收到 {bad}")
    if a.print_prompt:
        for r in ratios:
            print(f"[{r} · {RATIOS[r][0]}×{RATIOS[r][1]}]\n{prompt_for(r, a.scene, a.title, a.subtitle)}\n")
        return

    key = api_key()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 国内直连，绕开代理
    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for r in ratios:
        w, h = RATIOS[r]
        body = json.dumps({"model": "qwen-image", "input": {"prompt": prompt_for(r, a.scene, a.title, a.subtitle)},
                           "parameters": {"size": f"{w}*{h}", "n": 1}}).encode()
        req = urllib.request.Request(API, data=body, method="POST", headers={
            "Authorization": "Bearer " + key, "Content-Type": "application/json", "X-DashScope-Async": "enable"})
        tid = json.load(opener.open(req, timeout=60))["output"]["task_id"]
        for _ in range(90):
            rq = urllib.request.Request(TASK + tid, headers={"Authorization": "Bearer " + key})
            d = json.load(opener.open(rq, timeout=30))["output"]
            if d["task_status"] in ("SUCCEEDED", "FAILED"):
                break
            time.sleep(4)
        if d["task_status"] != "SUCCEEDED":
            sys.exit(f"✗ {r} 生图失败：{json.dumps(d, ensure_ascii=False)[:300]}")
        raw = out_dir / f"cover-{r}-raw.png"
        with opener.open(d["results"][0]["url"], timeout=120) as resp:
            raw.write_bytes(resp.read())
        out = out_dir / f"cover-{r}.jpg"
        fit(raw, out, (w, h))
        raw.unlink()
        print(f"✓ {r}  {out}  {w}×{h}")


if __name__ == "__main__":
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    main()
