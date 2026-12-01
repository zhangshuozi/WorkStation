"""Format OJ payloads and read metadata exported by the workbench gateway."""
import base64
import io
import json
import re
import zipfile

from authoring import mcp_client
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



def check_programming_assets(statement, solution, data):
    """核对实际待上传的题解正文和平台自测。"""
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
        return
    sections = re.split(r"^##[ \t]+样例[^\n]*$", statement, flags=re.M)[1:]
    if sections and len(sections) != len(tests):
        raise ValueError("selftest.json 与题面样例组数不同。")
    for i, (section, case) in enumerate(zip(sections, tests), 1):
        values = re.findall(r"^(?:#{1,6}[ \t]+)?(输入|输出)[ \t：:]*\n\s*```[^\n]*\n(.*?)^```", section, re.M | re.S)
        if [label for label, _ in values] != ["输入", "输出"]:
            raise ValueError(f"无法核对题面样例 {i} 的输入输出。")
        for (_, value), key in zip(values, ("input", "output")):
            if value.rstrip("\n") != case[key].replace("\r\n", "\n").rstrip("\n"):
                raise ValueError(f"题面样例 {i} 与 selftest.json 的 {key} 不一致。")


def split_tags(text):
    return [tag.strip() for tag in text.replace("，", ",").split(",") if tag.strip()]


def exported_tags(key, pid):
    try:
        result = mcp_client.call_tool("oj_download_problem_zip",
                                      {"pid": pid, "domainId": "system"}, key, timeout=20)
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(result["base64"], validate=True))) as archive:
            info = archive.read("problem_info.yaml").decode("utf-8-sig")
            meta = archive.read("problem.yaml").decode("utf-8-sig") if "problem.yaml" in archive.namelist() else ""
    except (ValueError, TypeError, KeyError, zipfile.BadZipFile, OSError):
        return {}

    def yaml_list(text, field):
        block = re.search(rf"^{field}:[ \t]*\r?\n((?:[ \t]+- [^\r\n]+(?:\r?\n|$))+)", text, re.M)
        return [line.split("- ", 1)[1].strip().strip("'\"") for line in block[1].splitlines()] if block else []

    alg_tag = re.search(r"^alg_tag:[ \t]*(.*)$", info, re.M)
    return {"ai": yaml_list(info, "ai_alg_tags"), "tag": yaml_list(meta, "tag"),
            "alg_tag": split_tags(alg_tag[1].strip().strip("'\"")) if alg_tag else []}
