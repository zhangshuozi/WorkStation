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
import time
from urllib.parse import urlsplit
import uuid
import zipfile

import paper
import history
import huawei_direction
import review
import oj_format
import diagram
from authoring import choice
from authoring import mcp_client as gateway
from authoring.workflows import campus_position, is_huawei_campus, is_huawei_od, track_cn


OJ_BASE_URL = "https://codefun2000.com"
PID_PATTERN = r"P0*[1-9][0-9]*"
HUAWEI_AI_BANK = "hw"
HUAWEI_AI_BANK_NAME = "华为校招机考题库"
CHOICE_BANK_TOOL = "oj_get_choice_banks"
CHOICE_QUESTION_TOOL = "oj_get_choice_question"
CHOICE_PLAN_TOOLS = {"oj_get_release_plan", "oj_update_release_plan"}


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
    for delay in (30, 60, None):
        try:
            result = gateway.call_tool(name, body, key, timeout=180)
            break
        except gateway.ToolError as error:
            if name != "oj_upload_problem_testdata" or not body.get("overwrite") or error.status != 429 or delay is None:
                raise
            time.sleep(delay)
    if name == "oj_upload_problem_solution" and isinstance(result, str):
        pid = body.get("pid")
        if pid and result.strip().endswith(f"{pid} solution upload success"):
            return {}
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
    if task_data["params"]["solution_mode"] == "leetcode" and not any(
        c.get("name") == "核心代码 v1 协议和服务端标程" and c.get("ok") for c in report.get("checks", [])
    ):
        raise ValueError("核心代码题包缺少 v1 校验记录，请按新版规范运行 finish。")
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


def verify_choice(view, questions, bank, key, tools):
    files = view("testdata").get("files") or {}
    config = files.get("config.yaml", "")
    rows = choice.config_rows(config)
    if len(rows) != len(questions):
        raise ValueError("选择题配置回读的题数不符。")
    qids = [qid for qid, _ in rows]
    if len(set(qids)) != len(qids) or any(qid <= 0 for qid in qids):
        raise ValueError("选择题配置回读出现无效或重复的 qid。")

    tool = CHOICE_QUESTION_TOOL if CHOICE_QUESTION_TOOL in tools else CHOICE_BANK_TOOL
    bank_questions = {}
    if tool == CHOICE_BANK_TOOL:
        result = call(tool, {"bankSlug": bank, "includeQuestions": True}, key)
        items = result.get("questions")
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ValueError(f"选择题集合 {bank} 回包没有可核对的题目列表。")
        wanted = set(qids)
        for item in items:
            qid = item.get("qid")
            if type(qid) is int and qid in wanted:
                if qid in bank_questions:
                    raise ValueError(f"选择题集合 {bank} 回包包含重复的 qid {qid}。")
                bank_questions[qid] = item

    for index, ((qid, score), question) in enumerate(zip(rows, questions), 1):
        if "qid" in question and qid != question["qid"]:
            raise ValueError(f"第 {index} 题应复用 QID {question['qid']}，卷面回读为 {qid}。")
        if tool == CHOICE_QUESTION_TOOL:
            remote = call(tool, {"bankSlug": bank, "qid": qid}, key).get("question")
        else:
            remote = bank_questions.get(qid)
        if not isinstance(remote, dict) or not remote or remote.get("qid", qid) != qid:
            raise ValueError(f"第 {index} 道选择题（qid {qid}）未在集合 {bank} 中回读到。")
        if "type" in question and remote.get("type") != question["type"]:
            raise ValueError(f"第 {index} 道选择题（qid {qid}）单选或多选题型回读不符。")
        if score != question["score"] or any(
            remote.get(field) != question[field] for field in ("options", "answer")
        ) or any(not same_markdown(remote.get(field), question[field]) for field in ("content", "solution")):
            raise ValueError(f"第 {index} 道选择题（qid {qid}）的题干、选项、答案、解析或分值回读不符。")
    return {"questions": len(qids), "qids": qids, "question_tool": tool}


