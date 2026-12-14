param(
    [string]$Workspace,
    [string]$LegacyStateDirectory,
    [string]$Vault,
    [switch]$CreateVault,
    [string]$AssistantRoot,
    [string]$PythonExecutable,
    [switch]$SkipBrowserInstall,
    [switch]$NoRegister,
    [switch]$NonInteractive,
    [switch]$SkipDependencies
)
$ErrorActionPreference = 'Stop'
$skillRoot = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'paths.ps1')
. (Join-Path $PSScriptRoot 'migration.ps1')
$plan = Get-CyMigrationPlan (Get-CyStateRoot) (Split-Path -Parent $skillRoot) $Workspace $LegacyStateDirectory
if ($plan.choice_required) {
    @{status='needs_workspace_choice';candidates=$plan.candidates} | ConvertTo-Json -Depth 6
    exit 2
}
$Workspace = $plan.workspace
if (-not $Workspace) {
    $prompt = Get-CyWorkspacePrompt
    if ($NonInteractive -or -not $prompt.choices.Count) {
        $prompt | ConvertTo-Json -Depth 4
        exit 2
    }
    $Workspace = Read-CyWorkspaceChoice $prompt
}
if (-not $plan.selected) { Assert-CyNewWorkspace $Workspace }
$workspacePath = [IO.Path]::GetFullPath($Workspace)

function Refresh-ProcessPath {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
        [Environment]::GetEnvironmentVariable('Path', 'User') + ';' +
        (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links') + ';' + $env:Path
}
function Install-UserPackage([string]$PackageId) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "缺少 WinGet。请先从 Microsoft Store 安装 App Installer，或手动安装 $PackageId 后重试。"
    }
    & winget install --id $PackageId --exact --source winget --scope user --accept-package-agreements --accept-source-agreements --silent
    if ($LASTEXITCODE -notin @(0, 3010)) { throw "$PackageId 安装未成功，退出码：$LASTEXITCODE" }
    Refresh-ProcessPath
}

if (-not $PythonExecutable) {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        try {
            $candidate = & py -3.12 -c 'import sys; print(sys.executable)' 2>$null
            if ($LASTEXITCODE -eq 0) { $PythonExecutable = $candidate | Select-Object -Last 1 }
        } catch {
            $PythonExecutable = $null
        }
    }
    if (-not $PythonExecutable) {
        $candidate = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
        if (Test-Path -LiteralPath $candidate) { $PythonExecutable = $candidate }
    }
    if (-not $PythonExecutable) {
        Install-UserPackage 'Python.Python.3.12'
        $candidate = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
        if (Test-Path -LiteralPath $candidate) { $PythonExecutable = $candidate }
    }
}
if (-not $PythonExecutable -or -not (Test-Path -LiteralPath $PythonExecutable)) {
    throw '未找到 Python 3.12。安装完整 Python（含 pip、venv）后，使用 -PythonExecutable 指定路径。'
}
& $PythonExecutable -c 'import sys, venv; assert sys.version_info >= (3,12)'
if ($LASTEXITCODE -ne 0) { throw '需要含 pip、venv 的完整 Python 3.12 或更高版本。' }

$brainPath = Join-Path $PSScriptRoot 'brain.py'
$configPath = Join-Path $workspacePath 'config.json'
$configuredVault = $null
if (Test-Path -LiteralPath $configPath) {
    $configuredVault = (Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json).vault_root
}
if (-not $Vault -and -not $configuredVault) {
    if ($CreateVault) {
        $baseVault = Join-Path (Split-Path -Parent $workspacePath) 'cy-charmyee-知识库'
        $Vault = $baseVault
        $suffix = 2
        $knownLibrary = $false
        while (Test-Path -LiteralPath $Vault) {
            $knownLibrary = (Test-Path -LiteralPath (Join-Path $Vault 'AGENTS.md')) -and
                (Test-Path -LiteralPath (Join-Path $Vault 'SCHEMA.md')) -and
                (Test-Path -LiteralPath (Join-Path $Vault 'SOURCE_OF_TRUTH.md')) -and
                (Test-Path -LiteralPath (Join-Path $Vault 'index.md'))
            if ($knownLibrary -or -not (Get-ChildItem -LiteralPath $Vault -Force | Select-Object -First 1)) { break }
            $Vault = $baseVault + '-' + $suffix
            $suffix += 1
        }
        $CreateVault = -not $knownLibrary
        Write-Output ('自动配置知识库：' + $Vault)
    }
}
if ($CreateVault -and $configuredVault -and $Vault -and
    ([IO.Path]::GetFullPath($configuredVault) -eq [IO.Path]::GetFullPath($Vault)) -and
    (Test-Path -LiteralPath $Vault)) {
    # Resume the same configured installation without recreating library rules.
    $CreateVault = $false
}
$freshWorkspace = -not (Test-Path -LiteralPath $workspacePath)
$initArgs = @('--workspace', $workspacePath, 'init')
if ($Vault) { $initArgs += @('--vault', $Vault) }
if ($CreateVault) { $initArgs += '--create-vault' }
if ($AssistantRoot) { $initArgs += @('--assistant', $AssistantRoot) }
if (-not $NoRegister) { $initArgs += '--register' }
& $PythonExecutable -X utf8 $brainPath @initArgs
if ($LASTEXITCODE -ne 0) { throw '工作目录或知识库配置失败，未继续安装。' }

if ($freshWorkspace) {
    foreach ($name in @('.local','.cache','.venv','runs','outputs')) {
        $directory = [IO.Directory]::CreateDirectory((Join-Path $workspacePath $name))
        $directory.Attributes = $directory.Attributes -bor [IO.FileAttributes]::Hidden
    }
}

if ($SkipDependencies) {
    Write-Output '仅完成隔离配置检查，运行依赖尚未安装。'
    return
}

$pythonPath = Join-Path $workspacePath '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    & $PythonExecutable -m venv (Join-Path $workspacePath '.venv')
    if ($LASTEXITCODE -ne 0) { throw '创建独立 Python 运行环境失败。' }
}
& $pythonPath -m pip install -r (Join-Path $PSScriptRoot 'runtime\requirements.lock.txt')
if ($LASTEXITCODE -ne 0) { throw '安装 Python 依赖失败，保留现场，可再次运行安装。' }

Refresh-ProcessPath
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue) -or -not (Get-Command ffprobe -ErrorAction SilentlyContinue)) {
    Install-UserPackage 'Gyan.FFmpeg'
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue) -or -not (Get-Command ffprobe -ErrorAction SilentlyContinue)) {
    throw 'FFmpeg/ffprobe 尚不可用，请核对安装结果和 PATH 后重试。'
}
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $workspacePath '.local\browsers'
if (-not $SkipBrowserInstall) {
    & $pythonPath -m playwright install chromium
    if ($LASTEXITCODE -ne 0) { throw 'Chromium 安装失败，未标记环境就绪。' }
}
& $pythonPath -X utf8 $brainPath --workspace $workspacePath doctor
if ($LASTEXITCODE -ne 0 -and -not $SkipBrowserInstall) { throw '环境检查未通过，请看缺失项。' }
if ($SkipBrowserInstall) { Write-Output '已跳过浏览器安装；抖音链接功能仍需补齐 Chromium。' }
Write-Output ('工作区已准备好。打开 ' + (Join-Path $workspacePath '开始使用.md') + '，或直接在聊天里把素材交给承意。')
