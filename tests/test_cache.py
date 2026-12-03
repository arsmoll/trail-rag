"""缓存隔离与命中标识，不访问真实 Redis/PG。"""
import json

from src.cache.semantic import SemanticCache, canonical, exact_key


class FakeRedis:
    def __init__(self): self.data = {}
    def get(self, key): return self.data.get(key)
    def set(self, key, value, ex=None): self.data[key] = value


class FakeEmbedder:
    def encode_query(self, text): return [0.1] * 1024


def cache(monkeypatch):
    monkeypatch.setattr("src.cache.semantic.redis.Redis.from_url", lambda *a, **k: FakeRedis())
    return SemanticCache()


def test_key_includes_filters_and_history():
    a = canonical("这个呢", {}, [{"role": "user", "content": "格聂"}])
    b = canonical("这个呢", {}, [{"role": "user", "content": "武功山"}])
    c = canonical("这个呢", {"route": "格聂牧场"}, [{"role": "user", "content": "格聂"}])
    assert len({a, b, c}) == 3
    assert exact_key(a) != exact_key(b)


def test_exact_roundtrip_marks_hit(monkeypatch):
    c = cache(monkeypatch)
    text = canonical("鞋多重", {}, [])
    c.put(text, {}, {"answer": "330g"}, FakeEmbedder())
    hit = c.get_exact(text)
    assert hit["answer"] == "330g"
    assert hit["cache"] == {"hit": True, "kind": "exact", "similarity": 1.0}


def test_semantic_hit_returns_similarity(monkeypatch):
    c = cache(monkeypatch)
    class Cur:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def execute(self, sql, params):
            assert "%s::vector" in sql
            assert params[-2] == c.cfg.cache_sim  # 阈值绑定参数，不拼 SQL
        def fetchone(self): return (json.dumps({"answer": "cached"}), 0.9876)
    class Conn:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def cursor(self): return Cur()
    monkeypatch.setattr("src.cache.semantic.psycopg.connect", lambda dsn: Conn())
    hit = c.get_semantic("query", {}, FakeEmbedder())
    assert hit["cache"]["kind"] == "semantic"
    assert hit["cache"]["similarity"] == 0.9876


def test_redis_failure_degrades_to_miss(monkeypatch):
    c = cache(monkeypatch)
    class BadRedis:
        def get(self, key): raise ConnectionError("down")
    c.redis = BadRedis()
    assert c.get_exact("x") is None
