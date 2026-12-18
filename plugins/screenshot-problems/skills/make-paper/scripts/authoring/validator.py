"""出题产物的确定性校验：不信任 Agent 的自述，由平台自己跑一遍。"""
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

from . import core_io
from .config import DATA_DIR, REPO_ROOT
from .winhide import hidden_kwargs
from .huawei_math import math_issue
from .huawei_editorial import layout_ok
from .workflows import LEVEL_FILE, is_huawei_campus, is_huawei_od, od_plain_title


def configure_toolchains():
    candidates = [Path(entry) for entry in os.environ.get("SCREENSHOT_TOOLCHAIN_PATH","").split(os.pathsep) if entry]
    if os.name == "nt":
        candidates.extend([Path.home() / "mingw64" / "bin", Path.home() / "jdk-21" / "bin"])
    installed = [str(path) for path in candidates if path.is_dir()]
    if installed:
        os.environ["PATH"] = os.pathsep.join([os.environ.get("PATH",""), *installed])


configure_toolchains()

CASE_TIMEOUT = 20
COMPILE_TIMEOUT = 120
FIXED_WORDS = ["题目内容", "输入描述", "输出描述", "样例", "输入", "输出", "说明"]


@contextmanager
def _workdir():
    """校验用的临时目录：放在 data/tmp 下，用完删掉。

    不用 tempfile.TemporaryDirectory：Windows 上它按 0700 建目录，环境一旦被
    沙箱或安全软件接管 %TEMP%，就会出现「能建目录、建完却写不进去」，
    清理阶段再抛 PermissionError，把整个校验打成 500。
    """
    base = DATA_DIR / "tmp"
    base.mkdir(parents=True, exist_ok=True)
    d = base / f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
    d.mkdir()
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)



def _norm(s: str) -> str:
    lines = [ln.rstrip() for ln in s.replace("\r\n", "\n").split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def _han(text: str) -> str:
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"\$[^$]*\$", "", text)
    for w in FIXED_WORDS:
        text = text.replace(w, "")
    return "".join(re.findall(r"[一-鿿]", text))


_LEVEL2_STOP = frozenset(
    "一个 一种 一句 一行 不可 不能 为了 以及 或者 如果 给定 对于 例如 如下 这样 其中 所有 每个 不同 包含 恰好 等于 "
    "统计 计算 输出 输入 返回 需要 可以 必须 保证 表示 整数 数组 列表 连续 子段 片段 个数 数量 题目 内容 "
    "描述 样例 说明 数据 范围 形态 格式 之间 先给 再给 单行 读入 整体 编码 形似 一致 满足 通过 进行 具有 "
    "写入 先后 形态 形态 英文 逗号 方括号 保证 始终 定义 固定 只能 四邻 计入 此外 虽为".split()
)


def _statement_body(md: str) -> str:
    """`# 题目内容` 小节正文（到下一章标题前）。"""
    if not md:
        return ""
    m = re.search(r"^#{1,6}[ \t]*题目内容[ \t]*\r?\n(.*?)(?=^#{1,6}[ \t]*输入描述|\Z)", md, re.S | re.M)
    return m.group(1) if m else ""


def _level2_story_anchors(body: str):
    runs = re.findall(r"[一-鿿]+", body)
    if sum(map(len, runs)) < 8:
        return []
    anchors = {}
    for length in (4, 3, 2):
        if length == 2 and len(anchors) >= 3:
            break
        for run in runs:
            for i in range(len(run) - length + 1):
                word = run[i:i + length]
                if word not in _LEVEL2_STOP and word[0] not in "的了在与和及为把将从对以到" and word[-1] not in "的了在与和及为把将从对以到":
                    anchors[word] = None
    return list(anchors)


def level2_story_ok(orig_md: str, fin_md: str) -> tuple:
    """二级：改写后须保留原题题目内容里的场景锚点（禁止三级式换背景）。"""
    ob, fb = _statement_body(orig_md), _statement_body(fin_md)
    if not ob.strip():
        return True, ""
    anchors = _level2_story_anchors(ob)
    if not anchors:
        return True, ""
    hit = [a for a in anchors if a in fb]
    need = min(len(anchors), 3)
    if len(hit) >= need:
        return True, f"保留场景词 {len(hit)} 处"
    missed = "、".join(anchors[:5])
    return False, f"疑似换成新故事（原文场景锚点几乎未保留，如 {missed}…）；二级只能在原场景上句内改写"


