"""Local PNG proof, reviewed WebP, PID binding and OJ attachment checks."""
import argparse
import base64
import hashlib
import html
import io
import json
from pathlib import Path
import re


SIZE = (1680, 945)
TOOLS = {"oj_upload_problem_attachments", "oj_list_problem_attachments"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    require(path.is_file(), f"缺少配图文件 {path}")
    return json.loads(path.read_text("utf-8-sig"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")


def plan(job):
    folder = job / "diagrams"
    items = read(folder / "plan.json")
    require(isinstance(items, list) and any(i["kind"] == "sol" for i in items), "至少一张题解原理图")
    for kind in ("sol", "stmt"):
        group = [i for i in items if i["kind"] == kind]
        for n, item in enumerate(group, 1):
            stem = kind if len(group) == 1 else f"{kind}_{n}"
            require(re.fullmatch(r"[^\[\]\r\n]+", item["caption"].strip()), "图注须为非空单行")
            yield stem, item
    require(all(i["kind"] in ("sol", "stmt") for i in items), "未知配图类型")


def render(folder, stem, item):
    from playwright.sync_api import sync_playwright
    middle = (folder / (stem + ".svg")).read_text("utf-8-sig")
    template = Path(__file__).with_name("diagram.html").read_text("utf-8")
    page = template.replace("{{title}}", html.escape(item["title"])).replace(
        "{{note}}", html.escape(item["note"])).replace("{{middle}}", middle)
    (folder / (stem + ".html")).write_text(page, "utf-8")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        tab = browser.new_page(viewport={"width": SIZE[0], "height": SIZE[1]}, device_scale_factor=1)
        tab.route("**/*", lambda route: route.abort())
        tab.set_content(page)
        issue = tab.evaluate("layout()")
        require(not issue, issue)
        tab.screenshot(path=str(folder / (stem + ".png")))
        browser.close()


def encode(raw):
    from PIL import Image
    with Image.open(io.BytesIO(raw)) as im:
        require(im.format == "PNG" and im.size == SIZE, "必须使用 1680×945 PNG")
        rgb = im.convert("RGB")
        for method in (6, 2, 1, 0):
            out = io.BytesIO()
            rgb.save(out, format="WEBP", quality=82, method=method)
            data = out.getvalue()
            if 120*1024 <= len(data) <= 350*1024:
                break
    require(120*1024 <= len(data) <= 350*1024,
            f"WebP 为 {len(data)/1024:.1f} KB，须在 120～350 KB 内，请修改原图后重新目检")
    return data


def prepare(job, reviewer):
    require(reviewer.strip(), "请填写逐字、布局、样例逻辑验收人")
    folder = job / "diagrams"
    records = {}
    for stem, item in plan(job):
        raw = (folder / (stem+".png")).read_bytes()
        data = encode(raw)
        (folder / (stem+".webp")).write_bytes(data)
        records[stem] = [sha(raw), sha(data)]
    write(folder/"review.json", dict(reviewer=reviewer, images=records, quality=82,
          plan=sha((folder/"plan.json").read_bytes()), archive=sha((job/"题包.zip").read_bytes())))


def bind(job, digest, pid):
    require(re.fullmatch(r"P0*[1-9]\d*", pid), "配图 PID 无效")
    folder = job / "diagrams"
    proof = read(folder/"review.json")
    require(proof["archive"] == digest and proof["quality"] == 82 and proof["reviewer"].strip()
            and proof["plan"] == sha((folder/"plan.json").read_bytes()), "题包或图注变化，须重新目检")
    assets = {}
    for stem, item in plan(job):
        kind, separator, number = stem.partition("_")
        suffix = separator + number
        name = f"{kind}_{pid}{suffix}.webp"
        raw = (folder / (stem+".png")).read_bytes()
        data = (folder / (stem+".webp")).read_bytes()
        require(proof["images"][stem] == [sha(raw), sha(data)] and 120*1024 <= len(data) <= 350*1024,
                f"{stem} 配图已变化，须重新验收")
        (folder/name).write_bytes(data)
        (folder/(name[:-5]+".png")).write_bytes(raw)
        assets[name] = (item["caption"].strip(), data, item.get("anchor", "").strip())
    return assets


def fingerprint(assets):
    return {name: sha(json.dumps([caption,anchor]).encode()+data) for name,(caption,data,anchor) in assets.items()}


def embed(text, assets, kind):
    for name, (caption, _, anchor) in reversed(list(assets.items())):
        if not name.startswith(kind+"_") or f"](file://{name})" in text:
            continue
        if anchor:
            matches = list(re.finditer(r"(?m)^"+re.escape(anchor)+r"[ \t]*$", text))
            require(len(matches) == 1, f"须有唯一配图锚点 {anchor}")
            at = matches[0].end()
        else:
            heading = "解题思路" if kind == "sol" else "题目内容"
            match = re.search(r"(?m)^#{1,3}[ \t]+"+heading+r"[ \t]*$", text)
            at = match.end() if match else 0
        link = f"![{caption}](file://{name})"
        text = (text[:at]+"\n\n" if at else "") + link + "\n\n" + text[at:].lstrip("\n")
    return text


def names(entries):
    return {entry if isinstance(entry, str) else entry["name"] for entry in entries}


def sync(invoke, assets, upload):
    if upload:
        files = [{"name": n, "base64": base64.b64encode(v[1]).decode("ascii")} for n,v in assets.items()]
        result = invoke("oj_upload_problem_attachments", files=files, overwrite=True)
        require(not any(result.get(k) for k in ("failed", "failedFiles", "errors", "skippedFiles", "skipped"))
                and names(result.get("uploadedFiles", [])) == set(assets), "配图上传失败或有遗漏")
    require(set(assets) <= names(invoke("oj_list_problem_attachments")["files"]), "附件清单缺图")
    return fingerprint(assets)


def screens(job, pid, hashes, reviewer=None):
    folder = job/"diagrams"
    path = folder/"screens.json"
    files = {f"{pid}-{mode}.png" for mode in ("desktop","mobile")}
    if reviewer is not None:
        from PIL import Image
        require(reviewer.strip(), "需要双端目检人")
        for name in files:
            with Image.open(folder/name) as image:
                require(image.format == "PNG" and image.width > 0, "截图无效")
                image.verify()
        write(path, dict(pid=pid, images=hashes, reviewer=reviewer,
                         captures={f: sha((folder/f).read_bytes()) for f in files}))
    proof = read(path)
    require(proof["pid"] == pid and proof["images"] == hashes and proof["reviewer"].strip()
            and proof["captures"] == {f: sha((folder/f).read_bytes()) for f in files},
            "桌面端、手机端配图须重新目检")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("action", choices=["render", "approve-png", "approve-pages"])
    cli.add_argument("--job", type=Path, required=True)
    cli.add_argument("--reviewer", default="")
    args = cli.parse_args()
    job = args.job
    if args.action == "render":
        for stem, item in plan(job):
            render(job/"diagrams", stem, item)
    elif args.action == "approve-png":
        prepare(job, args.reviewer)
    else:
        state = read(job/"上传回执.json")
        screens(job, state["pid"], state["readback"]["diagrams"], args.reviewer)
