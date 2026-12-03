"""API 契约：同步与 SSE 共用同一回答结构，前端不依赖真实模型即可回归。"""
from fastapi.testclient import TestClient

from src.api import main
from src.models import Answer

client = TestClient(main.app)


def fake_answer(req):
    return Answer(answer="参数为 330g[1]", evidence=[{"source": "gear_specs"}],
                  confidence="high", uncertainty=""), 12


def test_sync_chat_contract(monkeypatch):
    monkeypatch.setattr(main.cfg, "cache_enabled", False)
    monkeypatch.setattr(main, "_answer", fake_answer)
    r = client.post("/api/chat", json={"query": "鞋多重", "history": [], "filters": {}})
    assert r.status_code == 200
    data = r.json()
    assert data["answer"] == "参数为 330g[1]"
    assert isinstance(data["latency_ms"], int) and data["latency_ms"] >= 0
    assert data["refused"] is False


def test_sse_four_event_sequence(monkeypatch):
    monkeypatch.setattr(main.cfg, "cache_enabled", False)
    monkeypatch.setattr(main, "_answer", fake_answer)
    with client.stream("POST", "/api/chat/stream", json={"query": "鞋多重"}) as r:
        body = "".join(r.iter_text())
    positions = [body.index(f"event: {name}") for name in ("retrieval", "evidence", "token", "done")]
    assert positions == sorted(positions)
    assert '"text": "参数为 330g[1]"' in body


def test_query_required():
    assert client.post("/api/chat", json={"query": ""}).status_code == 422


def test_index_is_real_frontend():
    r = client.get("/")
    assert r.status_code == 200
    assert "TrailRAG" in r.text
    assert "/api/chat/stream" in r.text
    assert "证据区" in r.text
