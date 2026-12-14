# Shared Windows path selection, independent of the model or Agent application.
$OutputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

# Old callers may still provide DYB_*; explicit CY_* always wins.
foreach ($suffix in @('STATE_DIR','WORKSPACE','UPDATE_CHECK','UPDATE_ID','SUITE_TRANSACTION')) {
    $current = [Environment]::GetEnvironmentVariable('CY_' + $suffix)
    $legacy = [Environment]::GetEnvironmentVariable('DYB_' + $suffix)
    if (-not $current -and $legacy) { [Environment]::SetEnvironmentVariable('CY_' + $suffix, $legacy) }
}

function Get-CyStateRoot {
    if ($env:CY_STATE_DIR) { return [IO.Path]::GetFullPath($env:CY_STATE_DIR) }
    $current = Join-Path $env:LOCALAPPDATA 'cy-charmyee'
    $legacy = Join-Path $env:LOCALAPPDATA 'dyb-douyinbrain'
    if (-not (Test-Path -LiteralPath (Join-Path $current 'settings.json')) -and
        (Test-Path -LiteralPath (Join-Path $legacy 'settings.json'))) { return $legacy }
    return $current
}

function Get-CySkillsRoot([string]$AgentName, [string]$Override) {
    if ($Override) { return [IO.Path]::GetFullPath($Override) }
    if ($AgentName -eq 'custom') { throw 'Custom Agent requires -SkillsRoot <directory>.' }
    if ($AgentName -eq 'claude') { return Join-Path $env:USERPROFILE '.claude\skills' }
    if ($AgentName -eq 'deepseek' -and $env:DSH_AGENTS_HOME) {
        return Join-Path ([IO.Path]::GetFullPath($env:DSH_AGENTS_HOME)) 'skills'
    }
    return Join-Path $env:USERPROFILE '.agents\skills'
}

function Register-CyClaudeLink([string]$Target, [string]$AgentName, [bool]$CustomRoot) {
    # A custom root is explicit and must not register into unrelated user directories.
    if ($CustomRoot -or $AgentName -notin @('auto','all')) { return $null }
    $claudeHome = Join-Path $env:USERPROFILE '.claude'
    if ($AgentName -eq 'auto' -and -not (Test-Path -LiteralPath $claudeHome)) { return $null }
    $memberName = Split-Path -Leaf $Target
    $link = Join-Path (Join-Path $claudeHome 'skills') $memberName
    if (Test-Path -LiteralPath $link) {
        $item = Get-Item -LiteralPath $link
        $existing = [string]($item.Target | Select-Object -First 1)
        if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -and $existing -and
            ([IO.Path]::GetFullPath($existing) -eq [IO.Path]::GetFullPath($Target))) { return $link }
        # Keep independent installations intact. The shared installation still succeeds.
        Write-Warning ('Claude has an independent ' + $memberName + ' installation; it was preserved. Update it with -Agent claude when needed.')
        return $null
    }
    New-Item -ItemType Directory -Path (Split-Path -Parent $link) -Force | Out-Null
    New-Item -ItemType Junction -Path $link -Target $Target | Out-Null
    return $link
}

function Get-CyWorkspaceChoices {
    foreach ($drive in [IO.DriveInfo]::GetDrives() | Sort-Object Name) {
        if ($drive.Name -notmatch '^[DEF]:\\$' -or $drive.DriveType -notin @('Fixed','Removable')) { continue }
        try {
            if (-not $drive.IsReady -or $drive.AvailableFreeSpace -le 0) { continue }
            $folder = [IO.Path]::Combine($drive.Name, '承意工作区')
            $suffix = 2
            while (Test-Path -LiteralPath $folder) {
                $folder = [IO.Path]::Combine($drive.Name, "承意工作区-$suffix")
                $suffix += 1
            }
            if (Test-CyDocumentsPath $folder) { continue }
            [pscustomobject]@{drive=$drive.Name[0].ToString();workspace=$folder;free_gb=[Math]::Round($drive.AvailableFreeSpace / 1GB, 1)}
        } catch [IO.IOException] { continue }
          catch [UnauthorizedAccessException] { continue }
    }
}

function Test-CyDocumentsPath([string]$Path) {
    foreach ($dir in @([Environment]::GetFolderPath('MyDocuments', 'DoNotVerify'), (Join-Path $env:USERPROFILE 'Documents'))) {
        if ($dir -and ($Path + '\').StartsWith($dir.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) { return $true }
    }
    return $false
}

function Get-CyWorkspacePrompt {
    return New-CyWorkspacePrompt @(Get-CyWorkspaceChoices)
}

function New-CyWorkspacePrompt([object[]]$Choices) {
    if (-not $choices.Count) {
        return @{status='workspace_drive_unavailable';choices=@();next_action_for_agent='没有可用的 D、E、F 盘。请先连接或腾出其中一个盘，再重新检查。未创建工作区。'}
    }
    $options = ($choices | ForEach-Object { "$($_.workspace)（余 $($_.free_gb) GB）" }) -join '、'
    return @{status='needs_workspace_drive';choices=$choices;question="素材和成果要存在哪个工作区？可选 $options。"
        next_action_for_agent='先在聊天中展示 question，等待用户选定后用对应的 -Workspace 完整路径继续。只有一个选项也要问，不能代选。'}
}

function Read-CyWorkspaceChoice($Prompt) {
    $letter = (Read-Host ($Prompt.question + ' 请输入盘符')).Trim().TrimEnd(':')
    $folder = ($Prompt.choices | Where-Object { $_.drive -eq $letter }).workspace
    if (-not $folder -or (Test-Path -LiteralPath $folder)) { throw '未选择可用的空位置，请重新选择。' }
    return $folder
}

function Assert-CyNewWorkspace([string]$Path) {
    $full = [IO.Path]::GetFullPath($Path).TrimEnd('\')
    if ($full -notmatch '^[DEF]:\\.' -or (Test-CyDocumentsPath $full) -or
        $full.Substring(0,1) -notin @(Get-CyWorkspaceChoices | ForEach-Object { $_.drive })) {
        throw '请在可用的 D、E 或 F 盘选择独立工作区，不能放在盘符根目录或系统文档目录。'
    }
    for ($dir = [IO.DirectoryInfo]::new($full); $dir; $dir = $dir.Parent) {
        if ($dir.Exists -and ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw '新工作区不能经过目录链接，请在所选盘直接指定文件夹。'
        }
    }
}
