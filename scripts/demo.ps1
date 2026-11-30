[CmdletBinding()]
param(
    [int]$Port = 8000,
    [switch]$SkipFrontend,
    [switch]$NoBrowser,
    [switch]$Stop
)

$ErrorActionPreference = 'Stop'

$scriptsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $scriptsDir
$backendDir = Join-Path $root 'backend'
$frontendDir = Join-Path $root 'frontend'
$backendScript = Join-Path $scriptsDir 'run-backend.ps1'
$baseUrl = "http://127.0.0.1:$Port"
$healthUrl = "$baseUrl/api/v1/health"
$docsUrl = "$baseUrl/docs"
$logFile = Join-Path $backendDir '.tmp\backend.log'
$fallbackLog = Join-Path $backendDir '.tmp\demo-backend.log'

function Get-ListeningPid {
    param([int]$LocalPort)
    $conn = Get-NetTCPConnection -LocalPort $LocalPort -State Listen -ErrorAction SilentlyContinue
    if ($conn) { return ($conn | Select-Object -First 1).OwningProcess }
    return $null
}

function Test-BackendHealth {
    try {
        $resp = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 3
        return ($resp.status -eq 'ok')
    } catch {
        return $false
    }
}

function Wait-Backend {
    param([int]$Attempts = 30)
    for ($i = 0; $i -lt $Attempts; $i++) {
        if (Test-BackendHealth) { return $true }
        Start-Sleep -Seconds 2
    }
    return $false
}

function Write-Step {
    param([string]$Text)
    Write-Host "[OK] $Text" -ForegroundColor Green
}

function Write-Warn {
    param([string]$Text)
    Write-Host "[!] $Text" -ForegroundColor Yellow
}

function Show-LogTail {
    foreach ($file in @($fallbackLog, $logFile)) {
        if (Test-Path $file) {
            Write-Host ""
            Write-Host "---- $(Split-Path $file -Leaf) 末尾 ----" -ForegroundColor DarkGray
            Get-Content $file -Tail 15 -ErrorAction SilentlyContinue | ForEach-Object { Write-Host "  $_" -ForegroundColor DarkGray }
        }
    }
}

Write-Host ""
Write-Host "==============================================" -ForegroundColor Cyan
Write-Host "  AI 闯关学习系统 - 面试演示启动器" -ForegroundColor Cyan
Write-Host "==============================================" -ForegroundColor Cyan

if ($Stop) {
    $killed = @()
    for ($round = 0; $round -lt 3; $round++) {
        $targets = @()
        $conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
        if ($conns) { $targets += $conns.OwningProcess }
        $pythonProcs = Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -match 'uvicorn app\.main:app' }
        if ($pythonProcs) { $targets += $pythonProcs.ProcessId }
        $shellProcs = Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -match 'run-backend\.ps1' }
        if ($shellProcs) { $targets += $shellProcs.ProcessId }

        $targets = @($targets | Sort-Object -Unique)
        if ($targets.Count -eq 0) { break }

        foreach ($targetPid in $targets) {
            & taskkill.exe /F /T /PID $targetPid 2>$null | Out-Null
            $killed += $targetPid
        }
        Start-Sleep -Seconds 2
    }

    $killed = @($killed | Sort-Object -Unique)
    if ($killed.Count -gt 0) {
        Write-Step "已停止 $($killed.Count) 个进程（PID: $($killed -join ', ')）"
    } else {
        Write-Warn "没有找到运行中的后端进程"
    }

    if (Get-ListeningPid -LocalPort $Port) {
        $owner = Get-ListeningPid -LocalPort $Port
        Write-Warn "$Port 仍被 PID $owner 占用，手动结束：taskkill /F /T /PID $owner"
    } else {
        Write-Step "$Port 已释放"
    }
    exit 0
}

if (-not (Test-Path (Join-Path $backendDir '.env'))) {
    Write-Warn "backend\.env 不存在，数据库与模型 Key 会走默认值，演示可能失败"
}

