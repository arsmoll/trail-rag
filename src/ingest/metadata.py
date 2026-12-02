"""元数据抽取：frontmatter 优先 → 规则兜底 → （可选）LLM 兜底。

契约：缺字段填 unknown，绝不阻断解析。
"""

from __future__ import annotations

import re

from src.models import Meta

ROUTES = ("格聂牧场", "武功山", "南太行")

ROUTE_ALIASES = {
    "格聂牧场": ("格聂", "冷谷寺", "格聂之眼", "乃干多", "理塘"),
    "武功山": ("武功山", "金顶", "发云界", "沈子村", "龙山村", "萍乡"),
    "南太行": ("南太行", "抱犊", "王莽岭", "八里沟", "十字岭", "双底", "郭亮"),
}

CATEGORY_KEYWORDS = {
    "climate": ("温度", "气温", "降水", "降雨", "降雪", "风力", "气候", "温差", "结霜", "雾"),
    "route": ("里程", "公里", "km", "爬升", "耗时", "小时", "营地", "垭口", "岔路", "撤退", "路线"),
    "gear": ("睡袋", "冲锋衣", "背包", "登山鞋", "炉具", "帐篷", "垫", "克重", "R值", "防水", "透气", "温标"),
    "risk": ("失温", "高反", "迷路", "滑坠", "山洪", "事故", "受伤", "复盘", "救援"),
    "faq": ("门票", "许可", "包车", "马帮", "住宿", "补给", "信号", "费用", "多少钱"),
}

SEASON_RE = re.compile(r"(\d{1,2})\s*月")
RANGE_SEASON_RE = re.compile(r"(\d{1,2})\s*[-~至]\s*(\d{1,2})\s*月")
ALTITUDE_RE = re.compile(r"(\d{3,4})\s*米?\s*(?:[-~至到]\s*(\d{3,4})\s*米)?")

CN_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6,
             "七": 7, "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12}
CN_MONTH_RE = re.compile(r"(十[一二]?|[一二三四五六七八九])\s*月")


def normalize_cn_months(text: str) -> str:
    """把"八月""十月"统一成阿拉伯数字，再交给正则抽取。"""
    def repl(m: re.Match) -> str:
        return f"{CN_DIGITS.get(m.group(1), m.group(1))}月"
    return CN_MONTH_RE.sub(repl, text)


def normalize_route(value: str, text: str = "") -> str:
    """严格枚举：只认三条路线，别名与正文关键词都收敛到标准名。"""
    value = (value or "").strip()
    if value in ROUTES:
        return value
    haystack = f"{value}\n{text}"
    for route, aliases in ROUTE_ALIASES.items():
        if route in haystack or any(alias in haystack for alias in aliases):
            return route
    return "unknown"


def detect_season(text: str) -> str:
    text = normalize_cn_months(text)
    span = RANGE_SEASON_RE.search(text)
    if span:
        return f"{int(span.group(1))}-{int(span.group(2))}月"
    months = {int(m) for m in SEASON_RE.findall(text) if 1 <= int(m) <= 12}
    if len(months) == 1:
        return f"{months.pop()}月"
    if len(months) > 1:
        return "multi"
    return "unknown"


def detect_altitude(text: str) -> str:
    text = text.replace(",", "").replace("，", "").replace(" ", "")
    m = ALTITUDE_RE.search(text)
    if not m:
        return "unknown"
    low, high = m.group(1), m.group(2)
    return f"{low}-{high}" if high and high != low else low


def detect_category(text: str, current: str = "unknown") -> str:
    if current in CATEGORY_KEYWORDS:
        return current
    scores = {cat: sum(1 for kw in kws if kw in text) for cat, kws in CATEGORY_KEYWORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "unknown"


def extract(text: str, meta: Meta | None = None) -> Meta:
    """用正文补全缺失字段；frontmatter 已有的值不覆盖。"""
    meta = meta or Meta()
    if meta.route in ("unknown", "", None):
        meta.route = normalize_route(meta.route, text)
    if meta.season in ("unknown", "", None):
        meta.season = detect_season(text)
    if meta.altitude in ("unknown", "", None):
        meta.altitude = detect_altitude(text)
    meta.category = detect_category(text, meta.category)
    return meta


def season_covers(field: str, month: int) -> bool:
    """season 支持 '10月' / '6-8月' / '全年' / 'multi'，按区间包含判断。

    multi（跨季综述）与 unknown 一律放行，避免元数据缺失造成误杀。
    """
    field = (field or "unknown").strip()
    if field in ("全年", "multi", "unknown", ""):
        return True
    span = RANGE_SEASON_RE.fullmatch(field)
    if span:
        low, high = int(span.group(1)), int(span.group(2))
        return low <= month <= high
    single = SEASON_RE.fullmatch(field)
    if single:
        return int(single.group(1)) == month
    return True