def longest_common_substring(a: str, b: str) -> int:
    if not a or not b:
        return 0
    best = 0
    prev = [0] * (len(b) + 1)
    for ca in a:
        cur = [0] * (len(b) + 1)
        for j, cb in enumerate(b, 1):
            if ca == cb:
                v = prev[j - 1] + 1
                cur[j] = v
                if v > best:
                    best = v
        prev = cur
    return best


def _run(cmd, cwd, inp=None, timeout=CASE_TIMEOUT):
    try:
        r = subprocess.run(cmd, cwd=cwd, input=inp, capture_output=True, timeout=timeout,
                           **hidden_kwargs())
        return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return -999, "", "超时"
    except FileNotFoundError as e:
        return -998, "", str(e)


def _which(name):
    return shutil.which(name)


class Report:
    def __init__(self):
        self.errors, self.warnings, self.checks = [], [], []

    def check(self, name, ok, detail="", warn_only=False, ok_detail="", file=None):
        """file：这项检查对应的产物文件（相对任务目录），缺失时网页可以一键让 AI 补齐。"""
        self.checks.append({"name": name, "ok": bool(ok), "detail": ok_detail if ok else detail,
                            "warn": warn_only and not ok, "file": file})
        if not ok:
            (self.warnings if warn_only else self.errors).append(f"{name}：{detail}" if detail else name)
        return ok

    def as_dict(self):
        return {"ok": not self.errors, "errors": self.errors, "warnings": self.warnings, "checks": self.checks}


def _cases(data: Path):
    ins = sorted(data.glob("*.in"), key=lambda p: (len(p.stem), p.stem))
    return [(i, data / (i.stem + ".out")) for i in ins]


# ---------- 各语言的「编译 + 运行器」 ----------
def _prepare_runner(lang, prob: Path, mode, tmp: Path):
    """返回 (run_cmd, None) 或 (None, 错误说明)；未安装编译器返回 (None, 'SKIP:...')"""
    data = prob / "data"
    if lang == "python":
        src = prob / "std.py"
        if not src.exists():
            return None, "缺少 std.py"
        if mode == "acm":
            shutil.copy(src, tmp / "foo.py")
        else:
            (tmp / "foo.py").write_text(src.read_text("utf-8") + "\n" + (data / "template.py").read_text("utf-8"), "utf-8")
        return [sys.executable, str(tmp / "foo.py")], None

    if lang == "cpp":
        src = prob / "std.cpp"
        if not src.exists():
            return None, "缺少 std.cpp"
        if not _which("g++"):
            return None, "SKIP:本机没有 g++"
        exe = tmp / "cpp.exe"
        if mode == "acm":
            cmd = ["g++", "-O2", "-std=c++17", str(src), "-o", str(exe)]
        else:
            shutil.copy(src, tmp / "foo.cc")
            shutil.copy(data / "template.cc", tmp / "template.cc")
            cmd = ["g++", "-O2", "-std=c++14", "-x", "c++", str(tmp / "template.cc"), "-o", str(exe)]
        code, _, err = _run(cmd, tmp, timeout=COMPILE_TIMEOUT)
        return ([str(exe)], None) if code == 0 else (None, "编译失败：" + err[-1500:])

    if lang == "java":
        src = prob / "Main.java"
        if not src.exists():
            return None, "缺少 Main.java"
        if not (_which("javac") and _which("java")):
            return None, "SKIP:本机没有 JDK"
        jd = tmp / "java"
        jd.mkdir()
        if mode == "acm":
            shutil.copy(src, jd / "Main.java")
            files = ["Main.java"]
        else:
            shutil.copy(src, jd / "Solution.java")
            shutil.copy(data / "template.java", jd / "Main.java")
            files = ["Main.java", "Solution.java"]
        code, _, err = _run(["javac", "-encoding", "utf8", "-d", str(jd), *files], jd, timeout=COMPILE_TIMEOUT)
        return (["java", "-cp", str(jd), "Main"], None) if code == 0 else (None, "编译失败：" + err[-1500:])

    if lang == "js":
        src = prob / "std.js"
        if not src.exists():
            return None, "缺少 std.js"
        if not _which("node"):
            return None, "SKIP:本机没有 node"
        (tmp / "foo.js").write_text((data / "template.js").read_text("utf-8") + "\n" + src.read_text("utf-8"), "utf-8")
        return ["node", str(tmp / "foo.js")], None

    if lang == "c":
        src = prob / "std.c"
        if not src.exists():
            return None, "缺少 std.c"
        if not _which("gcc"):
            return None, "SKIP:本机没有 gcc"
        shutil.copy(src, tmp / "foo.c")
        shutil.copy(data / "template.c", tmp / "template.c")
        exe = tmp / "c.exe"
        code, _, err = _run(["gcc", "-O2", str(tmp / "template.c"), "-o", str(exe), "-lm"], tmp, timeout=COMPILE_TIMEOUT)
        return ([str(exe)], None) if code == 0 else (None, "编译失败：" + err[-1500:])
    raise ValueError(lang)


