"""预约华为 OD 场次、公开后生成小红书素材，以及离线验收归档。"""
import argparse
import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zipfile import ZipFile

import publish
import review
import xhs
from authoring.workflows import LEVEL_FILE, is_huawei_od


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def instant(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(dt.utcoffset() is not None, "时间戳缺少时区")
    return dt


def check(plan_path, bundle, jobs, session, expected_pids, at):
    record = read(plan_path)
    plan = record["plan"]
    pids = [item["pid"] for item in plan["problems"]]
    match_plan(plan, expected_pids, at)
    require(record["chapter"] == "hwod / " + session, "归档场次不符")
    require(pids and len(jobs) == len(pids) == len(set(pids)), "题目数量或 PID 不符")
    require(record["hidden_verified"] == pids, "缺少本批次隐藏核验")
    receipt = read(bundle / "公开回查.json")
    require(receipt["planId"] == plan["planId"] and receipt["chapter"] == record["chapter"], "计划或章节不符")
    require(receipt["public"] == pids and len(receipt["hidden"]) == len(pids)
            and all(v is False for v in receipt["hidden"]), "公开回执题序或状态不符")
    due = instant(plan["releaseAt"])
    checked = instant(receipt["verified_at_utc"])
    require(checked >= due, "回查时间早于约定公开时间")
    report = read(bundle / "生成报告.json")
    require(report["pids"] == pids and report["text"] == (bundle / "文案.md").read_text(encoding="utf-8-sig"), "报告与文案或题序不符")
    sources = report["image_sources"]
    expected = set()
    for index, (job, pid) in enumerate(zip(jobs, pids), 1):
        upload = read(job / "上传回执.json")
        params, files, digest = publish.checked(job)
        require(is_huawei_od(params), "题包须属于华为 OD")
        publish.check_chapter_target(session, params["exam_date"], "od")
        require(params["exam_date"] == report["exam_date"] and int(params["index"]) == index, "题包日期或题序不符")
        require(upload["pid"] == pid and upload["digest"] == digest, f"{pid} 题包或回执不符")
        names = [f"{index + 2:02d}_题目内容_{index}.jpg"]
        if index == len(jobs):
            names.append(f"{max(6, len(jobs) + 3):02d}_题解.jpg")
        for name in names:
            row = sources[name]
            source = "题解.md" if name.endswith("_题解.jpg") else LEVEL_FILE[params["rewrite_level"]]
            require(row["pid"] == pid and row["source"] == source, f"{name} 来源错误")
            require(hashlib.sha256(files[source].encode()).hexdigest() == row["source_sha256"], f"{name} 来源版本不符")
            xhs.verify_capture(bundle, name, pid, "题解区" if name.endswith("_题解.jpg") else "题目内容",
                               report.get("site_captures", {}).get(name, {}))
            expected.add(name)
    require(set(sources) == expected, "图片来源清单多项或缺项")
    members = expected | {"公开回查.json", "01_主站截图.png", "文案.md", "生成报告.json"}
    with ZipFile(bundle / "素材包.zip") as archive:
        require(sorted(archive.namelist()) == sorted(members) and archive.testzip() is None, "ZIP 成员或 CRC 错误")
        for name in members:
            require(archive.read(name) == (bundle / name).read_bytes(), f"ZIP 与目录不一致：{name}")
    beijing = timezone(timedelta(hours=8))
    return {"章节": record["chapter"], "题号": pids, "约定时间": due.astimezone(beijing).isoformat(),
            "公开回查": checked.astimezone(beijing).isoformat(), "ZIP成员": len(members), "归档验收": "通过"}



BEIJING = timezone(timedelta(hours=8))


def beijing_time(value):
    require("T" in value or " " in value, "北京时间须包含日期与时分")
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=BEIJING)
    require(dt.utcoffset() == timedelta(hours=8), "请使用北京时间或 +08:00")
    return dt


