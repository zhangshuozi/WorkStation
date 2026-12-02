"""Keep the visual comparison separate from the OJ readback."""
import argparse
import hashlib
import json
from pathlib import Path
import re

import history
from authoring.workflows import is_huawei_od


REPORT = "上传后核对.md"
RECORD = "复核记录.json"
RECEIPT = "上传回执.json"
XHS_PROMPT = "把今天我已确认一致并已公开的华为 OD 题生成小红书文案和配图，按场次出素材包。"
ISSUE_FIELDS = ("location", "reason", "difference", "improvement", "resolution")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def receipt(job):
    state = read_json(job / RECEIPT)
    if state.get("phase") != "verified" or state.get("public") is not True:
        raise ValueError("请先完成 OJ 上传、回读及公开验证。")
    if hashlib.sha256((job / "题包.zip").read_bytes()).hexdigest() != state.get("digest"):
        raise ValueError("当前题包与已公开回执不一致。")
    return state


def record_for(job, state):
    path = job / RECORD
    if not path.is_file():
        return {}
    result = read_json(path)
    if (result.get("pid"), result.get("digest")) != (state["pid"], state["digest"]):
        return {}
    return result


def write_report(job, state):
    task = read_json(job / "task.json")
    result = record_for(job, state)
    status = result.get("status", "pending")
    lines = ["# 上传后核对", "", f"- OJ 链接：{state['url']}",
             "- OJ 回读：题包内容已核对，题号已出现在公开清单。",
             "- 原图复核：" + {"pending": "待核对", "matched": "已核对，等待用户确认",
                              "confirmed": "用户已确认"}[status]]
    chapter = state.get("readback", {}).get("chapter")
    if chapter:
        lines.append(f"- 场次归属｜{chapter['slug']} / {chapter['title']}，第 {chapter['position']} 题")
    if result.get("comparison"):
        lines.append(f"- 核对记录：{result['comparison']}")
    if result.get("confirmation"):
        lines.append(f"- 用户确认：{result['confirmation']}")
    for item in result.get("issues", []):
        lines.extend(["", f"## {item['location']}", "", f"- 原因：{item['reason']}",
                      f"- 与原图的差异或未处理项：{item['difference']}",
                      f"- 改进方法：{item['improvement']}", f"- 处理状态：{item['resolution']}"])
    supplement = job / "problem/转录补充.md"
    if supplement.is_file():
        note = supplement.read_text(encoding="utf-8-sig").strip()
        if note:
            lines.extend(["", "## 原转录补充", "", note])
    if status == "pending":
        lines.extend(["", "请按原始截图逐页核对已回读的题面。若仍有模糊或缺页，请指出截图页、"
                       "题面位置和差异，补清晰原图或确认准确值后再修订。"])
    if status == "confirmed" and is_huawei_od(task["params"]):
        lines.extend(["", "## 小红书生成提示词", "", XHS_PROMPT])
    (job / REPORT).write_text("\n".join(lines) + "\n", encoding="utf-8")


def save(job, payload):
    state = receipt(job)
    task = read_json(job / "task.json")
    previous = record_for(job, state)
    status = payload.get("status")
    if status not in {"pending", "matched", "confirmed"}:
        raise ValueError("复核状态须为 pending、matched 或 confirmed。")
    comparison = payload.get("comparison", "")
    images = payload.get("images", [])
    issues = payload.get("issues", [])
    confirmation = payload.get("confirmation", "")
    if not isinstance(comparison, str) or not comparison.strip():
        raise ValueError("请记录已比较的项目和结果。")
    if not isinstance(images, list) or any(not isinstance(image, str) for image in images):
        raise ValueError("images 须列出已核对的截图文件名。")
    if set(images) - task["images"].keys():
        raise ValueError("截图文件名须与 task.json 一致。")
    if status != "pending" and set(images) != task["images"].keys():
        raise ValueError("全图核对完成前，请保留 pending 状态。")
    if not isinstance(issues, list) or any(
        not isinstance(issue, dict) or any(
            not isinstance(issue.get(field), str) or not issue[field].strip() for field in ISSUE_FIELDS
        ) for issue in issues
    ):
        raise ValueError("每条问题须记录位置、原因、差异、改进方法和处理状态。")
    if status == "pending" and not issues:
        raise ValueError("待确认状态须记录具体缺口与改进方法。")
    if status == "confirmed" and (not previous or not isinstance(confirmation, str) or not confirmation.strip()):
        raise ValueError("请先记录复核过程，再填写用户的明确确认。")
    if status != "pending":
        locations = {issue["location"] for issue in issues}
        if any(issue["location"] not in locations for issue in previous.get("issues", [])):
            raise ValueError("请保留先前的问题条目并补充其处理结果。")
        for name in images:
            expected = task.get("image_sha256", {}).get(name)
            actual = hashlib.sha256((job / "input" / name).read_bytes()).hexdigest()
            if expected and expected != actual:
                raise ValueError(f"{name} 已变化，请先核对原图与题包。")
    if status != "pending" and any(item["resolution"] not in {"已解决", "用户接受"} for item in issues):
        raise ValueError("仍有未处理问题，请保留 pending 状态。")
    if status == "matched" and any(item["resolution"] == "用户接受" for item in issues):
        raise ValueError("请在用户明确确认后记录其接受的差异。")
    result = dict(pid=state["pid"], digest=state["digest"], status=status, comparison=comparison,
                  images=images, issues=issues, confirmation=confirmation)
    (job / RECORD).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    history.record(job, "post-upload-review", status, pid=state["pid"], issues=issues,
                   comparison=comparison, confirmation=confirmation)
    write_report(job, state)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--job", required=True, type=Path)
    cli.add_argument("--result", required=True, type=Path)
    args = cli.parse_args()
    with history.job_lock(args.job):
        save(args.job, read_json(args.result))
    print(args.job / REPORT)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError) as error:
        raise SystemExit(f"复核记录失败：{error}")
