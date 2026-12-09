"""按场次把题目拼成公众号 markdown。

华为非 AI：题面只留样例 1，题解只留 Python。
华为 AI：写在前面用 AI 岗位导语；选择题只贴前 10 题题面；编程题按 wechat/README 收成摘要或原文，题解不写复杂度。
其他公司：通用导语。
"""
import json
import re
from pathlib import Path

from authoring.workflows import LEVEL_FILE, is_huawei_campus

_SAMPLE_HEADING = re.compile(r"^(#{1,6})[ \t]+样例[ \t]*(\d+|[一二三四五六七八九十])")
_CN_SAMPLE_NO = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_NON_PY_LANG_HEADING = re.compile(
    r"^(#{1,6})[ \t]+(?:JavaScript|TypeScript|Java|C\+\+|Cpp|Golang|Kotlin|Scala|Rust|PHP|Go|C#|C)(?:代码)?[ \t]*$",
    re.IGNORECASE,
)
_PYTHON_HEADING = re.compile(r"^#{1,6}[ \t]+Python(?:代码)?[ \t]*$", re.IGNORECASE | re.MULTILINE)
_CORRECT_HEAD = re.compile(r"^#{1,6}[ \t]+正确解法[ \t]*$")
# OJ 题解里自带的推广/分隔噪声
_NOISE = re.compile(r"(PC端刷题|手机端刷题|CodeFun2000\.com|塔子哥刷题宝)", re.IGNORECASE)


def _read(path: Path, limit=None) -> str:
    try:
        return path.read_text("utf-8-sig")[:limit]
    except OSError:
        return ""


def _fence_mask(lines):
    in_fence = False
    marker = ""
    mask = []
    for line in lines:
        stripped = line.lstrip()
        if not in_fence and (stripped.startswith("```") or stripped.startswith("~~~")):
            in_fence = True
            marker = stripped[:3]
            mask.append(True)
        elif in_fence and stripped.startswith(marker):
            mask.append(True)
            in_fence = False
            marker = ""
        else:
            mask.append(in_fence)
    return mask


def _skip_section(lines, mask, start, level):
    i = start + 1
    while i < len(lines):
        if not mask[i]:
            m = re.match(r"^(#{1,6})[ \t]+", lines[i])
            if m and len(m.group(1)) <= level:
                break
        i += 1
    return i


def _sample_no(token):
    return int(token) if token.isdigit() else _CN_SAMPLE_NO.get(token, 1)


def keep_first_sample(content: str) -> str:
    """题面只保留样例 1，样例 2 及之后整段删掉。"""
    if not content:
        return content
    text = content.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    mask = _fence_mask(lines)
    out, i = [], 0
    while i < len(lines):
        if not mask[i]:
            m = _SAMPLE_HEADING.match(lines[i])
            if m and _sample_no(m.group(2)) >= 2:
                i = _skip_section(lines, mask, i, len(m.group(1)))
                continue
        out.append(lines[i])
        i += 1
    return "\n".join(out).rstrip() + "\n"


def drop_brute_solution(solution: str) -> str:
    """华为双解：暴力段整段去掉，只留「# 正确解法」之后的正文。没有这段就原样返回。"""
    if not solution or "正确解法" not in solution:
        return solution
    text = solution.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    mask = _fence_mask(lines)
    for i, line in enumerate(lines):
        if not mask[i] and _CORRECT_HEAD.match(line):
            return "\n".join(lines[i + 1:]).lstrip("\n")
    return solution


def _clean_solution(text: str) -> str:
    """去掉 OJ 题解里自带的推广行、纯星号噪声行和 #code-switcher 标记。"""
    keep = []
    lines = text.split("\n")
    for line, inside in zip(lines, _fence_mask(lines)):
        if inside:
            keep.append(line)
            continue
        t = line.strip()
        if _NOISE.search(t) or "LeetCode Hot 100" in t:
            continue
        if t and re.fullmatch(r"[\\*\s]+", t):
            continue
        if re.fullmatch(r"#\s*code-switcher", t, re.IGNORECASE):
            continue
        keep.append(line)
    return "\n".join(keep)


