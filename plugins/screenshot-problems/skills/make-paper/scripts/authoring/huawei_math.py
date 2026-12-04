"""Check common missing math delimiters in Huawei programming editorials."""
import re

from .huawei_editorial import FENCE

# Consume code, links and complete math spans before scanning ordinary text.
TOKEN = re.compile(
    r"(?P<code>(?P<ticks>`+)[^\n]*?(?P=ticks))"
    r"|(?P<link>\]\([^\s)]*\))"
    r"|(?P<escaped>\\\$)"
    r"|(?P<display>\$\$(?:\\.|[^$\\])*?\$\$)"
    r"|(?P<inline>\$(?!\$)(?:\\[^\n]|[^$\\\n])+\$)"
    r"|(?P<delimiter>\$)"
    r"|(?P<bare>(?<![A-Za-z0-9_])(?:ceil|floor|O)\s*\("
    r"|\\(?:frac|lceil|rceil|sum|sqrt|bmod)\b"
    r"|(?<![A-Za-z0-9_])[A-Za-z](?:_\d+)?[ \t]*=(?!=)[ \t]*(?=[A-Za-z0-9(]))"
)


def math_issue(markdown):
    """Return the first actionable diagnostic, or an empty string."""
    prose = FENCE.sub(lambda m: "\n" * m.group().count("\n"),
                      markdown.replace("\r\n", "\n"))
    for match in TOKEN.finditer(prose):
        if match.lastgroup in ("bare", "delimiter"):
            line = prose.count("\n", 0, match.start()) + 1
            return f"第 {line} 行 {match.group()!r}：请检查公式定界符，正文公式使用 $…$ 或 $$…$$。"
    return ""
