"""参数表结构化查询（对应 02 文档 D1）。

为什么需要它：向量相似度表达不了"防水 ≥15000mm"这种数值条件，所以参数走模板 SQL。
本模块只做"字段白名单 + 参数化查询"，不生成 SQL 字符串——用户输入只能是
字段名枚举与数值，绝无拼接进 SQL 的可能。

设计边界：
- 列名与操作符来自 ALLOWED_FIELDS / ALLOWED_OPS 白名单，写死在代码里。
- 值一律走 psycopg 参数绑定（%s），即使被注入也只能当字符串。
- 查不到就是空列表，调用方据此拒答，不做"猜一个最接近的型号"。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import psycopg
from psycopg import sql

from src.config import Cfg, cfg as default_cfg

# 可查询字段 → (列名, 单位说明)。中文别名用于把口语条件映射到字段。
FIELDS: dict[str, tuple[str, str]] = {
    "weight_g": ("weight_g", "g"),
    "fill_weight_g": ("fill_weight_g", "g"),
    "waterproof_mm": ("waterproof_mm", "mmH2O"),
    "breathability_g": ("breathability_g", "g/(m²·24h)"),
    "comfort_temp_c": ("comfort_temp_c", "℃"),
    "limit_temp_c": ("limit_temp_c", "℃"),
    "capacity_l": ("capacity_l", "L"),
    # 睡垫隔热值，厂商页标 R Value；没标就是 NULL，不用厚度/克重倒推
    "r_value": ("r_value", ""),
    # 羽绒服的蓬松度，厂商页标 XXFP；没标就是 NULL，不按充绒量估
    "fill_power": ("fill_power", "FP"),
}

ALIASES: dict[str, str] = {
    "防水": "waterproof_mm", "防水指数": "waterproof_mm", "耐水压": "waterproof_mm",
    "透气": "breathability_g", "透湿": "breathability_g", "透湿指数": "breathability_g",
    "重量": "weight_g", "重": "weight_g", "克重": "weight_g",
    "充绒量": "fill_weight_g", "充绒": "fill_weight_g",
    "舒适温标": "comfort_temp_c", "极限温标": "limit_temp_c",
    "容量": "capacity_l", "升数": "capacity_l",
    "r值": "r_value", "r 值": "r_value", "r-value": "r_value", "隔热值": "r_value",
    "蓬松度": "fill_power", "填充力": "fill_power", "fp": "fill_power",
    # "1000 蓬以上" 是口语说法；单字"蓬"只在 _COND_RE 里跟着数字才生效，
    # 这里的映射不会让"蓬"单独被当成"用户在问蓬松度"
    "蓬": "fill_power",
}

OPS: dict[str, str] = {">=": ">=", "<=": "<=", ">": ">", "<": "<", "=": "="}

# 品类词归一：冲锋衣/硬壳/雨衣都是同一张表里的 category 值
CATEGORIES: dict[str, str] = {
    "冲锋衣": "shell_jacket", "硬壳": "shell_jacket", "雨衣": "shell_jacket",
    "睡袋": "sleeping_bag", "睡垫": "sleeping_pad", "蛋巢": "sleeping_pad",
    "鞋": "shoes", "篮球鞋": "shoes", "登山鞋": "shoes",
    "背包": "backpack",
    "羽绒服": "down_jacket", "羽绒衣": "down_jacket", "排骨羽绒": "down_jacket",
}


@dataclass
class Condition:
    """一条数值条件，如防水 ≥ 15000。"""

    field: str
    op: str
    value: float

    def __post_init__(self) -> None:
        if self.field not in FIELDS:
            raise ValueError(f"不支持的字段：{self.field}，可选 {list(FIELDS)}")
        if self.op not in OPS:
            raise ValueError(f"不支持的操作符：{self.op}")


@dataclass
class SpecQuery:
    """结构化查询：品类可选，型号可选，数值条件任意条。"""

    conditions: list[Condition] = field(default_factory=list)
    category: str | None = None
    model: str | None = None
    variant: str | None = None  # 如 45°F / Regular，避免同系列不同温标/尺码混答
    limit: int = 5


# 形如"防水15000""防水 15000mm 以上""15000 克"的片段
_COND_RE = re.compile(
    r"(?P<alias>防水指数|耐水压|防水|透湿指数|透湿|透气|舒适温标|极限温标|充绒量|充绒|容量|升数|克重|重量|蓬松度|填充力|蓬|隔热值|R\s*-?\s*[Vv]alue|R\s*值)"
    r"\s*(?:为|是|有|达|达到)?\s*(?P<value>-?\d+(?:\.\d+)?)\s*"
    r"(?:mmH2O|mm|毫米|克|g|升|L|℃|度)?\s*"
    r"(?P<op>以上|以下|以内|及以上|及以下)?"
)
# 口语叫法 → 表内型号。不做模糊匹配：型号对不上就查不到，查不到就拒答。
MODEL_ALIASES: dict[str, str] = {
    "欧文一": "KAI 1", "欧文一代": "KAI 1", "欧文1": "KAI 1",
    "kai1": "KAI 1", "kai 1": "KAI 1", "黑武士": "KAI 1 黑武士",
    "岩壳": "岩壳", "北极狼": "北极狼",
    "山野经典3.0": "山野经典 3.0", "山野经典 3.0": "山野经典 3.0",
    "经典3.0": "山野经典 3.0", "经典 3.0": "山野经典 3.0",
    "山野3.0": "山野经典 3.0", "山野 3.0": "山野经典 3.0",
    "玛丁图": "玛丁图", "mardingtop": "玛丁图",
    # 公共参数表的系列别名；长名在前，避免 Spark Pro 被 Spark 截走。
    "spark pro": "Spark Pro Down Sleeping Bag", "spark down": "Spark Down Sleeping Bag",
    "spark": "Spark Down Sleeping Bag", "boab": "Boab Synthetic Sleeping Bag",
    "hamelin": "Hamelin Synthetic Sleeping Bag", "circuit": "Circuit Down Sleeping Bag",
    "ember": "Ember Down Quilt", "traveller": "Traveller Down Sleeping Bag",
    "trek": "Trek Down Sleeping Bag", "basecamp": "Basecamp Down Sleeping Bag",
    "alpine": "Alpine Down Sleeping Bag", "tanami": "Tanami Down Comforter",
    "ascent": "Ascent Women's Down Sleeping Bag",
    "ether light xr pro": "Ether Light XR Pro Insulated Air Sleeping Pad",
    "ether light xr": "Ether Light XR Insulated Air Sleeping Pad",
    "ultralight xr": "Ultralight XR Insulated Air Sleeping Pad",
    "pursuit": "Pursuit Self Inflating Sleeping Pad",
    "comfort deluxe": "Comfort Deluxe Self Inflating Sleeping Pad",
    # Rab 羽绒服：长名写在短名前，否则 "mythic alpine" 会先把
    # "mythic alpine light" 吃掉，给出错型号的重量
    "mythic alpine light": "Mythic Alpine Light Down Jacket",
    "mythic alpine": "Mythic Alpine Down Jacket",
    "mythic ultra": "Mythic Ultra Down Jacket",
    "mythic g": "Mythic G Down Jacket",
    "electron pro": "Electron Pro Down Jacket",
    "neutrino pro": "Neutrino Pro Down Jacket",
    "positron pro": "Positron Pro Down Jacket",
    "glaceon pro": "Glaceon Pro Down Jacket",
}

_VARIANT_RE = re.compile(
    r"(?P<temp>-?\d+)\s*(?:°\s*F|华氏度)?\s*(?:/|｜|\s)+"
    r"(?P<size>Regular|Long|Double|Small|Large)", re.I
)


def parse_question(question: str) -> SpecQuery:
    """把口语条件解析成 SpecQuery。

    只抽取能确定的数值条件；抽不到就返回空条件，由调用方决定是否拒答。
    温标类"够用吗"是舒适温标 ≥ 环境温度的反向比较，本函数不猜，
    只抽字面出现的字段与数值。
    """
    conds: list[Condition] = []
    # 口语里蓬松度常写成"1000 蓬以上"（数字在前），正规写成"蓬松度 1000"。
    # 先统一成后者，免得为同一个字段维护两条正则。
    normalized = re.sub(r"(\d+(?:\.\d+)?)\s*(?:蓬|FP|fp)(?![A-Za-z])\s*(以上|以下)?", r"蓬松度 \1 \2", question)
    for m in _COND_RE.finditer(normalized):
        raw = m.group("alias")
        field_name = ALIASES.get(raw) or ALIASES.get(re.sub(r"\s+", "", raw).lower())
        if field_name is None:
            continue
        op_word = m.group("op")
        # 未写明"以上/以下"时按字段语义给默认值：防水/透气/容量越大越好，
        # 重量越小越好，温标单独处理（舒适温标取"不高于"）。
        if op_word in ("以上", "及以上"):
            op = ">="
        elif op_word in ("以下", "以内", "及以下"):
            op = "<="
        elif field_name == "weight_g":
            op = "<="
        elif field_name == "comfort_temp_c":
            op = "<="
        else:
            op = ">="
        conds.append(Condition(field_name, op, float(m.group("value"))))

    category = None
    for word, cat in CATEGORIES.items():
        if word in question:
            category = cat
            break
    model = None
    lowered = question.lower()
    # 取"命中的最长别名"，不是"第一个命中的别名"：
    # 表里既有 "alpine"（Sea to Summit 睡袋），也有 "mythic alpine light"（Rab 羽绒服），
    # 按字典顺序取第一个会把 "Rab Mythic Alpine Light 多重" 答成睡袋。
    hits = [(word, m) for word, m in MODEL_ALIASES.items() if word.lower() in lowered]
    if hits:
        model = max(hits, key=lambda kv: len(kv[0]))[1]
    variant = None
    vm = _VARIANT_RE.search(question)
    if vm:
        variant = f"{vm.group('temp')}°F / {vm.group('size').title()}"
    elif category == "sleeping_pad":
        sm = re.search(r"(?<![A-Za-z])(Regular|Long|Double|Small|Large)(?![A-Za-z])", question, re.I)
        if sm:
            variant = sm.group(1).title()
    return SpecQuery(conditions=conds, category=category, model=model, variant=variant)


def requested_fields(question: str) -> set[str]:
    """问题里明确问了哪些字段（不要求带数值）。

    用于区分"玛丁图背包多重"（问 weight_g）与"玛丁图背包"（泛问）。
    只认长度≥2的别名，"重"这种单字会误伤"重大/严重"，不纳入。
    """
    found = {field for alias, field in ALIASES.items() if len(alias) >= 2 and alias in question}
    if "多重" in question or "自重" in question:
        found.add("weight_g")
    return found


def query_specs(q: SpecQuery, cfg: Cfg | None = None) -> list[dict]:
    """按白名单模板查 gear_specs，返回行字典列表。"""
    cfg = cfg or default_cfg
    where = []
    params: list = []
    for c in q.conditions:
        col = FIELDS[c.field][0]
        where.append(sql.SQL("{} {} %s").format(sql.Identifier(col), sql.SQL(OPS[c.op])))
        params.append(c.value)
    if q.category:
        where.append(sql.SQL("category = %s"))
        params.append(q.category)
    if q.model:
        # 型号别名可能命中品牌列：用户说"北极狼"，表里 model 是"具体型号未确认"。
        # 只查 model 会把已入库的行误判为不存在。
        where.append(sql.SQL("(model ILIKE %s OR brand ILIKE %s)"))
        params.extend([f"%{q.model}%", f"%{q.model}%"])

    if q.variant:
        where.append(sql.SQL("model ILIKE %s"))
        # 温度档/尺码在末尾，用右锚避免 Regular 命中 Regular Wide。
        params.append(f"%{q.variant}")

    stmt = sql.SQL(
        "SELECT category, brand, model, weight_g, fill_weight_g, waterproof_mm, breathability_g,"
        " comfort_temp_c, limit_temp_c, capacity_l, r_value, fill_power, source_url, updated_at,"
        " test_standard, evidence_type"
        " FROM gear_specs"
    )
    if where:
        stmt += sql.SQL(" WHERE ") + sql.SQL(" AND ").join(where)
    stmt += sql.SQL(" ORDER BY updated_at DESC, brand ASC, model ASC LIMIT %s")
    params.append(max(1, min(q.limit, 20)))

    with psycopg.connect(cfg.pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(stmt, params)
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def format_rows(rows: list[dict]) -> str:
    """把参数行格式化成可引用的文本，供生成器拼进上下文。"""
    if not rows:
        return ""
    labels = {"r_value": "R值", "fill_power": "蓬松度"}
    lines = []
    for r in rows:
        parts = [f"{r['brand']} {r['model']}（{r['category']}）"]
        for f, (col, unit) in FIELDS.items():
            if r.get(col) is not None:
                parts.append(f"{labels.get(col, col)}={r[col]}{unit}")
        if r.get("test_standard"):
            parts.append(f"测试标准={r['test_standard']}")
        if r.get("evidence_type"):
            parts.append(f"证据类型={r['evidence_type']}")
        parts.append(f"来源：{r['source_url']}")
        lines.append("；".join(parts))
    return "\n".join(lines)


if __name__ == "__main__":
    import sys

    question = " ".join(sys.argv[1:]) or "防水15000以上的冲锋衣"
    q = parse_question(question)
    print(f"query={question}")
    print(f"  category={q.category} conditions={q.conditions}")
    rows = query_specs(q)
    print(f"  命中 {len(rows)} 行")
    print(format_rows(rows) or "  （参数表为空或无匹配，应拒答）")
