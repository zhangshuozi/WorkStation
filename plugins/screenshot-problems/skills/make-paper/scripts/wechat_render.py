"""Render the Studio article using bundled assets and a local headless Chromium."""
from pathlib import Path
from html import escape
import os
import shutil

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "wechat"
THEMES = ("ink", "doc", "repo", "note")


def render(md, title, theme, footer):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        candidates = [Path(pw.chromium.executable_path)]
        for base in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
            if os.environ.get(base):
                candidates.extend(Path(os.environ[base]) / path for path in
                                  ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"))
        candidates.extend(Path(p) for cmd in ("chromium", "google-chrome") if (p := shutil.which(cmd)))
        executable = next((p for p in candidates if p.is_file()), None)
        if not executable:
            raise ValueError("安装浏览器依赖：python -m playwright install chromium")
        browser = pw.chromium.launch(executable_path=str(executable))
        page = browser.new_page(viewport={"width": 680, "height": 900})
        page.route("**/*", lambda route: route.abort())
        page.set_content("<html><body></body></html>")
        page.evaluate("window.MathJax = {startup:{typeset:false},svg:{fontCache:'none'}}")
        for file in ("marked.min.js", "highlight.min.js", "tex-svg.js", "wechat.js"):
            page.add_script_tag(path=str(ASSETS / file))
        page.evaluate("MathJax.startup.promise")
        fragment = page.evaluate("""async ([md,theme,footer]) => {
          const mark = '<!--wx-footer-->';
          const parts = md.split(mark);
          if(parts.length>2) throw Error('重复的文末标记');
          const article = await renderWechat(parts[0], theme, parts.length>1 ? footer : null);
          if(parts[1]) article.append(...(await renderWechat(parts[1],theme,null)).childNodes);
          document.body.append(article);
          await bakeMath(article);
          if(article.querySelector('mjx-merror,[data-mjx-error]')) throw Error('公式解析失败');
          return article.outerHTML;
        }""", [md, theme, footer])
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>' + escape(title) + '</title><body><!--StartFragment-->' + fragment +
            '<!--EndFragment--></body></html>')
