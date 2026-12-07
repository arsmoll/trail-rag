"""公开参数采集器：只用页面表格原值，不拿包装重量或别的字段顶替。"""

from scripts.fetch_public_specs import sleeping_bag_rows, sleeping_pad_rows


def product(body, product_type="Sleeping Bags"):
    return {"title": "Demo Bag", "handle": "demo-bag", "product_type": product_type,
            "body_html": body}


def test_sleeping_bag_uses_weight_fill_and_iso_temperatures():
    body = """<table><tr><th>Temp Rating &amp; Size</th><th>Weight</th>
    <th>Packed Weight</th><th>Fill Weight</th><th>Temp Rating (ISO Lower)</th>
    <th>Temp Rating (ISO Comfort)</th></tr>
    <tr><td>30°F / Regular</td><td>619 g | 21.8 oz</td><td>684 g</td>
    <td>310 g</td><td>-1 °C</td><td>3 °C</td></tr></table>"""
    rows = sleeping_bag_rows([product(body)])
    assert len(rows) == 1
    row = rows[0]
    assert row["weight_g"] == 619  # 不是 packed weight 684
    assert row["fill_weight_g"] == 310
    assert row["limit_temp_c"] == -1
    assert row["comfort_temp_c"] == 3
    assert row["source_url"].endswith("/products/demo-bag")


def test_sleeping_pad_only_weight_other_fields_null():
    body = """<table><tr><th>Size</th><th>Weight</th><th>Packed Weight</th></tr>
    <tr><td>Regular</td><td>490 g</td><td>510 g</td></tr></table>"""
    row = sleeping_pad_rows([product(body, "Sleeping Pads")])[0]
    assert row["weight_g"] == 490
    assert row["comfort_temp_c"] is None
    assert row["capacity_l"] is None


def test_unrelated_product_type_not_collected():
    body = "<table><tr><th>Weight</th></tr><tr><td>1 g</td></tr></table>"
    assert sleeping_bag_rows([product(body, "Accessories")]) == []

def test_sleeping_pad_r_value_only_when_declared():
    body = """<h4>R Value</h4><ul><li>4.1</li></ul>
    <table><tr><th>Size</th><th>Weight</th></tr><tr><td>Regular</td><td>470 g</td></tr></table>"""
    row = sleeping_pad_rows([product(body, "Sleeping Pads")])[0]
    assert row["r_value"] == 4.1
    assert row["weight_g"] == 470  # R 值不影响重量列


def test_sleeping_pad_without_r_value_stays_null():
    body = """<table><tr><th>Size</th><th>Weight</th></tr>
    <tr><td>Regular</td><td>395 g</td></tr></table>"""
    row = sleeping_pad_rows([product(body, "Sleeping Pads")])[0]
    assert row["r_value"] is None  # 页面没写 R 值就不推算