def python_solution(text, name):
    # 旧题包在语言说明之后连续列出所有代码块。先独立取出 Python，再处理小节。
    fence = re.compile(r"^([ \t]*)(`{3,}|~{3,})([^\n]*)\n(.*?)^\1\2[ \t]*$", re.M | re.S)
    python = []
    def extract(match):
        label = match[3].strip().lower()
        if label in ("py", "python", "python3"):
            python.append("```python\n" + match[4] + "```")
        if label in ("py", "python", "python3", "java", "c++", "cpp", "c", "js", "javascript",
                     "go", "golang", "rust", "csharp", "typescript", "kotlin", "php", "scala"):
            return ""
        return match[0]
    prose = fence.sub(extract, text)
    # 实现说明由代码展现。保留各语言小节之外的推导。
    lines = prose.splitlines()
    mask = _fence_mask(lines)
    kept, i = [], 0
    while i < len(lines):
        if not mask[i] and _PYTHON_HEADING.fullmatch(lines[i]):
            i += 1
            continue
        if not mask[i] and _NON_PY_LANG_HEADING.match(lines[i]):
            i = _skip_section(lines, mask, i, len(lines[i]) - len(lines[i].lstrip("#")))
            continue
        kept.append(lines[i])
        i += 1
    if not python:
        raise ValueError(f"{name} 的题解缺 Python 实现")
    return "\n\n".join(["\n".join(kept).strip(), f"**{_CODE_LABEL}**", *python]).strip()


def _title_kv(prob: Path):
    kv = {}
    for index, line in enumerate(_read(prob / "标题.txt", 2000).splitlines()):
        if "：" in line:
            k, v = line.split("：", 1)
            kv[k.strip()] = v.strip()
        elif index == 0 and line.strip():
            kv["标题"] = line.strip()
    return kv


_NOTE_LINE = re.compile(
    r"^(?:#{1,6}[ \t]+)?(?:\*\*)?(?:样例)?说明(?:\*\*)?(?:[ \t]*$|[ \t]+|[：:])"
)
_BRIEF_CUT = re.compile(
    r"^(#{1,6})[ \t]+(?:公式说明|概念说明|补充说明|输入描述|输入格式|输出描述|输出格式|数据范围|约束)\b"
)
_COMPLEX_HEAD = re.compile(r"^(#{1,6})[ \t]+复杂度分析")
_MCQ_HEAD = re.compile(r"^(?:#{2,6}[ \t]+|\*\*)(\d+)[、.]\s*(.*?)(?:\*\*)?\s*$")
_SELECT_MARK = re.compile(r"^\{\{\s*(?:multi)?select\(\d+\)\s*\}\}\s*$")


def _cn_date(s: str) -> str:
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", (s or "").strip())
    if not m:
        return (s or "").strip()
    return f"{m.group(1)}年{int(m.group(2))}月{int(m.group(3))}日"


def _order(tasks):
    def idx(t):
        v = str(t["params"].get("index") or "").strip()
        return int(v) if v.isdigit() else 9999
    return sorted(tasks, key=lambda t: (idx(t), t["id"]))


def _drop_sample_note(content: str) -> str:
    """样例里的说明整段删掉，输入和输出留下。"""
    if not content:
        return content
    lines = content.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    mask = _fence_mask(lines)
    out, i = [], 0
    sample_level = None
    while i < len(lines):
        if not mask[i]:
            heading = re.match(r"^(#{1,6})[ \t]+", lines[i])
            if _SAMPLE_HEADING.match(lines[i]):
                sample_level = len(heading[1])
            elif heading and sample_level and len(heading[1]) <= sample_level:
                sample_level = None
            if sample_level and _NOTE_LINE.match(lines[i].strip()):
                i += 1
                while i < len(lines):
                    if not mask[i] and re.match(r"^#{1,6}[ \t]+", lines[i]):
                        break
                    i += 1
                continue
        out.append(lines[i])
        i += 1
    return "\n".join(out).rstrip() + "\n"


def _strip_complexity(text: str) -> str:
    if not text:
        return text
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    mask = _fence_mask(lines)
    out, i = [], 0
    while i < len(lines):
        if not mask[i]:
            m = _COMPLEX_HEAD.match(lines[i])
            if m:
                i = _skip_section(lines, mask, i, len(m.group(1)))
                continue
        out.append(lines[i])
        i += 1
    return "\n".join(out).rstrip() + "\n"


