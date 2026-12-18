# -*- coding: utf-8 -*-
"""零依赖选择题题解自动质检脚本。

支持检查两种格式：
1. JSON 文件：数组或 {"questions": [...]}，每题含 qid/type/options/answer/solution
2. Markdown 文件：以 `## Qxxx`（或 `## 第x题`）分题，含选项、`**答案：**` 与正文解析

用法：
  python scripts/check_choice_solution.py examples/02_四大题型标杆定稿_12例.md
  python scripts/check_choice_solution.py my_questions.json
"""

import json
import re
import sys
from pathlib import Path

TRUNCATED_ENDINGS = (
    "故", "于是", "因此", "所以", "可得", "即", "因为", "由于",
    "作成矩阵", "化简得", "代入得", "求导得", "从而", "进而",
)

SINGLE_SHORT_WARN = 60
MULTI_SHORT_WARN = 80


def strip_answer_header(sol: str) -> str:
    """剔除题解开头重复的答案段，仅计实质解析字符数。"""
    lines = sol.strip().splitlines()
    out = []
    skipping_answer = False
    for idx, line in enumerate(lines):
        s = line.strip()
        if idx == 0 and re.match(r"^\*{0,2}答案[：:]", s):
            skipping_answer = True
            continue
        if skipping_answer:
            if not s or re.match(r"^[A-H][\.、\s]", s):
                continue
            skipping_answer = False
        s = re.sub(r"^\*{0,2}解析[：:]\*{0,2}\s*", "", s)
        out.append(s)
    return "\n".join(out).strip()


def check_latex_balance(text: str):
    """检查 $$...$$ 与 $...$ 是否成对闭合（忽略代码块内与转义 \\$）。"""
    # 移除围栏代码块与行内代码
    cleaned = re.sub(r"```[\s\S]*?```", "", text)
    cleaned = re.sub(r"`[^`\n]+`", "", cleaned)
    cleaned = cleaned.replace(r"\$", "")

    issues = []
    dd_count = len(re.findall(r"\$\$", cleaned))
    if dd_count % 2 != 0:
        issues.append(f"块级公式 $$ 数量为奇数 ({dd_count})，存在未闭合")

    no_dd = re.sub(r"\$\$[\s\S]*?\$\$", "", cleaned)
    d_count = no_dd.count("$")
    if d_count % 2 != 0:
        issues.append(f"行内公式 $ 数量为奇数 ({d_count})，存在未闭合")
    return issues


def extract_explicit_answer(sol: str):
    """提取解析开头显式标注的答案字母集合（如有）。"""
    m = re.search(r"^\s*\*{0,2}答案[：:]\*{0,2}\s*([^\n]+)", sol, re.M)
    if not m:
        return None
    head = m.group(1)
    # 常见写法：C / C.xxx / A、B、C / ABD
    m_single = re.match(r"^([A-H])(?:\s*[\.。、,，\s]|$)", head.strip())
    letters = re.findall(r"(?<![A-Za-z])([A-H])(?![A-Za-z])", head)
    if re.fullmatch(r"[A-H]+", head.strip()):
        letters = list(head.strip())
    elif m_single and len(head.strip()) > 3 and "." in head[:3]:
        letters = [m_single.group(1)]
    return sorted(set(letters)) if letters else None


def normalize_answer(ans):
    if isinstance(ans, list):
        raw = "".join(str(x) for x in ans)
    else:
        raw = str(ans or "")
    return sorted(set(re.findall(r"[A-H]", raw.upper())))


