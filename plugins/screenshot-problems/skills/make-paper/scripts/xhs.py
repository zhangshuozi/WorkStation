"""Generate local Xiaohongshu copy and screenshots for confirmed OD questions."""
import argparse
from contextlib import contextmanager
import json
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


def generate(jobs, target):
    rows = []
    for job in jobs:
        params, files, digest = publish.checked(job)
        if not is_huawei_od(params) or params["solution_mode"] == "choice":
            raise ValueError(f"{job.name} 不是华为 OD 编程题。")
        receipt = review.receipt(job)
        if receipt["digest"] != digest or review.record_for(job, receipt).get("status") != "confirmed":
            raise ValueError(f"{job.name} 需先确认与原图核对结果。")
        meta = dict(tuple(part.strip() for part in line.split("：", 1))
                    for line in files.get("标题.txt", "").splitlines() if "：" in line)
        pid = receipt["pid"]
        statement = LEVEL_FILE[params["rewrite_level"]]
        rows.append({"index": int(params["index"]), "pid": pid, "url": receipt["url"],
                     "title": od_plain_title(meta.get("标题")) or pid,
                     "tags": xhs_copy.online_tags(receipt) or meta.get("算法标签") or "未标注",
                     "date": params["exam_date"], "mode": params["solution_mode"],
                     "statement": files[statement], "statement_file": statement,
                     "solution": files["题解.md"], "idea": xhs_copy.idea(files)})
    if not rows or len({row["date"] for row in rows}) != 1 or len({row["index"] for row in rows}) != len(rows):
        raise ValueError("请选择同一场日期且题号各不相同的已确认 OD 题。")
    if target.exists():
        raise ValueError("素材目录已存在，请指定新目录。")
    rows.sort(key=lambda row: row["index"])
    copy = xhs_copy.document(rows)
    cover = Path(__file__).resolve().parents[1] / "media" / "xhs-cover.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    sources, warnings = {}, []
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        stage = Path(temp) / "materials"
        stage.mkdir()
        (stage / "文案.md").write_text(copy, encoding="utf-8")
        shutil.copyfile(cover, stage / "01_主站截图.png")
        with browser_renderer() as snap:
            for idx, row in enumerate(rows, 1):
                name = f"{idx + 2:02d}_题目内容_{idx}.jpg"
                statement = row["statement"].lstrip()
                if statement.split("\n", 1)[0].strip() != f"# {row['title']}":
                    statement = f"# {row['title']}\n\n{statement}"
                if snap(xhs_render.md_to_html(statement), stage / name):
                    warnings.append(f"{name} 首次截图失败，已自动重试恢复")
                sources[name] = {"pid": row["pid"], "title": row["title"],
                                 "source": row["statement_file"], "url": row["url"]}
            row = rows[-1]
            name = f"{max(6, len(rows) + 3):02d}_题解.jpg"
            if snap(xhs_render.solution_preview(row["solution"]), stage / name):
                warnings.append(f"{name} 首次截图失败，已自动重试恢复")
            sources[name] = {"pid": row["pid"], "title": row["title"], "source": "题解.md",
                             "url": row["url"]}
        (stage / "生成报告.json").write_text(json.dumps(
            {"id": uuid.uuid4().hex, "files": sorted(file.name for file in stage.iterdir()),
             "exam_date": rows[0]["date"], "warnings": warnings, "text": copy,
             "pids": [row["pid"] for row in rows], "image_sources": sources},
            ensure_ascii=False, indent=2),
            encoding="utf-8")
        with zipfile.ZipFile(stage / "素材包.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            for file in sorted(stage.iterdir()):
                if file.name != "素材包.zip":
                    archive.write(file, file.name)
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
