"""从品牌公开 Shopify JSON 采集装备参数，输出带来源的 CSV。

数据源为商品页同源的公开 products.json；只解析页面明确给出的表格，不推测缺失值。
用法：.venv\\Scripts\\python.exe scripts\\fetch_public_specs.py
"""
from __future__ import annotations

import csv
import json
import re
import sys
import time
from html.parser import HTMLParser
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "structured" / "gear_specs_public.csv"
MERGED = ROOT / "data" / "structured" / "gear_specs.csv"
RAW = ROOT / "data" / "structured" / "public_source_snapshot.json"
BASE = "https://seatosummit.com"


class TableParser(HTMLParser):
    """只保留表格行列文本；嵌套 b/span 不影响单元格内容。"""

    def __init__(self) -> None:
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self._table = None
        self._row = None
        self._cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._table = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if any(self._row):
                self._table.append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None


def number(text: str) -> float | None:
    m = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:°\s*)?(?:g|°C)\b", text, re.I)
    return float(m.group(1)) if m else None


def litres(text: str) -> float | None:
    """容量单元格，如 "20 L" / "20-35 L"（多档取上限并保留原文另存于 model）。"""
    nums = re.findall(r"(\d+(?:\.\d+)?)\s*L\b", text, re.I)
    return float(nums[-1]) if nums else None


# 商品页规格区：<h4>R Value</h4><ul><li>4.1</li></ul>
R_VALUE_RE = re.compile(r"<h4>\s*R\s*Value\s*</h4>\s*<ul>\s*<li>\s*([0-9.]+)\s*</li>", re.I)
TODAY = time.strftime("%Y-%m-%d")


