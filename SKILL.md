---
name: cy-charmyee
description: 在用户提供抖音作品、主页、分享文案或本地音视频并需要组合处理、用途分流时使用。也用于承意 CY-CharmYee 的安装、诊断、更新、任务续办和已启用的承意知识检索或复盘。单项优先用对应 cy 子 Skill。普通聊天、无关写作、剪辑和通用决策不触发。
license: MIT
---

# 承意 · CY-CharmYee

仅支持 Gemini 4、GPT-6.3 Astra 及各自系列的后续版本。

首次安装或首次自我介绍，第一条可见消息先说“你好，我是承意。承你所想，会你所意。”，再按[首次介绍](references/onboarding.md)简述三个方向。

用本目录 `scripts/invoke.ps1`，先读[共用规则和校对入口](references/suite.md)。按用户要的成品选路线，能直接做就开始。

- 单条视频按[直听](references/runtime.md)用 `listen --emit`，将声音传给宿主，听到后再回答。已有文稿按需校对。批量、字幕或分析看[任务](references/tasks.md)。主页研究或下载看[博主](references/creator.md)。
- 写稿看[改写](references/content-writing.md)，复用历史、选题去重和反馈看[创作](references/creative.md)。
- 归档看[知识整理](references/knowledge.md)，建库看[个人知识库](references/personal-vault.md)，查旧稿看[搜索](references/search.md)，复盘看[决定](references/decisions.md)。
- 跨任务看[组合](references/work.md)，中断看[续办](references/continuation.md)。安装、配置、更新分别看[安装](INSTALL.md)、[设置](references/setup.md)、[运行](references/runtime.md)。
