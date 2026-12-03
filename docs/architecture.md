# TrailRAG 架构

## 请求链路

```mermaid
flowchart TD
    U[浏览器 / CLI / API] --> C{精确缓存命中?}
    C -->|是| OUT[返回答案 + cache=exact]
    C -->|否| H{有多轮历史?}
    H -->|有| RW[LLM 改写独立问题\n失败回退原问]
    H -->|无| Q[原问题]
    RW --> DUAL[原问 + 改写问双路检索]
    DUAL --> S{参数表路由?}
    Q --> S
    S -->|型号/数值条件命中| SQL[白名单模板 SQL\nbrand/model/变体定位]
    SQL --> SA[数据行拼答案\n字段+标准+来源]
    S -->|未命中或需实测判断| R[向量 + BM25 + RRF]
    R --> RR[bge-reranker-v2-m3]
    RR --> G{向量/重排双闸门}
    G -->|不过| REFUSE[拒答 + 原因]
    G -->|通过| L[DeepSeek API 生成]
    L --> V[引用校验]
    V -->|失败率>0.2| REWRITE[带失败角标重写一次]
    V -->|失败率>0.5| DEG[降级为证据陈述]
    REWRITE --> DEG
    SA --> TRACE[Trace + 写缓存]
    REFUSE --> TRACE
    DEG --> TRACE
    TRACE --> SEM[bge-m3 语义缓存\nquery+filters+history]
    SEM --> OUT2[SSE / JSON / 前端证据区]
```

## 三条答案路径

1. **结构化事实**：重量、防水、温标、容量等。命中参数表后不经 LLM，避免把 1050g 充绒量说成总重。所问字段为空时明确报缺口。
2. **实测判断**：某路线某季节睡袋够不够、雨天鞋表现如何。必须检索个人实测文档并带引用。
3. **越界问题**：未记录路线、季节、索道、电影等。双阈值任一不过即拒答，不因语句通顺就回答。

## 数据与证据

- `parents`：生成上下文，保存 section_path 与 frontmatter。
- `chunks`：检索单元，1024 维向量，BM25 倒排另行落盘。
- `gear_specs`：116 行，含测试标准与证据类型。
- `traces`：问题、命中、答案、角标、拒答、降级、延迟。
- `semantic_cache`：问题向量、filters、答案 payload、创建时间。

## 运行模式

- **本机完整模式**：db/redis 容器 + 宿主机模型/API，当前完整验收模式。
- **轻量核心容器**：无 Torch，健康检查、页面与文档接口；不冒充完整问答。
- `Dockerfile.full` 保留完整镜像构建路径，但本次未构建成功。

## 防编造边界

- 公开标称与本人实测分字段、分语料标注。
- Weight ≠ Packed Weight，充绒量 ≠ 整件重量，内胆重量 ≠ 冲锋衣总重。
- 不同测试标准不直接比较。
- spec 使用行级 gold；普通文档题使用 doc_id gold，不能混算。
- 128 题为分批结果合并，不合并跨批 P95。
