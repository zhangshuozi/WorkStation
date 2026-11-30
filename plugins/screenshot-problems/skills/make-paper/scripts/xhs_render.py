#!/usr/bin/env python3
r"""来自 xhs_prepare 配套渲染器的纯 HTML 排版逻辑。

清晰度策略（2026-11-09 优化）
----------------------------
  · 按 1080px 设计版面（= 小红书实际展示宽度），输出也正好 1080px：
    XHS 不再二次缩放，文字边缘不会被平台再糊一遍；
  · 代码单列整行显示（旧版两列并排，长行折行、字号只有 12.5px），
    正文 16px / 代码 14px，手机上字号约 +25%，且不再出现折行错位；
  · 渲染时 device_scale_factor=2（2160px 源图），再 2:1 缩回 1080px，
    等于整张图 2 倍超采样，笔画比 1x 直接排版更实；
  · JPEG quality=92 且 subsampling=0（4:4:4），黑字彩边不被色度抽样抹掉；
  · 题面使用完整 Markdown 内容，题解单独截取代码预览。
"""
from __future__ import annotations

import html
import re
WIDTH = 1080          # 版面设计宽度（CSS px，= 输出宽度）
MAX_LINES = 12        # 每段代码最多显示多少行（有就行，别把图拉太长）
MAX_W = 1080          # 输出图片宽度（= 版面宽度，避免二次缩放）
QUALITY = 92          # JPEG 质量
DSF = 2               # 设备像素比（超采样倍数）


def page_css(width: int = WIDTH, cols: int = 1) -> str:
    return (
        "*{box-sizing:border-box}"
        f"body{{margin:0;padding:26px 30px;width:{width}px;background:#fff;color:#1f2329;"
        "font-family:'Microsoft YaHei','PingFang SC',system-ui,sans-serif}"
        "h1{font-size:26px;margin:0 0 14px;font-weight:700}"
        "h2{font-size:19px;margin:20px 0 8px;font-weight:700}"
        "h3{font-size:14px;margin:0 0 5px;color:#4b5563;font-weight:600}"
        "p{font-size:16px;line-height:1.75;margin:6px 0}"
        "ul{margin:6px 0 6px 24px;padding:0}"
        "ol{margin:6px 0 6px 24px;padding:0;list-style:none}"
        ".n{display:inline-block;min-width:2em;color:#6b7280}"
        "table{border-collapse:collapse;width:100%;margin:8px 0;font-size:14px}"
        "th,td{border:1px solid #e2e8f0;padding:6px 8px;text-align:left;vertical-align:middle}"
        "th{background:#f8fafc;font-weight:600}"
        "td code{font-size:13px;background:none;padding:0}"
        "li{font-size:16px;line-height:1.75;margin:3px 0}"
        "code{background:#f3f4f6;color:#111827;border-radius:4px;padding:1px 5px;"
        "font-family:Consolas,'Courier New',monospace;font-size:14px}"
        "pre{background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;"
        "padding:10px 12px;margin:8px 0;overflow:visible}"
        "pre code{background:none;padding:0;font-size:14px;line-height:1.5;color:#111827;"
        "display:block;white-space:pre-wrap;font-family:Consolas,'Courier New',monospace}"
        f".grid{{display:grid;grid-template-columns:repeat({cols},1fr);gap:10px 12px;margin:6px 0 4px}}"
        ".card{min-width:0}"
    )


LANG_LABEL = {"python": "Python", "java": "Java", "cpp": "C++",
              "javascript": "JavaScript", "c": "C"}

# 只做最常见的几类 TeX 替换，目的是别在图上留下 $1 \le n \le 6$ 这种源码
TEX_REPL = {
    r"\cdots": "…", r"\dots": "…", r"\ldots": "…",
    r"\le": "≤", r"\leq": "≤", r"\ge": "≥", r"\geq": "≥", r"\ne": "≠", r"\neq": "≠",
    r"\times": "×", r"\cdot": "·", r"\pm": "±", r"\to": "→", r"\infty": "∞",
    r"\alpha": "α", r"\beta": "β", r"\gamma": "γ", r"\theta": "θ", r"\lambda": "λ",
    r"\sum": "Σ", r"\log": "log", r"\max": "max", r"\min": "min", r"\sim": "~",
    r"\approx": "≈", r"\%": "%",
}

