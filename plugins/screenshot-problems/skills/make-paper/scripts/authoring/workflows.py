import datetime
import re

LEVEL_FILE = {"2": "编程题面_二级.md", "4": "编程题面_四级.md", "0": "编程题面_原题.md"}
LEVEL_CN = {"skill": "修改","2": "小改 = 二级修改", "4": "大改 = 四级修改", "0": "不修改题面（直接用原题）"}


def is_huawei(p):
    """公司是华为（含校招和手撕）。兼容旧任务：只有 company 字段且为「华为」。"""
    if p.get("company_type"):
        return p["company_type"] == "huawei"
    return (p.get("company") or "").strip() == "华为"


def is_huawei_campus(p):
    """华为校招机考（AI / 非AI）。手撕不算，题解不走 new-hw。"""
    return is_huawei(p) and p.get("huawei_track") != "hand"


def is_kexin(p):
    """华为可信编程题库。"""
    p = p or {}
    return p.get("mock_track") == "kexin" or (p.get("company") or p.get("company_name") or "").strip() == "可信"


def is_huawei_od(p):
    """华为 OD（公司名可能写成 华为od / 华为OD / 华为 od）。"""
    p = p or {}
    names = (p.get("company"), p.get("company_name"))
    return any(re.sub(r"\s+", "", str(n or "")).lower() == "华为od" for n in names)


_OD_Q_PREFIX = re.compile(r"^第\s*(?:\d+|[一二三四五六七八九十]+)\s*题\s*[-－—:：]\s*")
_OD_SCORE_SUFFIX = re.compile(r"[（(]\s*\d+\s*分\s*[)）]\s*$")


def od_plain_title(name):
    """去掉题名里已有的「第1题- / 第二题-」和末尾的「(100分)」。"""
    t = _OD_Q_PREFIX.sub("", str(name or "").strip())
    t = _OD_SCORE_SUFFIX.sub("", t).strip()
    return t


def od_score(index):
    """华为 OD：第 1、2 题 100 分，第 3 题起 200 分。"""
    try:
        n = int(str(index).strip())
    except (TypeError, ValueError):
        n = 1
    return 100 if n <= 2 else 200


def od_scored_title(name, index):
    """华为 OD 对外标题：题名（100分）或题名（200分）。"""
    title = od_plain_title(name) or "未命名"
    return f"{title}（{od_score(index)}分）"


def campus_position(params):
    """校招 OJ 卷内位置。原卷小题号另存于转录记录。"""
    track = params.get("huawei_track")
    if not is_huawei_campus(params) or is_huawei_od(params) or track not in ("ai", "nonai"):
        return None
    if params.get("solution_mode") == "choice":
        return 1
    index = str(params.get("index", "")).strip()
    allowed = ("2", "3") if track == "ai" else ("1", "2", "3")
    if index not in allowed:
        raise ValueError(f"华为校招编程题 --index 须按 OJ 题序填写 {'、'.join(allowed)}，AI 选择卷占第 1 题。")
    return int(index)


def oj_problem_title(name, params):
    """详情预览和上传共用的发布题名。"""
    index = str(params.get("index") or "").strip()
    if is_huawei_od(params):
        return od_scored_title(name, index)
    plain = od_plain_title(name)
    position = campus_position(params)
    if position is not None:
        if params.get("solution_mode") == "choice":
            return "第1题-选择题"
        if not plain or _OD_Q_PREFIX.match(plain):
            raise ValueError("华为校招题名为空或含重复题号")
        return f"第{position}题-{plain}"
    if is_huawei_campus(params) or is_kexin(params):
        return plain or "未命名"
    return f"第{index}题-{plain}" if index else plain


def normalize_chuti_params(p):
    """由公司类型算出 company（目录树的公司名）。"""
    if p.get("company_type") == "huawei":
        p["company"] = "华为"
        p.pop("company_name", None)
    elif p.get("company_type") == "other":
        p["company"] = (p.get("company_name") or "").strip()
        p.pop("huawei_track", None)
    return p


def track_cn(p):
    """华为方向的中文名；非华为返回空串。"""
    if not is_huawei(p):
        return ""
    return {"ai": "AI方向", "nonai": "非AI方向", "hand": "手撕"}.get(p.get("huawei_track"), "")


def validate_chuti_params(p):
    errs = []
    if p.get("company_type") not in ("huawei", "other"):
        errs.append("请选择题目公司（华为 / 其他公司）")
    elif p["company_type"] == "huawei" and p.get("huawei_track") not in ("ai", "nonai", "hand"):
        errs.append("请选择华为方向（AI / 非AI / 手撕）")
    elif p["company_type"] == "other":
        name = (p.get("company_name") or "").strip()
        if not name:
            errs.append("请填写公司名称")
        elif re.search(r'[\\/:*?"<>|]', name) or len(name) > 30:
            errs.append("公司名称不能含 \\ / : * ? \" < > | 等字符，且不超过 30 个字")
    if p.get("solution_mode") not in ("acm", "leetcode", "choice"):
        errs.append("请选择题解类型")
    elif p.get("solution_mode") == "choice" and not (
        p.get("company_type") == "huawei" and p.get("huawei_track") == "ai"
    ):
        errs.append("仅华为 AI 方向支持选择题（整卷）")
    if p.get("rewrite_level") not in ("2", "4", "0", "skill"):
        errs.append("请选择题面修改方式")
    d = p.get("exam_date") or ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
        errs.append("考试日期必须具体到年月日")
    else:
        try:
            datetime.date.fromisoformat(d)
        except ValueError:
            errs.append("考试日期不合法")
    pid = (p.get("pid") or "").strip()
    if pid and not re.fullmatch(r"P\d+", pid):
        errs.append("PID 格式应为 P 加数字，如 P6117")
    return errs
