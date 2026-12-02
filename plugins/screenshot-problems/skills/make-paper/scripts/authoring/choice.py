import re


def config_rows(text):
    """Read the qid and score entries written by the OJ choice publisher."""
    import yaml
    try:
        config = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ValueError("选择题 config.yaml 解析失败。") from error
    if isinstance(config, dict) and "answers" in config and "questions" not in config:
        raise ValueError("此卷为卷内答案配置，请按题序核对 answers 中的答案和分值。")
    rows = config.get("questions") if isinstance(config, dict) else None
    if not isinstance(rows, list) or any(not isinstance(row, dict) or type(row.get("qid")) is not int
                                         or type(row.get("score")) is not int for row in rows):
        raise ValueError("选择题配置缺少有序 QID 或整数分值。")
    return [(row["qid"], row["score"]) for row in rows]


def _one_match(name, choices):
    name = (name or "").strip()
    if not name:
        return ""
    if name in choices:
        return name
    matches = [choice for choice in choices if name in choice or choice in name]
    if len(matches) == 1:
        return matches[0]
    if len(name) >= 2:
        matches = [choice for choice in choices if name[:2] in choice]
        if len(matches) == 1:
            return matches[0]
    return ""


def fit_tags(tag1, tag2, taxonomy):
    names = [item.get("name", "") if isinstance(item, dict) else str(item or "")
             for item in taxonomy.get("tag1List", [])]
    names = list(dict.fromkeys(name.strip() for name in names if name and name.strip()))
    topics = taxonomy.get("topicsMap") or {}
    group = _one_match(tag1, names)
    if not group and tag2:
        owners = [name for name in names if tag2 in (topics.get(name) or [])]
        if len(owners) != 1:
            owners = [name for name in names if _one_match(tag2, topics.get(name) or [])]
        if len(owners) == 1:
            group = owners[0]
    if not group:
        group = "机器学习基础" if "机器学习基础" in names else (names[0] if names else (tag1 or "").strip())
    return group, _one_match(tag2, topics.get(group) or []) or "其他"

_FENCE_LINE = re.compile(r"^\s*```(?:markdown|md)?\s*$")
_SELECT_LINE = re.compile(r"\{\{\s*(multi)?select\s*\(", re.IGNORECASE)
_HEAD_BOLD = re.compile(r"^\*\*(\d+)\s*[、.．]\s*(.*)$")
_HEAD_HASH = re.compile(r"^#{1,6}\s*(\d+)\s*[、.．]\s*(.*)$")
_HEAD_BARE = re.compile(r"^(\d+)\s*[、．]\s*(.+)$")
_OPT_DASH = re.compile(r"^[-*]\s+(.+)$")
_OPT_LETTER = re.compile(r"^([A-H])\s*[.、．:：]\s*(.*)$", re.IGNORECASE)


def _stem_text(raw):
    text = raw.strip()
    if text.endswith("**"):
        text = text[:-2]
    return text.strip().rstrip("*").strip()


def parse_statement(md):
    """卷面 → 小题列表。

    主站上见过三种题面，都收：
    - `**1、题干**` + `{{ select(1) }}` + `- 选项`（改写后的标准卷）
    - `##### 1、题干` + `{{ select(1) }}` + `- 选项`
    - `1、题干` + `A. 选项`（原卷，没有 select 标记）
    """
    text = (md or "").replace("\r\n", "\n")
    out, cur, stem_open = [], None, False
    for raw in text.split("\n"):
        line = raw.strip()
        if not line or _FENCE_LINE.match(line):
            continue
        if stem_open and cur is not None:
            sm = _SELECT_LINE.search(line)
            if sm:
                cur["type"] = "multi" if sm.group(1) else "single"
                stem_open = False
                continue
            piece = line[:-2] if line.endswith("**") else line
            cur["stem"] = _stem_text(cur["stem"] + " " + piece)
            stem_open = not line.endswith("**")
            continue
        sm = _SELECT_LINE.search(line)
        if sm and cur is not None and not cur["options"]:
            cur["type"] = "multi" if sm.group(1) else "single"
            continue
        hm = _HEAD_BOLD.match(line) or _HEAD_HASH.match(line)
        if hm is None:
            hm = _HEAD_BARE.match(line)
        if hm:
            stem_open = bool(_HEAD_BOLD.match(line)) and not line.endswith("**")
            cur = {"no": int(hm.group(1)), "type": "single", "stem": _stem_text(hm.group(2)), "options": []}
            out.append(cur)
            continue
        if cur is None:
            continue
        dm = _OPT_DASH.match(line)
        if dm:
            cur["options"].append(dm.group(1).strip())
            continue
        lm = _OPT_LETTER.match(line)
        if lm and lm.group(2).strip():
            cur["options"].append(lm.group(2).strip())
            continue
        if cur["options"] and not line.startswith("#") and not line.startswith("**"):
            cur["options"][-1] += " " + line
        elif not cur["options"] and not line.startswith("#"):
            cur["stem"] = _stem_text(cur["stem"] + " " + line)
    return [q for q in out if q.get("stem") or q.get("options")]

def parse_solutions(md):
    """解析 `## Tn` + `答案：` + `解析：` 的题解。"""
    out, cur = {}, None
    for raw in md.split("\n"):
        line = raw.strip()
        m = re.match(r"^##\s*T(\d+)$", line)
        if m:
            cur = int(m.group(1))
            out[cur] = {"answer": "", "solution": ""}
            continue
        if cur is None:
            continue
        if line.startswith("答案："):
            out[cur]["answer"] = line[3:].strip()
        elif line.startswith("解析："):
            out[cur]["solution"] = (out[cur]["solution"] + " " + line[3:].strip()).strip()
        elif line and out[cur]["solution"]:
            out[cur]["solution"] += " " + line
    return out
