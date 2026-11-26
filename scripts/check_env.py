#!/usr/bin/env python3
"""
环境自检：第一次用这个技能先跑一遍，缺什么按提示装。

用法: python check_env.py
"""
import importlib.util, json, os, platform, shutil, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from asr_paraformer import find_python  # noqa: E402

WIN = platform.system() == "Windows"
MIRROR = "-i https://mirrors.aliyun.com/pypi/simple/"


def ver(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
        return (r.stdout or r.stderr).strip().splitlines()[0] if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return None


def main():
    rows, fixes = [], []

    def add(ok, name, detail, fix=None, must=True):
        rows.append(("✓" if ok else ("✗" if must else "–"), name, detail))
        if not ok and fix:
            fixes.append(f"[{name}] {fix}")

    py = f"{sys.executable}（{platform.python_version()}）"
    add(sys.version_info >= (3, 9), "Python ≥ 3.9", py, "装 Python 3.9 以上：https://www.python.org/downloads/")
    missing = [m for m in ("numpy", "fontTools", "brotli") if importlib.util.find_spec(m) is None]
    req = Path(__file__).resolve().parent.parent / "requirements.txt"
    add(not missing, "numpy / fontTools / brotli", "缺 " + "、".join(missing) if missing else "都在",
        f'"{sys.executable}" -m pip install -r "{req}" {MIRROR}')

    for tool in ("ffmpeg", "ffprobe"):
        add(bool(shutil.which(tool)), tool, ver([tool, "-version"]) or "没找到",
            "Windows：winget install Gyan.FFmpeg（装完重开终端）" if WIN else "Mac：brew install ffmpeg")
    node = ver(["node", "--version"])
    ok = bool(node) and int(node.lstrip("v").split(".")[0]) >= 18
    add(ok and bool(shutil.which("npx")), "Node.js ≥ 18 + npx", node or "没找到",
        "装 Node.js LTS：https://nodejs.org/zh-cn（国内可再执行 npm config set registry https://registry.npmmirror.com）")

    asr = find_python()
    venv = Path.home() / ".venvs" / "funasr"
    vpy = venv / ("Scripts/python.exe" if WIN else "bin/python")
    add(bool(asr), "语音识别 funasr", asr or "没找到装了 funasr 的 Python",
        f'"{sys.executable}" -m venv "{venv}"  然后  "{vpy}" -m pip install torch torchaudio funasr modelscope {MIRROR}'
        "（约 2GB；第一次转写会再从魔搭下载约 1GB 的中文模型）")

    cfg = Path.home() / ".bailian" / "config.json"
    has_key = bool(os.environ.get("DASHSCOPE_API_KEY")) or (
        cfg.is_file() and bool(json.loads(cfg.read_text(encoding="utf-8")).get("api_key")))
    add(has_key, "百炼 API Key（封面，可选）", "已配置" if has_key else "未配置",
        "要用 gen_cover.py 直接出封面才需要：设置环境变量 DASHSCOPE_API_KEY；"
        "不配也行，用 --print-prompt 拿提示词去别的生图工具", must=False)

    for mark, name, detail in rows:
        print(f"{mark} {name:28s} {detail}")
    if fixes:
        print("\n要补的：")
        for f in fixes:
            print("  " + f)
    need = [r for r in rows if r[0] == "✗"]
    print("\n" + ("✓ 环境齐了，可以开始做" if not need else f"还差 {len(need)} 项必需的，装好再跑一遍本脚本"))
    print(f"\n本机跑脚本用这个 Python：{sys.executable}")
    return 1 if need else 0


if __name__ == "__main__":
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