def _strip_oj_see(text: str) -> str:
    keep = []
    for line in (text or "").split("\n"):
        if "完整题面" in line and ("在线评测" in line or "OJ" in line):
            continue
        keep.append(line)
    return "\n".join(keep)


def _brief_statement(content: str) -> str:
    """改写场：题意摘要 + 样例 1 的输入输出。"""
    text = keep_first_sample(content or "")
    text = re.sub(r"^<!--.*?-->\s*", "", text, count=1, flags=re.S)
    lines = text.split("\n")
    mask = _fence_mask(lines)
    cut = sample_at = None
    for i, line in enumerate(lines):
        if mask[i]:
            continue
        if sample_at is None and _SAMPLE_HEADING.match(line):
            sample_at = i
        if cut is None and _BRIEF_CUT.match(line):
            cut = i
    if sample_at is None:
        head, sample = "\n".join(lines), ""
    else:
        head = "\n".join(lines[:sample_at])
        sample = "\n".join(lines[sample_at:])
    if cut is not None and (sample_at is None or cut < sample_at):
        head = "\n".join(lines[:cut])
    head = re.split(r"\n###[ \t]+\d+", head, maxsplit=1)[0].rstrip()
    head = re.sub(r"^#\s*题面\s*\n+", "", head).strip()
    sample = _drop_sample_note(sample).strip() if sample else ""
    parts = [p for p in (head, sample) if p]
    return ("\n\n".join(parts) + "\n") if parts else ""


def _full_statement(content: str) -> str:
    """原创模拟赛：题面按原文，只去掉样例 2 和样例说明。"""
    text = keep_first_sample(content or "")
    text = re.sub(r"^<!--.*?-->\s*", "", text, count=1, flags=re.S)
    text = re.sub(r"^#\s*题面\s*\n+", "", text)
    return _strip_oj_see(_drop_sample_note(text)).strip() + "\n"


def _is_choice(task, prob: Path) -> bool:
    p = task["params"]
    if p.get("kind") == "choice" or p.get("solution_mode") == "choice":
        return True
    return (prob / "选择题.json").is_file()


def is_mock(params):
    return str(params.get("source") or "").strip().lower() == "mock"


def _full_oj(task) -> bool:
    """华为原创模拟赛才保留完整编程题面。"""
    p = task["params"]
    src = str(p.get("source") or "").strip().lower()
    origin = str(p.get("origin") or "").strip().lower()
    return src in ("huawei", "mock") or origin == "huawei"


def _parse_mcq(statement: str):
    items, cur, in_fence = [], None, False
    for raw in (statement or "").splitlines():
        line = raw.rstrip()
        if line.startswith("```") or line.startswith("~~~"):
            in_fence = not in_fence
            continue
        m = None if in_fence else _MCQ_HEAD.match(line)
        if m:
            if cur:
                items.append(cur)
            stem = m.group(2).strip().rstrip("*").strip()
            cur = {"n": int(m.group(1)), "stem": stem, "options": []}
            continue
        if cur is None or in_fence:
            continue
        if line.startswith("## "):
            items.append(cur)
            cur = None
            continue
        if _SELECT_MARK.match(line.strip()):
            continue
        if line.startswith("- "):
            cur["options"].append(line[2:].strip())
    if cur:
        items.append(cur)
    return items