def release_choice_plan(state, questions, key):
    ref = {"kind": "choice-paper", "batchKey": state["batch"]}
    # The service includes only newly created bank questions in the release plan.
    new_qids = [qid for qid, question in zip(state["readback"]["qids"], questions) if "qid" not in question]
    expected = {"pid": state["pid"], "batchKey": state["batch"], "qids": new_qids}

    def read_plan():
        plan = call("oj_get_release_plan", ref, key).get("plan") or {}
        if any(plan.get(field) != value for field, value in expected.items()):
            raise ValueError("发布计划的卷面、批次或题号与已回读结果不符。")
        return plan

    plan = read_plan()
    if plan.get("status") in {"pending", "failed"}:
        call("oj_update_release_plan", {**ref, "action": "publish"}, key)
        plan = read_plan()
    if plan.get("status") != "released":
        raise ValueError("选择题发布计划尚未确认公开，请核对计划后继续。")



def verify_nonai_submissions(job, state, solution, key):
    username = os.environ.get("CF_UNAME") or os.environ.get("HYDRO_API_UNAME")
    password = os.environ.get("CF_PASSWORD") or os.environ.get("HYDRO_API_PASSWORD")
    journal = job / "上传回执.json"
    records = state.setdefault("judge", {})
    correct = solution.split("# 正确解法", 1)[-1]
    for language, platform in (("python", "py.py3"), ("cpp", "cc.cc14o2"), ("java", "java")):
        saved = records.get(language, {})
        if saved.get("accepted") is True and saved.get("rid"):
            continue
        if saved.get("pending"):
            raise ValueError(f"{language} 上次交题结果待核实，RID {saved.get('rid') or '尚未返回'}。请核对已有提交记录。")
        if not username or not password:
            raise ValueError("华为非 AI 三语言线上验题需要配置交题账号 CF_UNAME 和 CF_PASSWORD。")
        blocks = re.findall(rf"^```{language}[ \t]*\n(.*?)^```[ \t]*$", correct, re.M | re.S)
        if len(blocks) != 1 or not blocks[0].strip():
            raise ValueError(f"无法唯一确定 {language} 正解代码。")
        records[language] = {"pending": True}
        atomic_json(journal, state)
        try:
            response = gateway.call_tool("oj_submit_code", {"domainId": "system", "pid": state["pid"],
                            "uname": username, "password": password, "lang": platform,
                            "code": blocks[0], "timeoutMs": 180000}, key, timeout=240)
        except gateway.ToolError as error:
            if not isinstance(error.details, dict) or not error.details.get("rid"):
                raise
            response = {"rid": error.details["rid"]}
        if not isinstance(response, dict):
            raise ValueError(f"{language} 评测回执格式异常，请核对已有提交记录。")
        result = response.get("result") if isinstance(response.get("result"), dict) else {}
        rid = result.get("rid") or response.get("rid")
        accepted = result.get("isAccepted")
        if not rid:
            raise ValueError(f"{language} 评测回执缺少 RID，请核对已有提交记录。")
        if not isinstance(accepted, bool) or response.get("ok") is False:
            records[language] = {"rid": rid, "pending": True}
            atomic_json(journal, state)
            history.record(job, "upload", "judge-pending", pid=state["pid"], language=language, rid=rid)
            raise ValueError(f"{language} 已收到 RID {rid}，最终判定待回查。")
        records[language] = {"rid": rid, "accepted": accepted, "score": result.get("score")}
        status = result.get("status")
        if isinstance(status, dict):
            records[language]["status"] = status.get("name") or status.get("code")
        failed = result.get("firstFailedCase")
        if isinstance(failed, dict):
            records[language]["first_failed_case"] = failed.get("id")
        atomic_json(journal, state)
        history.record(job, "upload", "judge-result", pid=state["pid"], language=language, **records[language])
        if not accepted:
            raise ValueError(f"{language} 未通过线上评测，记录 {rid}，判定 {records[language].get('status') or '见提交记录'}。")


