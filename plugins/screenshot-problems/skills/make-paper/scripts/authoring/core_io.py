"""Generate and check the CodeFun core-code v1 testdata protocol."""
import argparse
import ast
import json
import re
import shutil
from pathlib import Path

TYPES = set("int long float bool string char int[] int[][] long[] float[] string[] string[][] char[][] bool[] TreeNode ListNode".split())
EXTRAS = {"compile.sh", "execute.sh", *("template." + ext for ext in ("c", "cc", "java", "js", "py"))}
LANGS = {"c", "cc.cc14o2", "java", "py.py3", "js"}


def selftests(protocol):
    if not isinstance(protocol, dict) or type(protocol.get("version")) is not int or protocol["version"] != 1:
        raise ValueError("core_io.version 必须为整数 1")
    fmt = protocol.get("inputFormat")
    if fmt not in ("comma-line", "lines"):
        raise ValueError("core_io.inputFormat 必须为 comma-line 或 lines")
    params = protocol.get("params")
    if not isinstance(params, list) or not 1 <= len(params) <= 16:
        raise ValueError("core_io.params 需要 1～16 个参数")
    names = set()
    for p in params:
        if not isinstance(p, dict) or not isinstance(p.get("name"), str) or not p["name"].isidentifier() or p["name"] in names:
            raise ValueError("core_io 参数名缺失、重复或不合法")
        if p.get("type") not in TYPES or not isinstance(p.get("description", ""), str):
            raise ValueError("core_io 参数类型或说明不合法")
        names.add(p["name"])
    if "returnType" in protocol and protocol["returnType"] not in TYPES:
        raise ValueError("core_io.returnType 不支持")
    samples = protocol.get("samples")
    if not isinstance(samples, list) or not 1 <= len(samples) <= 5:
        raise ValueError("core_io.samples 需要 1～5 组")
    rows = []
    for i, sample in enumerate(samples, 1):
        args = sample.get("args") if isinstance(sample, dict) else None
        if not isinstance(args, list) or len(args) != len(params) or not isinstance(sample.get("expected"), str):
            raise ValueError(f"core_io 第 {i} 组参数个数或预期输出格式不符")
        for text in [*args, sample["expected"]]:
            if not isinstance(text, str) or any(x in text for x in ("```", "**输入**", "**输出**")):
                raise ValueError(f"core_io 第 {i} 组含非字符串或 Markdown 残留")
        for p, value in zip(params, args):
            if "\n" in value or "\r" in value:
                raise ValueError(f"core_io 第 {i} 组参数需为单行字面量")
            if fmt == "comma-line" and p["type"] == "string" and not isinstance(json.loads(value), str):
                raise ValueError(f"core_io 第 {i} 组字符串需要 JSON 双引号")
        rows.append({"input": ("," if fmt == "comma-line" else "\n").join(args), "output": sample["expected"].strip("\r\n")})
    return rows


def emit_core_io(data_dir, params, return_type, samples, input_format="comma-line"):
    protocol = dict(version=1, inputFormat=input_format, params=params, samples=samples)
    if return_type is not None:
        protocol["returnType"] = return_type
    rows = selftests(protocol)
    data = Path(data_dir)
    data.mkdir(parents=True, exist_ok=True)
    for name, value in (("core_io.json", protocol), ("selftest.json", rows)):
        (data / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def copy_core(problem, template):
    data = problem / "data"
    data.mkdir(parents=True, exist_ok=True)
    source = next((problem / n for n in ("std.py", "std.cpp", "std.cc") if (problem / n).is_file()), None)
    if source is None:
        raise ValueError("缺少 std.py 或 C++ 标程")
    target = "std.py" if source.suffix == ".py" else "std.cc"
    # An old Python file takes precedence on the server even after a switch to C++.
    if target == "std.cc" and (data / "std.py").exists():
        raise ValueError("data/std.py 会优先运行，请先核对旧的 Python 标程")
    for name in ("config.yaml", "compile.sh", "execute.sh"):
        shutil.copyfile(template / name, data / name)
    shutil.copyfile(source, data / target)


def check_files(data):
    import yaml

    protocol = json.loads((data / "core_io.json").read_text("utf-8-sig"))
    rows = selftests(protocol)
    if rows != json.loads((data / "selftest.json").read_text("utf-8-sig")):
        raise ValueError("selftest.json 与 core_io.samples 不一致")
    try:
        cfg = yaml.safe_load((data / "config.yaml").read_text("utf-8-sig"))
    except yaml.YAMLError as error:
        raise ValueError("config.yaml 解析失败") from error
    for field, allowed in (("user_extra_files", EXTRAS), ("langs", LANGS)):
        items = cfg.get(field) if isinstance(cfg, dict) else None
        if not isinstance(items, list) or len(items) != len(allowed) or set(items) != allowed:
            raise ValueError(f"config.yaml 的 {field} 与核心代码 v1 规范不符")
    shell = (data / "compile.sh").read_text("utf-8-sig")
    branch = re.search(r"^\s*cc\.cc14o2\)(.*?)^\s*;;", shell, re.M | re.S)
    if not branch or not re.search(r"(?<!\S)-O2(?!\S)", branch[1]):
        raise ValueError("cc.cc14o2 分支缺少 -O2")
    names = [p["name"] for p in protocol["params"]]
    tree = ast.parse((data / "user.py").read_text("utf-8-sig"))
    methods = [m for cls in tree.body if isinstance(cls, ast.ClassDef) and cls.name == "Solution"
               for m in cls.body if isinstance(m, ast.FunctionDef) and not m.name.startswith("_")]
    method = next((m for m in methods if [a.arg for a in m.args.args if a.arg != "self"] == names), None)
    if not method:
        raise ValueError("core_io.params 与 user.py 函数签名不符")
    for filename in ("user.cc", "user.java"):
        source = (data / filename).read_text("utf-8-sig")
        signature = re.search(r"\b" + re.escape(method.name) + r"\s*\(([^()]*)\)", source)
        # A comma inside a generic type does not delimit function parameters.
        decl = signature[1] if signature else ""
        while re.search(r"<[^<>]*>", decl):
            decl = re.sub(r"<[^<>]*>", "", decl)
        declared = [re.search(r"(\w+)\s*(?:\[\s*\]\s*)*$", arg) for arg in decl.split(",")]
        if [m[1] if m else None for m in declared] != names:
            raise ValueError(f"core_io.params 与 {filename} 函数签名不符")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["copy-core"])
    parser.add_argument("problem", type=Path)
    parser.add_argument("--template", type=Path, default=Path(__file__).resolve().parent / "核心代码模式模板")
    args = parser.parse_args()
    copy_core(args.problem, args.template)