def _run_lang(rep: Report, lang, label, prob, mode, cases, required):
    with _workdir() as tmp:
        cmd, err = _prepare_runner(lang, prob, mode, tmp)
        if cmd is None:
            std_file = {"python": "problem/std.py", "cpp": "problem/std.cpp", "java": "problem/Main.java",
                        "js": "problem/std.js", "c": "problem/std.c"}.get(lang)
            if err.startswith("SKIP:"):
                rep.check(f"{label} 标程", False, err[5:] + "，未校验", warn_only=True)
            else:
                rep.check(f"{label} 标程", False, err, warn_only=not required,
                          file=std_file if err.startswith("缺少") else None)
            return
        for fin, fout in cases:
            inp = fin.read_bytes()
            code, out, e = _run(cmd, tmp, inp)
            if code != 0:
                rep.check(f"{label} 标程", False, f"第 {fin.stem} 组运行出错（{'超时' if code == -999 else '退出码 ' + str(code)}）：{e[-800:]}")
                return
            if not fout.exists():
                continue
            if _norm(out) != _norm(fout.read_text("utf-8", "replace")):
                exp = _norm(fout.read_text("utf-8", "replace"))
                rep.check(f"{label} 标程", False,
                          f"第 {fin.stem} 组输出与 {fout.name} 不一致（期望前 200 字：{exp[:200]!r}，实际：{_norm(out)[:200]!r}）")
                return
        rep.check(f"{label} 标程", True, ok_detail=f"{len(cases)} 组全部一致")


def statement_fence_issue(text):
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        match = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if not match:
            continue
        mark, tail = match.groups()
        if fence is None:
            if mark.startswith("`") and "`" in tail:
                continue
            fence = (mark, number)
        elif mark.startswith(fence[0]) and not tail.strip():
            fence = None
    return f"第 {fence[1]} 行的代码围栏未闭合，后文会显示为代码" if fence else ""


def rule_boundaries(text):
    # Only compare rule text. Level two deliberately replaces example numbers.
    rule_lines = []
    example_depth = 0
    fence = ""
    for line in text.splitlines():
        mark = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if fence:
            if mark and mark[1].startswith(fence) and not mark[2].strip():
                fence = ""
        elif mark:
            fence = mark[1]
        else:
            heading = re.match(r"^ {0,3}(#{1,6})\s+(.+)", line)
            if heading:
                depth, title = len(heading[1]), heading[2].strip()
                if re.match(r"(?:样例|示例)", title):
                    example_depth = example_depth or depth
                elif depth <= example_depth or re.fullmatch(r"(?:数据范围|数据规模|约束条件|数据约束)", title):
                    example_depth = 0
        if not example_depth:
            rule_lines.append(line)
    body = "\n".join(rule_lines)
    for old, new in [(r"\leq", "≤"), (r"\geq", "≥"), (r"\le", "≤"), (r"\ge", "≥"),
                     ("<=", "≤"), (">=", "≥")]:
        body = body.replace(old, new)
    body = re.sub(r"\^\{(\d+)\}", r"^\1", body)
    number = r"-?\d+(?:\.\d+)?(?:\^\d+)?"
    # Canonicalize reversed inequalities, ignoring variable renames.
    flip = {"<": ">", ">": "<", "≤": "≥", "≥": "≤"}
    right = re.findall(r"([<>≤≥])\s*(" + number + ")", body)
    left = re.findall(r"(" + number + r")\s*([<>≤≥])", body)
    return {op + n for op, n in right} | {flip[op] + n for n, op in left}


