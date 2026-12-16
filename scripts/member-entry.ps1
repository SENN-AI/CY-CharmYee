param([string]$Module = 'cy-charmyee')
$ErrorActionPreference = 'Stop'
try {
    . (Join-Path $PSScriptRoot 'paths.ps1')
    . (Join-Path $PSScriptRoot 'suite-guard.ps1')
    $sharedRoot = Split-Path -Parent $PSScriptRoot
    $manifest = Assert-CySuiteAvailable $sharedRoot
    $modules = @{}
    foreach ($route in $manifest.skill_routes.members) {
        $modules[$route.name] = Join-Path $sharedRoot $route.source
    }
    if ($Module -ne $manifest.name -and -not $modules.ContainsKey($Module)) { throw '未知的承意模块。' }
    $references = @{}
    foreach ($topic in @('suite','onboarding','runtime','content','creator','knowledge','work','continuation','personal-vault')) {
        $references[$topic] = Join-Path $sharedRoot ('references/' + $topic + '.md')
    }
    $layout = if (Test-Path -LiteralPath (Join-Path $sharedRoot '.cy-suite.json')) { 'installed' } else { 'source' }
    $result = @{status='ready';skill=$Module;version=$manifest.version;shared_root=$sharedRoot;
                entrypoint=(Join-Path $sharedRoot 'scripts/invoke.ps1');references=$references;layout=$layout;
                public_skill=$manifest.name;modules=$modules}
    $settingsPath = Join-Path (Get-CyStateRoot) 'settings.json'
    if (Test-Path -LiteralPath $settingsPath) { $result.workspace = (Get-Content -LiteralPath $settingsPath -Raw -Encoding UTF8 | ConvertFrom-Json).workspace }
    if ($result.workspace -and (Test-Path -LiteralPath (Join-Path $result.workspace '.local\vault\auto-index.json'))) {
        $python = Join-Path $result.workspace '.venv\Scripts\python.exe'
        $check = & $python -B -X utf8 (Join-Path $PSScriptRoot 'brain.py') --workspace $result.workspace kb status
        if ($LASTEXITCODE -ne 0) { throw ($check -join "`n") }
    }
    $result | ConvertTo-Json -Depth 5
    exit 0
} catch {
    @{status='error';error=$_.Exception.Message} | ConvertTo-Json -Compress
    exit 1
}