def match_plan(plan, pids, at):
    require(plan.get("kind") == "problems" and plan.get("planId")
            and [p["pid"] for p in plan["problems"]] == pids
            and instant(plan["releaseAt"]) == at, "计划类型、题序或约定时间不符")


def live(args, at, key):
    pids, session = args.pid, args.session
    chapter = "hwod / " + session
    date = None
    packages = []
    for index, (job, pid) in enumerate(zip(args.job, pids), 1):
        params, files, digest = publish.checked(job)
        upload = read(job / "上传回执.json")
        require(is_huawei_od(params) and params["solution_mode"] != "choice", "需要华为 OD 编程题")
        require(upload["pid"] == pid and upload["digest"] == digest and int(params["index"]) == index,
                "本地回执、题包或题序不符")
        publish.check_chapter_target(session, params["exam_date"], "od")
        require(date is None or date == params["exam_date"], "题包跨场次")
        date = params["exam_date"]
        if upload.get("diagram_required"):
            images = publish.diagram.bind(job, digest, pid)
            hashes = publish.diagram.fingerprint(images)
            require(hashes == upload["diagram_required"] == upload["readback"]["diagrams"], "配图记录不符")
            publish.diagram.screens(job, pid, hashes)
        packages.append((params, files, upload))
    dag = publish.call("oj_get_problem_set", {"domainId": "system", "psid": "hwod", "view": "dag"}, key)["dag"]
    require([n["pids"] for n in dag if n["title"] == session] == [pids], "线上章节题序不符")
    if args.action in {"schedule", "reschedule"}:
        require(at > datetime.now(BEIJING), "预约时间已过")
        details = publish.call("oj_get_problems_with_solutions", {"domainId": "system", "pids": pids}, key)["data"]
        require(len(details) == len(pids) and {r["pid"] for r in details} == set(pids)
                and all(r.get("hidden") is True for r in details)
                and set(pids).isdisjoint(publish.problem_ids(key, False)), "预约前须核实全部隐藏")
        by_pid = {row["pid"]: row for row in details}
        for params, files, upload in packages:
            title = publish.oj_format.publication(files, params)["title"]
            publish.verify_od_title(upload["pid"], title, by_pid[upload["pid"]])
        # Stable across retries; a changed time must never silently create a second plan.
        batch = "hwod-" + hashlib.sha256((session + "|" + ",".join(pids)).encode()).hexdigest()[:24]
        if args.action == "reschedule":
            require(args.plan.is_file(), "改约需要已有计划回执")
        args.plan.parent.mkdir(parents=True, exist_ok=True)
        if args.plan.exists():
            saved = read(args.plan)
            require(saved["chapter"] == chapter and saved["hidden_verified"] == pids, "回执属于其他批次")
            prior = instant(saved["plan"]["releaseAt"])
            match_plan(saved["plan"], pids, prior)
            ref = {"planId": saved["plan"]["planId"]}
            if args.action == "reschedule":
                current = publish.call("oj_get_release_plan", dict(kind="problems", **ref), key)["plan"]
                require(current["planId"] == ref["planId"] and current["status"] == "pending", "计划不可改约")
                if instant(current["releaseAt"]) != at:
                    match_plan(current, pids, prior)
                    publish.call("oj_update_release_plan", dict(kind="problems", releaseAt=at.isoformat(), **ref), key)
            else:
                match_plan(saved["plan"], pids, at)
        else:
            payload = dict(domainId="system", pids=pids, releaseAt=at.isoformat(), batchKey=batch, name=chapter)
            preview = publish.call("oj_create_problem_release_plan", dict(payload, dryRun=True), key)
            require(preview.get("dryRun") is True, "预约预检失败")
            created = publish.call("oj_create_problem_release_plan", payload, key)["plan"]
            match_plan(created, pids, at)
            ref = {"planId": created["planId"]}
        plan = publish.call("oj_get_release_plan", dict(kind="problems", **ref), key)["plan"]
        match_plan(plan, pids, at)
        require(plan["planId"] == ref["planId"] and plan["status"] == "pending", "预约未处于待执行状态")
        publish.atomic_json(args.plan, dict(plan=plan, hidden_verified=pids, chapter=chapter))
        return {"预约": plan["planId"], "北京时间": at.isoformat()}
    require(datetime.now(BEIJING) >= at, "尚未到约定公开时间")
    saved = read(args.plan)
    require(saved["chapter"] == chapter and saved["hidden_verified"] == pids, "预约回执不符")
    match_plan(saved["plan"], pids, at)
    plan_id = saved["plan"]["planId"]
    plan = publish.call("oj_get_release_plan", dict(kind="problems", planId=plan_id), key)["plan"]
    match_plan(plan, pids, at)
    require(plan["planId"] == plan_id, "线上计划编号不符")
    deadline = time.monotonic() + 120
    while True:
        try:
            remote = xhs.require_public(key, pids)
            break
        except xhs.VisibilityError:
            if not args.wait or time.monotonic() >= deadline:
                raise
            time.sleep(5)
    rows = []
    for job, (params, files, upload) in zip(args.job, packages):
        pid = upload["pid"]
        require(review.record_for(job, upload).get("status") == "confirmed", f"{pid} 原图核对尚未确认")
        publish.verify_od_title(pid, publish.oj_format.publication(files, params)["title"], remote[pid])
        row = xhs.material_row(params, files, upload)
        assets = publish.diagram.bind(job, upload["digest"], pid) if upload.get("diagram_required") else {}
        require(publish.same_markdown(remote[pid]["content"], publish.diagram.embed(row["statement"], assets, "stmt")), f"{pid} 线上题面不符")
        solutions = publish.call("oj_get_problem", dict(domainId="system", pid=pid, view="solution"), key)["data"]
        require(any(publish.same_markdown(s["content"], publish.diagram.embed(row["solution"], assets, "sol")) for s in solutions), f"{pid} 线上题解不符")
        rows.append(row)
    evidence = dict(planId=plan_id, chapter=chapter, public=pids, hidden=[False] * len(pids),
                    verified_at_utc=datetime.now(timezone.utc).isoformat())
    if args.bundle.exists():
        check(args.plan, args.bundle, args.job, session, pids, at)
    xhs.render_materials(rows, args.bundle, public_check=evidence, reuse=True, captures=getattr(args, "captures", None))
    return check(args.plan, args.bundle, args.job, session, pids, at)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("schedule", "reschedule", "deliver", "verify"))
    cli.add_argument("--session", required=True, help="hwod 题库完整章节名")
    cli.add_argument("--pid", action="append", required=True)
    cli.add_argument("--at", required=True, help="北京时间，含日期与时分")
    cli.add_argument("--job", type=Path, action="append", required=True)
    cli.add_argument("--plan", type=Path, required=True)
    cli.add_argument("--bundle", type=Path)
    cli.add_argument("--captures", type=Path, help="本场真实网站截图 captures.json")
    cli.add_argument("--wait", action="store_true", help="交付进程保持运行至约定时刻，并等待公开回查")
    args = cli.parse_args()
    require(len(args.job) == len(args.pid) == len(set(args.pid)), "PID 重复或题包数量不符")
    require(not args.wait or args.action == "deliver", "--wait 仅用于 deliver")
    require(args.action in {"schedule", "reschedule"} or args.bundle is not None, "请指定 --bundle")
    at = beijing_time(args.at)
    if args.action == "verify":
        result = check(args.plan, args.bundle, args.job, args.session, args.pid, at)
    else:
        key = os.environ.get("CF_API_KEY", "").strip()
        require(key, "需要 CF_API_KEY")
        if args.wait:
            match_plan(read(args.plan)["plan"], args.pid, at)
            while (remaining := (at - datetime.now(BEIJING)).total_seconds()) > 0:
                time.sleep(min(60, remaining))
        result = live(args, at, key)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as error:
        raise SystemExit(str(error)) from None
