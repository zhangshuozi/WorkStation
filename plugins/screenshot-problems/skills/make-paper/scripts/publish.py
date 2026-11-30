"""Upload a checked question package and verify the OJ copy."""
import argparse
import getpass
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urlsplit
import uuid
import zipfile

import paper
import history
import review
import oj_format
from authoring import choice
from authoring import mcp_client as gateway
from authoring.workflows import track_cn


OJ_BASE_URL = "https://codefun2000.com"
PID_PATTERN = r"P0*[1-9][0-9]*"


def pid_from_url(url):
    parts = urlsplit(url)
    match = re.fullmatch(rf"/p/({PID_PATTERN})/?", parts.path)
    if parts.scheme != "https" or parts.netloc != "codefun2000.com" or not match:
        raise ValueError("目标须是 https://codefun2000.com/p/P题号 形式的主站链接。")
    return match[1]


def atomic_json(path, data):
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf8",dir=path.parent,delete=False) as tmp:
        json.dump(data,tmp,ensure_ascii=False,indent=2)
    os.replace(tmp.name,path)


def call(name,body,key):
    result=gateway.call_tool(name,body,key,timeout=180)
    if not isinstance(result,dict) or result.get("ok") is False or result.get("success") is False:
        raise ValueError(f"OJ 未确认 {name} 成功，请核对上传回执。")
    return result


def checked(job):
    report=json.loads(paper.read(job/"校验.json"))
    task=(job/"task.json").read_bytes()
    data=(job/"题包.zip").read_bytes()
    if not report.get("ok") or hashlib.sha256(data).hexdigest()!=report.get("archive_sha256") or hashlib.sha256(task).hexdigest()!=report.get("task_sha256"):
        raise ValueError("题包或场次与校验结果不匹配，请重新运行 finish。")
    if any("未校验" in w or "未实测" in w for w in report.get("warnings", [])):
        raise ValueError("有标程尚未完成本机实测，请配置编译器后重跑 finish。")
    task_data = json.loads(task)
    paper.check_images(job, task_data)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        current = paper.problem_files(job / "problem")
        if set(z.namelist()) != {"problem/" + name for name in current} or any(
            z.read("problem/" + name) != source.read_bytes() for name, source in current.items()
        ):
            raise ValueError("本地题目文件在打包后有改动，请先重新校验。已有上传回执时请先核对回执。")
        selected = [name for name in current if (
            "/" not in name and name.endswith((".md", ".txt", ".json"))
            or name.startswith("data/") and "/" not in name[5:]
        )]
        files = {name: z.read("problem/" + name).decode("utf-8-sig").replace("\r\n", "\n")
                 for name in selected}
    return task_data["params"],files,report["archive_sha256"]


def problem_ids(key, include_hidden):
    result=call("oj_list_problem_ids",{"domainId":"system","includeHidden":include_hidden},key)
    rows=result.get("pids")
    if rows is None:
        rows=[r["pid"] for r in result["problems"]]
    if not isinstance(rows,list) or any(not isinstance(x,str) or not x.strip() for x in rows):
        raise ValueError("OJ 题号清单不完整，无法确认题号或公开状态。")
    return rows


def next_pid(key):
    rows = problem_ids(key, include_hidden=True)
    ids=[s[1:] for s in rows if re.fullmatch(r"P[0-9]+",s,re.I)]
    occupied=set(map(int,ids))
    number=1
    while number in occupied:
        number+=1
    widths=[len(s) for s in ids if s.startswith("0")]
    width=max(set(widths),key=widths.count) if widths else 0
    return "P"+str(number).zfill(width)


def normalized(text):
    return text.replace("\r\n", "\n") if isinstance(text, str) else None


def same_markdown(actual, expected):
    return isinstance(actual, str) and normalized(actual).strip() == expected.strip()


