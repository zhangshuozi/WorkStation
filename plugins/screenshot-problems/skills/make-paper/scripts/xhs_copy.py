"""OD copy format used by the OJ workbench's 场次「生成文案」."""
from datetime import date
import hashlib
import os
import re

from authoring import mcp_client
from authoring.workflows import od_score
from oj_format import exported_tags, split_tags


DIGITS = "零一二三四五六七八九"
INTRO = "🚨现在OD考试改革了，每周三和日晚上20:00~22:30一次机考，没有原题，每次都是新题～"
CORE_CODE = "🔔代码模式改为力扣那种核心代码模式，不再需要自己处理输入输出"
HASHTAGS = "🔖#算法 #华为机考 #华为OD #笔试 #华为面试 #面经 #面试题 #编程"
LATEX = {r"\le": "≤", r"\leq": "≤", r"\ge": "≥", r"\geq": "≥", r"\times": "×",
         r"\ldots": "…", r"\cdots": "…", r"\dots": "…", r"\in": "∈", r"\to": "→",
         r"\cdot": "·", r"\approx": "≈"}


def chinese_count(number):
    if number < 10:
        return DIGITS[number]
    if number < 20:
        return "十" + (DIGITS[number % 10] if number % 10 else "")
    if number < 100:
        return DIGITS[number // 10] + "十" + (DIGITS[number % 10] if number % 10 else "")
    return str(number)


def clean(text):
    text = " ".join(text.split())
    text = re.sub(r"^[#*\-+>\s]+", "", text)
    text = re.sub(r"^\d+\s*[.、)）]\s*", "", text)
    text = re.sub(r"\\[a-zA-Z]+", lambda match: LATEX.get(match[0], match[0]), text)
    text = re.sub(r"\\sqrt\{([^{}]*)\}", r"√(\1)", text)
    text = re.sub(r"\\sum(?:_\{[^{}]*\}|_[A-Za-z0-9])?", "Σ", text)
    text = re.sub(r"\\(max|min|log|gcd|exp)\b", r"\1", text)
    text = text.replace(r"\_", "_").replace("→ ", "→")
    text = re.sub(r"\\[a-zA-Z]+", "", text).replace("{", "").replace("}", "")
    for marker in ("$", "**", "__", "`"):
        text = text.replace(marker, "")
    return text.strip("“”\"'。；; ")


def solution_sentences(solution):
    heading = re.search(r"^##\s*解题思路\s*$", solution, re.M)
    if not heading:
        return []
    body = re.split(r"^##\s+", solution[heading.end():], maxsplit=1, flags=re.M)[0]
    body = re.sub(r"```.*?```", "", body, flags=re.S)
    list_item = r"^(?:[-*+]|\d+[.、)）])\s+"
    all_sentences, after_item = [], []
    seen_item = False
    for raw in body.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        seen_item |= bool(re.match(list_item, line))
        for part in re.split(r"(?<=[。！？])", re.sub(list_item, "", line)):
            part = part.strip()
            if len(part) >= 12 and part[-1] not in "：:；;，,":
                all_sentences.append(part)
                if seen_item:
                    after_item.append(part)
    return after_item or (all_sentences[1:] if len(all_sentences) > 1 else all_sentences)


def idea(files):
    base = clean(files.get("一句话.txt", "")[:4000]).rstrip("。；; ")
    if "。" in base:
        return base + "。"
    parts = [base] if base else []
    size = len(base)
    for sentence in solution_sentences(files["题解.md"][:40000]):
        sentence = clean(sentence).rstrip("。；; ")
        if len(sentence) < 8 or re.match(r"^(?:由参数|读入|输入|首先读|第一行|第二行)", sentence):
            continue
        if any(sentence[:12] in part or part[:12] in sentence for part in parts):
            continue
        if parts and size + len(sentence) > 200:
            break
        parts.append(sentence)
        size += len(sentence)
        if len(parts) == 3:
            break
    return "。".join(parts) + "。" if parts else "（没有题解，没能概括）"


def online_tags(receipt):
    key = os.environ.get("CF_API_KEY", "").strip()
    endpoint = hashlib.sha256(mcp_client.mcp_url().encode()).hexdigest()
    if not key or receipt.get("endpoint") != endpoint:
        return ""
    return ",".join(exported_tags(key, receipt["pid"]).get("ai", []))


def document(rows):
    exam = date.fromisoformat(rows[0]["date"])
    blocks = [f"{exam.month}月{exam.day}日华为OD机考{chinese_count(len(rows))}道题分享|题目+解析", INTRO]
    if all(row["mode"] == "leetcode" for row in rows):
        blocks.append(CORE_CODE)
    for row in rows:
        idx = row["index"]
        number = f"{idx}\ufe0f\u20e3" if idx < 10 else str(idx)
        tags = ",".join(split_tags(row["tags"].replace("、", ",")))
        blocks.append(f"第{number}题-({od_score(idx)}分)-{row['title']}（{tags}）：{row['idea']}")
    blocks.append(HASHTAGS)
    return "\n\n".join(blocks) + "\n"
