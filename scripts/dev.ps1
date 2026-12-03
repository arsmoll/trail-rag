param([int]$Port = 8001)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
if (-not (Test-Path ".venv\Scripts\python.exe")) { throw "未找到 .venv，请先创建虚拟环境并安装 requirements-lock.txt" }
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env"; throw "已创建 .env，请填写 LLM_API_KEY 后重跑" }
docker compose up -d db redis
$env:PYTHONPATH = "."
Write-Host "TrailRAG 本机完整模式：http://127.0.0.1:$Port （模型在宿主机，不走轻量 API 容器）"
& .\.venv\Scripts\python.exe -m uvicorn src.api.main:app --host 127.0.0.1 --port $Port
