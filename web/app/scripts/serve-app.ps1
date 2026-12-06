# 启动 @loong/web 静态服务（Windows）。
# 运行前需先执行：npm run build:serve

param(
    [string]$ApiTarget = "http://127.0.0.1:9528",
    [int]$Port = 4173,
    [string]$Dist = "F:\workspace\code\python\loong_auto\web\app\dist",
    [string]$Server = "F:\workspace\code\python\loong_auto\web\app\server.mjs"
)

$ErrorActionPreference = "Stop"

function Resolve-AppPath {
    param([string]$Value, [string]$Default)
    if (-not $Value) { return $Default }
    if ([IO.Path]::IsPathRooted($Value)) { return $Value }
    return Join-Path (Split-Path -Parent $PSScriptRoot) $Value
}

$Dist = Resolve-AppPath $Dist (Join-Path (Split-Path -Parent $PSScriptRoot) "dist")
$Server = Resolve-AppPath $Server (Join-Path (Split-Path -Parent $PSScriptRoot) "server.mjs")

if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    throw "Node.js is required but was not found in PATH."
}
if (-not (Test-Path $Server)) {
    throw "Static server not found: $Server"
}
if (-not (Test-Path (Join-Path $Dist "index.html"))) {
    throw "Web build not found: $Dist\index.html. Run 'npm run build:serve' first."
}

$env:API_TARGET = $ApiTarget
$env:PORT = [string]$Port

Write-Host ""
Write-Host "Starting Loong Web static server"
Write-Host "  URL:        http://127.0.0.1:$Port"
Write-Host "  API_TARGET: $env:API_TARGET"
Write-Host "  PORT:       $env:PORT"
Write-Host ""

Set-Location (Split-Path -Parent $PSScriptRoot)
node $Server
