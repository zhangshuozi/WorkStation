"""公众号制稿、重排、发布进度与富文本复制。"""
import argparse
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory, NamedTemporaryFile

import wechat_content as content
from oj_format import archive_tags
from wechat_render import render, THEMES
from xhs_copy import online_tags

STEPS = ("检查公众号题目内容", "填作者名字", "选择先变窄再居中对齐", "手动插入标题",
         "手动添加小程序", "上传公众号封面", "填写简介", "填写原创", "插入合集（如果有的话）",
         "创作来源无需声明", "不展示广告")
META = "制稿记录.json"
MD = "公众号.md"
HTML = "公众号.html"


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def save(path, text):
    with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as tmp:
        tmp.write(text)
    Path(tmp.name).replace(path)


def record(out, info):
    save(out / META, json.dumps(info, ensure_ascii=False, indent=2))


def digest(out):
    return [hashlib.sha256((out / f).read_bytes()).hexdigest() for f in (MD, HTML)]


def paint(out, info):
    md = (out / MD).read_text("utf-8-sig")
    if not md.strip():
        raise ValueError("公众号正文为空")
    html = render(md, info["title"], info["theme"], info["footer"])
    save(out / HTML, html)
    fingerprint = digest(out)
    if info.get("fingerprint") != fingerprint:
        info["checked"] = []
    info["fingerprint"] = fingerprint
    record(out, info)


def material_tags(path):
    by_pid = {}
    for row in read(path):
        pid = str(row["pid"]).strip().upper()
        if pid in by_pid:
            raise ValueError(f"{path} 中 PID 重复：{pid}")
        by_pid[pid] = None
        for field in ("ai_alg_tags", "alg_tag"):
            value = row.get(field)
            if isinstance(value, list):
                value = ",".join(str(v).strip() for v in value if str(v).strip())
            if isinstance(value, str) and value.strip():
                by_pid[pid] = (value.strip(), field)
                break
    return by_pid


def load_editorial(args, tasks):
    parents = {Path(t["id"]).parent for t in tasks}
    path = getattr(args, "editorial", None)
    if not path and len(parents) == 1:
        candidate = parents.pop() / "公众号编辑.json"
        if candidate.is_file():
            path = candidate
    if not path:
        return {}, None
    data = read(path)
    expected = data["problems"]
    pids = [str(t["params"].get("pid", "")).upper() for t in tasks]
    if len(set(pids)) != len(pids) or set(pids) != set(expected):
        raise ValueError(f"{path} 的 PID 清单与本次题目不符")
    for task, pid in zip(tasks, pids):
        task["editorial"] = expected[pid]
    return data, path


def apply_edits(markdown, edits):
    for edit in edits:
        anchor = edit["before"]
        if not anchor or markdown.count(anchor) != 1:
            raise ValueError(f"公众号编辑锚点缺失或重复：{anchor[:80]}")
        markdown = markdown.replace(anchor, edit["after"], 1)
    return markdown


def generate(args):
    tasks, online, seen = [], {}, set()
    group = None
    cache = {}
    packages = {}
    for binding in getattr(args, "package", None) or []:
        pid, sep, path = binding.partition("=")
        pid = pid.strip().upper()
        if not sep or not pid or not path or pid in packages:
            raise ValueError("--package 需要唯一的 PID=题包.zip")
        fields = archive_tags(Path(path), pid)
        for field in ("ai", "alg_tag", "tag"):
            if fields[field]:
                packages[pid] = (",".join(fields[field]), "ai_alg_tags" if field == "ai" else field)
                break
        else:
            packages[pid] = None
    jobs = list(args.job or [])
    if args.group:
        jobs.extend(p.parent for p in args.group.glob("*/task.json"))
    for job in jobs:
        job = job.resolve()
        params = read(job / "task.json")["params"].copy()
        key = (params["company"], params["exam_date"], params.get("huawei_track", ""), content.is_mock(params))
        if group and key != group:
            raise ValueError("不能合并不同公司、方向或日期的任务")
        group = key
        idx = int(params["index"])
        if idx in seen:
            raise ValueError(f"同场题序重复：{idx}")
        seen.add(idx)
        receipt_path = job / "上传回执.json"
        if receipt_path.exists():
            receipt = read(receipt_path)
            if receipt.get("pid"):
                params["pid"] = receipt["pid"]
        pid = str(params.get("pid") or "").strip().upper()
        material = job.parent / "线上素材.json"
        if material.is_file() and material not in cache:
            cache[material] = material_tags(material)
        saved = cache.get(material, {}).get(pid)
        packaged = packages.get(pid)
        if packaged and (packaged[1] == "ai_alg_tags" or not saved or saved[1] != "ai_alg_tags"):
            saved = packaged
        params["wechat_tag_origin"] = "题包" if packaged and saved is packaged else "线上素材.json"
        if saved:
            online[pid], params["wechat_tag_field"] = saved
        if receipt_path.exists() and receipt.get("pid") and (not saved or saved[1] != "ai_alg_tags"):
            try:
                tags = online_tags(receipt)
            except (RuntimeError, OSError, ValueError):
                tags = ""
            if tags:
                online[pid] = tags
                params["wechat_tag_field"] = "ai_alg_tags"
                params["wechat_tag_origin"] = "上传回执回查"
        tasks.append({"id": str(job), "params": params})
    if not tasks:
        raise ValueError("指定的场次没有 task.json")
    company, day, track, mock = group
    exam = date.fromisoformat(day)
    if company == "华为" and track not in ("ai", "nonai", "hand"):
        raise ValueError("华为场次缺少明确方向")
    kind = content.layout_kind(tasks[0]["params"])
    config_path = args.config or os.environ.get("CODEFUN_WECHAT_CONFIG")
    config = read(Path(config_path)) if config_path else {}
    nodes = config.get("layouts", {}).get(kind)
    footer = {"pc_text": "CodeFun2000.com", "pc_url": "https://codefun2000.com", **config.get("footer", {})}
    editorial, editorial_path = load_editorial(args, tasks)
    article = content.build(tasks, online, footer, nodes)
    direction = {"ai": "AI方向", "nonai": "非AI方向", "hand": "手撕"}.get(track, "")
    stamp = f"{exam.month}月{exam.day}日"
    title = f"华为机考{direction}{stamp}笔试题与解析" if company == "华为" else f"{company}{stamp}机考笔试题与解析"
    if mock:
        title = title.replace("笔试题与解析", "模拟赛题与解析")
    brief = "机考解析分享" if company == "华为" else "求职必备刷题网站：CodeFun2000.com"
    title = editorial.get("title", title)
    brief = editorial.get("brief", brief)
    article["markdown"] = apply_edits(article["markdown"], editorial.get("edits", []))
    out = args.out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        raise ValueError(f"输出目录已存在，请用 render 重排手改稿或选择新目录：{out}")
    footer["link_label"] = article["link_label"]
    info = dict(title=title, brief=brief, kind=kind, theme=args.theme, footer=footer,
                warnings=article["warnings"], rows=article["rows"], steps=STEPS,
                jobs=[t["id"] for t in content._order(tasks)])
    info["tag_sources"] = [
        {"no": task.get("editorial", {}).get("no", int(p["index"])), "pid": p.get("pid", ""),
         "field": p.get("wechat_tag_field") or ("算法标签" if content._title_kv(Path(task["id"]) / "problem").get("算法标签") else "选择题"),
         "origin": p["wechat_tag_origin"] if p.get("wechat_tag_field") else "本地任务"}
        for task in content._order(tasks) for p in [task["params"]]
    ]
    if editorial_path:
        info["editorial"] = {"path": str(editorial_path.resolve()),
                             "sha256": hashlib.sha256(editorial_path.read_bytes()).hexdigest(),
                             "notes": editorial.get("notes", [])}
    with TemporaryDirectory(dir=out.parent) as temp:
        stage = Path(temp) / "article"
        stage.mkdir()
        save(stage / MD, article["markdown"])
        paint(stage, info)
        stage.rename(out)
    return info