def _load_choice_items(prob: Path):
    path = prob / "选择题.json"
    if path.is_file():
        try:
            data = json.loads(path.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            data = None
        questions = (data or {}).get("questions") or []
        if questions:
            items = []
            for i, q in enumerate(questions, 1):
                items.append({
                    "n": q.get("no") or i,
                    "stem": str(q.get("stem") or "").strip(),
                    "options": [str(o).strip() for o in (q.get("options") or []) if str(o).strip()],
                })
            return items
    return _parse_mcq(_read(prob / "题面.md", 200000))


def _render_choices(items, heading="", limit=10) -> str:
    items = list(items or [])[:limit]
    title = (heading or "").strip() or "选择题（15*6分 + 5*12分,共150分）"
    if not title.startswith("#"):
        title = "# " + title
    title = re.sub(r"(?<!\\)\*", r"\\*", title)
    if not items:
        return title + "\n\n> （选择题题面稍后补上，完整题目请到网站查看）\n"
    blocks = [title, ""]
    for it in items:
        blocks.append(f"##### {it['n']}、{it['stem']}")
        blocks.append("")
        for opt in it["options"]:
            blocks.append(f"- {opt}")
        blocks.append("")
    return "\n".join(blocks).rstrip() + "\n"


def _short_name(title: str) -> str:
    t = re.sub(r"^第\s*\d+\s*题\s*[-—–:：]\s*", "", (title or "").strip())
    parts = [p.strip() for p in re.split(r"[：:]", t) if p.strip()]
    return parts[-1] if parts else t


def _stmt_path(task, prob: Path) -> Path:
    level = str(task["params"].get("rewrite_level", "0"))
    stmt_file = prob / LEVEL_FILE.get(level, "题面.md")
    if not stmt_file.exists():
        stmt_file = prob / "题面.md"
    return stmt_file


_LAYOUT_KINDS = ("hw_ai", "hw_nonai", "other")
_NODE_KINDS = {"intro", "table", "choices", "problems", "ending", "note"}
_CODE_LABEL = "python代码(C++和JAVA代码见平台)"
_INTRO_AI = """# 写在前面

> 本次给大家带来{date}华为AI方向{exam_type}题，**本套题涉及到的岗位是：AI算法工程师,AI应用开发工程师,AI数据科学工程师等以AI为开头的岗位，统一笔试，不区分部门。**
>
> 需要我整理的AI机考速成攻略&题单可访问文章底部左侧：阅读原文
"""
_INTRO_NONAI = """# 写在前面

> 本次给大家带来{date}华为非AI方向{exam_type}题的{n}道题，
>
> **涉及到的岗位是：通软，嵌软，测试，普通算法(岗位名中不包含AI)以及数据科学，考试内容和报考部门无关，只和岗位有关。**
>
> **需要我整理的机考一周速成题单可访问文章底部左侧：阅读原文**
>
> **每周2举行华为机考公开模拟赛，自主命题，贴合考点，欢迎各位参与。**
"""
_INTRO_OTHER = """# 写在前面

> 本次给大家带来{date}{company}{exam_type}题的{n}道题，本场机考题目可在咱们平台上在线刷题。
"""


def layout_kind(params) -> str:
    company = str((params or {}).get("company") or "").strip()
    track = str((params or {}).get("huawei_track") or "")
    if company == "华为" and track == "ai":
        return "hw_ai"
    if company == "华为" and track == "nonai":
        return "hw_nonai"
    return "other"


def default_nodes(kind: str):
    """一套公众号的出厂节点。日期不在节点里，生成时按场次填进 {date}。"""
    kind = kind if kind in _LAYOUT_KINDS else "other"
    intro = {"hw_ai": _INTRO_AI, "hw_nonai": _INTRO_NONAI, "other": _INTRO_OTHER}[kind]
    huawei = kind in ("hw_ai", "hw_nonai")
    nodes = [
        {"id": "intro", "kind": "intro", "title": "写在前面", "text": intro.strip() + "\n"},
        {"id": "table", "kind": "table", "title": "题目总表", "columns": _default_columns()},
    ]
    if kind == "hw_ai":
        nodes.append({
            "id": "choices", "kind": "choices", "title": "选择题",
            "heading": "选择题（15*6分 + 5*12分,共150分）",
        })
    nodes.append({
        "id": "problems", "kind": "problems", "title": "编程题",
        "with_score": huawei,
        "score_first": "150" if huawei else "",
        "score_rest": "300" if huawei else "",
        "code_label": _CODE_LABEL,
        "sol_title": "" if kind == "hw_ai" else "# 题解",
    })
    nodes.append({
        "id": "ending", "kind": "ending", "title": "结尾",
        "text": "", "link_label": "PC端刷题：",
    })
    return nodes


def _default_columns():
    return [
        {"id": "no", "head": "题号", "from": "no"},
        {"id": "name", "head": "题目", "from": "name"},
        {"id": "tag", "head": "核心做法", "from": "tag"},
    ]


def _clean_columns(raw):
    if not isinstance(raw, list) or not raw:
        return _default_columns()
    out, seen = [], set()
    for i, col in enumerate(raw[:8]):
        if not isinstance(col, dict):
            continue
        src = col.get("from") if col.get("from") in ("no", "name", "tag", "text") else "text"
        cid = re.sub(r"[^a-zA-Z0-9_-]", "", str(col.get("id") or ""))[:16] or f"c{i}"
        if cid in seen:
            cid = f"{cid}{i}"[:16]
        seen.add(cid)
        item = {"id": cid, "head": _clip(col.get("head"), 24).strip() or "列", "from": src}
        if src == "text":
            item["text"] = _clip(col.get("text"), 80).strip()
        if src == "tag" and isinstance(col.get("cells"), dict):
            cells = {}
            for key, value in list(col["cells"].items())[:40]:
                name = _clip(key, 40).strip()
                if name:
                    cells[name] = _clip(value, 80).strip()
            if cells:
                item["cells"] = cells
        out.append(item)
    return out or _default_columns()


def _md_cell(value):
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ").strip()


def _render_table(node, rows):
    cols = _clean_columns(node.get("columns"))
    head = "| " + " | ".join(_md_cell(c["head"]) for c in cols) + " |"
    sep = "| " + " | ".join(":---" for _ in cols) + " |"
    lines = [head, sep]
    for no, name, tag in rows:
        got = {"no": no, "name": name, "tag": tag}
        cells = []
        for col in cols:
            if col["from"] == "text":
                cells.append(_md_cell(col.get("text")))
            elif col["from"] == "tag":
                cells.append(_md_cell((col.get("cells") or {}).get(name, tag)))
            else:
                cells.append(_md_cell(got.get(col["from"], "")))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _clip(value, limit):
    return str(value or "").replace("\r\n", "\n").replace("\r", "\n")[:limit]


def _looks_like_md(text):
    for line in (text or "").splitlines():
        s = line.strip()
        if s.startswith("#") or s.startswith(">") or s.startswith("```"):
            return True
    return False


def _plain_to_md(text, kind, title):
    """普通正文转成公众号用的 Markdown。已经是 Markdown 的不动。"""
    text = _clip(text, 8000).strip()
    if not text or _looks_like_md(text):
        if text and kind == "intro" and title:
            text = re.sub(r"^#{1,6}[ \t]+.*$", "# " + title, text, count=1, flags=re.M)
        return (text + "\n") if text and not text.endswith("\n") else text
    lines = text.split("\n")
    title = (title or "").strip()
    if title and lines and lines[0].strip() == title:
        lines = lines[1:]
    while lines and not lines[0].strip():
        lines = lines[1:]
    if kind == "intro":
        paras = [p.strip() for p in re.split(r"\n\s*\n", "\n".join(lines)) if p.strip()]
        body = []
        for i, para in enumerate(paras):
            if i:
                body.append(">")
            for line in para.split("\n"):
                body.append("> " + line.strip())
        head = title or "写在前面"
        return f"# {head}\n\n" + "\n".join(body) + "\n"
    paras = []
    for para in re.split(r"\n\s*\n", "\n".join(lines)):
        chunk = "\n".join(line.strip() for line in para.split("\n")).strip()
        if chunk:
            paras.append(chunk)
    return ("\n\n".join(paras) + "\n") if paras else ""


def clean_nodes(raw):
    """只留下认识的节点。开头、总表、选择题、编程题、结尾各留一个，补充段可以有多段。"""
    if not isinstance(raw, list):
        raise ValueError("结构要是一组节点")
    out, seen = [], set()
    single = {"intro", "table", "choices", "problems", "ending"}
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        kind = item.get("kind")
        if kind not in _NODE_KINDS or (kind in single and kind in seen):
            continue
        seen.add(kind)
        node = {
            "id": re.sub(r"[^a-zA-Z0-9_-]", "", str(item.get("id") or ""))[:32] or f"{kind}_{i}",
            "kind": kind,
            "title": _clip(item.get("title") or kind, 40).strip() or kind,
        }
        if kind == "note":
            node["text"] = _clip(item.get("text"), 8000).replace("\r\n", "\n").replace("\r", "\n")
            if node["text"] and not node["text"].endswith("\n"):
                node["text"] += "\n"
        elif kind in ("intro", "ending"):
            node["text"] = _plain_to_md(item.get("text"), kind, node["title"])
        if kind == "table":
            node["columns"] = _clean_columns(item.get("columns"))
        if kind == "choices":
            node["heading"] = _clip(item.get("heading"), 160).strip()
        if kind == "problems":
            node["with_score"] = bool(item.get("with_score"))
            node["score_first"] = _clip(item.get("score_first"), 20).strip()
            node["score_rest"] = _clip(item.get("score_rest"), 20).strip()
            node["code_label"] = _clip(item.get("code_label"), 80).strip() or _CODE_LABEL
            node["sol_title"] = _clip(item.get("sol_title"), 40).strip()
        if kind == "ending":
            node["link_label"] = _clip(item.get("link_label"), 40).strip() or "PC端刷题："
        if kind == "note":
            node["as_heading"] = bool(item.get("as_heading"))
        out.append(node)
        if len(out) >= 30:
            break
    if not out:
        raise ValueError("至少留一个节点")
    ids = set()
    for i, node in enumerate(out):
        if node["id"] in ids:
            node["id"] = f"{node['id']}_{i}"[:32]
        ids.add(node["id"])
    return out


def _fill(text, ctx):
    out = text or ""
    for key, value in ctx.items():
        out = out.replace("{" + key + "}", str(value))
    return out


def _relabel(solution, label):
    label = (label or "").strip() or _CODE_LABEL
    if label == _CODE_LABEL:
        return solution
    return (solution or "").replace(f"**{_CODE_LABEL}**", f"**{label}**")


def _score_suffix(node, first):
    if not node.get("with_score"):
        return ""
    raw = node.get("score_first") if first else node.get("score_rest")
    raw = str(raw or "").strip()
    return f"({raw}分)" if raw else ""


def _gather(tasks, online, kind):
    warnings = []
    pids = [str((t["params"].get("pid") or "")).strip().upper() for t in tasks]
    rows, choice_items, progs = [], [], []
    for i, t in enumerate(tasks, 1):
        prob = Path(t["id"]) / "problem"
        kv = _title_kv(prob)
        name = kv.get("标题") or ""
        tag = kv.get("算法标签") or ""
        diff = kv.get("难度") or ""
        if not name:
            raise ValueError(f"第 {i} 题没有标题（problem/标题.txt），先补上再生成")
        pid = str(t["params"].get("pid") or "").strip().upper()
        if pid in online:
            tag = online[pid]
        choice = _is_choice(t, prob)
        if choice and not tag:
            tag = "选择题"
        elif not tag:
            raise ValueError(f"「{name}」没有算法标签，且网站上没有 AIAlgTag（先在网站生成 AI 标签）")
        if not diff:
            raise ValueError(f"「{name}」没有难度（problem/标题.txt 的「难度」行），公众号需要它")
        show = _short_name(name) if kind == "hw_ai" else name
        no = int(t["params"]["index"])
        edit = t.get("editorial", {})
        no = edit.get("no", no)
        rows.append((no, edit.get("table_name", show), tag))
        field = t["params"].get("wechat_tag_field")
        if field in ("alg_tag", "tag"):
            warnings.append(f"{pid} 采用站内普通算法标签（{field}）：{tag}")
        if choice:
            items = _load_choice_items(prob)
            if not items or any(not item["stem"] or not item["options"] for item in items):
                raise ValueError(f"{name} 缺选择题题干或选项")
            choice_items.extend(items)
            continue
        if kind == "hw_ai":
            raw = _read(_stmt_path(t, prob))
            body = _full_statement(raw) if _full_oj(t) else _brief_statement(raw)
            body = _strip_oj_see(body).strip()
        else:
            body = keep_first_sample(_read(_stmt_path(t, prob))).strip()
        raw_sol = _read(prob / "题解.md")
        if is_huawei_campus(t["params"]):
            raw_sol = drop_brute_solution(raw_sol)
        sol = _clean_solution(raw_sol)
        if kind == "hw_ai":
            sol = _strip_complexity(sol)
        sol = python_solution(sol, name)
        if not body.strip():
            raise ValueError(f"{name} 缺题面")
        progs.append({
            "no": no, "name": show, "body": body,
            "solution": sol,
        })
    with_pid = [pid for pid in pids if pid]
    miss = [pid for pid in with_pid if pid not in online]
    if miss:
        warnings.append("未取得线上 AIAlgTag，使用本地算法标签：" + "、".join(miss))
    return rows, choice_items, progs, warnings


def _emit(kind, tasks, rows, choice_items, progs, ctx, nodes):
    before, after = [], []
    passed = False
    link_label = ""
    for node in nodes:
        if node["kind"] == "ending":
            passed = True
            link_label = node.get("link_label") or "PC端刷题："
            text = _fill(node.get("text") or "", ctx).strip()
            if text:
                before.append(text)
            continue
        if node["kind"] == "intro":
            piece = _fill(node.get("text") or "", ctx).strip()
        elif node["kind"] == "table":
            piece = _render_table(node, rows).strip()
        elif node["kind"] == "choices":
            if choice_items:
                heading = node.get("heading") or ("选择题" if kind != "hw_ai" else "")
                piece = _render_choices(choice_items, heading, 10 if kind == "hw_ai" else None).strip()
            else:
                piece = "# 选择题\n\n> 本次制稿素材未收录选择卷。"
        elif node["kind"] == "problems":
            blocks = []
            for n, prog in enumerate(progs):
                score = _score_suffix(node, n == 0)
                block = f"# 第{prog['no']}题-{prog['name']}{score}\n\n{prog['body']}\n"
                sol_title = (node.get("sol_title") or "").strip()
                solution = _relabel(prog["solution"], node.get("code_label"))
                if sol_title:
                    block += f"\n{sol_title}\n"
                if solution:
                    block += f"\n{solution}\n"
                blocks.append(block.strip())
            piece = "\n\n".join(blocks)
        else:
            text = _fill(node.get("text") or "", ctx).strip()
            if node.get("as_heading") and (node.get("title") or "").strip():
                text = f"# {node['title'].strip()}\n\n{text}".strip()
            piece = text
        if not piece:
            continue
        (after if passed else before).append(piece)
    main = "\n\n".join(before).strip()
    tail = "\n\n".join(after).strip()
    if any(n["kind"] == "ending" for n in nodes):
        md = main + "\n\n<!--wx-footer-->\n"
        if tail:
            md += "\n" + tail + "\n"
    else:
        md = (main + ("\n\n" + tail if tail else "")).strip() + "\n"
    return md, link_label, [p["name"] for p in progs]


def build(tasks, online, pc, nodes=None):
    """返回文章。节点顺序和可改文案来自公众号结构；题目标题和题面仍按本场题目生成。"""
    tasks = _order(tasks)
    if not tasks:
        raise ValueError("这个场次里还没有题")
    p0 = tasks[0]["params"]
    date_txt = _cn_date(p0.get("exam_date") or "")
    if not date_txt:
        raise ValueError("这个场次没有考试日期，公众号开头需要日期，先在「新建目录 / 加题」里补上")
    company = str(p0.get("company") or "").strip() or "未分类"
    kind = layout_kind(p0)
    rows, choice_items, progs, warnings = _gather(tasks, online, kind)
    ctx = {
        "date": date_txt, "exam_type": "模拟赛" if is_mock(p0) else "笔试", "n": len(tasks), "company": company,
        "pc_text": pc["pc_text"], "pc_url": pc["pc_url"],
    }
    if nodes is None:
        nodes = default_nodes(kind)
        if choice_items and kind != "hw_ai":
            nodes.insert(2, {"kind": "choices", "heading": "选择题"})
    else:
        nodes = clean_nodes(nodes)
    md, link_label, names = _emit(kind, tasks, rows, choice_items, progs, ctx, nodes)
    if kind == "hw_ai":
        title = f"{date_txt}华为AI方向笔试"
    elif kind == "hw_nonai":
        title = f"{date_txt}华为非AI方向笔试"
    else:
        title = f"{date_txt}{company}笔试"
    if is_mock(p0):
        title = title.removesuffix("笔试") + "模拟赛"
    return {
        "title": title, "markdown": md, "count": len(tasks), "warnings": warnings,
        "kind": kind, "link_label": link_label, "date_txt": date_txt, "names": names,
        "rows": [{"no": no, "name": name, "tag": tag} for no, name, tag in rows],
    }
