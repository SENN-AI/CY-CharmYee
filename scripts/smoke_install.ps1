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
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $source 'scripts\install.ps1') -Agent shared -SkillsRoot $skills -StateDirectory $state -DataDirectory $data -PythonExecutable $PythonExecutable -NoApiWindow
if ($LASTEXITCODE -ne 0) { throw 'Full installation failed; isolated evidence remains at ' + $sandbox }
$result = Get-Content -LiteralPath (Join-Path $state 'install-result.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($result.status -ne 'awaiting_api' -or -not $result.local_entry_verified -or $result.live_asr_requests -ne 0) {
    throw 'Installation did not reach the expected local-ready / no-API state.'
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
$review = Join-Path $result.workspace ('runs\' + $task.id + '\review.txt')
[IO.File]::WriteAllText($review, 'A short local transcript. Keep this source unchanged.', [Text.UTF8Encoding]::new($false))
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $entry register-review $task.id --file $review | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Review registration failed.' }
$deliveredText = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $entry deliver $task.id
if ($LASTEXITCODE -ne 0) { throw 'Text delivery failed.' }
$delivered = ($deliveredText -join "`n") | ConvertFrom-Json
if ($delivered.status -ne 'completed') { throw 'Text delivery did not complete.' }
$output = Join-Path $delivered.workspace $delivered.delivery.file
if (-not (Test-Path -LiteralPath $output)) { throw 'Delivery file is missing.' }
if (Get-ChildItem -LiteralPath $sandbox -Filter '*.dpapi' -File -Recurse) { throw 'Unexpected credentials were created.' }
$child = Join-Path $skills 'cy-transcribe\scripts\invoke.ps1'
$infoText = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $child guide
if ($LASTEXITCODE -ne 0) { throw 'Child discovery failed.' }
$info = ($infoText -join "`n") | ConvertFrom-Json
if (-not (Test-Path -LiteralPath $info.references.suite)) { throw 'Child guide is not accessible.' }
$sampleHash = (Get-FileHash -LiteralPath $sample).Hash
$preparedText = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $child prepare --astra --text $sample --no-save
if ($LASTEXITCODE -ne 0) { throw 'Preparation through cy-transcribe failed.' }
$prepared = ($preparedText -join "`n") | ConvertFrom-Json
if (-not $prepared.first -or $prepared.agent.baseline -ne 'gpt-6.3-astra' -or $prepared.items[0].suspects) { throw 'Independent pass missing or hints disclosed.' }
$firstPath = Join-Path $prepared.workspace $prepared.first
$first = Get-Content -LiteralPath $firstPath -Raw -Encoding UTF8 | ConvertFrom-Json
if ($prepared.items[0].text.TrimEnd() -ne [IO.File]::ReadAllText($sample).TrimEnd()) { throw 'Missing input.' }
$first.items[0].read = $true
[IO.File]::WriteAllText($firstPath, ($first | ConvertTo-Json -Depth 20), [Text.UTF8Encoding]::new($false))
$checkText = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $child crosscheck $prepared.id --file $prepared.first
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
[ordered]@{status='passed';sandbox=$sandbox;local_entry_verified=$true;text_delivery_verified=$true;live_asr_requests=0;output=$output;proof_delivery=$proofOutput;checks=$finish.checks.file} | ConvertTo-Json