def audit_question(item: dict):
    qid = str(item.get("qid") or (f"T{item['no']}" if item.get("no") is not None else "UNKNOWN"))
    qtype = str(item.get("type") or "").lower()
    ans = normalize_answer(item.get("answer"))
    sol = str(item.get("solution") or "").strip()
    options = item.get("options") or []
    is_multi = (qtype in ("multi", "multiple", "多选")) or len(ans) > 1

    errors = []
    warns = []

    if not sol:
        errors.append("题解为空")
        return qid, errors, warns

    body = strip_answer_header(sol)
    compact_len = len(re.sub(r"\s+", "", body))

    if compact_len == 0:
        errors.append("只有答案段，缺少实质解析正文")

    # 检查句末是否停在连接词
    tail = body.rstrip("：:，, ")
    for bad in TRUNCATED_ENDINGS:
        if tail.endswith(bad):
            errors.append(f"疑似推导截断：句末停在「{bad}」")
            break

    # 检查 LaTeX 公式闭合
    for err in check_latex_balance(sol):
        errors.append(err)

    # 检查选项范围与显式答案一致
    if options:
        valid_letters = {chr(ord("A") + i) for i in range(len(options))}
        for a in ans:
            if a not in valid_letters:
                errors.append(f"标准答案字母 {a} 超出选项范围 {sorted(valid_letters)}")

    explicit = extract_explicit_answer(sol)
    if ans and explicit and explicit != ans:
        errors.append(f"解析开头显式答案 {''.join(explicit)} 与标准答案 {''.join(ans)} 不一致")

    # 检查多选题是否逐项覆盖选项字母
    if is_multi and options:
        opt_letters = [chr(ord("A") + i) for i in range(len(options))]
        missing_opts = [
            ch for ch in opt_letters
            if not re.search(rf"(?<![A-Za-z]){ch}(?![A-Za-z])", body)
        ]
        if missing_opts:
            warns.append(f"多选题正文未显式提及选项 {','.join(missing_opts)}，请人工核对是否逐项给出依据")

    # 短文本预警（仅 WARN，不直接判错，因简洁定义题可能已足够清楚）
    threshold = MULTI_SHORT_WARN if is_multi else SINGLE_SHORT_WARN
    if 0 < compact_len < threshold:
        kind = "多选" if is_multi else "单选"
        warns.append(f"{kind}正文仅 {compact_len} 字符（<{threshold} 预警线），请确认未跳步且已排除主要干扰项")

    return qid, errors, warns


def parse_markdown(path: Path):
    text = path.read_text(encoding="utf-8")
    sections = re.split(r"(?m)^##\s+", text)
    items = []
    for sec in sections[1:]:
        lines = sec.splitlines()
        title = lines[0].strip()
        m_qid = re.search(r"\b(Q\d+|第?\d+题)\b", title)
        qid = m_qid.group(1) if m_qid else title[:24]
        body = "\n".join(lines[1:])

        # 提取类型与答案
        qtype = "multi" if ("多选" in title) else ("single" if "单选" in title else "")
        ans = []
        m_ans = re.search(r"^\s*\*{0,2}答案[：:]\*{0,2}\s*([^\n]+)", body, re.M)
        if m_ans:
            ans = extract_explicit_answer(m_ans.group(0)) or []
        else:
            m_t_ans = re.search(r"[·|｜]\s*([A-H](?:[、,，\s]*[A-H])*)\s*$", title)
            if m_t_ans:
                ans = normalize_answer(m_t_ans.group(1))

        # 提取选项列表
        opts = re.findall(r"(?m)^(?:\*\*([A-H])\.\*\*|-\s*([A-H])[\.\s、])\s*(.+)$", body)
        options = [o[2] for o in opts]

        # 提取解析段（优先取「### 标杆题解 / ### 建议稿 / ### 解析」，否则取「**答案：**」起至段末）
        m_sol = re.search(r"(?ms)^###\s*(?:标杆题解|建议稿|标准解析|解析|题解)\s*\n(.*)", body)
        if m_sol:
            sol = m_sol.group(1).strip()
        elif m_ans:
            sol = body[m_ans.start():].strip()
        else:
            sol = ""

        if sol or options or ans:
            items.append({"qid": qid, "type": qtype, "answer": ans, "options": options, "solution": sol})
    return items


def load_items(path: Path):
    if path.suffix.lower() == ".json":
        obj = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(obj, list):
            return obj
        if isinstance(obj, dict):
            return obj.get("questions") or obj.get("items") or list(obj.values())
        raise ValueError("Unsupported JSON structure")
    return parse_markdown(path)


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: python scripts/check_choice_solution.py <file.md|file.json> [...]")
        return 2

    total_q = 0
    total_err = 0
    total_warn = 0

    for arg in sys.argv[1:]:
        p = Path(arg)
        if not p.exists():
            print(f"[ERROR] File not found: {p}")
            return 1
        items = load_items(p)
        print(f"=== Checking {p} ({len(items)} questions) ===")
        for it in items:
            total_q += 1
            qid, errs, warns = audit_question(it)
            total_err += len(errs)
            total_warn += len(warns)
            for e in errs:
                print(f"  [ERROR] {qid}: {e}")
            for w in warns:
                print(f"  [WARN]  {qid}: {w}")

    verdict = "PASS" if total_err == 0 else "FAIL"
    print(f"\nSUMMARY: checked={total_q} | ERROR={total_err} | WARN={total_warn} | VERDICT={verdict}")
    return 0 if total_err == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
