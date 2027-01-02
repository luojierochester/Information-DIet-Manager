[CmdletBinding()]
param(
    [switch]$CheckOnly,
    [switch]$NoLaunch,
    [switch]$CreateShortcut,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ForwardArgs
)

$ErrorActionPreference = 'Stop'
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
} catch {
    # Redirected or non-interactive hosts may reject console encoding changes.
}

$ProjectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $ProjectRoot

$env:PYTHONNOUSERSITE = '1'
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue

$CleanForwardArgs = @($ForwardArgs | Where-Object { -not [string]::IsNullOrEmpty($_) })
if (($CleanForwardArgs -contains '--help') -or ($CleanForwardArgs -contains '-h')) {
    Write-Host '用法: scripts\windows_bootstrap.ps1 [-CheckOnly] [-NoLaunch] [-CreateShortcut] [run_desktop 参数]'
    Write-Host '  -CheckOnly              仅执行环境准备与 --headless-check 自检，不启动桌面窗口'
    Write-Host '  -NoLaunch               完成依赖与前端构建及自检后不启动桌面窗口'
    Write-Host '  -CreateShortcut         创建 Windows 桌面快捷方式'
    Write-Host '  --headless-check        等价于 -CheckOnly（跳过 pythonw.exe GUI 启动）'
    Write-Host '  --demo                  使用独立演示沙盒数据库启动'
    Write-Host '  --port <N>              指定本机回环监听端口（1-65535）'
    Write-Host '  --no-open               仅启动托盘服务，不自动打开初始窗口'
    Write-Host '  --autostart {on,off,status}  配置或查看开机自启动状态并退出'
    Write-Host '  --help, -h              显示本帮助并退出'
    exit 0
}
if ($CleanForwardArgs -contains '--headless-check') {
    $CheckOnly = $true
}

$CheckArgs = @('--headless-check')
for ($i = 0; $i -lt $CleanForwardArgs.Count; $i++) {
    $arg = $CleanForwardArgs[$i]
    if ($arg -eq '--port' -and ($i + 1) -lt $CleanForwardArgs.Count) {
        $CheckArgs += '--port'
        $CheckArgs += $CleanForwardArgs[$i + 1]
        $i++
    } elseif ($arg -like '--port=*') {
        $CheckArgs += $arg
    }
}

Write-Host ''
Write-Host '============================================================' -ForegroundColor Cyan
Write-Host '  Information Diet Manager · 本地运行环境一键自举向导' -ForegroundColor Cyan
Write-Host '  Manage the information you take in every day like your diet.' -ForegroundColor DarkCyan
Write-Host '============================================================' -ForegroundColor Cyan

function Invoke-NativeCommand([scriptblock]$Action) {
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $global:LASTEXITCODE = 0
        & $Action
    } finally {
        $ErrorActionPreference = $prevEap
    }
}

function Format-ProcessArg([string]$Arg) {
    if ($Arg.Length -eq 0) { return '""' }
    if ($Arg -notmatch '[\s"]') { return $Arg }
    $escaped = [System.Text.RegularExpressions.Regex]::Replace($Arg, '(\\*)"', '$1$1\"')
    $escaped = [System.Text.RegularExpressions.Regex]::Replace($escaped, '(\\+)$', '$1$1')
    return '"' + $escaped + '"'
}

$DesktopArgLine = (@('-s', 'scripts\run_desktop.py') + $CleanForwardArgs | ForEach-Object { Format-ProcessArg $_ }) -join ' '

function Test-Python312Command([string[]]$Candidate) {
    $probe = "import platform, sys, sysconfig; ok = (platform.python_implementation().lower() == 'cpython' and sys.version_info[:2] == (3, 12) and sysconfig.get_platform() == 'win-amd64'); print('ok' if ok else 'no')"
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        if ($Candidate.Count -gt 1) {
            $out = & $Candidate[0] $Candidate[1] -s -c $probe 2>$null
        } else {
            $out = & $Candidate[0] -s -c $probe 2>$null
        }
        return ($LASTEXITCODE -eq 0 -and "$out".Trim() -eq 'ok')
    } catch {
        return $false
    } finally {
        $ErrorActionPreference = $prevEap
    }
}

function Find-Python312 {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        if (Test-Python312Command @('py', '-3.12')) {
            return @('py', '-3.12')
        }
    }
    foreach ($candidate in @('python', 'python3')) {
        if (Get-Command $candidate -ErrorAction SilentlyContinue) {
            if (Test-Python312Command @($candidate)) {
                return @($candidate)
            }
        }
    }
    if ($env:LOCALAPPDATA) {
        $localPrograms = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
        if ((Test-Path -LiteralPath $localPrograms) -and (Test-Python312Command @($localPrograms))) {
            return @($localPrograms)
        }
    }
    return $null
}