def clipboard(out):
    # Windows CF_HTML uses absolute UTF-8 byte offsets, including its ASCII header.
    html = (out / HTML).read_bytes()
    fmt = "Version:1.0\r\nStartHTML:{:010d}\r\nEndHTML:{:010d}\r\nStartFragment:{:010d}\r\nEndFragment:{:010d}\r\n"
    start = len(fmt.format(0, 0, 0, 0))
    marker = b"<!--StartFragment-->"
    header = fmt.format(start, start + len(html), start + html.index(marker) + len(marker),
                        start + html.index(b"<!--EndFragment-->"))
    cmd = ("Add-Type -AssemblyName System.Windows.Forms; "
           "$h=[Console]::OpenStandardInput(); $m=[IO.MemoryStream]::new(); $h.CopyTo($m); "
           "$d=[Windows.Forms.DataObject]::new(); $m.Position=0; $d.SetData('HTML Format',$m); "
           "[Windows.Forms.Clipboard]::SetDataObject($d,$true,8,100)")
    subprocess.run(["powershell.exe", "-NoProfile", "-STA", "-Command", "$ErrorActionPreference='Stop';" + cmd],
                   input=header.encode("ascii") + html, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    gen = subs.add_parser("generate")
    gen.add_argument("--job", type=Path, action="append")
    gen.add_argument("--group", type=Path)
    gen.add_argument("--package", action="append", metavar="PID=ZIP")
    gen.add_argument("--editorial", type=Path)
    gen.add_argument("--config", type=Path)
    gen.add_argument("--theme", choices=THEMES, default="ink")
    for action in ("generate", "render", "step", "status", "copy", "template"):
        p = gen if action == "generate" else subs.add_parser(action)
        p.add_argument("--out", type=Path, required=True)
        if action == "render":
            p.add_argument("--theme", choices=THEMES)
        if action == "step":
            p.add_argument("numbers", nargs="+", type=int, choices=range(1, 12))
            p.add_argument("--undo", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    if args.action == "template":
        with out.open("x", encoding="utf-8") as f:
            json.dump({"layouts": {kind: content.default_nodes(kind) for kind in content._LAYOUT_KINDS},
                       "footer": {"pc_text": "CodeFun2000.com", "pc_url": "https://codefun2000.com"}},
                      f, ensure_ascii=False, indent=2)
        return
    if args.action == "generate":
        info = generate(args)
    else:
        info = read(out / META)
        if args.action == "render":
            if args.theme:
                info["theme"] = args.theme
            paint(out, info)
        elif info["fingerprint"] != digest(out):
            raise ValueError("文稿已修改，先 render 并重新核对内容")
        elif args.action == "step":
            done = set(info["checked"])
            if args.undo:
                done.difference_update(args.numbers)
            else:
                done.update(args.numbers)
            info["checked"] = sorted(done)
            record(out, info)
        elif args.action == "copy":
            if 1 not in info["checked"]:
                raise ValueError("复制前请先核对内容并登记第 1 项")
            clipboard(out)
    print(json.dumps({"title": info["title"], "brief": info["brief"], "out": str(out),
                      "warnings": info["warnings"], "checked": info["checked"],
                      "complete": len(info["checked"]) == len(STEPS)}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, ImportError) as exc:
        raise SystemExit(str(exc))
