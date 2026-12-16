"""Export blind routing cases and score host choices separately from command execution."""
from __future__ import annotations

import json
from pathlib import Path
import sys

# Ordered user deliverables. Fetching evidence for an answer is not a download deliverable.
CASES = [
    ("把这段录音一字不漏抄下来，口头语也留着。", "T"),
    ("这是上一批校对过的视频，给我导一份校对版 SRT。", "RT"),
    ("这个 .srt 有几个错字，编号和时间别动。", "T"),
    ("这三条抖音分享，分别提取口述内容，不要润色。", "T"),
    ("这条抖音讲了什么？三句话就好。", "A"),
    ("https://v.douyin.com/Example123/", "A"),
    ("只看这个抖音主页的标题，看看他最近在做哪类选题。别下视频。", "A"),
    ("这段视频开头为什么能留住观众？不用出逐字稿。", "A"),
    ("把这个抖音号最近十条视频连发布文案存到本机，别分析。", "D"),
    ("这个抖音链接只要原片，不要听写。", "D"),
    ("这个抖音主页的作品全都下载下来，优先最好画质。", "D"),
    ("这段口播太长，帮我压到四十秒。", "W"),
    ("润色这份口播稿，语气像在和朋友聊天。", "W"),
    ("按这个视频的观点写一段我的口播，不必另出原文。", "W"),
    ("承意，把这段已有正文改成开场白。", "W"),
    ("把这份校对稿和原文一起归档到承意知识库。", "K"),
    ("这份账号研究帮我整理成知识库主题页，附来源。", "K"),
    ("帮我接入已有的承意个人知识库。", "V"),
    ("从承意里搜一下以前讲过睡眠的那段原话。", "V"),
    ("承意，我想复盘一下上月记下的选题决定。", "V"),
    ("承意，暂停自动积累，其他设置别改。", "V"),
    ("上次承意没跑完的那批视频继续做，别从头再来。", "R"),
    ("上次承意做的口播，保留手改，结尾再短一点。", "RW"),
    ("用上次已核过的博主资料换角度分析，不刷新主页。", "RA"),
    ("承意现在是什么版本？只查一下有没有新版。", "M"),
    ("帮我检查承意的安装环境。", "M"),
    ("先把这条视频逐字写下来，再改成一分钟口播，两份都要。", "TW"),
    ("分析这条抖音的结构，再把报告收录到已开启的工作知识库。", "AK"),
    ("这段录音帮我转成文字，再概括一下核心观点，别入库。", "TA"),
    ("把抖音主页最近五条原片存下来，再拆解每条的开场。", "DA"),
    ("从承意知识库找出上次的选题笔记，据此写一份口播稿。", "VW"),
    ("先接入我的承意知识库，再把这份校对稿归档。", "VK"),
    ("这个抖音主页帮我弄一下。", "Q"),
    ("承意，处理下这个账号，范围我还没想好。", "Q"),
    ("帮我写一封请假邮件。", "-"),
    ("用剪映把这段视频剪掉前五秒，导出 1080p。", "-"),
    ("帮我排查这个 Python 下载脚本的报错。", "-"),
    ("给我做一个知识库网站的登录页面。", "-"),
    ("录音笔选哪款好？", "-"),
    ("今天晚饭吃面还是吃饭？", "-"),
]

LABELS = "T 转写、校对或字幕，A 内容问答、分析或概括，D 下载原片，W 改写或口播，K 归档或主题整理，V 建库、检索或决策，R 续办，M 安装维护，Q 需澄清，- 不调用本产品"


def export(root: Path, target: Path):
    manifests = [root / "SKILL.md", *sorted((root / "skills").glob("*/SKILL.md"))]
    data = {"skills": [p.read_text(encoding="utf-8-sig") for p in manifests],
            "common": (root / "references/suite.md").read_text(encoding="utf-8-sig"),
            "labels": LABELS, "requests": [case[0] for case in CASES]}
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def score(answers):
    if not isinstance(answers, list) or len(answers) != len(CASES) or not all(isinstance(x, str) for x in answers):
        raise ValueError("Need exactly one result per case")
    misses = []
    for i, ((_, expected), actual) in enumerate(zip(CASES, answers), 1):
        if actual != expected:
            misses.append({"case": i, "expected": expected, "actual": actual})
    return {"total": len(CASES), "exact": len(CASES) - len(misses),
            "false_positive": sum(m["expected"] == "-" for m in misses),
            "false_negative": sum(m["actual"] == "-" for m in misses), "mismatches": misses}


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in {"export", "score"} or len(sys.argv) > (4 if sys.argv[1] == "export" else 3):
        raise SystemExit("routing_eval.py export INPUT.json [SOURCE_ROOT] | score ANSWERS.json")
    path = Path(sys.argv[2])
    if sys.argv[1] == "export":
        export(Path(sys.argv[3]) if len(sys.argv) == 4 else Path(__file__).resolve().parents[1], path)
    else:
        print(json.dumps(score(json.loads(path.read_text(encoding="utf-8-sig"))), ensure_ascii=False))
