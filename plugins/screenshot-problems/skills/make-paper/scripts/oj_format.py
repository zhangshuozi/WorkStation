"""Format OJ payloads and read metadata exported by the workbench gateway."""
import base64
import io
import json
import re
import zipfile

from authoring.workflows import LEVEL_FILE, oj_problem_title


def publication(files, params):
    metadata = dict(tuple(part.strip() for part in line.split("：", 1))
                    for line in files.get("标题.txt", "").splitlines() if "：" in line)
    if params["solution_mode"] == "choice":
        title, content, difficulty = "第1题-选择题", files["题面.md"], 5
        tags = metadata.get("算法标签") or "选择题"
    else:
        lines = files[LEVEL_FILE[params["rewrite_level"]]].splitlines()
        while lines and (lines[0].startswith("<!--") or not lines[0].strip()):
            lines.pop(0)
        name = metadata.get("标题", "")
        if lines and lines[0].startswith("# ") and lines[0][2:].strip() != "题目内容":
            name = name or lines[0][2:].strip()
            lines.pop(0)
        title = oj_problem_title(name, params)
        content = "\n".join(lines).lstrip("\n") + "\n"
        difficulty = metadata.get("难度", "")
        if not re.fullmatch(r"(?:[1-9]|10)", difficulty):
            raise ValueError(f"标题.txt 的难度须为 1～10 的整数，当前为「{difficulty}」。")
        difficulty = int(difficulty)
        tags = metadata.get("算法标签", "")
    body = {"title": title, "content": content, "difficulty": difficulty}
    if tags:
        body["tag"] = split_tags(tags)
        body["alg_tag"] = ",".join(body["tag"])
    return body



def statement_samples(statement):
    """Extract labelled I/O blocks, preserving spaces and meaningful blank lines."""
    lines = statement.replace("\r\n", "\n").split("\n")
    cases = []
    current = None
    numbered = False
    label = None
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        fence = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence:
            mark = fence[1]
            start = i
            closing = re.compile(rf" {{0,3}}{mark}{mark[0]}*[ \t]*")
            while i < len(lines) and not closing.fullmatch(lines[i]):
                i += 1
            if i == len(lines):
                raise ValueError(f"题面第 {start} 行的代码围栏未闭合。")
            if label:
                current[label] = "\n".join(lines[start:i])
                label = None
            i += 1
            continue
        if label and line.startswith("    "):
            block = [line[4:]]
            while i < len(lines) and lines[i].startswith("    "):
                block.append(lines[i][4:])
                i += 1
            current[label] = "\n".join(block)
            label = None
            continue
        if not line.strip():
            continue
        heading = re.match(r"^ {0,3}#{1,6}[ \t]+(.+)", line)
        title = (heading[1] if heading else line).strip().strip("*").strip()
        if heading and re.fullmatch(r"(?:样例|示例)[ \t]*(?:[0-9一二三四五六七八九十]+.*)?", title):
            # A bare “样例” heading may just introduce numbered subheadings.
            if current is not None and (current or numbered):
                cases.append(current)
            current = {}
            numbered = title not in ("样例", "示例")
            label = "input" if numbered else None
        elif current is not None and title.strip("*：: ") in ("输入", "输出"):
            label = "input" if "输入" in title else "output"
            if label in current:
                raise ValueError(f"题面样例第 {i} 行有重复的输入或输出。")
        elif current is not None and re.fullmatch(r"(?:样例|结果)?(?:说明|解释)[：:]?", title):
            if current or numbered:
                cases.append(current)
            current = None
            label = None
        else:
            label = None
    if current is not None and (current or numbered):
        cases.append(current)
    return cases


