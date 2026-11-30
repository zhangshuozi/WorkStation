"""Format OJ payloads and read metadata exported by the workbench gateway."""
import base64
import io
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
        difficulty = int(difficulty) if difficulty.isdigit() else None
        tags = metadata.get("算法标签", "")
    body = {"title": title, "content": content}
    if difficulty is not None:
        body["difficulty"] = difficulty
    if tags:
        body["tag"] = split_tags(tags)
        body["alg_tag"] = ",".join(body["tag"])
    return body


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
