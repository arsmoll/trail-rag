"""采集 Rab 官网（rab.equipment/us）外套与背包的公开标称参数。

为什么不用 products.json：rab.equipment 是 Magento 站，没有 Shopify 的
/products.json；its sitemap 返回的是一张占位图，分类页的商品卡由 Algolia
前端渲染，HTML 里没有商品链接。

所以走"从已知商品页出发、顺着站内商品链接爬一层"的路子：只认
/us/<slug> 形态的链接，只保留页面里真的写了 `Weight:` 的那些，
数字一律从页面 Features / spec 区块原文抓，抓不到就不写。
"""

from __future__ import annotations

import argparse
import csv
import html as htmllib
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

import requests

BASE = "https://rab.equipment"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

SEEDS = [
    "/us/mens-mythic-g-down-jacket",
    "/us/mythic-alpine-light-jacket",
    "/us/mens-electron-pro-down-jacket",
    "/us/mythic-alpine-jacket",
    "/us/mythic-ultra-jacket",
]

# 这些 slug 是栏目页/政策页，不是商品
NOT_PRODUCT = {
    "accessibility", "athletes", "basecamp", "careers", "cookie-policy",
    "counterfeit-information", "dealers", "expedition-collection",
    "material-facts", "new-arrivals", "our-story", "partnerships",
    "privacy-notice", "rab-dna", "rab-lab", "rab-pro", "rab-promise",
    "service-centre", "terms-of-use", "microlight-collection", "homepage",
}

WEIGHT_RE = re.compile(r"Weight:?\s*([\d.]+)\s*oz\s*/\s*([\d.]+)\s*g", re.I)
WEIGHT_G_ONLY = re.compile(r"Weight:?\s*([\d.]+)\s*g\b", re.I)
FP_RE = re.compile(r"(\d{3,4})\s*FP", re.I)
FILL_RE = re.compile(r"\((\d+(?:\.\d+)?)\s*oz\s*/\s*(\d+(?:\.\d+)?)\s*g", re.I)
VOLUME_RE = re.compile(r"Volume:?\s*([\d.]+)\s*(?:L|litres?|liters?)\b", re.I)
TITLE_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.S | re.I)


def text_of(html: str) -> str:
    html = re.sub(r"(?is)<script.*?</script>", " ", html)
    html = re.sub(r"(?is)<style.*?</style>", " ", html)
    txt = re.sub(r"<[^>]+>", " ", html)
    txt = txt.replace("&nbsp;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", txt)


def classify(slug: str, body: str) -> str | None:
    if "backpack" in slug or "pack" in slug.split("-"):
        return "backpack"
    if any(k in slug for k in ("jacket", "vest", "smock", "pull-on")):
        low = body.lower()
        if " fp " in low or "down" in slug or "goose down" in low or "duck down" in low:
            return "down_jacket"
        return "synthetic_jacket"
    return None


def parse_page(html: str, slug: str) -> dict | None:
    body = text_of(html)
    m = WEIGHT_RE.search(body) or WEIGHT_G_ONLY.search(body)
    if not m:
        return None
    weight_g = float(m.groups()[-1])
    title_m = TITLE_RE.search(html)
    title = re.sub(r"\s+", " ", TITLE_RE.sub(r"\1", title_m.group(0))).strip() if title_m else slug
    title = re.sub(r"<[^>]+>", "", title)
    title = htmllib.unescape(title)
    for suffix in (" | Rab® US", " | Rab", " | Rab®"):
        title = title.replace(suffix, "")
    title = title.strip()

    fill_weight = None
    fp = None
    # 页面上 "1000FP" 会出现在描述、卖点、规格三处，只有规格那句后面跟着
    # "(4.5oz / 127g)" 才是充绒量；逐个找、找到带括号克重的那个为止
    for cand in FP_RE.finditer(body):
        tail = body[cand.end(): cand.end() + 140]
        fm = FILL_RE.search(tail)
        fp = cand
        if fm:
            fill_weight = float(fm.groups()[-1])
            break

    volume = None
    vm = VOLUME_RE.search(body)
    if vm:
        volume = float(vm.group(1))

    return {
        "brand": "Rab",
        "name": title,
        "category": classify(slug, body),
        "weight_g": weight_g,
        "fill_weight_g": fill_weight,
        "fill_power": float(fp.group(1)) if fp else None,
        "volume_l": volume,
        "source_url": urljoin(BASE, slug),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-pages", type=int, default=40)
    ap.add_argument("--delay", type=float, default=1.2)
    ap.add_argument("--out", default="data/structured/rab_specs.csv")
    args = ap.parse_args()

    sess = requests.Session()
    sess.headers["User-Agent"] = UA
    seen: set[str] = set()
    queue = list(dict.fromkeys(SEEDS))
    rows: list[dict] = []

    while queue and len(seen) < args.max_pages:
        slug = queue.pop(0)
        if slug in seen:
            continue
        seen.add(slug)
        url = urljoin(BASE, slug)
        try:
            r = sess.get(url, timeout=25)
        except Exception as exc:  # noqa: BLE001
            print(f"[skip] {slug}: {exc}", file=sys.stderr)
            continue
        if r.status_code != 200:
            print(f"[{r.status_code}] {slug}", file=sys.stderr)
            continue
        row = parse_page(r.text, slug)
        print(f"[{'ok ' if row else 'not-product'}] {slug}", file=sys.stderr)
        if row and row["category"]:
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), file=sys.stderr)
        # 顺着站内 /us/<slug> 链接继续，只挑可能是商品的
        for link in set(re.findall(r'href="(?:https://rab\.equipment)?(/us/([a-z0-9\-]+))"', r.text)):
            path, name = link[0], link[1]
            if name in NOT_PRODUCT or path in seen:
                continue
            if not any(k in name for k in ("jacket", "vest", "smock", "pack")):
                continue
            queue.append(path)
        time.sleep(args.delay)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else
                           ["brand", "name", "category", "weight_g", "fill_weight_g",
                            "fill_power", "volume_l", "source_url"])
        w.writeheader()
        w.writerows(rows)
    print(f"\nwrote {len(rows)} rows -> {out}")
    for r in rows:
        print(f"  {r['category']:<16} {r['name'][:44]:<46} {r['weight_g']:>6}g "
              f"fill={r['fill_weight_g']} vol={r['volume_l']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