def validate_transcribe(prob: Path, level=None):
    rep = Report()
    f = prob / "题面.md"
    ok = rep.check("题面.md 存在", f.exists() and f.stat().st_size > 20, "截图转录结果为空或不存在")
    if ok:
        t = f.read_text("utf-8", "replace")
        if level == "2":
            issue = statement_fence_issue(t)
            rep.check("原题 Markdown 代码围栏配对", not issue, issue, file="problem/题面.md")
        rep.check("题面.md 含样例", "样例" in t, "没有找到「样例」小节")
    return rep.as_dict()


def huawei_title_unchanged(params, original, title):
    campus = is_huawei_campus(params) and params.get("huawei_track") in ("ai", "nonai")
    if (not (campus or is_huawei_od(params)) or params.get("rewrite_level") != "2"
            or params.get("source") == "oj"
            or params.get("keep_original_title") is True):
        return False
    heading = re.match(r"^#[ \t]+(.+)", original.strip())
    if not heading or heading[1].strip() == "题目内容":
        return False

    def plain(name):
        name = od_plain_title(name)
        name = re.sub(r"^(?:第\s*\d+\s*题\s*[-—：:]?|\d+\s*[、.．])\s*", "", name.strip())
        name = re.sub(r"[（(]\s*\d+\s*分\s*[）)]\s*$", "", name)
        return re.sub(r"[\W_]", "", name).casefold()

    return plain(heading[1]) == plain(title)


