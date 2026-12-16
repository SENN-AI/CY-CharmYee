# Transactional program installation. Workspace files are never moved by this module.
function Resolve-CyPayloadFile([string]$Root, [string]$Name) {
    $file = [IO.Path]::GetFullPath((Join-Path $Root $Name))
    if (-not $file.StartsWith([IO.Path]::GetFullPath($Root).TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) { throw '程序文件路径超出来源目录。' }
    return $file
}

function Save-CySuiteJournal($Transaction) {
    $temporary = $Transaction.journal + '.' + [Guid]::NewGuid().ToString('N') + '.tmp'
    $Transaction | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $temporary -Encoding UTF8
    Move-Item -LiteralPath $temporary -Destination $Transaction.journal -Force
}

function Assert-CySuiteMove($Entry, $Transaction) {
    $root = [IO.Path]::GetFullPath($Transaction.skills_root).TrimEnd('\')
    $trash = [IO.Path]::GetFullPath((Join-Path (Split-Path -Parent $root) '.trash')).TrimEnd('\')
    if ($Entry.name -notmatch '^cy-[a-z][a-z0-9-]*$' -or
        [IO.Path]::GetFullPath($Entry.target) -ne (Join-Path $root $Entry.name) -or
        [IO.Path]::GetFullPath((Split-Path -Parent $Entry.backup)) -ne $trash -or
        [IO.Path]::GetFullPath((Split-Path -Parent $Entry.failed_backup)) -ne $trash) {
        throw '套件移动路径超出已核对的安装或备份目录。'
    }
    foreach ($file in @($Entry.target, $Entry.backup)) {
        if ((Test-Path -LiteralPath $file) -and ((Get-Item -LiteralPath $file).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw '程序目录或备份为链接，保留现场，不移动链接目标。'
        }
    }
}

function Undo-CySuiteInstall($Transaction, [switch]$IncludeCommitted) {
    if ($Transaction.status -eq 'rolled_back' -or ($Transaction.status -eq 'committed' -and -not $IncludeCommitted)) { return $Transaction }
    $Transaction.status = 'rolling_back'
    Save-CySuiteJournal $Transaction
    foreach ($entry in @($Transaction.entries | Sort-Object order -Descending)) {
        if ($entry.state -eq 'pending' -or $entry.state -eq 'unchanged' -or $entry.state -eq 'restored') { continue }
        Assert-CySuiteMove $entry $Transaction
        # A journal is persisted before each move. Existence resolves an interrupted move.
        if (Test-Path -LiteralPath $entry.backup) {
            if (Test-Path -LiteralPath $entry.target) {
                if (Test-Path -LiteralPath $entry.failed_backup) { throw '失败程序备份位置已有内容，保留现场。' }
                [IO.Directory]::Move($entry.target, $entry.failed_backup)
            }
            [IO.Directory]::Move($entry.backup, $entry.target)
        } elseif (-not $entry.had_existing -and (Test-Path -LiteralPath $entry.target)) {
            New-Item -ItemType Directory -Path (Split-Path -Parent $entry.failed_backup) -Force | Out-Null
            if (Test-Path -LiteralPath $entry.failed_backup) { throw '失败程序备份位置已有内容，保留现场。' }
            [IO.Directory]::Move($entry.target, $entry.failed_backup)
        } elseif ($entry.had_existing -and $entry.state -ne 'moving_old') {
            throw ('原程序备份缺失，未完成恢复：' + $entry.name)
        }
        $entry.state = 'restored'
        Save-CySuiteJournal $Transaction
    }
    $Transaction.status = 'rolled_back'
    Save-CySuiteJournal $Transaction
    $sentinel = Join-Path $Transaction.skills_root '.cy-suite-installing.json'
    if ((Test-Path -LiteralPath $sentinel) -and
        (Get-Content -LiteralPath $sentinel -Raw -Encoding UTF8 | ConvertFrom-Json).id -eq $Transaction.id) {
        Remove-Item -LiteralPath $sentinel
    }
    return $Transaction
}

function Start-CySuiteInstall([string]$Source, [string]$Target, [string]$StateRoot, $Manifest) {
    $skillsRoot = [IO.Path]::GetFullPath((Split-Path -Parent $Target))
    $journal = Join-Path $StateRoot 'suite-install.json'
    if (Test-Path -LiteralPath $journal) {
        $prior = Get-Content -LiteralPath $journal -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($prior.status -notin @('committed', 'rolled_back')) {
            if ([IO.Path]::GetFullPath($prior.skills_root) -ne $skillsRoot) { throw '另一安装位置有未恢复事务，请先恢复该位置。' }
            $null = Undo-CySuiteInstall $prior
        }
    }
    $id = [Guid]::NewGuid().ToString('N')
    $stage = Join-Path $StateRoot ('suite-staging/' + $id)
    $trash = [IO.Path]::GetFullPath((Join-Path (Split-Path -Parent $skillsRoot) '.trash'))
    $stamp = (Get-Date -Format 'yyyy-MM-dd') + '_' + $id.Substring(0,8)
    $files = @($Manifest.file_sha256.PSObject.Properties.Name)
    $routes = $Manifest.skill_routes
    if ($Manifest.name -ne 'cy-charmyee' -or $Manifest.skill_suite -or $routes.schema -ne 2 -or
        $routes.product -ne $Manifest.name -or 'SKILL.md' -notin $files -or
        ($files -match '[/\\]SKILL\.md$|^skills[/\\]')) { throw '需要只有承意主入口的安装包。' }
    $catalog = Get-Content -LiteralPath (Join-Path $Source 'assets/skill-suite.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if (($routes | ConvertTo-Json -Depth 5 -Compress) -cne ($catalog | ConvertTo-Json -Depth 5 -Compress)) { throw '模块清单不一致。' }
    $specs = @(@{name='cy-charmyee';files=$files + @('bundle.json')})
    $seen = @()
    foreach ($module in $routes.members) {
        if ($module.name -cnotmatch '^cy-(transcribe|analyze|download|write|knowledge|vault)$' -or $module.name -in $seen -or
            $module.source -cnotmatch '^references/[a-z-]+\.md$' -or $module.source -cnotin $files) { throw '内部模块名称或指南无效。' }
        $seen += $module.name
        # Only existing owners need a script bridge. New installations have one directory.
        if (Test-Path -LiteralPath (Join-Path $skillsRoot $module.name)) {
            $specs += @{name=$module.name;files=@()}
        }
    }
    if ($seen.Count -ne 6) { throw '内部模块不完整。' }
    $entries = @()
    $manifestHash = Get-ContentSha256 (Join-Path $Source 'bundle.json')
    foreach ($spec in $specs) {
        $destination = Join-Path $skillsRoot $spec.name
        $staged = Join-Path $stage $spec.name
        $entry = @{name=$spec.name;target=$destination;staged=$staged;order=$entries.Count;
                   backup=(Join-Path $trash ($stamp + '_' + $spec.name));
                   failed_backup=(Join-Path $trash ($stamp + '_failed_' + $spec.name));
                   had_existing=(Test-Path -LiteralPath $destination);state='pending'}
        $check = @{skills_root=$skillsRoot}
        Assert-CySuiteMove $entry $check
        if ($entry.had_existing -and $spec.name -ne 'cy-charmyee') {
            $markerFile = Join-Path $destination '.cy-member.json'
            if (-not (Test-Path -LiteralPath $markerFile)) { throw ('同名目录未登记为本套件，已保留：' + $destination) }
            $marker = Get-Content -LiteralPath $markerFile -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($marker.product -ne 'cy-charmyee' -or $marker.name -ne $spec.name) { throw '同名目录属于其他程序，已保留。' }
        }
        if ($spec.name -eq 'cy-charmyee') {
            foreach ($name in $spec.files) {
                $from = Resolve-CyPayloadFile $Source $name
                $to = Join-Path $staged $name
                New-Item -ItemType Directory -Path (Split-Path -Parent $to) -Force | Out-Null
                Copy-Item -LiteralPath $from -Destination $to -Force
                if ($name -ne 'bundle.json' -and (Get-ContentSha256 $to) -ne $Manifest.file_sha256.$name) { throw ('暂存文件校验失败：' + $name) }
            }
            $markerName = '.cy-suite.json'
        } else {
            $entry.bridge = $true
            if ($Workspace -eq $destination -or $Workspace.StartsWith($destination + '\', [StringComparison]::OrdinalIgnoreCase)) {
                throw '旧子入口内存在工作区，已保留原目录。'
            }
            Write-CyForwarder $staged $Target $StateRoot $spec.name
            $markerName = '.cy-member.json'
        }
        [ordered]@{product='cy-charmyee';name=$spec.name;version=$Manifest.version;manifest_sha256=$manifestHash} |
            ConvertTo-Json | Set-Content -LiteralPath (Join-Path $staged $markerName) -Encoding UTF8
        $same = $entry.had_existing -and -not ($entry.bridge -and (Test-Path -LiteralPath (Join-Path $destination 'SKILL.md')))
        foreach ($file in Get-ChildItem -LiteralPath $staged -Recurse -File) {
            $name = $file.FullName.Substring($staged.Length).TrimStart('\')
            $current = Join-Path $destination $name
            if (-not (Test-Path -LiteralPath $current -PathType Leaf) -or (Get-ContentSha256 $current) -ne (Get-ContentSha256 $file.FullName)) { $same = $false; break }
        }
        if ($same) { $entry.state = 'unchanged' }
        if (-not $same -and (Test-Path -LiteralPath (Join-Path $destination '.git'))) { throw '安装目标是源码工作区，不能由安装包覆盖。' }
        $entries += $entry
    }
    $script:suiteTransaction = @{schema=1;id=$id;status='prepared';journal=$journal;skills_root=$skillsRoot;version=$Manifest.version;entries=$entries}
    Save-CySuiteJournal $script:suiteTransaction
    New-Item -ItemType Directory -Path $skillsRoot -Force | Out-Null
    @{id=$id;journal=$journal} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $skillsRoot '.cy-suite-installing.json') -Encoding UTF8
    $env:CY_SUITE_TRANSACTION = $id
    $script:suiteTransaction.status = 'installing'
    Save-CySuiteJournal $script:suiteTransaction
    $script:backupPath = if ($entries[0].had_existing -and $entries[0].state -ne 'unchanged') { $entries[0].backup } else { $null }
    Save-InstallResult @{status='installing';stage='install_suite';skill=$Target;version=$Manifest.version;workspace=$Workspace;backup=$script:backupPath;live_asr_requests=0} -Quiet
    foreach ($entry in $entries) {
        if ($entry.state -eq 'unchanged') { continue }
        Assert-CySuiteMove $entry $script:suiteTransaction
        if ($entry.had_existing) {
            New-Item -ItemType Directory -Path $trash -Force | Out-Null
            $entry.state = 'moving_old'
            Save-CySuiteJournal $script:suiteTransaction
            # Backup is a sibling on the same volume. Rename the directory as a unit:
            # Move-Item may fall back to a partial recursive move after a sharing violation.
            [IO.Directory]::Move($entry.target, $entry.backup)
        }
        $entry.state = 'installing_new'
        Save-CySuiteJournal $script:suiteTransaction
        if ([IO.Path]::GetFullPath((Split-Path -Parent $entry.staged)) -ne [IO.Path]::GetFullPath($stage)) { throw '暂存程序路径无效。' }
        Move-Item -LiteralPath $entry.staged -Destination $entry.target
        $entry.state = 'installed'
        Save-CySuiteJournal $script:suiteTransaction
    }
}

function Complete-CySuiteInstall($Transaction) {
    $Transaction.status = 'committed'
    Save-CySuiteJournal $Transaction
    $sentinel = Join-Path $Transaction.skills_root '.cy-suite-installing.json'
    if ((Get-Content -LiteralPath $sentinel -Raw -Encoding UTF8 | ConvertFrom-Json).id -ne $Transaction.id) { throw '套件安装事务标识已改变。' }
    Remove-Item -LiteralPath $sentinel
}