def check_switcher_content(markdown):
    """语言切换器只隐藏代码块，块外的标题会在每个标签下同时显示。"""
    in_switcher = False
    fence = ""
    for line in markdown.splitlines():
        stripped = line.strip()
        if fence:
            if re.fullmatch(re.escape(fence[0]) + "{" + str(len(fence)) + ",}", stripped):
                fence = ""
            continue
        if stripped == "#code-switcher":
            in_switcher = not in_switcher
            continue
        opening = re.match(r"^(`{3,}|~{3,})(.*)$", stripped)
        if opening:
            if in_switcher and not opening[2].strip():
                raise ValueError("切换器中的代码围栏缺少语言标记。")
            fence = opening[1]
        elif in_switcher and stripped:
            raise ValueError("语言切换器内只放带语言标记的代码块；标题和说明请移至切换器外。")
    if in_switcher:
        raise ValueError("题解缺少配对的 #code-switcher。")


def check_programming_assets(statement, solution, data):
    """核对实际待上传的题解正文和平台自测。"""
    check_switcher_content(solution)
    correct = solution.split("# 正确解法", 1)[-1]
    blocks = re.findall(r"^```(\w+)[ \t]*\n(.*?)^```[ \t]*$", correct, re.M | re.S)
    present = {lang for lang, code in blocks if code.strip()}
    missing = {"python", "java", "cpp", "javascript", "c"} - present
    if missing:
        raise ValueError("正式题解缺少语言代码：" + "、".join(sorted(missing)))
    if "selftest.json" not in data:
        raise ValueError("缺少与公开样例对应的 selftest.json。")
    tests = json.loads(data["selftest.json"])
    if not isinstance(tests, list) or not tests or any(
        not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in ("input", "output"))
        for row in tests
    ):
        raise ValueError("selftest.json 需要包含每组样例的 input、output。")
    if "core_io.json" in data:
        from authoring.core_io import selftests
        if selftests(json.loads(data["core_io.json"])) != tests:
            raise ValueError("核心代码的自测与结构化协议不一致。")
    sections = statement_samples(statement)
    if len(sections) != len(tests):
        raise ValueError("selftest.json 与题面样例组数不同。")
    for i, (sample, case) in enumerate(zip(sections, tests), 1):
        if list(sample) != ["input", "output"]:
            raise ValueError(f"无法核对题面样例 {i} 的输入输出。")
        for key, value in sample.items():
            supplied = case[key].replace("\r\n", "\n")
            if supplied not in (value, value + "\n"):
                raise ValueError(f"题面样例 {i} 与 selftest.json 的 {key} 不一致。")


def split_tags(text):
    return [tag.strip() for tag in text.replace("，", ",").split(",") if tag.strip()]


def exported_tags(key, pid):
    from authoring import mcp_client

    try:
        result = mcp_client.call_tool("oj_download_problem_zip",
                                      {"pid": pid, "domainId": "system"}, key, timeout=20)
        return archive_tags(io.BytesIO(base64.b64decode(result["base64"], validate=True)))
    except (ValueError, TypeError, KeyError, zipfile.BadZipFile, OSError):
        return {}


def archive_tags(source, expected_pid=None):
    with zipfile.ZipFile(source) as archive:
        info = archive.read("problem_info.yaml").decode("utf-8-sig")
        meta = archive.read("problem.yaml").decode("utf-8-sig") if "problem.yaml" in archive.namelist() else ""

    if expected_pid:
        for field in (info, meta):
            match = re.search(r"^pid:[ \t]*['\"]?([^'\"#\s]+)", field, re.M)
            if match and match[1].casefold() != expected_pid.casefold():
                raise ValueError(f"题包 PID {match[1]} 与指定的 {expected_pid} 不符")

    def yaml_list(text, field):
        block = re.search(rf"^{field}:[ \t]*\r?\n((?:[ \t]+- [^\r\n]+(?:\r?\n|$))+)", text, re.M)
        return [line.split("- ", 1)[1].strip().strip("'\"") for line in block[1].splitlines()] if block else []

    alg_tag = re.search(r"^alg_tag:[ \t]*(.*)$", info, re.M)
    return {"ai": yaml_list(info, "ai_alg_tags"), "tag": yaml_list(meta, "tag"),
            "alg_tag": split_tags(alg_tag[1].strip().strip("'\"")) if alg_tag else []}
