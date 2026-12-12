# 运行命令与状态

`$dyRun` 指当前 Skill 的 `scripts/invoke.ps1`。按返回的 `workspace` 解析相对路径。`<task>` 使用真实 ID。

## 单条转写

```powershell
$dyRun = '<skill>\scripts\invoke.ps1'
& $dyRun prepare '<作品链接、分享文案或本地音视频>' --evidence '<用户原话>' --images --audio
& $dyRun prepare --text '<已有文稿.txt>'
& $dyRun prepare --task '<task>' --cached-only
```

三者择一。`--images`、`--audio` 只加本次能实际核查的能力。默认后台获取公开素材，豆包识别，复用有效缓存。仅用户明确要求登录、验证或界面排障时打开可见窗口。凭据缺失读[豆包配置](doubao-setup.md)，不把普通获取失败说成要登录。

- `prepared` 或 `prepared_with_gaps` 后按[校对交付](content.md)处理成功项，未覆盖部分保留。核查前不得宣称完成。
- 只要机器原文用 `quick '<素材>'` 和 `deliver <task> --kind raw`。现成文件用 `--text` 导入 UTF-8 TXT／MD，链接形状的正文也不识别。直接贴在聊天里的文字可以原地校对交付，无需另建文件。要求本次不保存时不导入、不积累、不学习。需要可下载文件或版本记录且工作区已登记时才另存 UTF-8 输入，并按本次要求使用 `--no-save`。已有字幕读[文稿处理](content-writing.md)。
- `--task` 复用原任务，不重跑识别。只用现有材料加 `--cached-only`，否则需要时可补取原视频。`review_exists` 仅复用核验通过的 `delivery`，需要修订才加 `--revise`。新草稿复制登记路径下当前工作稿，含其手改。`edited_delivery` 或其他手改稿需按[恢复规则](continuation.md#文稿修改和逐条保存)另行对照。
- 新旧任务均可加 `--no-save`。已登记的项目用 `--project '<名称>'`。仅改旧稿且本次不记住时执行 `prepare --task <task> --cached-only --revise --project '<名称>' --no-save`，没有校对版本时省略 `--revise`，没有指定项目时省略 `--project`。
- 多输入、主页、合集、`needs_scope`、分析或改写按[完整任务](tasks.md)确认用途和范围，已有明确要求无需再问。`run` 成功后用 `prepare --task` 接力。

## 后台识别与续看

`running` 或 `transcribing_in_background` 用 `status <task>` 续看。等待模型、失败、取消、中断见[异常恢复](runtime-detail.md)。付费请求失败或结果不明，先核实再取得明确重试指令，见[复用与重试](tasks.md#复用与重试)。

## 版本检查与升级

用户要求更新才执行 `& $dyRun update --apply`，成功后重读新版入口。详情读[更新](updates.md)。