def validate_chuti(prob: Path, params) -> dict:
    prob = Path(prob).resolve()
    rep = Report()
    mode = params["solution_mode"]
    level = params["rewrite_level"]
    imported = params.get("source") == "oj"  # 从主站导入的题：没有本地标程/造数脚本
    final_file = LEVEL_FILE[level]

    # 1. 题面
    orig = prob / "题面.md"
    rep.check("原题 题面.md", orig.exists() and orig.stat().st_size > 20, "缺失或为空", file="problem/题面.md")
    fin = prob / final_file
    if rep.check(f"改写题面 {final_file}", fin.exists() and fin.stat().st_size > 20, "缺失或为空",
                 file=f"problem/{final_file}"):
        text = fin.read_text("utf-8", "replace")
        rep.check("改写题面结构", all(k in text for k in ("输入描述", "输出描述", "样例")),
                  "缺少 输入描述/输出描述/样例 章节", file=f"problem/{final_file}")
        first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
        rep.check("改写题面首行是 # 题目内容（不写题名、不加注释）", first == "# 题目内容",
                  f"首行为「{first[:40]}」；题名只放 标题.txt", file=f"problem/{final_file}")
        is_kexin = params.get("mock_track") == "kexin" or (params.get("company") or "").strip() == "可信"
        if mode == "leetcode" and not is_kexin:
            rep.check("LeetCode 题面不写函数接口", "请实现" not in text and "class Solution" not in text,
                      "题面里不要放函数接口/签名，函数签名只放在 data/template.* 与 std.* 里",
                      warn_only=True, file=f"problem/{final_file}")
        if orig.exists() and level != "0":
            orig_text = orig.read_text("utf-8", "replace")
            lcs = longest_common_substring(_han(orig_text), _han(text))
            if level == "2":
                issue = statement_fence_issue(text)
                rep.check("小改 Markdown 代码围栏配对", not issue, issue, file=f"problem/{final_file}")
                old, new = rule_boundaries(orig_text), rule_boundaries(text)
                if old != new:
                    rep.check("小改约束边界需要人工核对", False,
                              f"原题独有 {sorted(old-new)}；改写独有 {sorted(new-old)}。若仅改成文字表述，请核对等价性。",
                              warn_only=True, file=f"problem/{final_file}")
                rep.check("二级修改：与原文最长公共汉字串 < 10", lcs < 10, f"当前为 {lcs}", ok_detail=f"当前为 {lcs}")
                ok_story, detail = level2_story_ok(orig_text, text)
                rep.check("二级修改：未整体换业务故事（保留原场景）", ok_story, detail,
                          file=f"problem/{final_file}", ok_detail=detail if ok_story else "")
            else:
                rep.check("四级修改：与原文最长公共汉字串 < 10", lcs < 10, f"当前为 {lcs}", warn_only=True)

    # 2. 标题
    tf = prob / "标题.txt"
    if rep.check("标题.txt", tf.exists(), "缺失", file="problem/标题.txt"):
        lines = [ln.strip() for ln in tf.read_text("utf-8", "replace").splitlines() if ln.strip()]
        kv = dict(ln.split("：", 1) for ln in lines if "：" in ln)
        title = kv.get("标题", "")
        if orig.is_file() and huawei_title_unchanged(params, orig.read_text("utf-8", "replace"), title):
            rep.check("华为二级改写题名", False, "发布标题沿用了原题名，请按业务对象和动作重拟",
                      file="problem/标题.txt")
        n = len(re.findall(r"[一-鿿]", title))
        rep.check("标题.txt 格式（标题/算法标签/难度 三行）", {"标题", "算法标签", "难度"} <= set(kv),
                  "需要 标题：/算法标签：/难度： 三行", file="problem/标题.txt")
        # 历史题面维护及显式保留的 OD 原名沿用原长度提醒。
        if level == "0" or (is_huawei_od(params) and (
                level != "2" or params.get("source") == "oj" or params.get("keep_original_title") is True)):
            rep.check("题名 5～10 个汉字", 5 <= n <= 10, f"「{title}」有 {n} 个汉字", warn_only=True,
                      file="problem/标题.txt")
        else:
            rep.check("题名 4～8 个汉字", 4 <= n <= 8, f"「{title}」有 {n} 个汉字",
                      file="problem/标题.txt")
            prefixed = bool(re.match(r"^第\s*(?:\d+|[一二三四五六七八九十]+)\s*题\s*[-－—:：]", title))
            rep.check("题名不含题号前缀", not prefixed, f"「{title}」", file="problem/标题.txt")
            if 4 <= n <= 8:
                rep.check("题名首选 4～6 个汉字", 4 <= n <= 6, f"「{title}」有 {n} 个汉字",
                          warn_only=True, file="problem/标题.txt")
        d = kv.get("难度", "").strip()
        rep.check("难度为 1～10 的整数", bool(re.fullmatch(r"(?:[1-9]|10)", d)), f"当前为「{d}」",
                  file="problem/标题.txt")

    # 3. 题解
    huawei = is_huawei_campus(params)
    dual = False
    sol = prob / "题解.md"
    if rep.check("题解.md", sol.exists() and sol.stat().st_size > 50, "缺失或为空", file="problem/题解.md"):
        s = sol.read_text("utf-8", "replace")
        first = next((ln for ln in s.splitlines() if ln.strip()), "").strip()
        dual = huawei and first.startswith("# ") and ("暴力解法" in first or "朴素解法" in first)
        if huawei:
            issue = math_issue(s)
            rep.check("华为题解数学公式", not issue, issue, file="problem/题解.md")
            rep.check("华为题解展示格式", layout_ok(s), "代码实现须直接使用切换器并移除语言说明和 Hot 100 卡片", file="problem/题解.md")
        if dual:
            _check_dual_editorial(rep, s)
        else:
            rep.check("题解首行为 ## 解题思路", first == "## 解题思路",
                      f"首行为「{first[:40]}」" + ("（华为题若写双解，首行应为「# xxx暴力解法」）" if huawei else ""),
                      file="problem/题解.md")
            for h in ("## 复杂度分析", "## 代码实现"):
                rep.check(f"题解含 {h}", h in s, "缺少该章节", file="problem/题解.md")
            for lang in ("Python", "Java", "C++", "JavaScript", "C"):
                pattern = rf"^###\s*{re.escape(lang)}\s*$"
                if huawei:
                    fence_lang = "cpp" if lang == "C++" else lang.lower()
                    pattern = rf"^```{fence_lang}[ \t]*$"
                rep.check(f"题解含 {lang} 实现", re.search(pattern, s, re.M) is not None,
                          "缺少该语言代码", warn_only=imported, file="problem/题解.md")
            if huawei:
                hit = _out_of_whitelist(prob)
                rep.check("华为题：正解全在白名单内才可只写一套解", not hit,
                          f"算法标签含白名单外的「{'、'.join(hit)}」，按 new-hw 规则必须写「暴力 + 正解」双解",
                          file="problem/题解.md")
        rep.check("题解不写常见假解", "假解" not in s, "题解里出现了「假解」", file="problem/题解.md")
        if mode == "leetcode":
            rep.check("LeetCode 题解不写 main", "public static void main" not in s and "int main(" not in s,
                      "LeetCode 模式题解里出现了 main 函数", warn_only=True, file="problem/题解.md")

    # 4. 数据
    rep.check("gen.py", (prob / "gen.py").exists(), "缺少数据生成脚本", warn_only=imported, file="problem/gen.py")
    data = prob / "data"
    cases = _cases(data) if data.exists() else []
    nums = sorted(int(i.stem) for i, _ in cases if i.stem.isdigit())
    data_ok = (nums == list(range(1, 11)) or (imported and len(nums) >= 10)) and all(o.exists() for _, o in cases)
    rep.check("data/ 有 10 组 1..10 的 .in/.out", data_ok,
              f"当前 .in 编号：{nums}", warn_only=imported)
    for i, o in cases:
        if i.read_bytes().endswith(b"\n"):
            rep.check(f"{i.name} 末尾不能有换行", False, "", warn_only=True)
        if o.exists():
            ob = o.read_bytes()
            if not ob.endswith(b"\n") or ob.endswith(b"\n\n"):
                rep.check(f"{o.name} 末尾必须恰好一个换行", False, "", warn_only=True)

    # 5. 配置文件
    if mode == "acm":
        if (data / "config.yaml").exists():
            rep.check("ACM 题不带 config.yaml", False, "普通 ACM 题不要 config.yaml（除非 SPJ）", warn_only=True)
    else:
        for name, src in (("compile.sh", REPO_ROOT / "compile.sh"), ("execute.sh", REPO_ROOT / "核心代码模式模板" / "execute.sh")):
            f = data / name
            rep.check(f"data/{name} 与模板一致", f.exists() and f.read_bytes() == src.read_bytes(),
                      "缺失或被修改（必须原样复制）", file=f"problem/data/{name}")
        try:
            samples = core_io.check_files(data)
            for name in ("std.cc", "std.cpp"):
                if (data / name).exists() and (data / name).read_bytes() != (prob / "std.cpp").read_bytes():
                    raise ValueError(f"data/{name} 与本地实测的 std.cpp 不一致")
            server = next((data / n for n in ("std.py", "std.cc", "std.cpp") if (data / n).is_file()), None)
            if server is None:
                raise ValueError("data/ 缺少服务端标程")
            lang = "python" if server.suffix == ".py" else "cpp"
            original = prob / ("std.py" if lang == "python" else "std.cpp")
            if original.read_bytes() != server.read_bytes():
                raise ValueError("服务端标程与本地实测标程不一致")
            with _workdir() as tmp:
                cmd, err = _prepare_runner(lang, prob, mode, tmp)
                if not cmd:
                    raise ValueError(err)
                for i, case in enumerate(samples, 1):
                    status, output, detail = _run(cmd, tmp, case["input"].encode())
                    if status or output.strip("\r\n") != case["output"]:
                        raise ValueError(f"服务端标程的第 {i} 组公开样例失败：{detail[:200]}")
            rep.check("核心代码 v1 协议和服务端标程", True, ok_detail=f"{len(samples)} 组样例一致")
        except (OSError, SyntaxError, ValueError, TypeError, ImportError) as error:
            rep.check("核心代码 v1 协议和服务端标程", False, str(error))
        cfg = data / "config.yaml"
        if rep.check("data/config.yaml", cfg.exists(), "缺失", file="problem/data/config.yaml"):
            c = cfg.read_text("utf-8", "replace")
            listed = set(re.findall(r"input:\s*(\S+\.in)", c))
            actual = {i.name for i, _ in cases}
            rep.check("config.yaml 的 cases 与 data/ 一致", (not listed and "subtasks:" not in c) or listed == actual,
                      f"config 中 {sorted(listed)}，实际 {sorted(actual)}")
        for ext in ("py", "cc", "java", "js", "c"):
            for kind in ("template", "user"):
                rep.check(f"data/{kind}.{ext}", (data / f"{kind}.{ext}").exists(), "缺失",
                          file=f"problem/data/{kind}.{ext}")

    # 5.5 公开自测（题面样例）
    _check_selftest(rep, prob, data, fin, mode, params)

    # 6. 跑标程
    if cases:
        langs = [("python", "Python", True), ("cpp", "C++", True), ("java", "Java", True)]
        if mode == "leetcode":
            langs += [("js", "JavaScript", True), ("c", "C", True)]
        for lang, label, required in langs:
            try:
                _run_lang(rep, lang, label, prob, mode, cases, required and not imported)
            except FileNotFoundError as e:
                rep.check(f"{label} 标程", False, f"缺少文件：{e.filename}", warn_only=imported)
        if dual and mode == "acm":
            _check_brute_not_pass(rep, (prob / "题解.md").read_text("utf-8", "replace"), cases)
    return rep.as_dict()