SUP_MAP = str.maketrans("0123456789-+", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺")
SUB_MAP = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")


def tex_to_text(s: str) -> str:
    """把 $...$ 里的简单 TeX 换成可读文本（不追求完整公式排版）。"""
    s = re.sub(r"\$\$(.+?)\$\$", r"\1", s)
    s = re.sub(r"\$(.+?)\$", r"\1", s)
    # \sqrt{...} → √(...)；只处理一层花括号，够这些题用
    s = re.sub(r"\sqrt\{([^{}]*)\}", lambda m: "√(" + m.group(1) + ")", s)
    for k in sorted(TEX_REPL, key=len, reverse=True):
        s = s.replace(k, TEX_REPL[k])
    s = re.sub(r"\^\{(-?[0-9]+)\}", lambda m: m.group(1).translate(SUP_MAP), s)
    s = re.sub(r"\^(-?[0-9]+)", lambda m: m.group(1).translate(SUP_MAP), s)
    s = re.sub(r"_\{([0-9]+)\}", lambda m: m.group(1).translate(SUB_MAP), s)
    s = re.sub(r"_([0-9]+)", lambda m: m.group(1).translate(SUB_MAP), s)
    s = s.replace("\\", "").replace("$", "")
    s = s.replace("{", "(").replace("}", ")")
    return s


def clean_directives(md: str) -> str:
    """去掉题解模板里的 #code-switcher 与 #hot100-card 指令块。"""
    out, skip = [], False
    for ln in md.splitlines():
        t = ln.strip()
        if t == "#code-switcher":
            continue
        if t.startswith("#hot100-card"):
            skip = True
            continue
        if skip:
            if t == "}":
                skip = False
            continue
        out.append(ln)
    return chr(10).join(out)


def fmt_inline(s: str) -> str:
    parts = re.split(r"(`[^`]+`|\$\$[^$]+\$\$|\$[^$]+\$)", s)
    for i, part in enumerate(parts):
        if i % 2 and part.startswith("`"):
            parts[i] = "<code>" + html.escape(part[1:-1]) + "</code>"
        elif i % 2:
            parts[i] = html.escape(tex_to_text(part))
        else:
            parts[i] = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", html.escape(part))
    return "".join(parts)


def solution_preview(md: str) -> str:
    """按样稿保留思路、复杂度和三种语言的代码节选。"""
    md = clean_directives(md)
    fences = list(re.finditer(r"(?ms)^[ \t]*```([^\n` ]*)[^\n]*\n(.*?)^[ \t]*```[ \t]*$", md))
    section = re.search(r"(?m)^#{1,6}[ \t]+代码实现[ \t]*$", md)
    if not fences:
        return md_to_html(md)
    split = section.start() if section else fences[0].start()
    blocks = [md[:split].strip(), "## 代码实现"]
    candidates = [block for block in fences if block.start() >= split]
    by_language = {}
    aliases = {"py": "python", "c++": "cpp", "cxx": "cpp"}
    for block in candidates or fences:
        language = block[1].lower()
        by_language.setdefault(aliases.get(language, language), block[2])
    languages = [lang for lang in ("python", "java", "cpp") if lang in by_language]
    languages.extend(lang for lang in by_language if lang not in languages)
    for language in languages[:3]:
        lines = by_language[language].strip("\n").splitlines()
        excerpt = lines[:MAX_LINES]
        if len(lines) > MAX_LINES:
            excerpt.append("… （完整代码见题目页）")
        label = LANG_LABEL.get(language, language or "代码")
        blocks.append(f"### {label}\n\n```\n" + "\n".join(excerpt) + "\n```")
    return md_to_html("\n\n".join(block for block in blocks if block))


def build_html(md: str, keep_langs: int = 3, max_lines: int = MAX_LINES,
               width: int = WIDTH, cols: int = 1) -> str:
    lines = clean_directives(md).splitlines()
    blocks: list[str] = []
    cards: list[str] = []
    buf: list[str] = []
    in_code = False
    pending_title = ""
    lang_count = 0

    def flush_cards() -> None:
        while cards:
            pair = cards[:2]
            blocks.append('<div class="grid">' + "".join(pair) + "</div>")
            del cards[:2]

    fence_lang = ""
    for ln in lines:
        if ln.startswith("```"):
            if in_code:
                raw = buf[:max_lines]
                if len(buf) > max_lines:
                    # 截断时跳过开头的 import/#include 样板，让预览直接看到函数体
                    skip = 0
                    while skip < len(buf) and re.match(
                            r"^\s*(?:import |from |#include|using namespace|package )", buf[skip]):
                        skip += 1
                    if skip and len(buf) - skip >= 6:
                        raw = buf[skip:skip + max_lines]
                    while raw and not raw[0].strip():
                        raw.pop(0)
                    raw.append("… （完整代码见题目页）")
                code = html.escape(chr(10).join(raw))
                buf = []
                in_code = False
                lang_count += 1
                if lang_count <= keep_langs:
                    label = pending_title or LANG_LABEL.get(fence_lang, fence_lang or "Code")
                    cards.append('<div class="card"><h3>' + html.escape(label)
                                 + "</h3><pre><code>" + code + "</code></pre></div>")
                pending_title = ""
                if lang_count >= keep_langs:
                    flush_cards()
                    break
            else:
                in_code = True
                fence_lang = ln[3:].strip().lower()
                fence_lang = {"c++": "cpp", "js": "javascript"}.get(fence_lang, fence_lang)
            continue
        if in_code:
            buf.append(ln)
            continue
        s = ln.rstrip()
        if not s.strip():
            continue
        if s.startswith("# "):
            flush_cards()
            blocks.append("<h1>" + html.escape(s[2:].strip()) + "</h1>")
        elif s.startswith("## "):
            flush_cards()
            blocks.append("<h2>" + html.escape(s[3:].strip()) + "</h2>")
        elif s.startswith("### "):
            pending_title = s[4:].strip()
        elif s.strip().startswith(("- ", "* ")):
            pending_title = ""
            blocks.append("<li>" + fmt_inline(s.strip()[2:]) + "</li>")
        else:
            if pending_title:
                blocks.append("<h3>" + html.escape(pending_title) + "</h3>")
                pending_title = ""
            blocks.append("<p>" + fmt_inline(s.strip()) + "</p>")
    flush_cards()

    body = "\n".join(blocks)
    body = re.sub(r"(?:<li>.*?</li>\n?)+", lambda m: "<ul>" + m.group(0) + "</ul>", body, flags=re.S)
    return ("<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><style>"
            + page_css(width, cols) + "</style></head><body>" + body + "</body></html>")


def _join_para(parts: list[str]) -> str:
    """中文之间不加空格，英文单词之间保留一个空格。"""
    out = ""
    for p in parts:
        if not out:
            out = p
            continue
        a, b = out[-1], p[:1]
        out += ("" if ("\u4e00" <= a <= "\u9fff" or "\u4e00" <= b <= "\u9fff") else " ") + p
    return out


def md_to_html(md: str, width: int = WIDTH) -> str:
    """轻量 markdown → HTML：标题 / 段落 / 列表 / 表格 / 代码块 / 行内样式。"""
    lines = md.replace("\r\n", "\n").split("\n")
    blocks: list[str] = []
    para: list[str] = []
    items: list = []
    ordered = False
    code: list[str] = []
    table: list[str] = []
    in_code = False

    def flush_para() -> None:
        if para:
            blocks.append("<p>" + fmt_inline(_join_para(para)) + "</p>")
            para.clear()

    def flush_list() -> None:
        nonlocal ordered
        if items:
            if ordered:
                body = "".join(f'<li><span class="n">{n}.</span>{fmt_inline(t)}</li>'
                               for n, t in items)
                blocks.append("<ol>" + body + "</ol>")
            else:
                blocks.append("<ul>" + "".join(f"<li>{fmt_inline(x)}</li>" for x in items) + "</ul>")
            items.clear()

    def flush_table() -> None:
        if not table:
            return
        rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in table]
        table.clear()
        if not rows:
            return
        head, rest = rows[0], rows[1:]
        if rest and all(re.fullmatch(r":?-{2,}:?", c or "-") for c in rest[0]):
            rest = rest[1:]
        th = "".join("<th>" + fmt_inline(c) + "</th>" for c in head)
        trs = "".join("<tr>" + "".join("<td>" + fmt_inline(c) + "</td>" for c in r) + "</tr>"
                      for r in rest)
        blocks.append("<table><thead><tr>" + th + "</tr></thead><tbody>"
                      + trs + "</tbody></table>")

    for ln in lines:
        if ln.startswith("```"):
            flush_table()
            if in_code:
                blocks.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
                code.clear()
                in_code = False
            else:
                flush_para()
                flush_list()
                in_code = True
            continue
        if in_code:
            code.append(ln)
            continue
        s = ln.strip()
        if not s:
            flush_table()
            flush_para()
            flush_list()
            continue
        if s.startswith("|"):
            flush_para()
            flush_list()
            table.append(s)
            continue
        flush_table()
        m = re.match(r"^(#{1,4})\s+(.*)$", s)
        if m:
            flush_para()
            flush_list()
            level = min(len(m.group(1)), 3)
            blocks.append(f"<h{level}>" + fmt_inline(m.group(2)) + f"</h{level}>")
            continue
        m = re.match(r"^[-*]\s+(.*)$", s)
        if m:
            flush_para()
            if ordered:
                flush_list()
            ordered = False
            items.append(m.group(1))
            continue
        m = re.match(r"^(\d+)[.)]\s+(.*)$", s)
        if m:
            flush_para()
            if items and not ordered:
                flush_list()
            ordered = True
            items.append((m.group(1), m.group(2)))
            continue
        para.append(s)
    flush_table()
    flush_para()
    flush_list()
    if in_code and code:
        blocks.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")

    body = "\n".join(blocks)
    return ("<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><style>"
            + page_css(width) + "</style></head><body>" + body + "</body></html>")
