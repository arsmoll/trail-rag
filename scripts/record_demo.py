"""录制真实演示视频：无头 Edge + Playwright 视频录制，全程走真实 SSE 链路。

用法：
    python scripts/record_demo.py --base http://127.0.0.1:8001
产物：
    docs/shots/demo_raw/*.webm  →  ffmpeg 转 docs/shots/demo.mp4 与 docs/shots/demo.gif
"""
import argparse
import shutil
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "shots"
RAW = OUT / "demo_raw"

parser = argparse.ArgumentParser()
parser.add_argument("--base", default="http://127.0.0.1:8001")
args = parser.parse_args()

RAW.mkdir(parents=True, exist_ok=True)
for old in RAW.glob("*.webm"):
    old.unlink()

Q1 = "格聂八月带舒适温标5℃的睡袋够不够"
Q2 = "Spark Down 45 Regular 睡袋多重"


def ask(page, question, hold_ms=2600):
    page.fill("#query", "")
    page.type("#query", question, delay=45)
    page.wait_for_timeout(300)
    page.click("#send")
    page.wait_for_function(
        "() => { const t = document.querySelector('#status').textContent;"
        " return t.includes('ms') || t.includes('拒答') || t.includes('异常'); }",
        timeout=240_000)
    page.wait_for_timeout(hold_ms)


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    ctx = browser.new_context(
        viewport={"width": 1280, "height": 800},
        record_video_dir=str(RAW),
        record_video_size={"width": 1280, "height": 800},
    )
    page = ctx.new_page()
    page.goto(args.base, wait_until="networkidle")
    page.wait_for_timeout(1200)

    # 1) 判断类问题：必须走语料，不能落到参数表
    ask(page, Q1)
    # 2) 点开第一条证据，展示原文可回溯
    cards = page.locator(".card")
    if cards.count() > 0:
        cards.first.click()
        page.wait_for_timeout(2800)
        page.click("#back")
        page.wait_for_timeout(600)
    # 3) 参数类问题：命中结构化参数表，返回带来源的字段
    ask(page, Q2, hold_ms=3000)

    print("status:", page.locator("#status").inner_text())
    video = page.video
    saved = Path(video.path())  # 必须在关闭 context 前取路径，关闭后才落盘
    ctx.close()
    browser.close()

saved = Path(saved)
target = RAW / "demo.webm"
shutil.move(str(saved), str(target))
print("video:", target, round(target.stat().st_size / 1024 / 1024, 2), "MB")
