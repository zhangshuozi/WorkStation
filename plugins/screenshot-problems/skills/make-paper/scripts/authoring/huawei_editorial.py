"""华为校招编程题管理员题解的展示格式。"""
import re

FENCE = re.compile(r"(?ms)^([ \t]*)(`{3,}|~{3,})[^\n]*\n.*?^\1\2[ \t]*(?=\n|$)")
LANG = r"(?:Python(?:\s*3)?|JavaScript|Java|C\+\+|C|Go|Rust)"
HEADER = re.compile(r"(?im)^#{2,6}[ \t]+(?:\*\*)?"+LANG+r"(?:\*\*)?[ \t]*[：:]?[ \t]*$")
SECTION = re.compile(r"(?im)^#{1,4}[ \t]+(?:\*\*)?代码实现(?:\*\*)?[ \t]*$")
CARD = re.compile(r"(?im)^[ \t]*#hot100-card[ \t]*\{[^{}]*?\}[ \t]*\n?")

def clean_solution(source):
    crlf = "\r\n" in source
    body = source.replace("\r\n","\n")
    blocks = []
    def mask(match):
        blocks.append(match.group())
        return f"\x00block{len(blocks)-1}\x00"
    body = FENCE.sub(mask,body)
    body = CARD.sub("",body)
    lines = body.splitlines(keepends=True)
    active = skip = False
    result = []
    for line in lines:
        s = line.strip()
        if SECTION.fullmatch(s):
            active,skip=True,False
        elif active and HEADER.fullmatch(s):
            skip=True
            continue
        elif s.startswith(("\x00block","#code-switcher")):
            skip=False
        elif s.startswith("#"):
            skip=False
            if re.match(r"^#{1,2}\s",s):
                active=False
        if not skip:
            result.append(line)
    body = "".join(result)
    # 旧稿逐语言标题直接夹在围栏之间时，用现有前端组件承载这些代码。
    if HEADER.search(FENCE.sub("",source)) and "#code-switcher" not in body:
        body = re.sub(r"(?m)(^#{1,4}[ \t]+代码实现[ \t]*\n\s*)(\x00block\d+\x00(?:\s*\x00block\d+\x00)+)",r"\1#code-switcher\n\2\n#code-switcher",body)
    for i,b in enumerate(blocks):
        body=body.replace(f"\x00block{i}\x00",b)
    return body.replace("\n","\r\n") if crlf else body


def layout_ok(source):
    masked = FENCE.sub("CODE", source.replace("\r\n", "\n"))
    sections = list(SECTION.finditer(masked))
    return (bool(sections) and not CARD.search(masked)
            and all(masked[m.end():].lstrip().splitlines()[:1] == ["#code-switcher"] for m in sections)
            and clean_solution(source) == source)
