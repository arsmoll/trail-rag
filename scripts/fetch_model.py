"""从魔搭（ModelScope）拉取句向量模型到本地目录。

为什么不用 huggingface_hub：本机走 hf-mirror 实测 0.5 MB/s，2.2GB 要 70 分钟；
魔搭实测 16 MB/s。模型只影响"能不能跑"，代码里统一走本地路径，换源不影响复现。

用法：
    python scripts/fetch_model.py BAAI/bge-m3 data/models/bge-m3
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import requests

API = "https://modelscope.cn/api/v1/models/{repo}/repo/files?Revision=master&Root="
RAW = "https://modelscope.cn/models/{repo}/resolve/master/{path}"
SKIP_PREFIX = ("onnx/", "imgs/")
SKIP_FILES = {"README.md", ".gitattributes", "long.jpg", "configuration.json"}


def list_repo(repo: str) -> list[tuple[str, int]]:
    """列出仓库全部文件；Size=0 的条目是目录，需要递归展开。"""
    r = requests.get(API.format(repo=repo), timeout=30)
    r.raise_for_status()
    out: list[tuple[str, int]] = []
    for f in r.json()["Data"]["Files"]:
        path, size = f["Path"], f["Size"]
        if size == 0:  # 目录
            if path in ("onnx", "imgs"):
                continue
            out += [(p, s) for p, s in list_dir(repo, path) if not p.startswith(SKIP_PREFIX)]
            continue
        if path.startswith(SKIP_PREFIX) or path in SKIP_FILES:
            continue
        out.append((path, size))
    return out


def list_dir(repo: str, root: str) -> list[tuple[str, int]]:
    r = requests.get(API.format(repo=repo) + root, timeout=30)
    r.raise_for_status()
    return [(f["Path"], f["Size"]) for f in r.json()["Data"]["Files"]]


def download(repo: str, target: str) -> None:
    dest = Path(target)
    dest.mkdir(parents=True, exist_ok=True)
    files = list_repo(repo)

    total = sum(s for _, s in files)
    print(f"共 {len(files)} 个文件，{total / 1024**3:.2f} GB")
    done = 0
    for path, size in files:
        out = dest / path
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.exists() and out.stat().st_size == size:
            print(f"  跳过 {path}（已存在）")
            done += size
            continue
        url = RAW.format(repo=repo, path=path)
        t0, written = time.time(), 0
        with requests.get(url, stream=True, timeout=60) as r, out.open("wb") as f:
            r.raise_for_status()
            for chunk in r.iter_content(1024 * 256):
                f.write(chunk)
                written += len(chunk)
                if written // (20 * 1024 * 1024) != (written - len(chunk)) // (20 * 1024 * 1024):
                    pct = (done + written) / total * 100
                    print(f"  {path} {written / 1024**2:.0f}MB "
                          f"({pct:.1f}%) {written / 1024**2 / max(time.time() - t0, .1):.1f}MB/s")
        if out.stat().st_size != size:
            raise IOError(f"{path} 大小不符：{out.stat().st_size} != {size}")
        done += size
    print("完成 ->", dest)


if __name__ == "__main__":
    repo = sys.argv[1] if len(sys.argv) > 1 else "BAAI/bge-m3"
    target = sys.argv[2] if len(sys.argv) > 2 else "data/models/bge-m3"
    download(repo, target)
