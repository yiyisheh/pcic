#!/usr/bin/env python3
"""Render an HTML slide deck to one PNG per slide with a headless Chromium browser.

The deck page must show only slide N when opened with ?s=N (1-based) and mark
each slide with class="slide". See README.md.
"""
import argparse, os, platform, re, shutil, struct, subprocess, sys, tempfile
from pathlib import Path

CANDIDATES = {
    "Darwin": ["/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
               "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
               "/Applications/Chromium.app/Contents/MacOS/Chromium"],
    "Windows": [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Google\Chrome\Application\chrome.exe"],
    "Linux": ["microsoft-edge", "google-chrome", "chromium", "chromium-browser"],
}


def find_browser(explicit):
    if explicit:
        return explicit
    for c in CANDIDATES.get(platform.system(), []):
        if Path(c).exists() or shutil.which(c):
            return c
    sys.exit("未找到 Edge/Chrome，请用 --browser 指定可执行文件路径")


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24])


def parse_pages(spec, total):
    if not spec:
        return list(range(1, total + 1))
    pages = set()
    for part in spec.split(","):
        a, _, b = part.partition("-")
        pages.update(range(int(a), int(b or a) + 1))
    return sorted(p for p in pages if 1 <= p <= total)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("html", type=Path, help="deck HTML 文件")
    ap.add_argument("--out", type=Path, default=Path.cwd() / "tmp" / "slide-render", help="PNG 输出目录")
    ap.add_argument("--pages", help="只渲染部分页，如 1,3,5-8")
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--scale", type=float, default=2.0, help="设备像素比，2 → 3840×2160")
    ap.add_argument("--wait-ms", type=int, default=4000, help="截图前虚拟等待时间")
    ap.add_argument("--browser", help="浏览器可执行文件路径")
    args = ap.parse_args()

    html = args.html.resolve()
    total = len(re.findall(r'<section class="slide"', html.read_text(encoding="utf-8")))
    if not total:
        sys.exit('HTML 中没有 <section class="slide">')
    browser = find_browser(args.browser)
    args.out.mkdir(parents=True, exist_ok=True)
    profile = tempfile.mkdtemp(prefix="slide-render-")
    expect = (round(args.width * args.scale), round(args.height * args.scale))
    try:
        for n in parse_pages(args.pages, total):
            target = (args.out / f"{n:02d}.png").resolve()
            cmd = [browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                   f"--user-data-dir={profile}", f"--force-device-scale-factor={args.scale}",
                   f"--window-size={args.width},{args.height}", f"--virtual-time-budget={args.wait_ms}",
                   f"--screenshot={target}", f"{html.as_uri()}?s={n}"]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
            size = png_size(target)
            flag = "" if size == expect else f"  ⚠ 期望 {expect[0]}×{expect[1]}"
            print(f"{target}  {size[0]}×{size[1]}{flag}")
    finally:
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == "__main__":
    main()