function Invoke-CreateDesktopShortcut([string]$PythonExe) {
    Invoke-NativeCommand { & $PythonExe -s -c "import sys; sys.path.insert(0, sys.argv[1]); from scripts.run_desktop import create_windows_desktop_shortcut; sys.exit(0 if create_windows_desktop_shortcut() else 1)" $ProjectRoot | Out-Null }
    if ($LASTEXITCODE -ne 0) {
        Write-Host '桌面快捷方式创建失败，请检查桌面目录权限。' -ForegroundColor Red
        exit $LASTEXITCODE
    }
}

# 1. Portable embedded runtime fast-path
$PortablePyW = Join-Path $ProjectRoot 'runtime\python\pythonw.exe'
$PortablePy = Join-Path $ProjectRoot 'runtime\python\python.exe'
if (Test-Path -LiteralPath $PortablePy) {
    Write-Host '[1/3] 检测到内置免安装 Python 3.12 运行时。' -ForegroundColor Green
    if ($CheckOnly -or $NoLaunch) {
        Invoke-NativeCommand { & $PortablePy -s 'scripts\run_desktop.py' @CheckArgs }
        if ($LASTEXITCODE -ne 0) {
            Write-Host '本机启动自检未通过，请检查端口或目录权限。' -ForegroundColor Red
            exit $LASTEXITCODE
        }
    }
    if ($CreateShortcut) {
        Invoke-CreateDesktopShortcut $PortablePy
    }
    if ($CheckOnly -or $NoLaunch) {
        Write-Host '便携运行时健康检查全部通过！' -ForegroundColor Green
        exit 0
    }
    if (Test-Path -LiteralPath $PortablePyW) {
        Start-Process -FilePath $PortablePyW -ArgumentList $DesktopArgLine -WorkingDirectory $ProjectRoot
    } else {
        Invoke-NativeCommand { & $PortablePy -s 'scripts\run_desktop.py' @CleanForwardArgs }
        exit $LASTEXITCODE
    }
    exit 0
}

# 2. Ensure CPython 3.12 .venv is available
$VenvDir = Join-Path $ProjectRoot '.venv'
$VenvPy = Join-Path $VenvDir 'Scripts\python.exe'
$VenvPyW = Join-Path $VenvDir 'Scripts\pythonw.exe'

if (Test-Path -LiteralPath $VenvPy) {
    if (-not (Test-Python312Command @($VenvPy))) {
        Write-Host '[错误] 现有的 .venv 不是 CPython 3.12 (Windows x64)，与 SHA-256 锁定清单不兼容。' -ForegroundColor Red
        Write-Host '请先删除 .venv 目录后重新运行本启动脚本。' -ForegroundColor Yellow
        exit 1
    }
} else {
    $PyCmd = Find-Python312
    if (-not $PyCmd) {
        Write-Host '[提示] 未在系统中检测到 Python 3.12（64 位）。' -ForegroundColor Yellow
        $IsInteractiveInput = $true
        try {
            $IsInteractiveInput = -not [Console]::IsInputRedirected
        } catch {
            $IsInteractiveInput = $false
        }
        if ((Get-Command winget -ErrorAction SilentlyContinue) -and -not $CheckOnly -and -not $NoLaunch -and $IsInteractiveInput) {
            $ans = Read-Host '是否通过 Windows 官方 winget 自动安装 Python 3.12？[Y/n]'
            if ([string]::IsNullOrWhiteSpace($ans) -or $ans -match '^[Yy]') {
                Invoke-NativeCommand { & winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements }
                $PyCmd = Find-Python312
            }
        }
        if (-not $PyCmd) {
            Write-Host '请先安装 Python 3.12 (Windows x64)：https://www.python.org/downloads/' -ForegroundColor Red
            exit 1
        }
    }
    Write-Host '[1/4] 正在创建本地隔离虚拟环境 (.venv)...' -ForegroundColor Cyan
    if ($PyCmd.Count -gt 1) {
        Invoke-NativeCommand { & $PyCmd[0] $PyCmd[1] -s -m venv $VenvDir }
    } else {
        Invoke-NativeCommand { & $PyCmd[0] -s -m venv $VenvDir }
    }
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $VenvPy)) {
        if (Test-Path -LiteralPath $VenvDir) {
            Remove-Item -LiteralPath $VenvDir -Recurse -Force -ErrorAction SilentlyContinue
        }
        throw '创建 .venv 失败（已清理不完整的虚拟环境）。'
    }
    Invoke-NativeCommand { & $VenvPy -s -m pip --version 2>$null | Out-Null }
    if ($LASTEXITCODE -ne 0) {
        if (Test-Path -LiteralPath $VenvDir) {
            Remove-Item -LiteralPath $VenvDir -Recurse -Force -ErrorAction SilentlyContinue
        }
        throw '新建的 .venv 缺少 pip（已清理不完整的虚拟环境）。'
    }
}