def verify_chapter(key, slug, title, pid):
    result = call("oj_get_problem_set", {"domainId": "system", "psid": slug, "view": "dag"}, key)
    chapters = result.get("dag")
    if result.get("abbreviation") != slug or not result.get("psid") or not isinstance(chapters, list):
        raise ValueError(f"未读回 {slug} 的完整章节。")
    matches = [c for c in chapters if isinstance(c, dict) and c.get("title") == title]
    members = matches[0].get("pids") if len(matches) == 1 else None
    if not isinstance(members, list) or members.count(pid) != 1:
        raise ValueError(f"{pid} 的场次归属待核对：{slug} / {title}。")
    return {"psid": result["psid"], "slug": slug, "title": title, "position": members.index(pid) + 1}


def verify_od_title(pid, expected, row):
    verify_published_title(pid, expected, row, "OD ")


def verify_published_title(pid, expected, row, label=""):
    if row.get("title") != expected:
        raise ValueError(f"{pid} 的 {label}题名回读不符：预期 {expected}，读到 {row.get('title')!r}。")


def check_chapter_target(title, date, track):
    match = re.match(r"^(\d{4})年(\d{1,2})月(\d{1,2})日", title)
    if match:
        year, month, day = map(int, match.groups())
        if date != f"{year:04}-{month:02}-{day:02}":
            raise ValueError("目标章节日期与题包场次不同。")
    direction = re.search(r"(非\s*)?AI\s*方向", title, re.I)
    if direction and track in {"ai", "nonai"} and bool(direction[1]) != (track == "nonai"):
        raise ValueError("目标章节的 AI 或非 AI 方向与题包不同。")