def fetch_collection(collection: str) -> list[dict]:
    """按页拉取公开 products.json；遇到 429 退避重试，不静默返回空列表。"""
    products: list[dict] = []
    for page in range(1, 20):
        url = f"{BASE}/collections/{collection}/products.json?limit=250&page={page}"
        for attempt in range(5):
            r = requests.get(url, timeout=40, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code == 429:
                wait = 15 * (attempt + 1)
                print(f"[429] {collection} page={page}，{wait}s 后重试")
                time.sleep(wait)
                continue
            r.raise_for_status()
            break
        else:
            raise RuntimeError(f"{collection} 连续 429，放弃；可用 --from-snapshot 复用本地快照")
        batch = r.json()["products"]
        products.extend(batch)
        if not batch:
            break
        time.sleep(1.0)
    return products


def sleeping_bag_rows(products: list[dict]) -> list[dict]:
    rows = []
    for p in products:
        if p["product_type"] != "Sleeping Bags":
            continue
        parser = TableParser()
        parser.feed(p["body_html"] or "")
        for table in parser.tables:
            if not table:
                continue
            header = [re.sub(r"[()]", "", h) for h in table[0]]
            # 同一商品的规格表：首列是温标/尺码，ISO Lower=极限，ISO Comfort=舒适。
            required = {"Weight", "Temp Rating ISO Lower", "Temp Rating ISO Comfort"}
            if not required.issubset(set(header)):
                continue
            idx = {name: header.index(name) for name in header}
            for cells in table[1:]:
                if len(cells) < len(header):
                    continue
                variant = cells[0]
                weight = number(cells[idx["Weight"]])
                comfort = number(cells[idx["Temp Rating ISO Comfort"]])
                limit = number(cells[idx["Temp Rating ISO Lower"]])
                if weight is None or comfort is None or limit is None:
                    continue
                fill = number(cells[idx["Fill Weight"]]) if "Fill Weight" in idx else None
                rows.append({
                    "category": "sleeping_bag", "brand": "Sea to Summit",
                    "model": f"{p['title']} {variant}", "weight_g": weight,
                    "fill_weight_g": fill, "waterproof_mm": None,
                    "breathability_g": None, "comfort_temp_c": comfort,
                    "limit_temp_c": limit, "capacity_l": None, "r_value": None,
                    "test_standard": "ISO 23537（商品页标称）", "evidence_type": "品牌官方商品页公开参数",
                    "source_url": f"{BASE}/products/{p['handle']}", "updated_at": TODAY,
                })
    return rows


def sleeping_pad_rows(products: list[dict]) -> list[dict]:
    """睡垫：整件重量按尺码采；R 值只在商品页明确写 R Value 时采，不按厚度倒推。"""
    rows = []
    for p in products:
        if p["product_type"] != "Sleeping Pads":
            continue
        body = p["body_html"] or ""
        rm = R_VALUE_RE.search(body)
        r_value = float(rm.group(1)) if rm else None
        parser = TableParser()
        parser.feed(body)
        for table in parser.tables:
            if not table:
                continue
            header = [re.sub(r"[()]", "", h) for h in table[0]]
            if "Size" not in header or "Weight" not in header:
                continue
            idx = {name: header.index(name) for name in header}
            for cells in table[1:]:
                if len(cells) < len(header):
                    continue
                weight = number(cells[idx["Weight"]])
                if weight is None:
                    continue
                rows.append({
                    "category": "sleeping_pad", "brand": "Sea to Summit",
                    "model": f"{p['title']} {cells[idx['Size']]}", "weight_g": weight,
                    "fill_weight_g": None, "waterproof_mm": None, "breathability_g": None,
                    "comfort_temp_c": None, "limit_temp_c": None, "capacity_l": None,
                    "r_value": r_value,
                    "test_standard": "未标", "evidence_type": "品牌官方商品页公开参数",
                    "source_url": f"{BASE}/products/{p['handle']}", "updated_at": TODAY,
                })
    return rows


def backpack_rows(products: list[dict]) -> list[dict]:
    """背包：容量(升)与整件重量；尺码/背长不同则分行，与睡袋同口径。"""
    rows = []
    for p in products:
        if p["product_type"] != "Backpacks":
            continue
        parser = TableParser()
        parser.feed(p["body_html"] or "")
        for table in parser.tables:
            if not table:
                continue
            header = [re.sub(r"[()]", "", h) for h in table[0]]
            if "Weight" not in header:
                continue
            vol_key = next((h for h in header if h.startswith("Volume")), None)
            if vol_key is None:
                continue
            idx = {name: header.index(name) for name in header}
            for cells in table[1:]:
                if len(cells) < len(header):
                    continue
                weight = number(cells[idx["Weight"]])
                vol = litres(cells[idx[vol_key]])
                if weight is None and vol is None:
                    continue
                rows.append({
                    "category": "backpack", "brand": "Sea to Summit",
                    "model": f"{p['title']} {cells[0]}".strip(),
                    "weight_g": weight, "fill_weight_g": None, "waterproof_mm": None,
                    "breathability_g": None, "comfort_temp_c": None, "limit_temp_c": None,
                    "capacity_l": vol, "r_value": None,
                    "test_standard": "未标", "evidence_type": "品牌官方商品页公开参数",
                    "source_url": f"{BASE}/products/{p['handle']}", "updated_at": TODAY,
                })
    return rows


def main() -> None:
    offline = "--from-snapshot" in sys.argv
    if offline:
        # 复用本地快照：数据仍来自官方商品页，只是不再重复请求（对方会 429）
        products = json.loads(RAW.read_text(encoding="utf-8"))
        print(f"[offline] 复用 {RAW.name}：{ {k: len(v) for k, v in products.items()} }")
    else:
        products = {
            "sleeping-bags": fetch_collection("sleeping-bags"),
            "sleeping-pads": fetch_collection("sleeping-pads"),
            # 官网没有 backpacks 合集；背包在 Luggage & Packs 里，按 product_type 过滤
            "backpacks": fetch_collection("luggage-and-packs"),
        }
        RAW.write_text(json.dumps(products, ensure_ascii=False, indent=2), encoding="utf-8")

    rows = (
        sleeping_bag_rows(products.get("sleeping-bags", []))
        + sleeping_pad_rows(products.get("sleeping-pads", []))
        + backpack_rows(products.get("backpacks", []))
    )
    # 同型号重复只保留第一次；任何重复都应暴露给报告，而非静默制造“更多行”。
    unique = {}
    for row in rows:
        unique.setdefault((row["brand"], row["model"], row["test_standard"]), row)
    rows = list(unique.values())
    fields = ["category", "brand", "model", "weight_g", "fill_weight_g", "waterproof_mm",
              "breathability_g", "comfort_temp_c", "limit_temp_c", "capacity_l", "r_value",
              "test_standard", "evidence_type", "source_url", "updated_at"]
    with OUT.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    # 合表幂等：自有装备与非本采集源的行原样保留，本脚本行全部替换。
    personal = []
    if MERGED.exists():
        with MERGED.open(encoding="utf-8-sig") as f:
            personal = [r for r in csv.DictReader(f) if r.get("brand") != "Sea to Summit"]
    with MERGED.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(personal + rows)
    print(f"products={sum(len(v) for v in products.values())} public_rows={len(rows)} "
          f"personal_rows={len(personal)} merged_rows={len(personal) + len(rows)} out={OUT}")
    by_product = {}
    for row in rows:
        by_product[row["source_url"]] = by_product.get(row["source_url"], 0) + 1
    for url, count in by_product.items():
        print(f"{count:3d} {url}")


if __name__ == "__main__":
    main()
