---
name: cy-analyze
description: 在用户要求拆解抖音作品、博主主页或本地音视频，分析选题、结构、表达和画面时使用。明确调用也可分析现成文稿。单纯下载、转写、剪辑不触发。
license: MIT
---

# CY-analyze · 内容与博主分析

分析用户指定的抖音作品、主页或本地音视频；显式调用本 Skill 时，也可分析现有文稿。基于实际读到、看到或听到的材料给结论、具体例证与覆盖范围。

先运行 `& '<当前子 Skill>/scripts/invoke.ps1' guide`。成功时从 JSON 的 `references.suite` 读取共用规则；单条素材按需读 `references.runtime` 和 `references.content`，主页分析读 `references.creator`。后续命令可经本子 Skill 的 `scripts/invoke.ps1` 透传。`guide` 返回错误或非零退出时，报告实际问题并停止，不能猜测共享目录或继续使用不一致的安装。

- 单条视频按 `references.runtime` 的 `listen --emit` 听取原声，围绕问题交付，不强制先转写。复用有效材料。批量或需要完整记录的新分析先按共享 `references/tasks.md` 登记分析目的，完整分析用 `prepare --astra --task <task> --mode analysis`，按实际能力加 `--images` 和 `--audio`。核查、交付校对稿后继续分析，注明未查看和存疑之处。
- 工作积累已授权时按共享 `references/creative.md` 保存有出处的研究笔记，保留发现范围、样本量和观察时间。
- 只分析主页标题／发布文案时停在发现及元数据分析，不下载作品或调用语音识别；标题和文案不能代表完整作品。
- 分析主页作品时按博主指南逐条阅读与核对，再汇总。新增语音先展示本批用量并取得授权，已授权部分按原授权继续；发现或处理不完整时交付实际覆盖与缺口。
- 已有材料换角度时读 `references.continuation`，用 `reanalyze` 或 `creator reanalyze` 建立独立离线任务，复用有效核对依据；新问题生成新结论。用户要求更新当前主页才刷新，不能把历史核对说成本次重新看图。
