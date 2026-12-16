param([Parameter(Mandatory=$true)][string]$PythonExecutable, [string]$SandboxDirectory)
$ErrorActionPreference = 'Stop'
$env:CY_UPDATE_CHECK = '0'
$env:CY_LEXICON_OFFLINE = '1'
$OutputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$source = Split-Path -Parent $PSScriptRoot
$sandbox = if ($SandboxDirectory) { [IO.Path]::GetFullPath($SandboxDirectory) } else { Join-Path ([IO.Path]::GetTempPath()) ('cy-smoke-' + [Guid]::NewGuid().ToString('N')) }
$state = Join-Path $sandbox 'state'
$data = Join-Path $sandbox 'data with spaces'
$skills = Join-Path $sandbox 'skills'
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $source 'scripts\install.ps1') -Agent shared -SkillsRoot $skills -StateDirectory $state -NoApiWindow
if ($LASTEXITCODE -ne 2) { throw 'Missing workspace choice did not stop installation.' }
$choice = Get-Content -LiteralPath (Join-Path $state 'install-result.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($choice.status -ne 'needs_workspace_drive' -or -not $choice.choices.Count -or
    ($choice.choices | Where-Object { $_.drive -notin @('D','E','F') }) -or
    (Test-Path -LiteralPath $skills) -or (Test-Path -LiteralPath (Join-Path $state 'settings.json'))) {
    throw 'The installer must ask before installing or registering.'
}
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $source 'scripts\install.ps1') -Agent shared -SkillsRoot $skills -StateDirectory $state -DataDirectory $data -PythonExecutable $PythonExecutable -NoApiWindow
if ($LASTEXITCODE -ne 0) { throw 'Full installation failed; isolated evidence remains at ' + $sandbox }
$result = Get-Content -LiteralPath (Join-Path $state 'install-result.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($result.status -ne 'installed' -or -not $result.local_entry_verified -or $result.live_asr_requests -ne 0) {
    throw 'Installation did not reach the expected local-ready / no-API state.'
}
foreach ($file in @('开始使用.md','知识库入口.md','我的素材\视频','我的素材\音频','我的素材\文稿','我的成果\博主研究','我的成果\内容分析','我的成果\创作文案','我的成果\字幕文件','我的任务\已完成\清单.md')) {
    if (-not (Test-Path -LiteralPath (Join-Path $result.workspace $file))) { throw "Missing workspace entry $file" }
}
$env:CY_STATE_DIR = $state
$entry = $result.entrypoint
$doctorText = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $entry doctor
if ($LASTEXITCODE -ne 0) { throw 'Installed entrypoint doctor failed.' }
$doctor = ($doctorText -join "`n") | ConvertFrom-Json
if ($doctor.status -ne 'environment_ready') { throw 'Installed environment is incomplete.' }
$sample = Join-Path $sandbox 'sample.txt'
[IO.File]::WriteAllText($sample, 'A short local transcript. Keep this source unchanged.', [Text.UTF8Encoding]::new($false))
$planText = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $entry plan-text $sample
if ($LASTEXITCODE -ne 0) { throw 'Text-only task could not be started without API credentials.' }
$task = ($planText -join "`n") | ConvertFrom-Json
if ($task.status -ne 'needs_intent') { throw 'Unexpected text task state.' }
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $entry confirm $task.id --purpose transcribe --evidence 'Review and deliver this isolated test transcript.' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Text task purpose registration failed.' }
$readyText = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $entry run $task.id
if ($LASTEXITCODE -ne 0) { throw 'Text import failed.' }
$ready = ($readyText -join "`n") | ConvertFrom-Json
if ($ready.status -ne 'awaiting_review') { throw 'Text import did not reach review.' }
if (-not [IO.File]::ReadAllText((Join-Path $result.workspace '我的任务\进行中\清单.md')).Contains($task.id)) { throw 'Missing active task' }
$review = Join-Path $result.workspace ('runs\' + $task.id + '\review.txt')
[IO.File]::WriteAllText($review, 'A short local transcript. Keep this source unchanged.', [Text.UTF8Encoding]::new($false))
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $entry register-review $task.id --file $review | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Review registration failed.' }
$deliveredText = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $entry deliver $task.id
if ($LASTEXITCODE -ne 0) { throw 'Text delivery failed.' }
$delivered = ($deliveredText -join "`n") | ConvertFrom-Json
if ($delivered.status -ne 'completed') { throw 'Text delivery did not complete.' }
if (-not $delivered.delivery.file.StartsWith('我的成果/转写文稿/') -or
    -not [IO.File]::ReadAllText((Join-Path $result.workspace '我的任务\已完成\清单.md')).Contains($task.id) -or
    [IO.File]::ReadAllText((Join-Path $result.workspace '我的任务\进行中\清单.md')).Contains($task.id)) {
    throw 'Delivery did not move from the active list to the completed list.'
}
$output = Join-Path $delivered.workspace $delivered.delivery.file
if (-not (Test-Path -LiteralPath $output)) { throw 'Delivery file is missing.' }
if (Get-ChildItem -LiteralPath $sandbox -Filter '*.dpapi' -File -Recurse) { throw 'Unexpected credentials were created.' }
$discovered = @(Get-ChildItem -LiteralPath $skills -Filter SKILL.md -File -Recurse -Force)
if ($discovered.Count -ne 1 -or $discovered[0].FullName -ne $result.skill_file) { throw 'Expected only cy-charmyee.' }
$infoText = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $entry guide
if ($LASTEXITCODE -ne 0) { throw 'Routing guide failed.' }
$info = ($infoText -join "`n") | ConvertFrom-Json
if ($info.skill -ne 'cy-charmyee' -or -not (Test-Path -LiteralPath $info.references.suite)) { throw 'Main guide is not accessible.' }
foreach ($name in @('cy-transcribe','cy-analyze','cy-download','cy-write','cy-knowledge','cy-vault')) {
    if (-not (Test-Path -LiteralPath $info.modules.$name -PathType Leaf)) { throw "Missing route $name" }
}
$sampleHash = (Get-FileHash -LiteralPath $sample).Hash
$clip = Join-Path $sandbox 'direct sample.mp4'
& ffmpeg -nostdin -v error -f lavfi -i color=c=blue:s=80x60:d=1 -f lavfi -i sine=duration=0.5 -c:v mpeg4 $clip
if ($LASTEXITCODE -ne 0) { throw 'Video fixture creation failed.' }
$directText = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $entry direct $clip --cached-only
if ($LASTEXITCODE -ne 0) { throw 'Direct video check failed.' }
$direct = ($directText -join "`n") | ConvertFrom-Json
if ($direct.status -ne 'video_ready' -or $direct.file -ne $clip -or -not $direct.has_audio -or
    $direct.audio_extracted -or $direct.transcribed -or $direct.cloud_asr_called) {
    throw 'Video should be available for the host without speech processing.'
}
$listenText = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $entry listen $clip --emit
if ($LASTEXITCODE -ne 0) { throw 'Native audio transport failed.' }
$heard = ($listenText -join "`n") | ConvertFrom-Json
if ($heard.status -ne 'audio_ready' -or $heard.transcribed -or $heard.audio.mimeType -ne 'audio/mpeg' -or
    [Convert]::FromBase64String($heard.audio.data).Length -lt 500 -or $heard.end -le 0) {
    throw 'Host audio packet incomplete.'
}
$preparedText = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $entry prepare --astra --text $sample --no-save
if ($LASTEXITCODE -ne 0) { throw 'Preparation through cy-charmyee failed.' }
$prepared = ($preparedText -join "`n") | ConvertFrom-Json
if (-not $prepared.first -or $prepared.agent.baseline -ne 'gpt-6.3-astra' -or $prepared.items[0].suspects) { throw 'Independent pass missing or hints disclosed.' }
$firstPath = Join-Path $prepared.workspace $prepared.first
$first = Get-Content -LiteralPath $firstPath -Raw -Encoding UTF8 | ConvertFrom-Json
if ($prepared.items[0].text.TrimEnd() -ne [IO.File]::ReadAllText($sample).TrimEnd()) { throw 'Missing input.' }
$first.items[0].read = $true
[IO.File]::WriteAllText($firstPath, ($first | ConvertTo-Json -Depth 20), [Text.UTF8Encoding]::new($false))
$checkText = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $entry crosscheck $prepared.id --file $prepared.first
if ($LASTEXITCODE -ne 0) { throw 'Cross-check failed.' }
$prepared = ($checkText -join "`n") | ConvertFrom-Json
if (-not $prepared.form -or $prepared.review_completed) { throw 'Preparation claimed a review.' }
$formPath = Join-Path $prepared.workspace $prepared.form
$form = Get-Content -LiteralPath $formPath -Raw -Encoding UTF8 | ConvertFrom-Json
$draft = Join-Path $prepared.workspace $prepared.items[0].draft
$before = [IO.File]::ReadAllText($draft).TrimEnd()
$notes = [IO.File]::ReadAllText((Join-Path $prepared.workspace $prepared.items[0].suspects))
if ($before -ne [IO.File]::ReadAllText($sample) -or -not $notes) { throw 'Incomplete preparation.' }
[IO.File]::WriteAllText($draft, ($before.TrimEnd('.') + '!'), [Text.UTF8Encoding]::new($false))
$form.items[0].basis = 'Synthetic punctuation fixture checked against local text.'
$form.items[0].checked = $true
[IO.File]::WriteAllText($formPath, ($form | ConvertTo-Json -Depth 20), [Text.UTF8Encoding]::new($false))
$finishText = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $entry finish $prepared.id --file $prepared.form
if ($LASTEXITCODE -ne 0) { throw 'Finishing failed.' }
$finish = ($finishText -join "`n") | ConvertFrom-Json
$proofOutput = Join-Path $prepared.workspace $finish.delivery.file
if (-not $finish.review_completed -or $finish.summary[0].changes -ne 1 -or $finish.cloud_asr_called -or
    $finish.learning.status -ne 'skipped' -or (Get-FileHash -LiteralPath $sample).Hash -ne $sampleHash -or
    (Get-FileHash -LiteralPath $proofOutput).Hash -ne $finish.delivery.sha256 -or
    [IO.File]::ReadAllText($proofOutput).TrimEnd() -ne ('1.' + $before.TrimEnd('.') + '!')) {
    throw 'Proof receipt or delivered text mismatch.'
}
[ordered]@{status='passed';single_entry_verified=$true;sandbox=$sandbox;local_entry_verified=$true;text_delivery_verified=$true;direct_video_verified=$true;audio_packet_verified=$true;live_asr_requests=0;output=$output;proof_delivery=$proofOutput;checks=$finish.checks.file} | ConvertTo-Json
