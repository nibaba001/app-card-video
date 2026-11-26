#!/usr/bin/env python3
"""
写发布文案前，把工程里的硬事实抽出来：主标题、高亮词、笔记卡、时长、口播结尾。
文案由 AI 助手照着这份事实和下面的规则写，不凭空编。

用法: python copy_facts.py --project <工程目录>
"""
import argparse, json, re, sys
from pathlib import Path

RULES = """## 写文案的规则

三平台各一份：视频号（观点型，句子可以长）、抖音（口语化，前 3 秒抓人，句子短）、小红书（分三段带小标题，像笔记）。
每个平台：标题 + 2–3 条备选标题（标注类型：结构型 / 清单型 / 观点型 / 反差型 / 结论型……）+ 简介 + 话题（视频号 3 个、抖音 5 个、小红书 6 个）。

1. 标题里要有具体数字或反差，不要「很多」「教你如何」这种空词
2. 主标题和封面大字、视频第一屏标题保持一致，信息流里才对得上
3. 钩子和口播结尾那句话对齐，零门槛；不写「建议收藏」「点赞关注」
4. 只写视频里讲过的东西，不编功能、数据、收益
5. 文件开头先写四行摘要：成片、封面、钩子、这条最该打的点；结尾附发布时间建议"""


def main():
    ap = argparse.ArgumentParser(description="抽取写发布文案要用的工程事实")
    ap.add_argument("--project", required=True)
    a = ap.parse_args()
    p = Path(a.project)
    card = p / "job" / "card.json"
    if not card.is_file():
        sys.exit(f"✗ 找不到 {card}")
    cfg = json.loads(card.read_text(encoding="utf-8"))
    tl = sorted(p.glob("自动剪*/*-字级时间轴.json"), key=lambda f: f.stat().st_mtime)
    words = json.loads(tl[-1].read_text(encoding="utf-8"))["words"] if tl else []

    first = cfg["phases"][0]
    title = " / ".join(first["title"]) if first["type"] == "title" else first["title"]
    hl = []
    for ph in cfg["phases"]:
        for x in ph.get("paragraphs", []) + [it["text"] for it in ph.get("chat", [])]:
            hl += re.findall(r"\*\*(.+?)\*\*", x)
    lines = [f"# 发布文案素材 · {p.name}", "",
             f"- 主标题（第一屏）：{title}",
             f"- 副标题：{first.get('subtitle', '')}",
             f"- 栏目：{cfg.get('header', {}).get('right', '')}",
             f"- 高亮词（视频要人记住的）：{'、'.join(dict.fromkeys(hl)) or '（无）'}",
             f"- 笔记卡：{' / '.join(n['title'] for n in cfg['notes'])}",
             f"- 成片时长：{round(words[-1]['end'], 1)}s" if words else "- 成片时长：（没找到字级时间轴）",
             f"- 口播结尾：{''.join(cfg['captions'][-2:])}", "",
             "## 口播全文", "", "".join(cfg["captions"]), "", RULES, "",
             f"写好存到 {p / 'job' / '发布文案.md'}"]
    print("\n".join(lines))


if __name__ == "__main__":
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    main()
