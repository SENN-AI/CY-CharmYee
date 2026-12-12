# 后台识别与异常恢复

## 后台识别与续看

```powershell
& $dyRun status <task>
& $dyRun show <task>
& $dyRun run <task>     # 模型就绪、取消或中断后续接
& $dyRun cancel <task>  # 用户要求取消本任务后台识别时
```

本地引擎预计识别超过默认 120 秒时转后台；豆包和 creator 不使用该阈值。`status` 返回分片进度、当前素材、用时、预计剩余时间和进程状态；估时不含未知排队、获取和整理。

| 返回状态 | 接着做 |
|---|---|
| `transcribing_in_background`／`running` | 转告返回进度，用 `status` 续看；重复 `run` 只返回进度，不另开任务 |
| `waiting_model` | 按返回命令查 `models status`；模型就绪后 `run` 原任务；取消下载用 `models cancel` |
| `interrupted`／`cancelled` | 保留成功分片，原授权内 `run` 续接；用户主动取消后等其续做要求 |
| `awaiting_review` | 读正文与疑点清单，完成校对、检查记录、登记和交付 |
| `incomplete`／`failed` | 查看 `failures`、`error` 和 `show`；交付已有结果并说明缺口 |

`cancel` 保留成功分片；前台任务需在原终端中断。后台退出风险见 `background_warning` 和 `tell_user`。任务目录的日志为 `background.log`、`local-asr.log`，身份与进度为 `asr-run.json`、`asr-progress.json`。

## 失败与产物

失败先查实际状态，保留现场；不删除文件、任务、锁或凭据来“修复”。失败或结果未知的付费请求，先核对再取得用户明确重试指令，按[重试流程](tasks.md#复用与重试)执行。本地未完成分片可沿原授权续做。

命令返回 `workspace`，记录内相对路径均相对此目录；交付时拼成完整路径。`show` 可读完整结果列表；机器稿、结构化结果和疑点清单在结果目录，校对检查记在 `runs/<task>/checks/校对检查-vN.md`，交付用 `deliver` 返回的实际路径。先读结果再报告，不把 `completed` 当作内容验收。

## 按需参考

- 入口异常、获取排障或自检：读 [acquisition.md](acquisition.md)。
- 首次介绍及本机准备状态：读 [onboarding.md](onboarding.md#首次介绍与配置状态)。
- 模型管理、本地识别参数、热词和实现细节：读 [local-asr.md](local-asr.md)。
- 数字／间距配置或另存展示版本：读 [display.md](display.md)。
- 多输入、分析改写接力、字幕、付费重试：读 [tasks.md](tasks.md)。