def verify_choice(view, questions, bank, key):
    files = view("testdata").get("files") or {}
    config = files.get("config.yaml", "")
    rows = choice.config_rows(config)
    if len(rows) != len(questions):
        raise ValueError("选择题配置回读的题数不符。")
    for index, ((qid, score), question) in enumerate(zip(rows, questions), 1):
        remote = call("oj_get_choice_question", {"bankSlug": bank, "qid": qid}, key).get("question") or {}
        if score != question["score"] or any(
            remote.get(field) != question[field] for field in ("options", "answer")
        ) or any(not same_markdown(remote.get(field), question[field]) for field in ("content", "solution")):
            raise ValueError(f"第 {index} 道选择题的题干、选项、答案、解析或分值回读不符。")


def publish(job,key,pid=None,bank=None,target_url=None):
    if not key or key.startswith("sk-"):
        raise ValueError("上传需要 OJ API Key。请设置 CF_API_KEY 或用 --ask-key 隐藏输入。")
    p,files,digest=checked(job)
    origin=(p.get("company") or p.get("company_name") or "")+track_cn(p)
    date=p.get("exam_date") or ""
    if not origin or not date:
        raise ValueError("请补充本题的来源及场次日期后重新校验。")
    quiz=p["solution_mode"]=="choice"
    metadata = oj_format.publication(files, p)
    face = metadata["content"]
    solution=files["题解.md"]
    questions = []
    if quiz:
        pack = json.loads(files["选择题.json"])
        questions = [{**{field: q[field] for field in ("options", "score", "answer", "solution")},
                      "content": q["stem"], "tag1": q.get("tag1", ""), "tag2": q.get("tag2", ""),
                      "difficulty": int(q.get("difficulty") or 5)} for q in pack["questions"]]
        if any(not isinstance(q["score"], int) or q["score"] <= 0 for q in questions):
            raise ValueError("选择题含未确认分值，请核对卷面后重新校验。")
    data = {name[5:]: content for name, content in files.items()
            if name.startswith("data/") and "/" not in name[5:] and name != "data/README.md"}
    if not quiz and not data:
        raise ValueError("题包缺少测试数据。")
    if target_url:
        pid = pid_from_url(target_url)
    if pid and not re.fullmatch(PID_PATTERN,pid):
        raise ValueError("题号格式应为 P 加正整数。")
    journal=job/"上传回执.json"
    state=json.loads(paper.read(journal)) if journal.exists() else {}
    endpoint = hashlib.sha256(gateway.mcp_url().encode()).hexdigest()
    if state and (state["digest"]!=digest or state["date"]!=date or state["origin"]!=origin or
                  state["endpoint"]!=endpoint or pid and pid!=state["pid"] or bank and state.get("bank")!=bank):
        raise ValueError("已有回执对应其他题包、题号、场次或网关，请先核对。")
    tools=gateway.list_tools(key)
    needed={"oj_create_problem","oj_get_problem","oj_upload_problem_solution",
            "oj_update_problem", "oj_list_problem_ids"}
    if quiz:
        needed.update(("oj_publish_choice_paper", "oj_get_choice_question", "oj_get_choice_banks"))
    else:
        needed.add("oj_upload_problem_testdata")
    if not needed.issubset(tools):
        raise ValueError("OJ 网关缺少 "+", ".join(sorted(needed-tools)))
    bank=bank or state.get("bank")
    if quiz and not bank:
        banks=call("oj_list_choice_banks",{},key).get("banks",[]) if "oj_list_choice_banks" in tools else []
        matches=[b["slug"] for b in banks if b.get("slug") and origin.replace("方向","") in re.sub(r"\s|校招|方向","",b.get("name",""))]
        if len(matches)!=1:
            raise ValueError("请补充本卷所属的选择题集合（bank slug）。")
        bank=matches[0]
    if quiz and state.get("phase", "new") in ("new", "updating", "created"):
        taxonomy = call("oj_get_choice_banks", {"bankSlug": bank, "includeQuestions": False}, key).get("bank")
        if not taxonomy:
            raise ValueError(f"未找到选择题集合 {bank}。")
        for question in questions:
            question["tag1"], question["tag2"] = choice.fit_tags(question["tag1"], question["tag2"], taxonomy)
    if not state:
        state=dict(pid=pid or next_pid(key),digest=digest,date=date,origin=origin,bank=bank,
                   batch="screens-"+uuid.uuid4().hex,phase="new",endpoint=endpoint,auto_pid=not pid,
                   allow_update=bool(target_url))
        atomic_json(journal,state)
    base={"domainId":"system","pid":state["pid"]}
    def invoke(name,**args):
        try:
            return call(name,{**base,**args},key)
        except (gateway.McpError, PermissionError) as error:
            history.record(job, "upload", "gateway-error", tool=name, pid=state["pid"],
                           phase=state["phase"], status=getattr(error, "status", None))
            raise
    def phase(value):
        state["phase"]=value
        atomic_json(journal,state)
        history.record(job, "upload", value, pid=state["pid"])
    def view(kind):
        return invoke("oj_get_problem",view=kind)
    def choice_statement():
        result = call("oj_get_problems_with_solutions", {"domainId": "system", "pids": [base["pid"]]}, key)
        rows = result.get("data")
        if not isinstance(rows, list):
            raise ValueError("选择题卷面列表回读格式异常。")
        return next((row.get("content", "") for row in rows if row.get("pid") == base["pid"]), None)
    def statement():
        try:
            result = view("statement")
        except gateway.McpError:
            if not quiz or "oj_get_problems_with_solutions" not in tools:
                raise
            result = {"data": choice_statement()}
        else:
            if quiz and result.get("data") == "" and "oj_get_problems_with_solutions" in tools:
                result = {"data": choice_statement()}
        return result
    if state["phase"]=="creating":
        # An interrupted creation cannot establish ownership of a remote PID.
        raise ValueError(f"上次创建 {state['pid']} 的结果未确认，请核对主站记录后处理。")
    if state["phase"]=="new":
        exists = False
        for attempt in range(3):
            try:
                current=statement()
                if "data" not in current:
                    raise ValueError("预检响应缺少题面，无法确认题号是否空闲。")
                if current["data"] is None:
                    break
                if state.get("allow_update"):
                    exists = True
                    break
            except gateway.ToolError as err:
                msg=str((err.details or {}).get("message","")) if isinstance(err.details,dict) else ""
                if err.status==404 or err.status==200 and msg==f"{state['pid']} in system not found":
                    break
                raise
            if not state["auto_pid"] or pid or attempt == 2:
                raise ValueError("目标题号已被占用，请核对题号。")
            state["pid"] = next_pid(key)
            base["pid"] = state["pid"]
            atomic_json(journal,state)
        if exists and not quiz:
            remote_files = view("testdata").get("files")
            if not isinstance(remote_files, dict) or set(remote_files) - data.keys():
                raise ValueError("目标题有题包之外的测试文件，请先核对现有 OJ 数据。")
        phase("updating" if exists else "creating")
    if state["phase"] in ("creating", "updating"):
        update = state["phase"] == "updating"
        body = metadata if update else {**metadata, "hidden": True}
        invoke("oj_update_problem" if update else "oj_create_problem", **body)
        phase("created")
    if quiz:
        if state["phase"] == "created":
            payload = dict(questions=questions, bankSlug=bank, batchKey=state["batch"],
                           scores={"single": 6, "multi": 12})
            invoke("oj_publish_choice_paper", **payload, dryRun=True)
            phase("writing-paper")
            invoke("oj_publish_choice_paper", **payload)
            phase("paper")
        elif state["phase"] == "writing-paper":
            verify_choice(view, questions, bank, key)
            phase("paper")
    if quiz and state["phase"]=="paper":
        invoke("oj_update_problem", **metadata)
        phase("metadata")
    def has_solution():
        rows=view("solution").get("data")
        if not isinstance(rows,list):
            raise ValueError("题解回读格式异常。")
        return any(isinstance(row,dict) and same_markdown(row.get("content"), solution) for row in rows)
    if state["phase"] in ("created","metadata"):
        if not has_solution():
            invoke("oj_upload_problem_solution",solution=solution)
        phase("solution")
    if not quiz and state["phase"]=="solution":
        remote=view("testdata").get("files")
        if not isinstance(remote,dict):
            raise ValueError("测试数据回读格式异常。")
        missing={n:v for n,v in data.items() if normalized(remote.get(n))!=v}
        batch={}
        size=0
        for n,v in missing.items():
            length=len(json.dumps({n:v},ensure_ascii=False).encode())
            if batch and size+length>1200000:
                invoke("oj_upload_problem_testdata",files=batch,overwrite=True)
                batch,size={},0
            batch[n]=v
            size+=length
        if batch:
            invoke("oj_upload_problem_testdata",files=batch,overwrite=True)
        phase("data")
    state.pop("readback", None)
    state.pop("public", None)
    phase("readback")
    remote_statement = statement().get("data")
    if isinstance(remote_statement, str):
        (job / "OJ回读题面.md").write_text(normalized(remote_statement), encoding="utf-8", newline="\n")
    if not same_markdown(remote_statement, face) or not has_solution():
        raise ValueError("OJ 题面或题解回读与本地不同，请核对回执。")
    if quiz:
        verify_choice(view, questions, bank, key)
        state["readback"] = {"statement": True, "solution": True, "questions": len(questions)}
    else:
        got=view("testdata").get("files",{})
        if any(normalized(got.get(n))!=v for n,v in data.items()):
            phase("solution")
            raise ValueError("测试数据回读不一致。可重试以补传缺失文件。")
        state["readback"] = {"statement": True, "solution": True, "testdata_files": len(data)}
    if state.get("ai_tags") != "aligned" and "oj_download_problem_zip" in tools:
        tags = oj_format.exported_tags(key, state["pid"])
        if not tags.get("ai") and "oj_generate_problem_ai_tags" in tools:
            try:
                invoke("oj_generate_problem_ai_tags", cover=True)
            except (gateway.McpError, PermissionError):
                pass
            tags = oj_format.exported_tags(key, state["pid"])
        if tags.get("ai"):
            alg_tags = tags["ai"]
            if not (set(tags["tag"]) == set(tags["alg_tag"]) == set(alg_tags)):
                try:
                    invoke("oj_update_problem", tag=alg_tags, alg_tag=",".join(alg_tags))
                except (gateway.McpError, PermissionError):
                    pass
                else:
                    tags = oj_format.exported_tags(key, state["pid"])
            if tags and set(tags["tag"]) == set(tags["alg_tag"]) == set(alg_tags):
                state["ai_tags"] = "aligned"
        state.setdefault("ai_tags", "pending")
    phase("opening")
    if state["pid"] not in problem_ids(key, include_hidden=False):
        invoke("oj_update_problem", hidden=False)
        if state["pid"] not in problem_ids(key, include_hidden=False):
            raise ValueError(f"网关未在公开题号清单中返回 {state['pid']}，请检查公开权限后重试。")
    state["public"] = True
    state["url"] = f"{OJ_BASE_URL}/p/{state['pid']}"
    phase("verified")
    review.write_report(job, state)
    return state


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--job",type=Path,required=True)
    target = cli.add_mutually_exclusive_group()
    target.add_argument("--pid", help="指定新题的 PID")
    target.add_argument("--target-url", help="按 OJ 题目链接发布到指定位置，可更新该题")
    cli.add_argument("--bank")
    cli.add_argument("--ask-key",action="store_true")
    args=cli.parse_args()
    key=getpass.getpass("OJ API Key: ") if args.ask_key else os.environ.get("CF_API_KEY","").strip()
    with history.job_lock(args.job):
        try:
            state=publish(args.job,key,args.pid,args.bank,target_url=args.target_url)
        except (ValueError, KeyError, OSError, TypeError) as error:
            # Gateway responses are untrusted and may echo request details.
            detail = (f"网关调用失败（{type(error).__name__}，HTTP {getattr(error, 'status', '未知')}）"
                      if isinstance(error, (gateway.McpError, PermissionError)) else str(error))
            if key:
                detail = detail.replace(key, "[已隐藏]")
            history.record(args.job, "upload", "failed", error=detail)
            raise ValueError(detail) from None
    print(f"已上传、回读并公开 {state['pid']}。\n{state['url']}\n{args.job / review.REPORT}")


if __name__=="__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, PermissionError, TypeError) as err:
        sys.exit(f"上传中止：{err}")
