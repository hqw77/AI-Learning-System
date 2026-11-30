[CmdletBinding()]
param(
    [int]$Port = 8000
)

$ErrorActionPreference = 'Stop'

$scriptsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $scriptsDir
$backendDir = Join-Path $root 'backend'
$tmpDir = Join-Path $backendDir '.tmp'
$python = Join-Path $backendDir 'venv\Scripts\python.exe'
$logFile = Join-Path $tmpDir 'backend.log'

if (-not (Test-Path $python)) {
    Write-Host "[错误] 找不到虚拟环境：$python" -ForegroundColor Red
    Write-Host "请先在 backend 目录执行：python -m venv venv，然后 pip install -r requirements.txt"
    Read-Host "按回车关闭窗口"
    exit 1
}

if (-not (Test-Path $tmpDir)) {
    New-Item -ItemType Directory -Force -Path $tmpDir | Out-Null
}

$env:TMP = $tmpDir
$env:TEMP = $tmpDir
$env:PYTHONUNBUFFERED = '1'

try { Start-Transcript -Path $logFile -Append | Out-Null } catch { }

Write-Host "后端启动中：http://127.0.0.1:$Port" -ForegroundColor Cyan
Write-Host "临时目录：$tmpDir" -ForegroundColor DarkGray
Write-Host "运行日志：$logFile" -ForegroundColor DarkGray
Write-Host "停止方式：关闭本窗口，或执行 .\demo.ps1 -Stop" -ForegroundColor DarkGray
Write-Host ""

Set-Location $backendDir
& $python -m uvicorn app.main:app --host 127.0.0.1 --port $Port --reload

try { Stop-Transcript | Out-Null } catch { }

Write-Host ""
Write-Host "后端已退出" -ForegroundColor Yellow
Read-Host "按回车关闭窗口"