$mysqlPid = Get-ListeningPid -LocalPort 3306
if (-not $mysqlPid) {
    Write-Warn "3306 没有监听，尝试启动本机 MySQL 服务"
    try {
        Start-Service -Name 'MySQL' -ErrorAction Stop
        Start-Sleep -Seconds 3
        $mysqlPid = Get-ListeningPid -LocalPort 3306
    } catch {
        Write-Warn "MySQL 启动失败：$($_.Exception.Message)"
    }
}
if ($mysqlPid) { Write-Step "MySQL 已就绪（PID $mysqlPid）" } else { Write-Warn "MySQL 未就绪，接口会报数据库错误" }

$existing = Get-ListeningPid -LocalPort $Port
if ($existing -and (Test-BackendHealth)) {
    Write-Step "后端已在运行（PID $existing），直接复用"
} else {
    if ($existing) {
        Write-Warn "$Port 被其他程序占用（PID $existing），换个端口：.\demo.ps1 -Port 8010"
        exit 1
    }

    Write-Host "正在新窗口启动后端 ..." -ForegroundColor DarkGray
    $backendArgs = @('-NoExit', '-ExecutionPolicy', 'Bypass', '-File', "`"$backendScript`"", '-Port', "$Port")
    $proc = Start-Process -FilePath 'powershell.exe' -ArgumentList $backendArgs -PassThru
    $ready = Wait-Backend

    if (-not $ready) {
        Write-Warn "新窗口方式未起来（可能被安全软件或会话限制拦截），改用后台方式重试"
        if ($proc -and -not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
        Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$backendScript`"", '-Port', "$Port") -NoNewWindow -RedirectStandardOutput $fallbackLog -RedirectStandardError $fallbackLog -ErrorAction SilentlyContinue | Out-Null
        $ready = Wait-Backend
    }

    if ($ready) {
        Write-Step "后端健康检查通过：$healthUrl"
    } else {
        Write-Warn "等了两轮仍未通过健康检查"
        Show-LogTail
        exit 1
    }
}

if (-not $SkipFrontend) {
    if (Test-Path $frontendDir) {
        Write-Host "正在新窗口启动前端编译 ..." -ForegroundColor DarkGray
        $frontendArgs = @('-NoExit', '-ExecutionPolicy', 'Bypass', '-Command', "Set-Location '$frontendDir'; npm run dev:weapp")
        Start-Process -FilePath 'powershell.exe' -ArgumentList $frontendArgs | Out-Null
    } else {
        Write-Warn "找不到 frontend 目录，跳过前端"
    }
}

if (-not $NoBrowser) {
    Start-Process $docsUrl | Out-Null
    Write-Step "已打开接口文档：$docsUrl"
}

Write-Host ""
Write-Host "---------------- 演示入口 ----------------" -ForegroundColor Cyan
Write-Host "  接口文档    $docsUrl"
Write-Host "  健康检查    $healthUrl"
Write-Host "  运行日志    $logFile"
Write-Host "  数据库      mysql -h 127.0.0.1 -u root -p ai_learn"
if (-not $SkipFrontend) {
    Write-Host "  小程序      微信开发者工具打开 frontend\dist（详情 - 本地设置 - 不校验合法域名）"
}
Write-Host ""
Write-Host "---------------- 5 分钟脚本 ----------------" -ForegroundColor Cyan
Write-Host "  1. /docs 里调 POST /quiz/generate（主题：JWT 结构），展示几秒出 3 题"
Write-Host "  2. 前端输入另一个主题，说明走异步任务 + 轮询"
Write-Host "  3. 答题故意答错一题，展示即时判分与解析"
Write-Host "  4. 报告页看掌握度/薄弱点/建议，说明同时落库并加经验值"
Write-Host "  5. 我的页看历史与经验值，打开数据库展示刚写入的 reports 行"
Write-Host ""
Write-Host "  收尾主动说：重复提交会丢经验值、任务接口不校验归属（见 docs/后端注释报告.md）"
Write-Host ""
Write-Host "停止后端：.\demo.ps1 -Stop" -ForegroundColor DarkGray
Write-Host ""
