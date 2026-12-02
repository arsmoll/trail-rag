# TrailRAG · 户外徒步装备与路线决策助手

一次提问，拿到**带出处**的装备与路线决策建议；资料不足时明确说"不知道"。

> 当前状态：**Step 0 完成（环境 + 骨架）**，检索与生成链路尚未接入，指标表待实测填充。

## 效果

| 指标 | 数值 |
|---|---|
| Recall@5 | 待测（Step 2 后填入） |
| 引用准确率 | 待测（Step 10 后填入） |
| 越界拒答率 / 误拒率 | 待测 |
| P95 首字延迟 | 待测 |

数字只从 `docs/eval_report.md` 抄，不在此处估算。

## 架构

分层：接入层（FastAPI + SSE）→ 编排层（routing → retrieve → generate → verify → guard）→ 子系统（检索 / 结构化查询 / 生成）→ 存储（pgvector + Redis）。
详见 `docs/02_系统架构设计.md` 与仓库内 Mermaid 图（Step 4 后导出 PNG）。

## 快速开始

```bash
cp .env.example .env        # 填 LLM_API_KEY；无 GPU 时保持 EMBED_DEVICE=cpu
docker compose up -d        # db(5433) / redis(6380) / api(8000)
curl http://localhost:8000/api/health
```

建索引（Step 4 后可用）：

```bash
python -m src.index.build_index
```

## 目录

```
src/        config / models / ingest / index / retrieval / generation / api / eval / obs
data/raw    语料（不进 Git，见 data/raw/README.md）
scripts/    init.sql、后续的 ingest_all / run_ablation / scan_threshold
docs/       设计文档与评测报告
```

## 本机环境（开发机实测）

| 项 | 值 | 影响 |
|---|---|---|
| CPU / RAM | 7.8 GB | 低于设计文档的 8 GB 底线，`EMBED_BATCH` 建议 8–16 |
| GPU | GTX 1650 4 GB | bge-m3 与 reranker 不建议同时驻显存，走 CPU 或 fp16 单模型 |
| Docker | 29.9.3（WSL2，内存 4 GB） | 三容器可跑；不要同时开大模型本地推理 |
| Python | 3.11（独立 venv） | 与 requirements 对齐 |

## 已知局限

- 语料目前仅 1 篇实测（格聂 8 月睡眠系统），24 篇目标未完成
- 评测集未建立，所有指标为空
- 语料为单人标注，后续需隔天重标

## 后续规划

- 24 篇语料 + 100 行参数表（Step 1）
- Parent-Child 切分与双索引（Step 2–4）
- 引用校验闭环与拒答阈值扫描（Step 10）