# Check if runtime dependencies (uvicorn + fastapi) are already installed
$DepsReady = $false
Invoke-NativeCommand { & $VenvPy -s -c "import fastapi, uvicorn, pydantic, python_multipart" 2>$null }
if ($LASTEXITCODE -eq 0) { $DepsReady = $true }

if (-not $DepsReady) {
    Write-Host '[2/4] 正在从 SHA-256 锁定清单安装最小运行时依赖...' -ForegroundColor Cyan
    Invoke-NativeCommand { & $VenvPy -s -m pip --isolated install --no-input --disable-pip-version-check --index-url https://pypi.org/simple --only-binary=:all: --require-hashes -r requirements/locks/installer.txt }
    if ($LASTEXITCODE -ne 0) { throw '安装 installer.txt 失败。' }
    Invoke-NativeCommand { & $VenvPy -s -m pip --isolated install --no-input --disable-pip-version-check --index-url https://pypi.org/simple --only-binary=:all: --require-hashes -r requirements/locks/runtime-windows-py312.txt }
    if ($LASTEXITCODE -ne 0) { throw '安装 runtime-windows-py312.txt 失败。' }
} else {
    Write-Host '[2/4] 本地 Python 运行时依赖已就绪。' -ForegroundColor Green
}

# 3. Ensure compiled frontend static bundle exists
$CustomDist = if ($env:IDM_FRONTEND_DIST) { $env:IDM_FRONTEND_DIST.Trim() } else { '' }
$DistDir = if ($CustomDist) { $CustomDist } else { Join-Path $ProjectRoot 'frontend\dist' }
$DistIndex = Join-Path $DistDir 'index.html'
if (-not (Test-Path -LiteralPath $DistIndex)) {
    if ($CustomDist) {
        Write-Host "[错误] IDM_FRONTEND_DIST 指向 '$DistDir'，但未找到 index.html。" -ForegroundColor Red
        exit 1
    }
    Write-Host '[3/4] 首次运行：正在编译前端液态玻璃工作台静态产物...' -ForegroundColor Cyan
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        Write-Host '缺少 frontend/dist 且未检测到 Node.js/npm，请安装 Node.js LTS 或使用免安装便携包。' -ForegroundColor Red
        exit 1
    }
    if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot 'frontend\node_modules'))) {
        Invoke-NativeCommand { & npm --prefix (Join-Path $ProjectRoot 'frontend') ci }
        if ($LASTEXITCODE -ne 0) { throw '前端依赖安装失败。' }
    }
    Invoke-NativeCommand { & npm --prefix (Join-Path $ProjectRoot 'frontend') run build }
    if ($LASTEXITCODE -ne 0) { throw '前端静态构建失败。' }
} else {
    Write-Host '[3/4] 前端工作台静态产物已就绪。' -ForegroundColor Green
}

# 4. Run headless self-check to guarantee healthy loopback startup
Write-Host '[4/4] 正在执行本机回环与免密握手自检...' -ForegroundColor Cyan
Invoke-NativeCommand { & $VenvPy -s 'scripts\run_desktop.py' @CheckArgs }
if ($LASTEXITCODE -ne 0) {
    Write-Host '本机启动自检未通过，请检查端口或目录权限。' -ForegroundColor Red
    exit $LASTEXITCODE
}

if ($CreateShortcut) {
    Invoke-CreateDesktopShortcut $VenvPy
}

if ($CheckOnly -or $NoLaunch) {
    Write-Host '自举与健康检查全部通过！' -ForegroundColor Green
    exit 0
}

Write-Host '正在启动系统托盘与信息饮食工作台...' -ForegroundColor Green
if (Test-Path -LiteralPath $VenvPyW) {
    Start-Process -FilePath $VenvPyW -ArgumentList $DesktopArgLine -WorkingDirectory $ProjectRoot
} else {
    Invoke-NativeCommand { & $VenvPy -s 'scripts\run_desktop.py' @CleanForwardArgs }
    exit $LASTEXITCODE
}
exit 0
