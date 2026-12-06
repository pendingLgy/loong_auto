# 构建 Loong Local Windows 安装包。
# 前置条件：已安装 Inno Setup 6，且 loong-local.exe 已构建。

param(
    [switch]$SkipExe
)

$ErrorActionPreference = "Stop"

# local/installer -> 仓库根目录
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$InstallerDir = Join-Path $Root "local\installer"
$Iss = Join-Path $InstallerDir "loong-local.iss"
$Exe = Join-Path $Root "local\dist\loong-local.exe"
$Setup = Join-Path $Root "local\dist\loong-local-setup.exe"

if (-not $SkipExe) {
    Write-Host "Building loong-local.exe..."
    Push-Location $Root
    try {
        uv sync --package loong-local --frozen
        if ($LASTEXITCODE -ne 0) {
            throw "uv sync failed with exit code $LASTEXITCODE"
        }

        uv run --package loong-local --with pyinstaller pyinstaller `
            --clean `
            --noconfirm `
            --distpath (Join-Path $Root "local\dist") `
            --workpath (Join-Path $Root "local\build") `
            (Join-Path $Root "local\loong_local.spec")

        if ($LASTEXITCODE -ne 0) {
            throw "PyInstaller failed with exit code $LASTEXITCODE"
        }
    } finally {
        Pop-Location
    }
}

if (-not (Test-Path $Exe)) {
    throw "Build output not found: $Exe"
}

# 优先从 PATH 查找 ISCC，其次查找常见安装目录。
$IsccPath = $null
$IsccCommand = Get-Command iscc.exe -ErrorAction SilentlyContinue
if ($IsccCommand) {
    $IsccPath = $IsccCommand.Source
} else {
    # 从卸载注册表查找 Inno Setup 的安装位置，兼容非默认安装盘符。
    $innoEntry = Get-ItemProperty `
        "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*", `
        "HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*", `
        "HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*" `
        -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -like "Inno Setup*" } |
        Select-Object -First 1
    if ($innoEntry -and $innoEntry.InstallLocation) {
        $registryIscc = Join-Path $innoEntry.InstallLocation "ISCC.exe"
        if (Test-Path $registryIscc) {
            $IsccPath = $registryIscc
        }
    }

    $candidates = @(
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    )
    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) {
            $IsccPath = $candidate
            break
        }
    }
}

if (-not $IsccPath) {
    throw "Inno Setup ISCC.exe not found. Install Inno Setup 6 or newer and retry."
}

Write-Host "Using ISCC: $IsccPath"
Write-Host "Building installer..."

& $IsccPath $Iss

if ($LASTEXITCODE -ne 0) {
    throw "Inno Setup failed with exit code $LASTEXITCODE"
}

if (-not (Test-Path $Setup)) {
    throw "Installer output not found: $Setup"
}

Write-Host ""
Write-Host "Installer complete: $Setup"
