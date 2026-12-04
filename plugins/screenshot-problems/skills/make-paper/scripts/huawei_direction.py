"""Mirror published Huawei campus chapters using their original problem IDs."""
from copy import deepcopy
from datetime import date
from pathlib import Path
import re
import tempfile

import history

BANKS = {"ai": ("hwai", "AI"), "nonai": ("hwkf", "非AI")}


def chapter_names(exam_date, track, main_title=None):
    day = date.fromisoformat(exam_date)
    prefix = f"{day.year}年{day.month}月{day.day}日"
    direction = f"{BANKS[track][1]}方向"
    main_title = main_title or f"{prefix}-{direction}"
    # Keep session qualifiers such as 暑期实习 distinct on the direction bank.
    pattern = rf"{re.escape(prefix)}-(?P<label>.+-)?{direction}(?P<mock>模拟赛)?"
    match = re.fullmatch(pattern, main_title)
    if not match:
        raise ValueError(f"请核对华为正式场或模拟赛的日期和方向：{main_title}")
    label = (match["label"] or "").strip("- ")
    target = prefix + ("-" + label if label else "") + ("模拟" if match["mock"] else "")
    return main_title, target


def sync_direction(call, visible_ids, key, track, exam_date, main_title, pid):
    slug, _ = BANKS[track]
    _, target = chapter_names(exam_date, track, main_title)

    def read(bank):
        result = call("oj_get_problem_set", {"domainId": "system", "psid": bank, "view": "dag"}, key)
        if result.get("abbreviation") != bank or not isinstance(result.get("dag"), list):
            raise ValueError(f"无法核对题库 {bank} 的章节。")
        return result["dag"]

    lock = Path(tempfile.gettempdir()) / ("codefun-workstation-chapters-" + slug)
    lock.mkdir(exist_ok=True)
    with history.job_lock(lock):
        source = [c["pids"] for c in read("hw") if c["title"] == main_title]
        if len(source) != 1 or pid not in source[0] or len(set(source[0])) != len(source[0]):
            raise ValueError(f"总题库的场次或题序待核对：{main_title}")
        public = set(visible_ids(key, False))
        members = [p for p in source[0] if p in public]
        if pid not in members:
            raise ValueError(f"{pid} 尚未在公开清单中出现。")
        before = read(slug)
        after = deepcopy(before)
        matches = [c for c in after if c["title"] == target]
        if len(matches) > 1 or any(set(source[0]).intersection(c["pids"]) for c in after if c["title"] != target):
            raise ValueError(f"{slug} 有重名章节或题号已挂在其他章节，请核对。")
        if matches:
            previous = matches[0]["pids"]
            existing = set(previous)
            if previous != [p for p in members if p in existing]:
                raise ValueError(f"{slug} 的既有成员或顺序与总题库不一致，请核对。")
            matches[0]["pids"] = members
        else:
            nid = max((int(c["_id"]) for c in after), default=0) + 1
            after.insert(0, {"_id": nid, "title": target, "requireNids": [], "pids": members})
        if before != after:
            if read(slug) != before:
                raise ValueError(f"{slug} 章节已被其他任务修改，请重试。")
            call("oj_update_problem_set", {"domainId": "system", "psid": slug, "fields": {"dag": after}}, key)
        if read(slug) != after or [c["pids"] for c in read("hw") if c["title"] == main_title] != source:
            raise ValueError(f"{pid} 双题库回读不一致，请重试。")
        return {"slug": slug, "title": target, "position": members.index(pid) + 1, "pids": members}
