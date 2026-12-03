# data/raw 说明

本目录存放 TrailRAG 的原始语料，**整目录不进 Git**（版权与体积原因）。

## 结构

- `genie/`：格聂牧场，8 篇，文件名前缀 `gn-`
- `wugong/`：武功山，8 篇，前缀 `wg-`
- `nanTaihang/`：南太行，8 篇，前缀 `nth-`

文件名（去扩展名）= doc_id，格式 `{route_code}-{category}-{nn}.md`，**不许改名**，因为评测集的 gold_docs 直接引用它。

## 类别配额（每路线 8 篇）

climate 2 / route 2 / gear 2 / risk 1 / faq 1

## 字段规范

见仓库根目录 `语料采集方案.md` 第 5 节。必填：title、route、season、category、source_url、collected_at、evidence_type、tags。

## 合规

- 二手语料只写摘要 + 原链接，不整段复制
- 本人实测可全文保留，但删除他人姓名、车牌、订单号等隐私
- 公开仓库只提交本 README 与 ≤300 字摘要

## 变更记录（本地语料，不进 Git）

- 2026-12-03 补“横向对比”节（来源：本人三次行程口述，无新增数字）：
  - `genie/gn-faq-01.md`、`nanTaihang/nth-faq-01.md`、`wugong/wg-faq-01.md` 各加「三条线补给对比」——格聂最稀疏 < 南太行少量 < 武功山最方便，注明是体验排序、非统计。
  - `genie/gn-climate-02.md`、`nanTaihang/nth-climate-01.md`、`wugong/wg-climate-01.md` 各加「三条线雨的时间规律对比」——共同规律只成立于两条 8 月线路（午后到傍晚阵雨），12 月武功山无雨样本不参与印证。
  - `genie/gn-gear-01.md` 加「三条线里这次余量最紧」——同一套睡袋只有格聂判“不够”，按夜间体感 0/10/12℃ 排序，非实测温标。
- 影响：父块 82→89、子块 85→95，重建索引后 E044/E047/E053 三题由误拒转为正确作答。
- 2026-12-03 装备型号补充与订正（本人口述）：`gn-gear-02` 背包 75L 订正为玛丁图 70L，冲锋衣补为山野经典 3.0；`gn-gear-01` 明确 1050g 是充绒量而非总重；`wg-gear-02`、`nth-gear-01` 同步同套装备型号。公开标称与本人口述/实测分开标注，背包自重与睡袋总重仍缺。重建后 parents=89 / children=95（篇数与切块数未变）。