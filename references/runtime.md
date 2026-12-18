# 运行命令与状态

Windows 用当前 Skill 的 `scripts/invoke.ps1`。Mac 用 `scripts/invoke.sh`，将下文和其他指南的 `& $dyRun` 换成 `"$dyRun"`，例如 `dyRun="$HOME/.agents/skills/cy-charmyee/scripts/invoke.sh"` 后执行 `"$dyRun" doctor`。按返回的 `workspace` 解析相对路径。`<task>` 使用真实 ID。

## 单条视频

抖音分享或本地路径直接交给 `listen --emit`，后续复用返回的 `file`。只需画面或单条原片时用 `direct <链接或路径>`，核对返回的 `file`，按要求另存后交付，画质只报实际核实值，不听写。主页批量下载见[独立下载](creator.md#独立下载主页视频)。只需声音时不要先上传整片或拆出音频文件。宿主接收声音可能上传内容，仅在允许时使用。用户要求完全离线时只用确认为本地的宿主，否则说明限制。若已有上传的附件引用，用同一引用请求指定区间的声音，把返回的 audio 块逐个传给宿主。

### Codex 直听

有 `functions.exec` 时每次只传一段。下例换成真实入口和本地绝对路径。例子根据入口后缀选择 PowerShell 或 macOS 默认 shell 的单引号转义。工具结果只输出时间和音频，勿把编码文本打印到聊天或写入回执。

```js
const call = async (run, file, start = 0, seconds = 55) => {
  const win = run.endsWith(".ps1")
  const q = s => "'" + String(s).replaceAll("'", win ? "''" : "'\\''") + "'"
  const r = await tools.exec_command({
    cmd: (win ? "& " : "") + q(run) + " listen " + q(file) + " --start " + Number(start) + " --seconds " + Number(seconds) + " --emit",
    max_output_tokens: 900000, yield_time_ms: 30000
  })
  if (r.exit_code !== 0) throw Error("检查输入路径、音轨及工具状态，未取得完整声音")
  const { audio: clip, ...info } = JSON.parse(r.output)
  text(info)
  audio(clip)
}
await call("实际入口路径", "实际原片路径", 0)
```

**必须执行 `audio(clip)`**。只输出 `text(info)` 会漏掉原声。听到后按 `next_start` 继续，复用 `file`，已知音轨末尾以 `null` 结束。检查实际收到的起止内容。返回被截断、只有时间信息、声音被省略或无法听清时，缩短为 10–20 秒，重取缺段，不重复上传完整视频。听不到则说明覆盖范围和具体缺口。其他宿主使用其原生音视频输入。没有音频通道时只能按明确依据看画面或处理已有文字。

窗口秒数从音轨开头起算。需要原片时间码时加上 `audio_offset`，正式登记的时间基准见[听稿格式](tasks.md#登记宿主听稿)。

简单问答和直写正文到此结束。仅需画面时按原路径取必要帧。额外的 `prepare`、`attach` 和校对单只用于正式留档。旧任务不覆盖原稿。

## 正式校对

按[共用规则](suite.md)先通读再核对。`--astra` 选择该流程，当前宿主负责判断。自动生成的 `first.json` 只登记读过的稿件、原文疑词和请求的音画秒数，每条最多八段，每段最多 24 秒。`crosscheck` 只补已有缓存，`extra` 指向补核清单。未声明的能力不补，不能把请求当核实。首读单经确认后不再改动。核对 `form` 和 `draft` 后才能 `finish`。旧版不带标志的普通校对单仍按原流程完成。

```powershell
$dyRun = '<skill>\scripts\invoke.ps1'
& $dyRun prepare --astra '<作品链接、分享文案或本地音视频>' --evidence '<用户原话>' --images --audio
& $dyRun prepare --astra --text '<已有文稿.txt>'
& $dyRun prepare --astra --task '<task>' --cached-only
```

三者择一。`--images`、`--audio` 只加本次能实际核查的能力。默认后台获取公开素材。

- `prepared` 或 `prepared_with_gaps` 后先完成首读和交叉核查，再按[校对交付](content.md)处理成功项，未覆盖部分保留。核查前不得宣称完成。
- 只要逐字稿时直接给出听到的正文。要正式留档才用 `quick`，出现 `needs_listening` 时先[登记听稿](tasks.md#登记宿主听稿)，再 `deliver <task> --kind raw`。现成文件用 `--text` 导入 UTF-8 TXT／MD，链接形状的正文也不识别。直接贴在聊天里的文字可以原地校对交付，无需另建文件。要求本次不保存时不导入、不积累、不学习。需要可下载文件或版本记录且工作区已登记时才另存 UTF-8 输入，并按本次要求使用 `--no-save`。已有字幕读[文稿处理](content-writing.md)。
- `--task` 复用原任务，不重跑识别。只用现有材料加 `--cached-only`，否则需要时可补取原视频。`review_exists` 仅复用核验通过的 `delivery`，需要修订才加 `--revise`。新草稿复制登记路径下当前工作稿，含其手改。`edited_delivery` 或其他手改稿需按[恢复规则](continuation.md#文稿修改和逐条保存)另行对照。
- 新旧任务均可加 `--no-save`。已登记的项目用 `--project '<名称>'`。仅改旧稿且本次不记住时执行 `prepare --astra --task <task> --cached-only --revise --project '<名称>' --no-save`，没有校对版本时省略 `--revise`，没有指定项目时省略 `--project`。
- 多输入、主页、合集、`needs_scope`、分析或改写按[完整任务](tasks.md)确认用途和范围，已有明确要求无需再问。`run` 成功后用 `prepare --astra --task` 接力。

## 版本检查与升级

Mac 源码按[安装指南](../INSTALL.md#macos)拉取当前分支。Windows 安装版仅在用户要求更新时执行 `& $dyRun update --apply`，成功后重读新版入口。详情读[更新](updates.md)。
