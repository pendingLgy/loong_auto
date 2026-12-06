# 本地网关 Windows 单文件构建脚本。
# 不要在 Windows 上交叉编译 Linux/macOS 产物；目标平台需分别构建。

# 任一命令失败时立即终止脚本。
$ErrorActionPreference = "Stop"

# 当前脚本位于 local/scripts，向上两级得到仓库根目录。
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $Root

# 检查 uv 是否可用；缺失时直接给出明确错误。
$Python = Get-Command uv -ErrorAction Stop
Write-Host "Using uv: $($Python.Source)"
Write-Host "Working directory: $Root"

# 按锁定文件同步 loong-local 依赖，避免构建时重新解析版本。
uv sync --package loong-local --frozen

if ($LASTEXITCODE -ne 0) {
  throw "uv sync failed with exit code $LASTEXITCODE"
}

# 构建输出目录：
#   dist  : 最终可执行文件
#   build : PyInstaller 中间文件
$Dist = Join-Path $Root "local\dist"
$Work = Join-Path $Root "local\build"
$Exe = Join-Path $Dist "loong-local.exe"

# 清理旧产物，避免误用上一次构建。
Remove-Item $Exe -Force -ErrorAction SilentlyContinue

# 使用临时 PyInstaller 环境构建，不写入项目依赖锁文件。
# --clean    清除 PyInstaller 缓存
# --noconfirm 覆盖已有输出
uv run --package loong-local --with pyinstaller pyinstaller `
  --clean `
  --noconfirm `
  --distpath $Dist `
  --workpath $Work `
  (Join-Path $Root "local\loong_local.spec")

if ($LASTEXITCODE -ne 0) {
  throw "PyInstaller failed with exit code $LASTEXITCODE"
}

# 确认产物存在，避免脚本在构建失败时仍返回成功。
if (-not (Test-Path $Exe)) {
  throw "Build output not found: $Exe"
}

# 输出构建结果与运行方式。
Write-Host ""
Write-Host "Build complete: $Exe"
Write-Host ""
Write-Host "Bundled config: local/config.example.yaml"
Write-Host "User config: `$env:USERPROFILE\loong_local\config.yaml"
Write-Host "Runtime data: `$env:USERPROFILE\loong_local"
Write-Host "Run:"
Write-Host "  & `"$Exe`" --run-mode exe --host 127.0.0.1 --port 9528"
Write-Host "Override config:"
Write-Host "  `$env:LOONG_LOCAL_CONFIG_PATH = `"C:\path\to\config.yaml`""
Write-Host "  & `"$Exe`" --run-mode exe --host 127.0.0.1 --port 9528"
