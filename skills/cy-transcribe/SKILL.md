---
name: cy-transcribe
description: 在用户要求提取、校对或导出抖音作品、本地音视频的逐字稿、字幕时使用。明确调用承意也可校对现成文字和字幕。剪辑、下载、创作和无关写作由各自入口处理。
license: MIT
---

# CY-transcribe · 转写与校对

先运行 `& '<当前子 Skill>/scripts/invoke.ps1' guide`。成功后读取 JSON 的 `references.suite`，失败或非零退出报告并停止，不猜共享路径。后续命令用此入口透传。

单条读 `references.runtime`、`references.content` 和共享目录的 `references/review-capabilities.md`。执行 `prepare`，逐条核查并填写校对单，执行 `finish`，核对版本与实际交付。无需加载总入口。

已有文字不识别。SRT 另存并保留未要求更改的结构，读 `references/content-writing.md`。批量或字幕导出读 `references/tasks.md`，校对字幕用 `export-srt --reviewed`。只要机器原文则标明未校对。