# ---------- 公开自测样例（data/selftest.json） ----------
def _check_selftest(rep: Report, prob: Path, data: Path, final_file: Path, mode: str, params):
    """题面样例 → data/selftest.json：组序、字段、内容都要对得上，还要用标程实跑一遍。"""
    f = data / "selftest.json"
    imported = params.get("source") == "oj"
    if not rep.check("data/selftest.json", f.exists() and f.stat().st_size > 4,
                     "缺失（题面每组样例都要写成 input/output 数组，规则见 skill §8.7）", warn_only=imported,
                     file="problem/data/selftest.json"):
        return
    try:
        cases = json.loads(f.read_text("utf-8", "replace"))
    except ValueError as e:
        rep.check("data/selftest.json 是合法 JSON", False, f"解析失败：{e}")
        return
    if not rep.check("data/selftest.json 是非空数组", isinstance(cases, list) and 1 <= len(cases) <= 50,
                     f"应为 1～50 组的数组，当前为 {type(cases).__name__}"):
        return
    bad = [i for i, c in enumerate(cases, 1)
           if not isinstance(c, dict) or not isinstance(c.get("input"), str) or not isinstance(c.get("output"), str)]
    if not rep.check("data/selftest.json 每组都有 input / output 字符串", not bad, f"第 {bad[:5]} 组字段不对"):
        return
    # 组数与题面「样例」小节对不上时只提醒（题面写法可能不统一）
    if final_file.exists():
        headings = re.findall(r"^#{1,4}[ \t]+样例([^\n]*)$", final_file.read_text("utf-8", "replace"), re.M)
        numbered = [h for h in headings if re.match(r"\s*[0-9一二三四五六七八九十]", h)]
        n = len(numbered) if numbered else sum(not h.strip() for h in headings)
        if n and n != len(cases):
            rep.check("selftest.json 组数与题面样例一致", False,
                      f"题面有 {n} 组样例，selftest.json 有 {len(cases)} 组", warn_only=True)
    # 用标程实跑每组样例的 input，输出必须与该组 output 一致（SPJ 只提醒：答案可能不唯一）
    try:
        with _workdir() as tmp:
            cmd, err = _prepare_runner("python", prob, mode, tmp)
            if cmd is None:
                rep.check("selftest.json 与标程一致", False, err or "没有可运行的 std.py", warn_only=True)
                return
            spj = mode == "acm" and (data / "config.yaml").exists()
            for i, c in enumerate(cases, 1):
                code, out, e = _run(cmd, tmp, c["input"].encode("utf-8"))
                if code != 0:
                    rep.check("selftest.json 与标程一致", False,
                              f"第 {i} 组标程运行出错（{'超时' if code == -999 else '退出码 ' + str(code)}）：{e[-500:]}")
                    return
                if _norm(out) != _norm(c["output"]):
                    rep.check("selftest.json 与标程一致", False,
                              f"第 {i} 组输出不一致（期望 {c['output'][:120]!r}，实际 {_norm(out)[:120]!r}）",
                              warn_only=spj)
                    return
            rep.check("selftest.json 与标程一致", True, ok_detail=f"{len(cases)} 组一致")
    except Exception as e:  # noqa: BLE001
        rep.check("selftest.json 与标程一致", False, f"无法验证：{type(e).__name__}: {e}", warn_only=True)


