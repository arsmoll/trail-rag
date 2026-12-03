"""真实页面截图：驱动内置前端提问，等待真实回答后截图（不使用假数据）。

用法：python scripts/shoot_demo.py --base http://127.0.0.1:8001
"""
import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "shots"

parser = argparse.ArgumentParser()
parser.add_argument("--base", default="http://127.0.0.1:8001")
parser.add_argument("--question", default="格聂八月带舒适温标5℃的睡袋够不够")
args = parser.parse_args()

OUT.mkdir(parents=True, exist_ok=True)
with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    page = browser.new_page(viewport={"width": 1500, "height": 1000})
    page.goto(args.base, wait_until="networkidle")
    page.fill("#query", args.question)
    page.click("#send")
    # 等到 done 事件把状态栏写成延迟，说明 SSE 全流程结束
    page.wait_for_function(
        "() => { const t = document.querySelector('#status').textContent;"
        " return t.includes('ms') || t.includes('拒答') || t.includes('异常'); }",
        timeout=240_000)
    page.wait_for_timeout(800)
    page.screenshot(path=str(OUT / "qa_answer.png"))
    # 点第一张证据卡，截原文页
    cards = page.locator(".card")
    if cards.count() > 0:
        cards.first.click()
        page.wait_for_timeout(800)
        page.screenshot(path=str(OUT / "evidence_doc.png"))
    print("status:", page.locator("#status").inner_text())
    print("answer:", page.locator(".msg.assistant .bubble").last.inner_text()[:300])
    browser.close()
print("shots written to", OUT)
