#!/usr/bin/env python3
"""
Paraformer 中文逐字转写（FunASR）：比 whisper 的字级时间准，也更会写出「嗯、呃」这类语气词。
要在装了 torch + funasr 的 Python 里跑，auto_koubo.py 会用 find_python() 自动找到它。

用法: <装了 funasr 的 python> asr_paraformer.py 音频16k.wav 输出.json
输出: {"words": [{"word": "目", "start": 0.03, "end": 0.19}, ...]}
"""
import json, os, subprocess, sys
from pathlib import Path

os.environ.setdefault("MODELSCOPE_LOG_LEVEL", "40")


def find_python():
    """找一个能 import funasr 的 Python：环境变量 FUNASR_PYTHON → 当前 Python → ~/.venvs/funasr。"""
    venv = Path.home() / ".venvs" / "funasr"
    cands = [os.environ.get("FUNASR_PYTHON"), sys.executable,
             venv / "bin" / "python", venv / "Scripts" / "python.exe"]
    for c in cands:
        if c and Path(c).is_file():
            r = subprocess.run([str(c), "-c", "import funasr"], capture_output=True)
            if r.returncode == 0:
                return str(c)
    return None


def main(wav, out):
    from funasr import AutoModel
    model = AutoModel(model="paraformer-zh", vad_model="fsmn-vad", disable_update=True, disable_pbar=True, log_level="ERROR")
    words = []
    for r in model.generate(input=wav, batch_size_s=300):
        tokens, stamps = r.get("text", "").split(), r.get("timestamp", [])
        if len(tokens) != len(stamps):
            raise SystemExit(f"字数 {len(tokens)} 和时间戳 {len(stamps)} 对不上")
        words += [{"word": t, "start": round(a / 1000, 3), "end": round(b / 1000, 3)} for t, (a, b) in zip(tokens, stamps)]
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"words": words}, f, ensure_ascii=False)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__.strip().splitlines()[-2])
    main(sys.argv[1], sys.argv[2])
