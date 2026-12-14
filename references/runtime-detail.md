# 任务续办与异常恢复

`resume --task <task>` 查看原任务的待办，`show <task>` 核对已完成条目。`needs_listening` 按[宿主听稿流程](tasks.md#登记宿主听稿)逐条接续。只有获取中断、已有范围确实需要恢复时用 `run <task> --saved-scope`。不要删除文件、任务、锁或凭据。旧任务读[续办](continuation.md)。

命令返回 `workspace`，记录内相对路径均相对此目录；交付时拼成完整路径。`show` 可读完整结果列表；机器稿、结构化结果和疑点清单在结果目录，校对检查记在 `runs/<task>/checks/校对检查-vN.md`，交付用 `deliver` 返回的实际路径。先读结果再报告，不把 `completed` 当作内容验收。

## 按需参考

- 入口异常、获取排障或自检：读 [acquisition.md](acquisition.md)。
- 首次介绍及本机准备状态：读 [onboarding.md](onboarding.md#首次介绍与配置状态)。
- 宿主听写与声音缺失处理见[直听](runtime.md)。
- 数字／间距配置或另存展示版本：读 [display.md](display.md)。
- 多输入、分析改写接力、字幕、听稿登记：读 [tasks.md](tasks.md)。
