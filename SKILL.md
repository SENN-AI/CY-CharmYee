---
name: cy-charmyee
description: 在用户提供抖音作品、主页、分享文案或本地音视频并需要组合处理、用途分流时使用。也用于承意 CY-CharmYee 的安装、诊断、更新、任务续办和已启用的承意知识检索或复盘。单项优先用对应 cy 子 Skill。普通聊天、无关写作、剪辑和通用决策不触发。
license: MIT
---

# 承意 · CY-CharmYee

承你所想，会你所意。

先读[共用规则](references/suite.md)。明确任务直接做，只问会改变执行范围的缺项。显式调用本入口可直接处理支持的单项任务，无需加载子入口。

单条转写或校对再读[运行](references/runtime.md)、[校对交付](references/content.md)、[实际能力](references/review-capabilities.md)。用 `prepare` 准备材料，实际核对后用 `finish` 验证交付。只要机器原文时按运行指南办理。

## 按需路由

| 请求 | 入口与细则 |
|---|---|
| 转写、字幕、导出 | `cy-transcribe`，多条或字幕读[任务流程](references/tasks.md) |
| 单条或博主分析 | `cy-analyze`，[分析接力](references/tasks.md#agent-接力)或[博主](references/creator.md) |
| 主页视频下载 | `cy-download`，[获取范围与画质](references/creator.md) |
| 结合已授权资料新写口播、改稿、压缩 | `cy-write`，[创作复用](references/creative.md)、[文稿改写](references/content-writing.md) |
| 承意建库、访谈、设置、复盘 | `cy-vault`，[个人知识库](references/personal-vault.md)、[决策](references/decisions.md) |
| 授权归档、编译、创作积累 | `cy-knowledge`，[知识整理](references/knowledge.md)、[创作复用](references/creative.md) |
| 全文检索、关联旧任务 | [搜索](references/search.md)、[组合](references/work.md) |
| 安装、迁移、修复或更新 | [安装](INSTALL.md)、[配置](references/setup.md)、[版本升级](references/runtime.md#版本检查与升级)、[来源](references/sources.md) |
