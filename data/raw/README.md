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