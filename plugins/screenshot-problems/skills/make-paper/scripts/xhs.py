"""Generate local Xiaohongshu copy and screenshots for confirmed OD questions."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import uuid
import zipfile

import publish
import review
import xhs_copy
import xhs_render
from authoring.workflows import LEVEL_FILE, is_huawei_od, od_plain_title


@contextmanager
def browser_renderer():
    try:
        from PIL import Image
        from playwright.sync_api import Error, sync_playwright
    except ImportError as error:
        raise ValueError("请安装 Pillow 和 Playwright（python -m pip install pillow playwright）。") from error
    with sync_playwright() as playwright:
        for channel in ("msedge", "chrome", None):
            try:
                browser = playwright.chromium.launch(channel=channel, headless=True)
                break
            except Error:
                continue
        else:
            raise ValueError("没有可用的 Edge、Chrome 或 Chromium。可运行 python -m playwright install chromium。")
        try:
            context = browser.new_context(viewport={"width": 1080, "height": 1200},
                                          device_scale_factor=2, java_script_enabled=False)
            context.route("**/*", lambda route: route.abort())

            def screenshot(doc, path):
                for attempt in range(2):
                    try:
                        page = context.new_page()
                        try:
                            page.set_content(doc, wait_until="load", timeout=20000)
                            png = path.with_suffix(".png")
                            page.locator("body").screenshot(path=png, timeout=20000)
                            with Image.open(png) as image:
                                resized = image.convert("RGB").resize(
                                    (1080, round(image.height * 1080 / image.width)), Image.Resampling.LANCZOS)
                                resized.save(path, quality=92, subsampling=0, optimize=True)
                            png.unlink()
                            return attempt
                        finally:
                            page.close()
                    except (OSError, Error) as error:
                        if attempt:
                            raise ValueError(f"{path.name} 连续截图失败：{type(error).__name__}") from error

            yield screenshot
        finally:
            browser.close()


def material_row(params, files, receipt):
    meta = dict(tuple(part.strip() for part in line.split("：", 1))
                for line in files.get("标题.txt", "").splitlines() if "：" in line)
    pid = receipt["pid"]
    statement = LEVEL_FILE[params["rewrite_level"]]
    return {"index": int(params["index"]), "pid": pid, "url": receipt["url"],
                 "title": od_plain_title(meta.get("标题")) or pid,
                 "tags": xhs_copy.online_tags(receipt) or meta.get("算法标签") or "未标注",
                 "date": params["exam_date"], "mode": params["solution_mode"],
                 "statement": files[statement], "statement_file": statement,
                 "solution": files["题解.md"], "idea": xhs_copy.idea(files)}


def generate(jobs, target):
    rows = []
    for job in jobs:
        params, files, digest = publish.checked(job)
        if not is_huawei_od(params) or params["solution_mode"] == "choice":
            raise ValueError(f"{job.name} 不是华为 OD 编程题。")
        receipt = review.receipt(job)
        if receipt["digest"] != digest or review.record_for(job, receipt).get("status") != "confirmed":
            raise ValueError(f"{job.name} 需先确认与原图核对结果。")
        rows.append(material_row(params, files, receipt))
    key = os.environ.get("CF_API_KEY", "").strip()
    if not key:
        raise ValueError("截图前需要 CF_API_KEY 以回查公开状态。")
    pids = [row["pid"] for row in sorted(rows, key=lambda row: row["index"])]
    require_public(key, pids)
    render_materials(rows, target, public_check={"public": pids, "hidden": [False] * len(pids)})


class VisibilityError(ValueError):
    """公开详情或公开列表尚未匹配目标题目。"""


def require_public(key, pids):
    details = publish.call("oj_get_problems_with_solutions", {"domainId": "system", "pids": pids}, key)["data"]
    if (len(details) != len(pids) or {row["pid"] for row in details} != set(pids)
            or any(row.get("hidden") is not False for row in details)
            or not set(pids) <= set(publish.problem_ids(key, False))):
        raise VisibilityError("场次中有题尚未通过 OJ 公开回查。")
    return {row["pid"]: row for row in details}


def picture_sources(rows):
    for index, row in enumerate(rows, 1):
        yield f"{index + 2:02d}_题目内容_{index}.jpg", row, row["statement_file"]
    yield f"{max(6, len(rows) + 3):02d}_题解.jpg", rows[-1], "题解.md"


def source_report(rows):
    sources = {}
    for name, row, source in picture_sources(rows):
        content = row["solution"] if source == "题解.md" else row["statement"]
        sources[name] = {"pid": row["pid"], "title": row["title"], "source": source, "url": row["url"],
                         "source_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest()}
    return sources


def verify_bundle(target, rows, *, require_receipt=False):
    copy = xhs_copy.document(rows)
    sources = source_report(rows)
    names = set(sources) | {"01_主站截图.png", "文案.md", "生成报告.json"}
    if require_receipt or (target / "公开回查.json").is_file():
        names.add("公开回查.json")
    try:
        report = json.loads((target / "生成报告.json").read_text(encoding="utf-8-sig"))
        if (report["text"] != copy or (target / "文案.md").read_text(encoding="utf-8-sig") != copy
                or report["exam_date"] != rows[0]["date"] or report["pids"] != [row["pid"] for row in rows]
                or report["image_sources"] != sources):
            raise ValueError("已有小红书素材的文案或题目来源不一致。")
        with zipfile.ZipFile(target / "素材包.zip") as archive:
            if sorted(archive.namelist()) != sorted(names) or archive.testzip() is not None:
                raise ValueError("已有小红书 ZIP 文件缺失、重复或损坏。")
            if any(archive.read(name) != (target / name).read_bytes() for name in names):
                raise ValueError("已有小红书 ZIP 与目录文件不一致。")
        if require_receipt:
            receipt = json.loads((target / "公开回查.json").read_text(encoding="utf-8-sig"))
            if receipt["public"] != report["pids"] or receipt["hidden"] != [False] * len(rows):
                raise ValueError("已有小红书素材的公开回执与题目不一致。")
    except (OSError, KeyError, zipfile.BadZipFile) as error:
        raise ValueError("已有小红书素材缺少可核验的文件。") from error


def seal_bundle(stage, rows, warnings):
    copy = xhs_copy.document(rows)
    (stage / "文案.md").write_text(copy, encoding="utf-8")
    (stage / "生成报告.json").write_text(json.dumps(
        {"id": uuid.uuid4().hex, "files": sorted(file.name for file in stage.iterdir()),
         "exam_date": rows[0]["date"], "warnings": warnings, "text": copy,
         "pids": [row["pid"] for row in rows], "image_sources": source_report(rows)},
        ensure_ascii=False, indent=2), encoding="utf-8")
    with zipfile.ZipFile(stage / "素材包.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for file in sorted(stage.iterdir()):
            if file.name != "素材包.zip":
                archive.write(file, file.name)
    verify_bundle(stage, rows, require_receipt=(stage / "公开回查.json").is_file())


def render_materials(rows, target, *, public_check, reuse=False):
    if not rows or any(len({row[key] for row in rows}) != size
                       for key, size in (("date", 1), ("index", len(rows)), ("pid", len(rows)))):
        raise ValueError("请选择同一场日期且题号和 PID 各不相同的 OD 题。")
    rows = sorted(rows, key=lambda row: row["index"])
    if (not isinstance(public_check, dict) or public_check.get("public") != [row["pid"] for row in rows]
            or public_check.get("hidden") != [False] * len(rows)
            or any(value is not False for value in public_check["hidden"])):
        raise ValueError("截图前需要本场所有题的公开回查记录。")
    if target.exists():
        if reuse:
            verify_bundle(target, rows, require_receipt=True)
            return
        raise ValueError("素材目录已存在，请指定新目录。")
    cover = Path(__file__).resolve().parents[1] / "media" / "xhs-cover.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    warnings = []
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        stage = Path(temp) / "materials"
        stage.mkdir()
        shutil.copyfile(cover, stage / "01_主站截图.png")
        with browser_renderer() as snap:
            for name, row, source in picture_sources(rows):
                if source == "题解.md":
                    doc = xhs_render.solution_preview(row["solution"])
                else:
                    statement = row["statement"].lstrip()
                    if statement.split("\n", 1)[0].strip() != f"# {row['title']}":
                        statement = f"# {row['title']}\n\n{statement}"
                    doc = xhs_render.md_to_html(statement)
                if snap(doc, stage / name):
                    warnings.append(f"{name} 首次截图失败，已自动重试恢复")
        (stage / "公开回查.json").write_text(json.dumps(public_check, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
        seal_bundle(stage, rows, warnings)
        stage.rename(target)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--job", action="append", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    generate(args.job, args.out)
    print(args.out / "素材包.zip")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as error:
        raise SystemExit(f"小红书素材生成失败：{error}")
