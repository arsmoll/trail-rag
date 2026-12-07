# TrailRAG

**有出处、该拒会拒的户外徒步装备与路线决策系统。**

语料来自三次真实徒步：格聂牧场（8 月）、武功山（12 月）、南太行（8 月）。系统把本人实测、公开商品标称、结构化参数查询分开；资料不足时明确拒答或指出缺口，不用网上同款替代实物，不编造数字。

> 仓库地址：<https://github.com/arsmoll/trail-rag>　｜　语料与评测集全部可复现，指标均为本机实测，未跑过的项目会显式标注为未验证。
>
> ![CI](https://github.com/arsmoll/trail-rag/actions/workflows/ci.yml/badge.svg)　测试只依赖 `requirements-core.txt`，不装 torch；GitHub Runner 上 104 项约 3 秒跑完，当前为 passing。

## 界面

左对话、右证据，引用角标可点、证据卡可回到原文。截图由 `scripts/shoot_demo.py` 驱动无头 Edge 走真实链路生成（输入问题 → 点发送 → 等 SSE 结束 → 点证据卡），不是设计稿。

| 首页 | 真实问答 | 证据原文 |
|---|---|---|
| ![首页](docs/shots/home.png) | ![问答](docs/shots/qa_answer.png) | ![原文](docs/shots/evidence_doc.png) |

第三张是被问到“格聂八月带舒适温标5℃的睡袋够不够”时点开的证据原文：答案里每个结论都能落回这段实测记录，末尾还会说明“资料里没有记录该睡袋的实测温标”。

## 演示

![TrailRAG 演示](docs/shots/demo.gif)

17 秒 GIF 是 2 倍速，[原始时长 MP4（35 秒，0.4MB）](docs/shots/demo.mp4)。录制脚本 `scripts/record_demo.py` 驱动无头 Edge 真实提问两次：先问判断类问题（走语料、带引用角标），点开证据卡回到原文，再问参数类问题（走结构化参数表，返回重量、充填量、温标与 ISO 标准）。录制前清空 Redis 与 pgvector 两级缓存，等待过程没有剪辑掉。

## 已实现

- Parent-Child 切块、bge-m3 向量、BM25、RRF、bge-reranker-v2-m3 重排。
- DeepSeek API 生成，OpenAI 兼容协议；引用角标校验、失败改写、过重失败降级。
- 双阈值拒答；未覆盖的路线、季节和设施不乱答。
- 124 行参数表：模板 SQL、字段/操作符白名单、参数绑定，不走自由 Text-to-SQL；睡垫 R 值、羽绒服蓬松度可查也可当数值条件筛选。
- 型号别名、温度档与尺码定位；充绒量与整件重量分列，JIS/ISO 标准随答案返回。
- 多轮查询改写：最近 3 轮，改写问 + 原问双路检索，失败回退原问。
- FastAPI 同步问答与 SSE，证据卡片、引用定位、拒答原因、多轮对话。
- Redis 精确缓存 + pgvector 语义缓存，filters 与历史隔离，命中显示相似度。
- Trace 查询与记录回放；128 题六类分层评测；C0–C4 七档消融。
- 104 个单元/契约测试。

## 快速开始

### 环境

- Windows + PowerShell（当前验证环境）
- Python 3.11
- Docker Desktop
- DeepSeek API Key

```powershell
git clone https://github.com/arsmoll/trail-rag.git
cd trail-rag
python -m venv .venv
.\.venv\Scripts\pip.exe install torch --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\pip.exe install -r requirements-lock.txt
Copy-Item .env.example .env
# 在 .env 填 LLM_API_KEY；不要把 .env 提交到 Git
.\scripts\fetch_model.py   # 若本机无模型缓存，按脚本实际参数下载
```

### 初始化数据

```powershell
$env:PYTHONPATH="."
docker compose up -d db redis
.\.venv\Scripts\python.exe -m src.ingest.run
.\.venv\Scripts\python.exe -m src.index.chunker
.\.venv\Scripts\python.exe -m src.index.build_index
```

### 启动完整演示

```powershell
.\scripts\demo.ps1
# 打开 http://127.0.0.1:8001
```

另开终端做真实冒烟：

```powershell
.\.venv\Scripts\python.exe scripts\smoke_api.py
```

本机完整模式：PostgreSQL/Redis 在 Docker，向量、重排和 API 在宿主机。端口 8001。

轻量核心容器：

```powershell
docker compose up -d api
# http://127.0.0.1:8000/api/health
```

核心容器不含 Torch，只用于健康检查、文档和页面查看，**不是完整问答服务**。

完整镜像（含 Torch，能跑向量检索、重排和生成）：

```powershell
docker build -f Dockerfile.full -t trail-rag:full .
docker compose --profile full up -d api-full
# http://127.0.0.1:8001/api/health
```

实测（2026-12-07，本机 Docker Desktop + WSL2）：构建完成，镜像 **2.82GB**；容器启动后 46 秒进入 healthy；容器内版本 `torch 2.15.0+cpu / sentence-transformers 6.3.0 / transformers 5.25.0`，与宿主机 venv 一致。在容器里直接问了两题——参数题"Ether Light XR Pro 的 R 值是多少"秒回 `R值=7.4`，文档题"格聂八月带舒适温标 5℃ 的睡袋够不够"首问 195 秒（含 bge-m3 与 reranker 首次加载），答案带 [1][2] 角标。

模型权重不进镜像：`data/models/` 两个模型各 2.2GB，塞进镜像会让 pull 变成 10GB 级；compose 里以只读卷挂 `/app/data/models`，没有卷时程序退回 hf-mirror 在线拉取。`requirements.txt` 的版本也换成了实测能跑通的（早先抄文档写的 `sentence-transformers==3.3.1` 在 transformers 5.x 下装得上但跑不起来）。

## 命令行问答

```powershell
$env:PYTHONPATH="."
.\.venv\Scripts\python.exe -m src.generation.pipeline "格聂八月带舒适温标5℃的睡袋够不够"
.\.venv\Scripts\python.exe -m src.retrieval.spec_router "Spark Down 45 Regular睡袋多重"
```

## API

| 接口 | 用途 |
|---|---|
| `GET /api/health` | DB、Redis、模型配置、语料与参数数量 |
| `POST /api/chat` | 同步问答，接收 query/history/filters |
| `POST /api/chat/stream` | SSE：retrieval → evidence → token → done |
| `GET /api/docs/{doc_id}` | 查看原文、标题和来源 |
| `GET /api/traces` | 查询最近链路 |
| `GET /api/traces/{id}` | 查询单条链路 |
| `GET /api/traces/{id}/replay` | 回放当时记录，不冒充新执行 |

SSE 当前是在完整答案校验后分片推送，不宣称 LLM 原生逐 token 流式生成。

## 真实评测结果

评测集：`data/eval/eval_set_v1.0.jsonl`，共 128 题。

| 指标 | 实测值 |
|---|---:|
| Recall@5 | **1.0000（74 道文档题）** |
| MRR@5 | **0.9396（74 道文档题）** |
| 域外拒答率 | **1.0000（12/12）** |
| 误拒率 | **0.0000** |
| 引用准确率 | **0.9640（321/333 条断言）** |
| 缺口题按缺口作答 | **1.0000（4/4，无一条被误拒）** |
| spec_accuracy | **1.0000（24/24）** |
| colloquial Recall@5 | **1.0000（18/18）** |

分层：fact 42、multi_hop 24、out_of_scope 12、boundary 8、spec 24、colloquial 18。

原始结果已随仓库提交，可直接核对每题得分：`results/C4_run10_gen86.json`（86 题生成层逐题）、`results/C4_run9_retrieval_only.json`（128 题检索层）、`results/ablation_C4.json`（C4 档消融）。

口径说明：引用准确率 0.9640 比上一轮的 0.9816 低，是本轮 86 题完整重跑后的真实值（321 条通过、11 条弱引用、1 条失败，共 333 条断言）。语料切分改过、参数表加了 R 值列，重跑结果与旧值不可直接相减，因此以本轮为准并把旧值撤下。

### 第二轮修复后的检索层复验

`chunker` 把路线名/季节拼进向量文本、参数路由加判断意图护栏之后，用 `scripts/eval_retrieval_only.py` 重测了检索层（不跑生成，13 分钟跑完 128 题）：

| 指标 | 修复前 | 修复后 |
|---|---:|---:|
| 74 道文档题 Recall@5 | 0.9855 | **1.0000** |
| 74 道文档题 MRR@5 | 0.9239 | **0.9396** |
| multi_hop Recall@5 | 0.9583 | **1.0000** |
| colloquial Recall@5 / MRR@5 | 1.0 / 0.8519 | **1.0 / 0.9630** |
| colloquial 引用准确率 | 0.9881 | **0.9892** |
| spec_accuracy（护栏上线后） | 1.0000 | **1.0000（24/24）** |

上表四个检索层指标来自 `results/C4_run9_retrieval_only.json`、`results/colloquial18_v4.json`、`results/spec24_v2.json`（三份均已提交，每题命中与分数可查）。生成层的引用与拒答指标已在 86 题上完整重跑（`results/C4_run10_gen86.json`，1418 秒，含模型预热），上表 0.9640 / 1.0 / 0.0 均来自这一次跑批。

**128 题仍由多批真实结果拼成，不是一次连续跑批**：86 题走生成层（`C4_run10_gen86`）、128 题检索层单独回归（`C4_run9_retrieval_only`）、参数题 24（`spec24_v2`）、口语题 18（`colloquial18_v4`）。不同批机器负载不同，因此不合并 P95，也不做跨批延迟比较。

复现新增题：

```powershell
$env:PYTHONPATH="."
.\.venv\Scripts\python.exe -m src.eval.run_eval --config C4 --only-types spec --out results/spec24_v1.json
.\.venv\Scripts\python.exe -m src.eval.run_eval --config C4 --only-types colloquial --by-type --out results/colloquial18_v3.json
.\.venv\Scripts\python.exe scripts\combine_eval_results.py
.\.venv\Scripts\python.exe -m pytest tests -q   # 104 passed
```

消融脚本与报告：`scripts/run_ablation.py`、`scripts/ablation_report.py`、`results/ablation_*.json`。

## 参数采集

公开新增数据来自 Sea to Summit 官方商品站公开 JSON，与商品页规格表同源。采集器区分 Weight/Packed Weight、充绒量/总重、ISO Comfort/Lower，保留原始快照。

睡垫的 R 值单独成列：只采商品页规格区里明确写出的 `R Value`，没写就留空，不用厚度或克重倒推。124 行里 41 行睡垫有官方 R 值，覆盖 Ether Light XR（4.1）、Ultralight XR（3.6）、Ether Light XR Pro（7.4）、Camp Plus（5.3）、Comfort Deluxe（7.7）等型号。

羽绒服的蓬松度同样单独成列（`fill_power`），只采商品页 Features 区写明的 `1000FP / 900FP`。8 件 Rab 羽绒服的整件重量、充绒量、蓬松度三项都取自 `rab.equipment` 对应商品页，逐行带 `source_url`，例：Mythic G 277g / 充绒 127g / 1000FP，Electron Pro 477g / 179g / 800FP。

```powershell
.\.venv\Scripts\python.exe scripts\fetch_public_specs.py            # 联网采集
.\.venv\Scripts\python.exe scripts\fetch_public_specs.py --from-snapshot   # 用本地快照重放
.\.venv\Scripts\python.exe scripts\fetch_rab_specs.py               # Rab 外套（顺站内商品链接爬一层）
.\.venv\Scripts\python.exe -m src.index.build_index
```

问法示例（都走参数表模板 SQL，不经过 LLM）：

```powershell
.\.venv\Scripts\python.exe -m src.retrieval.spec_router "Ether Light XR Pro 的 R 值是多少"
.\.venv\Scripts\python.exe -m src.retrieval.spec_router "R值4以上的睡垫"
.\.venv\Scripts\python.exe -m src.retrieval.spec_router "1000 蓬以上的羽绒服"
.\.venv\Scripts\python.exe -m src.retrieval.spec_router "Rab Electron Pro 的蓬松度和充绒量是多少"
```

当前 124 行：睡袋 70、睡垫 43、羽绒服 8、自有装备 3（背包/冲锋衣/鞋各 1）。**数量达标不等于全品类覆盖**。

背包仍只有 1 行自有数据，没有硬凑：Sea to Summit 官网 Luggage & Packs 合集里已无 `product_type=Backpacks` 产品；Rab 官网是 Magento 站，没有 `/products.json`，分类页商品卡由 Algolia 前端渲染、sitemap 返回的是占位图，虽然单件商品页能打开并抓到重量，但枚举不到背包的商品链接（试了 exion/aeon/tensor/muon/latok 十余种 URL 形态全是 404）；换一个品牌试过，其变体重量出现 60L 标 8000g / 10000g 这种含包装的运输重量。三条都不满足"只用页面明确标称"，因此宁缺不填。

## 缓存实测

同一进程、模型预热后：冷查询 7121.6ms；精确命中 101.3ms；语义命中 2577.7ms（相似度 0.9982）。这是单组 A/B，不是统计稳定的平均加速比。复跑：`scripts/bench_cache.py`。

## 目录

```text
src/
  ingest/       解析、校验、frontmatter
  index/        切块、向量化、建索引、参数入库
  retrieval/    向量+BM25、RRF、重排、拒答、参数路由、查询改写
  generation/   prompt、DeepSeek、引用校验、编排、Trace
  eval/         跑批与指标
  api/          FastAPI、SSE、证据、Trace
  cache/        Redis 精确缓存、pgvector 语义缓存
static/         内置演示前端
scripts/        采集、启动、评测、消融、冒烟与缓存 A/B
data/raw/       本人实测语料（本目录内容不默认入库提交）
data/structured/参数表、公开快照
data/eval/     128 题
results/        本地真实跑批结果（不作为可随时重建的源码）
```

## 边界

- 24 篇是单次个人实测，不是统计结论，不外推到所有路线与季节。
- 公开商品参数是厂商标称，不等于本人实测；吊牌丢失的型号标为同型号公开标称。
- 未知总重、背包自重、批次保持 NULL，系统会明确说未记录。
- 录屏脚本已提供，演示视频见上方"演示"一节的 `demo.mp4` / `demo.gif`。
- 完整 Docker 镜像已构建成功（2.82GB，见"启动完整演示"一节），但镜像不内置模型权重，需挂载 `data/models` 或联网拉取。
