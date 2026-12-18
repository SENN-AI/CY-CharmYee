function Get-CyFileHash([string]$File) {
    $stream = [IO.File]::OpenRead($File)
    $algorithm = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-', '').ToLowerInvariant() }
    finally { $stream.Dispose(); $algorithm.Dispose() }
}

function Assert-CySuiteAvailable([string]$SharedRoot) {
    $sentinel = Join-Path (Split-Path -Parent $SharedRoot) '.cy-suite-installing.json'
    if (Test-Path -LiteralPath $sentinel) {
        $transaction = Get-Content -LiteralPath $sentinel -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($env:CY_SUITE_TRANSACTION -ne $transaction.id) {
            throw '整套 Skill 正在安装或需要恢复，请完成安装后继续任务。'
        }
    }
    $manifest = Get-Content -LiteralPath (Join-Path $SharedRoot 'bundle.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($manifest.name -ne 'cy-charmyee') { throw '共享入口身份不一致。' }
    $markerPath = Join-Path $SharedRoot '.cy-suite.json'
    if (-not (Test-Path -LiteralPath $markerPath)) { return $manifest }
    $marker = Get-Content -LiteralPath $markerPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($marker.product -ne $manifest.name -or $marker.name -ne $manifest.name -or
        $marker.version -ne $manifest.version -or $marker.manifest_sha256 -ne (Get-CyFileHash (Join-Path $SharedRoot 'bundle.json')) -or
        (Get-Content -LiteralPath (Join-Path $SharedRoot 'VERSION') -Raw).Trim() -ne $manifest.version) {
        throw '承意主入口版本或清单不一致。'
    }
    $required = @('SKILL.md','agents/openai.yaml','assets/skill-suite.json','references/suite.md') + @($manifest.skill_routes.members.source)
    foreach ($name in $required) {
        $file = Join-Path $SharedRoot $name
        if (-not (Test-Path -LiteralPath $file -PathType Leaf) -or (Get-CyFileHash $file) -ne $manifest.file_sha256.$name) {
            throw ('承意入口或模块指南缺失或已改变，请重新安装：' + $name)
        }
    }
    return $manifest
}