# ---------- 华为校招机考题（new-hw 规则） ----------
OUT_OF_WHITELIST = ["线段树", "树状数组", "逆序对", "归并", "ST表", "ST 表", "单调队列", "Trie", "字典树", "KMP", "字符串哈希",
                    "Dijkstra", "SPFA", "Floyd", "拓扑", "最小生成树", "Kruskal", "Prim", "二分图", "LCA", "倍增", "树链剖分",
                    "网络流", "区间DP", "区间 DP", "状压", "树形DP", "树形 DP", "数位DP", "数位 DP", "多重背包", "分组背包",
                    "矩阵快速幂", "扩展欧几里得", "中国剩余定理", "莫比乌斯", "博弈", "二维前缀和", "二维差分", "分块", "莫队",
                    "平衡树", "有序集合", "对顶堆"]


def _out_of_whitelist(prob: Path):
    tf = prob / "标题.txt"
    if not tf.exists():
        return []
    tags = next((ln.split("：", 1)[1] for ln in tf.read_text("utf-8", "replace").splitlines() if ln.startswith("算法标签：")), "")
    return [k for k in OUT_OF_WHITELIST if k.lower() in tags.lower()]


def _brute_part(s: str):
    parts = s.split("#code-switcher")
    return parts[1] if len(parts) >= 3 else ""


