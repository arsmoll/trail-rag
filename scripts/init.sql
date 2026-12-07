CREATE EXTENSION IF NOT EXISTS vector;

-- 父块：喂给模型的完整上下文
CREATE TABLE IF NOT EXISTS parents (
  id           BIGSERIAL PRIMARY KEY,
  doc_id       TEXT NOT NULL,
  section_path TEXT NOT NULL,
  content      TEXT NOT NULL,
  token_count  INT  NOT NULL,
  meta         JSONB NOT NULL DEFAULT '{}'
);

-- 子块：检索单元
CREATE TABLE IF NOT EXISTS chunks (
  id          BIGSERIAL PRIMARY KEY,
  parent_id   BIGINT NOT NULL REFERENCES parents(id) ON DELETE CASCADE,
  doc_id      TEXT NOT NULL,
  content     TEXT NOT NULL,
  token_count INT NOT NULL,
  embedding   VECTOR(1024),
  meta        JSONB NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS chunks_embedding_idx ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS chunks_meta_idx      ON chunks USING gin (meta jsonb_path_ops);
CREATE INDEX IF NOT EXISTS chunks_doc_idx       ON chunks (doc_id);

-- 结构化装备参数
CREATE TABLE IF NOT EXISTS gear_specs (
  id               BIGSERIAL PRIMARY KEY,
  category         TEXT NOT NULL,
  brand            TEXT NOT NULL,
  model            TEXT NOT NULL,
  weight_g         INT,
  fill_weight_g    INT,  -- 填充物重量（如羽绒充绒量），与整件重量分开，禁止混填
  waterproof_mm    INT,
  breathability_g  INT,
  comfort_temp_c   NUMERIC(4,1),
  limit_temp_c     NUMERIC(4,1),
  capacity_l       NUMERIC(4,1),
  -- 睡垫隔热值：厂商页明确标 R Value 才填，没标保持 NULL，不按克重或厚度推算
  r_value          NUMERIC(3,1),
  -- 羽绒服蓬松度：厂商页明确标 800FP/1000FP 才填，没标保持 NULL，不按充绒量估
  fill_power       INT,
  source_url       TEXT NOT NULL,
  updated_at       DATE NOT NULL,
  -- 测试标准与证据类型：同一件硬壳日标 JIS 与国标 GB 的防水/透湿可差一倍，
  -- 没有这两列，"防水 15000 以上"这类查询会给出看似精确、实际错误的答案。
  test_standard    TEXT,
  evidence_type    TEXT
);
CREATE INDEX IF NOT EXISTS gear_specs_cat_idx ON gear_specs (category);
-- 唯一约束用表达式索引：test_standard 允许 NULL（未标），而普通 UNIQUE 遇 NULL 不去重。
CREATE UNIQUE INDEX IF NOT EXISTS gear_specs_uniq
  ON gear_specs (brand, model, category, COALESCE(test_standard, ''));

-- 语义缓存：filters 参与隔离；query_text 含最近历史，避免多轮指代串答案。
CREATE TABLE IF NOT EXISTS semantic_cache (
  id          BIGSERIAL PRIMARY KEY,
  query_text  TEXT NOT NULL,
  filters     JSONB NOT NULL DEFAULT '{}',
  embedding   VECTOR(1024) NOT NULL,
  payload     JSONB NOT NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS semantic_cache_embedding_idx
  ON semantic_cache USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS semantic_cache_filters_idx ON semantic_cache USING gin (filters jsonb_path_ops);

-- 评测集（文件是主源，表用于快速统计与回放）
CREATE TABLE IF NOT EXISTS eval_cases (
  id          TEXT PRIMARY KEY,
  question    TEXT NOT NULL,
  type        TEXT NOT NULL,
  gold_docs   TEXT[] NOT NULL,
  gold_answer TEXT,
  must_refuse BOOLEAN NOT NULL DEFAULT FALSE,
  difficulty  TEXT DEFAULT 'medium',
  note        TEXT,
  version     TEXT DEFAULT 'v0.1'
);

-- 全链路追踪
CREATE TABLE IF NOT EXISTS traces (
  id            BIGSERIAL PRIMARY KEY,
  ts            TIMESTAMPTZ DEFAULT now(),
  session_id    TEXT,
  query         TEXT,
  rewritten     JSONB,
  intent        TEXT,
  hits          JSONB,
  answer        TEXT,
  citations     JSONB,
  refused       BOOLEAN,
  refuse_reason TEXT,
  degraded      BOOLEAN,
  latency_ms    JSONB,
  tokens        JSONB,
  error         TEXT
);
CREATE INDEX IF NOT EXISTS traces_ts_idx ON traces (ts DESC);

CREATE TABLE IF NOT EXISTS feedback (
  id       BIGSERIAL PRIMARY KEY,
  trace_id BIGINT REFERENCES traces(id),
  label    TEXT,
  note     TEXT,
  ts       TIMESTAMPTZ DEFAULT now()
);
