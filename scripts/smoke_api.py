"""对运行中的 API 做真实冒烟：health → 首页 → SSE → Trace。默认本机 8001。"""
import argparse
import json
import urllib.request

parser = argparse.ArgumentParser()
parser.add_argument("--base", default="http://127.0.0.1:8001")
args = parser.parse_args()
base = args.base.rstrip("/")


def get(path):
    with urllib.request.urlopen(base + path, timeout=30) as r:
        return r.status, r.read().decode("utf-8")


status, health_raw = get("/api/health")
health = json.loads(health_raw)
assert status == 200 and health["db"]["ok"] and health["redis"]["ok"]
print("health: ok", health["db"])
status, html = get("/")
assert status == 200 and "证据区" in html
print("frontend: ok")
req = urllib.request.Request(base + "/api/chat/stream", method="POST",
                            data=json.dumps({"query": "安踏欧文一多重", "history": [], "filters": {}}).encode(),
                            headers={"Content-Type": "application/json"})
with urllib.request.urlopen(req, timeout=240) as r:
    sse = r.read().decode("utf-8")
for event in ("retrieval", "evidence", "token", "done"):
    assert f"event: {event}" in sse, event
assert "330g" in sse
print("sse: ok, 330g with source")
status, traces_raw = get("/api/traces?limit=1")
trace = json.loads(traces_raw)[0]
status, replay_raw = get(f"/api/traces/{trace['id']}/replay")
assert json.loads(replay_raw)["mode"] == "recorded_replay"
print("trace replay: ok", trace["id"])