def _check_dual_editorial(rep: Report, s: str):
    start = len(rep.checks)
    rep.check("华为双解：首段为 # xxx暴力解法 / 朴素解法", True)
    rep.check("华为双解：有「## xxx解法」小标题", re.search(r"^##\s*\S+解法\s*$", s, re.M) is not None, "暴力段缺少「## xxx解法」")
    rep.check("华为双解：暴力代码前后各一行 #code-switcher", s.count("#code-switcher") >= 2, "需要两行 #code-switcher 包住暴力代码")
    brute = _brute_part(s)
    for lang in ("python", "cpp", "java", "javascript", "c"):
        rep.check(f"华为双解：暴力段含 {lang} 代码", re.search(rf"^```{lang}\s*$", brute, re.M) is not None, "缺少该语言暴力代码")
    rep.check("华为双解：暴力段第一句点明正解", "正解是" in s.split("#code-switcher")[0], "第一句应为「这道题的正解是 …，但是我们用朴素解法 … 也能拿到一定的分数」",
              warn_only=True)
    for h in ("# 正确解法", "## 题目分析", "## 复杂度分析", "## 代码实现"):
        rep.check(f"华为双解：含 {h}", re.search(rf"^{re.escape(h)}\s*$", s, re.M) is not None, "缺少该章节")
    tail = s.split("# 正确解法", 1)[1] if "# 正确解法" in s else ""
    for lang in ("Python", "Java", "C++", "JavaScript", "C"):
        fence_lang = "cpp" if lang == "C++" else lang.lower()
        rep.check(f"华为双解：正解含 {lang} 代码", re.search(rf"^```{fence_lang}[ \t]*$", tail, re.M) is not None, "缺少该语言正解代码")
    for c in rep.checks[start:]:
        c["file"] = "problem/题解.md"


def _check_brute_not_pass(rep: Report, s: str, cases):
    """new-hw §5.5：暴力不能拿满分。用题解里的 C++ 暴力跑全部数据，每组限时 1 秒（常见 C++ 时限）。"""
    m = re.search(r"^```cpp[ \t]*\r?\n(.*?)^```", _brute_part(s), re.M | re.S)
    if not m or not cases:
        return
    if not _which("g++"):
        rep.check("华为双解：暴力不能通过全部数据", False, "本机没有 g++，未校验", warn_only=True)
        return
    with _workdir() as tmp:
        (tmp / "brute.cpp").write_text(m.group(1), "utf-8")
        exe = tmp / "brute.exe"
        code, _, err = _run(["g++", "-O2", "-std=c++17", str(tmp / "brute.cpp"), "-o", str(exe)], tmp, timeout=COMPILE_TIMEOUT)
        if code != 0:
            rep.check("华为双解：暴力 C++ 能编译", False, err[-800:])
            return
        passed, wrong, slow = 0, [], []
        for fin, fout in cases:
            c, out, _ = _run([str(exe)], tmp, fin.read_bytes(), timeout=1)
            if c == -999:
                slow.append(fin.stem)
            elif c == 0 and fout.exists() and _norm(out) == _norm(fout.read_text("utf-8", "replace")):
                passed += 1
            else:
                wrong.append(fin.stem)
        rep.check("华为双解：暴力答案正确（超时的组除外）", not wrong, f"第 {', '.join(wrong)} 组暴力输出错误")
        rep.check("华为双解：暴力不能通过全部数据（需要有让暴力超时的大数据）", passed < len(cases),
                  f"C++ 暴力 1 秒内通过了全部 {len(cases)} 组，数据太弱：请加让暴力超时的大数据（必要时放宽题面规模）",
                  ok_detail=f"暴力通过 {passed}/{len(cases)} 组，超时 {len(slow)} 组")
