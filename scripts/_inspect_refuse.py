import json

d = json.load(open("results/C4_scored.json", encoding="utf-8"))
rs = d["results"]
print("id   must type        topvec toprr n>=.08 refused")
for r in rs:
    hs = r["hit_scores"]
    tv = hs[0]["vec"] if hs else 0.0
    tr = max((h["rerank"] for h in hs), default=0.0)
    n8 = sum(1 for h in hs if h["rerank"] >= 0.08)
    if r["must_refuse"] or r["refused"]:
        print(f"{r['id']} {str(r['must_refuse']):5s} {r['type'][:10]:10s} {tv:.3f}  {tr:.3f} {n8:3d}    {r['refused']}")
