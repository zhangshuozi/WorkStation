"""Capture official Huawei OD pages in a dedicated headless browser session."""
import argparse
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import sys
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

ENTRY = "https://codefun2000.com/problemset/hwod"


def session_login(page, qr_path, timeout, password_stdin=False):
    login = page.get_by_text("登录", exact=True).filter(visible=True).first
    login.click()
    prompt = page.get_by_text("请使用微信扫描下方二维码登录", exact=False).filter(visible=True).first
    if password_stdin:
        password = page.locator("input[type=password]:visible")
        if not password.count():
            prompt.wait_for(timeout=15000)
            for _ in range(6):
                prompt.click()
        password.wait_for(state="visible", timeout=5000)
        form = password.locator("xpath=ancestor::form[1]")
        if urlsplit(page.url).netloc != "codefun2000.com":
            raise RuntimeError("登录表单不在指定的官网域名")
        if urlsplit(form.evaluate("el => el.action")).netloc != "codefun2000.com":
            raise RuntimeError("登录表单的提交目标与官网不符")
        username_value, password_value = json.load(sys.stdin)
        try:
            form.locator("input[type=text]:visible, input[type=email]:visible").fill(username_value)
            password.fill(password_value)
            form.locator("button[type=submit]:visible, input[type=submit]:visible").click()
        except Exception:
            raise RuntimeError("填写或提交账号登录表单失败") from None
        finally:
            del username_value, password_value
        password.wait_for(state="hidden", timeout=15000)
        page.goto(ENTRY, wait_until="domcontentloaded")
        return
    prompt.wait_for(timeout=15000)
    qr = page.get_by_alt_text("微信扫码登录二维码", exact=True)
    qr.wait_for()
    page.wait_for_function(
        "() => document.querySelector('img[alt=微信扫码登录二维码]')?.naturalWidth > 50",
        timeout=25000)
    qr.screenshot(path=str(qr_path), caret="hide")
    print(f"请在 {timeout} 秒内使用微信扫描本机登录二维码：{qr_path}", flush=True)
    try:
        prompt.wait_for(state="hidden", timeout=timeout * 1000)
    finally:
        qr_path.unlink(missing_ok=True)
    page.goto(ENTRY, wait_until="domcontentloaded")


def trim_bottom(path, padding=24):
    """Drop the empty pane below the last line. A partial page is kept as shot."""
    from PIL import Image
    image = Image.open(path).convert("RGB")
    width, height = image.size
    pixels = image.load()
    last = 0
    for y in range(height - 1, 80, -1):
        ink = 0
        for x in range(24, width - 24, 4):
            r, g, b = pixels[x, y]
            if min(r, g, b) < 186:
                ink += 1
                if ink >= 3:
                    last = y
                    break
        if last:
            break
    bottom = min(height, last + padding) if last else height
    if bottom < height:
        image.crop((0, 0, width, bottom)).save(path)


def grab(page, target, pid, tab):
    pane = page.locator("#problemIdeLeft")
    pane.get_by_role("tab", name=tab, exact=True).click()
    if tab == "题解区":
        pane.get_by_role("button", name=re.compile("官方题解.*查看")).click()
        pane.get_by_text("代码实现", exact=True).first.wait_for()
    else:
        pane.get_by_text(re.compile(r"^" + pid + r"\s*\.")).first.wait_for()
    page.evaluate("document.fonts.ready")
    bounds = pane.bounding_box()
    if not bounds:
        raise RuntimeError(f"{pid} {tab} 的阅读区不可见")
    page.mouse.move(page.viewport_size["width"] - 1, page.viewport_size["height"] - 1)
    name = f"{pid}-{tab}.png"
    page.screenshot(path=str(target / name), caret="hide", animations="disabled",
                    clip={"x": bounds["x"], "y": 0, "width": bounds["width"],
                          "height": bounds["y"] + bounds["height"]})
    trim_bottom(target / name)
    raw = (target / name).read_bytes()
    return dict(pid=pid, tab=tab, url=page.url, file=name, sha256=hashlib.sha256(raw).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("date", type=date.fromisoformat)
    parser.add_argument("pids", nargs="+", type=lambda v: v if re.fullmatch("P[0-9]+", v) else parser.error("题号需要为 P 加数字"))
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--login-wait", type=int, default=240)
    parser.add_argument("--password-stdin", action="store_true", help="从私有标准输入接收账号与密码的双元素 JSON 数组")
    args = parser.parse_args()
    target = args.out.resolve()
    target.mkdir(parents=True, exist_ok=True)
    if any(target.iterdir()):
        parser.error("请选择空目录暂存本次新图")
    state_root = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "CodeFunWorkstation" / "ODCapture"
    state_root.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw, tempfile.TemporaryDirectory(prefix="login-", dir=state_root) as temp:
        binaries = [Path(pw.chromium.executable_path)]
        for key in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
            if key in os.environ:
                binaries.append(Path(os.environ[key]) / "Microsoft/Edge/Application/msedge.exe")
        binary = next((file for file in binaries if file.is_file()), None)
        if binary is None:
            parser.error("请先安装 Playwright Chromium 或 Edge")
        ctx = pw.chromium.launch_persistent_context(str(state_root / "profile"), headless=True,
                  executable_path=str(binary), viewport={"width": 1800, "height": 1450},
                  device_scale_factor=1.5)
        try:
            page = ctx.new_page()
            page.goto(ENTRY, wait_until="domcontentloaded")
            page.get_by_text("华为od最新题库", exact=False).first.wait_for()
            if page.get_by_text("登录", exact=True).filter(visible=True).count():
                session_login(page, Path(temp) / "微信登录.png", args.login_wait, args.password_stdin)
            day = args.date
            header = page.get_by_text(f"{day.year}年{day.month}月{day.day}日", exact=True)
            header.first.wait_for()
            chapter = page.locator(".topic-group").filter(has=header)
            if chapter.count() != 1:
                raise RuntimeError("无法将题号与唯一日期章节对应")
            images = []
            last = args.pids[-1]
            for pid in args.pids:
                chapter.locator(f'a[href="/ide/{pid}?pset=hwod"]').click()
                page.wait_for_url(f"**/ide/{pid}?pset=hwod")
                tabs = ("题目内容", "题解区") if pid == last else ("题目内容",)
                for tab in tabs:
                    images.append(grab(page, target, pid, tab))
                page.goto(ENTRY, wait_until="domcontentloaded")
            manifest = dict(entry=ENTRY, date=day.isoformat(), images=images)
            (target/"captures.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        finally:
            ctx.close()


if __name__ == "__main__":
    main()