def publish(job,key,pid=None,bank=None,target_url=None,*,stage_only=None,chapter=None,existing_only=False):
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
        questions = [{**{field: q[field] for field in ("options", "score", "answer", "solution", "type")},
                      **({"qid": q["qid"]} if q.get("qid") is not None else {}),
                      "content": q["stem"], "tag1": q.get("tag1", ""), "tag2": q.get("tag2", ""),
                      "difficulty": int(q.get("difficulty") or 5)} for q in pack["questions"]]
        if any(not isinstance(q["score"], int) or q["score"] <= 0 for q in questions):
            raise ValueError("选择题含未确认分值，请核对卷面后重新校验。")
    data = {name[5:]: content for name, content in files.items()
            if name.startswith("data/") and "/" not in name[5:] and name != "data/README.md"}
    if not quiz and is_huawei_campus(p):
        from authoring.huawei_editorial import layout_ok
        from authoring.huawei_math import math_issue
        issue = math_issue(solution)
        if issue:
            raise ValueError(issue)
        if not layout_ok(solution):
            raise ValueError("华为题解须移除复习卡片及逐语言说明，代码实现直接使用切换器。")
    if not quiz and not data:
        raise ValueError("题包缺少测试数据。")
    if not quiz:
        oj_format.check_programming_assets(face, solution, data)
    if target_url:
        pid = pid_from_url(target_url)
    if pid and not re.fullmatch(PID_PATTERN,pid):
        raise ValueError("题号格式应为 P 加正整数。")
    journal=job/"上传回执.json"
    state=json.loads(paper.read(journal)) if journal.exists() else {}
    if stage_only is False and not state:
        raise ValueError("--release 需要已有上传回执，请核对任务目录。")
    if existing_only and not pid and not state:
        raise ValueError("仅更新已有题时须提供 PID 或目标链接。")
    existing_only = existing_only or state.get("existing_only", False)
    if chapter is not None and (not chapter.strip() or state.get("expected_chapter") not in (None, chapter)):
        raise ValueError("目标章节为空或与原回执不一致，请核对场次。")
    chapter = chapter or state.get("expected_chapter")
    slug = "hwod" if is_huawei_od(p) else "hw" if is_huawei_campus(p) else None
    track = p.get("huawei_track")
    mirror = slug == "hw" and track in huawei_direction.BANKS and stage_only is False
    if mirror:
        chapter, _ = huawei_direction.chapter_names(date, track, chapter)
    if chapter and not slug:
        raise ValueError("按场次核对需要华为校招或 OD 任务。")
    if chapter:
        check_chapter_target(chapter, date, p.get("huawei_track"))
    if stage_only is None:
        stage_only = True
    position = campus_position(p)
    od_program = slug == "hwod" and not quiz
    if od_program and not stage_only and not chapter:
        chapter = f"{int(date[:4])}年{int(date[5:7])}月{int(date[8:10])}日"
    endpoint = hashlib.sha256(gateway.mcp_url().encode()).hexdigest()
    if state and (state["digest"]!=digest or state["date"]!=date or state["origin"]!=origin or
                  state["endpoint"]!=endpoint or pid and pid!=state["pid"] or bank and state.get("bank")!=bank):
        raise ValueError("已有回执对应其他题包、题号、场次或网关，请先核对。")
    tools=gateway.list_tools(key)
    needed={"oj_get_problem","oj_upload_problem_solution",
            "oj_update_problem", "oj_list_problem_ids", "oj_get_problems_with_solutions"}
    if not existing_only:
        needed.add("oj_create_problem")
    if quiz:
        needed.update(("oj_publish_choice_paper", CHOICE_BANK_TOOL))
    else:
        needed.add("oj_upload_problem_testdata")
    if not quiz and p.get("huawei_track") == "nonai" and not stage_only:
        needed.add("oj_submit_code")
    check_od_position = od_program and chapter and (existing_only or not stage_only)
    if chapter and (not stage_only or check_od_position):
        needed.add("oj_get_problem_set")
    if mirror:
        needed.add("oj_update_problem_set")
    if not needed.issubset(tools):
        raise ValueError("OJ 网关缺少 "+", ".join(sorted(needed-tools)))
    if check_od_position:
        target_pid = state["pid"] if state else pid
        observed = verify_chapter(key, slug, chapter, target_pid)
        if observed["position"] != int(p["index"]):
            raise ValueError(f"{target_pid} 的题序已改变或挂章错误：原题序 {p['index']}，章节位置 {observed['position']}。")
    bank=bank or state.get("bank")
    official_bank = quiz and not bank and p.get("huawei_track") == "ai"
    if quiz and not bank:
        if official_bank:
            bank = HUAWEI_AI_BANK
        else:
            banks=call("oj_list_choice_banks",{},key).get("banks",[]) if "oj_list_choice_banks" in tools else []
            matches=[b["slug"] for b in banks if b.get("slug") and origin.replace("方向","") in re.sub(r"\s|校招|方向","",b.get("name",""))]
            if len(matches)!=1:
                raise ValueError("请补充本卷所属的选择题集合（bank slug）。")
            bank=matches[0]
    use_choice_plan = quiz and (bank == HUAWEI_AI_BANK or state.get("choice_plan") or CHOICE_PLAN_TOOLS <= tools)
    if use_choice_plan and not CHOICE_PLAN_TOOLS <= tools:
        raise ValueError("OJ 网关缺少选择题发布计划工具：" + ", ".join(sorted(CHOICE_PLAN_TOOLS - tools)))
    if quiz and state.get("phase", "new") in ("new", "updating", "created"):
        taxonomy = call(CHOICE_BANK_TOOL, {"bankSlug": bank, "includeQuestions": False}, key).get("bank")
        if not isinstance(taxonomy, dict) or not taxonomy:
            raise ValueError(f"未找到选择题集合 {bank}。")
        if bank == HUAWEI_AI_BANK and (taxonomy.get("slug"), taxonomy.get("name")) != (bank, HUAWEI_AI_BANK_NAME):
            raise ValueError("华为 AI 正式题库的标识或名称与预期不符，请先核对题库。")
        history.record(job, "upload", "choice-bank-matched", bank=bank, name=taxonomy.get("name"),
                       automatic=official_bank)
        for question in questions:
            question["tag1"], question["tag2"] = choice.fit_tags(question["tag1"], question["tag2"], taxonomy)
    if not state:
        state=dict(pid=pid or next_pid(key),digest=digest,date=date,origin=origin,bank=bank,
                   batch="screens-"+uuid.uuid4().hex,phase="new",endpoint=endpoint,auto_pid=not pid,
                   allow_update=bool(target_url))
    if existing_only:
        state["allow_update"] = True
        state["existing_only"] = True
    if stage_only and state["pid"] in problem_ids(key, include_hidden=False):
        if not existing_only:
            raise ValueError(f"{state['pid']} 已公开，不能作为隐藏暂存目标。")
        stage_only = False
        if od_program and not chapter:
            chapter = f"{int(date[:4])}年{int(date[5:7])}月{int(date[8:10])}日"
        if chapter and "oj_get_problem_set" not in tools:
            raise ValueError("OJ 网关缺少 oj_get_problem_set")
        if od_program and chapter:
            observed = verify_chapter(key, slug, chapter, state["pid"])
            if observed["position"] != int(p["index"]):
                raise ValueError(f"{state['pid']} 的题序已改变或挂章错误：原题序 {p['index']}，章节位置 {observed['position']}。")
    state["stage_only"] = stage_only
    if chapter:
        state["expected_chapter"] = chapter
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
    assets = {}
    if state.get("diagram_required"):
        assets = diagram.bind(job, digest, state["pid"])
        if diagram.fingerprint(assets) != state["diagram_required"]:
            raise ValueError("已上传任务的配图或图注变化，须重新核对回执")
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
                missing=f"{state['pid']} in system not found"
                if err.status in (404, 200) and (msg == missing or missing in str(err)):
                    break
                raise
            if not state["auto_pid"] or pid or attempt == 2:
                raise ValueError("目标题号已被占用，请核对题号。")
            state["pid"] = next_pid(key)
            base["pid"] = state["pid"]
            atomic_json(journal,state)
        if existing_only and not exists:
            raise ValueError(f"仅更新已有题，但 MCP 未读到 {state['pid']}。请核对题号或访问权限。")
        if exists and not quiz:
            remote_files = view("testdata").get("files")
            if not isinstance(remote_files, dict) or set(remote_files) - data.keys():
                raise ValueError("目标题有题包之外的测试文件，请先核对现有 OJ 数据。")
        if not exists or (job/"diagrams/plan.json").is_file():
            assets = diagram.bind(job, digest, state["pid"])
            # Validate every insertion point before creating a remote record.
            diagram.embed(solution, assets, "sol")
            diagram.embed(face, assets, "stmt")
            if quiz and len(questions) > 1:
                anchors = {a for n, (_, _, a) in assets.items() if n.startswith("sol_")}
                for number, question in enumerate(questions, 1):
                    if "qid" not in question and f"## T{number}" not in anchors:
                        raise ValueError(f"新选择题 T{number} 缺少原理配图")
            required = diagram.TOOLS.copy()
            if any(n.startswith("stmt_") for n in assets):
                required.add("oj_upload_problem_statement")
            if required - tools:
                raise ValueError("缺少配图接口 " + ", ".join(sorted(required - tools)))
            state["diagram_required"] = diagram.fingerprint(assets)
        phase("updating" if exists else "creating")
    if state["phase"] in ("creating", "updating"):
        update = state["phase"] == "updating"
        body = metadata if update else {**metadata, "hidden": True}
        invoke("oj_update_problem" if update else "oj_create_problem", **body)
        phase("created")
    if quiz:
        if state["phase"] == "created":
            payload = dict(questions=questions, bankSlug=bank, batchKey=state["batch"],
                           scores={"single": 6, "multi": 12}, releaseAt=None)
            preview = invoke("oj_publish_choice_paper", **payload, dryRun=True)
            if stage_only and (preview.get("release") or {}).get("releaseAt"):
                raise ValueError("选择卷已有自动公开时间，请核对发布计划后再暂存。")
            phase("writing-paper")
            submitted = invoke("oj_publish_choice_paper", **payload)
            if submitted.get("plan") is not None:
                state["choice_plan"] = True
            phase("paper")
        elif state["phase"] == "writing-paper":
            verify_choice(view, questions, bank, key, tools)
            phase("paper")
    if quiz and state["phase"]=="paper":
        invoke("oj_update_problem", **metadata)
        phase("metadata")
    if assets:
        initial = state["phase"] in ("created", "metadata")
        diagram.sync(invoke, assets, upload=initial)
        solution = diagram.embed(solution, assets, "sol")
        illustrated = diagram.embed(face, assets, "stmt")
        if initial and illustrated != face:
            invoke("oj_upload_problem_statement", content=illustrated)
        face = illustrated
    def has_solution():
        try:
            rows = view("solution").get("data")
        except gateway.ToolError as error:
            details = error.details if isinstance(error.details, dict) else {}
            missing = f"problem {state['pid']}'s admin solution not found"
            if error.status in (200, 404) and details.get("message", str(error)) == missing:
                return False
            raise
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
        choice_readback = verify_choice(view, questions, bank, key, tools)
        state["readback"] = {"statement": True, "solution": True, **choice_readback}
        history.record(job, "upload", "choice-questions-verified", bank=bank, **choice_readback)
    else:
        got=view("testdata").get("files",{})
        if not isinstance(got, dict):
            raise ValueError("测试数据回读格式异常。")
        extra = sorted(got.keys() - data.keys())
        if extra:
            history.record(job, "upload", "unexpected-testdata", pid=base["pid"], files=extra)
            raise ValueError("远端含题包之外的测试文件，请核对：" + "、".join(extra))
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
    details = call("oj_get_problems_with_solutions", {"domainId": base["domainId"], "pids": [base["pid"]]}, key)
    rows = [row for row in (details.get("data") or []) if isinstance(row, dict) and row.get("pid") == base["pid"]]
    actual = rows[0].get("difficulty") if len(rows) == 1 else None
    expected = metadata["difficulty"]
    if type(actual) is not int or actual != expected:
        history.record(job, "upload", "difficulty-mismatch", pid=base["pid"], expected=expected, actual=actual)
        raise ValueError(f"{base['pid']} 难度回读不符：预期 {expected}，读到 {actual!r}。请核对后续传。")
    if od_program or position is not None:
        verify_published_title(base["pid"], metadata["title"], rows[0])
        state["readback"]["title"] = metadata["title"]
    if assets:
        state["readback"]["diagrams"] = diagram.sync(invoke, assets, upload=False)
    state["readback"]["difficulty"] = actual
    state["url"] = f"{OJ_BASE_URL}/p/{state['pid']}"
    if stage_only:
        if rows[0].get("hidden") is not True or state["pid"] in problem_ids(key, include_hidden=False):
            raise ValueError(f"{state['pid']} 的隐藏状态未能确认。")
        state["public"] = False
        phase("staged")
        return state
    if chapter:
        observed = verify_chapter(key, slug, chapter, base["pid"])
        if position is not None and observed["position"] != position:
            raise ValueError(f"{base['pid']} 标题题号 {position} 与章节位置 {observed['position']} 不符。")
        if od_program and observed["position"] != int(p["index"]):
            raise ValueError(f"{base['pid']} 的题序已改变或挂章错误：原题序 {p['index']}，章节位置 {observed['position']}。")
        previous = state.get("chapter_before_release")
        if od_program and previous and previous.get("position") != observed["position"]:
            # Older receipts could have accepted an incorrect position in this same chapter.
            if {**previous, "position": observed["position"]} == observed:
                state["chapter_before_release"] = observed
        before = state.setdefault("chapter_before_release", observed)
        if observed != before:
            raise ValueError(f"{state['pid']} 的场次或题序已改变，请核对原回执。")
        state["readback"]["chapter"] = observed
    if not quiz and p.get("huawei_track") == "nonai":
        verify_nonai_submissions(job, state, solution, key)
    if assets:
        diagram.screens(job, base["pid"], state["diagram_required"])
    phase("opening")
    if use_choice_plan or state.get("choice_plan"):
        if not CHOICE_PLAN_TOOLS <= tools:
            raise ValueError("选择题卷面已生成发布计划，当前网关缺少操作该计划的工具。")
        release_choice_plan(state, questions, key)
        if state["pid"] not in problem_ids(key, include_hidden=False):
            raise ValueError(f"网关未在公开题号清单中返回 {state['pid']}，请核对发布计划。")
        state["choice_plan"] = True
    elif state["pid"] not in problem_ids(key, include_hidden=False):
        invoke("oj_update_problem", hidden=False)
        if state["pid"] not in problem_ids(key, include_hidden=False):
            raise ValueError(f"网关未在公开题号清单中返回 {state['pid']}，请检查公开权限后重试。")
    public_details = call("oj_get_problems_with_solutions", {"domainId": base["domainId"], "pids": [base["pid"]]}, key)
    matches = [row for row in public_details.get("data", []) if isinstance(row, dict) and row.get("pid") == base["pid"]]
    if len(matches) != 1 or matches[0].get("hidden") is not False:
        raise ValueError(f"{state['pid']} 的公开清单与 hidden 回读未能共同确认公开。")
    if od_program or position is not None:
        verify_published_title(base["pid"], metadata["title"], matches[0])
    state["public"] = True
    if chapter:
        state["readback"].pop("chapter")
        phase("public")
        state["readback"]["chapter"] = verify_chapter(key, slug, chapter, base["pid"])
        if state["readback"]["chapter"] != before:
            atomic_json(journal, state)
            raise ValueError(f"{state['pid']} 公开前后的场次或题序发生变化，请核对后续传。")
    if mirror:
        state["readback"]["direction_chapter"] = huawei_direction.sync_direction(
            call, problem_ids, key, track, date, chapter, state["pid"])
    phase("verified")
    review.write_report(job, state)
    return state


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--job",type=Path,required=True)
    target = cli.add_mutually_exclusive_group()
    target.add_argument("--pid", help="指定新题的 PID")
    target.add_argument("--target-url", help="按 OJ 题目链接发布到指定位置，可更新该题")
    cli.add_argument("--existing-only", action="store_true", help="仅更新已存在的目标题号")
    cli.add_argument("--bank")
    visibility = cli.add_mutually_exclusive_group()
    visibility.add_argument("--stage-only", dest="stage_only", action="store_true", help="只暂存并回读隐藏题（默认）")
    visibility.add_argument("--release", dest="stage_only", action="store_false", help="继续已暂存题目的公开流程")
    cli.set_defaults(stage_only=None)
    cli.add_argument("--chapter", help="公开前后核对华为目标题库的完整章节名和题序")
    cli.add_argument("--ask-key",action="store_true")
    args=cli.parse_args()
    key=getpass.getpass("OJ API Key: ") if args.ask_key else os.environ.get("CF_API_KEY","").strip()
    with history.job_lock(args.job):
        try:
            state=publish(args.job,key,args.pid,args.bank,target_url=args.target_url,
                          stage_only=args.stage_only,chapter=args.chapter,existing_only=args.existing_only)
        except (ValueError, KeyError, OSError, TypeError) as error:
            # Gateway responses are untrusted and may echo request details.
            detail = (f"网关调用失败（{type(error).__name__}，HTTP {getattr(error, 'status', '未知')}）"
                      if isinstance(error, (gateway.McpError, PermissionError)) else str(error))
            if key:
                detail = detail.replace(key, "[已隐藏]")
            history.record(args.job, "upload", "failed", error=detail)
            raise ValueError(detail) from None
    if state["phase"] == "staged":
        print(f"{state['pid']} 已隐藏暂存并回读。\n{args.job / '上传回执.json'}")
    else:
        print(f"已上传、回读并公开 {state['pid']}。\n{state['url']}\n{args.job / review.REPORT}")


if __name__=="__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, PermissionError, TypeError) as err:
        sys.exit(f"上传中止：{err}")
