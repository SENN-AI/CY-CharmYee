---
name: cy-transcribe
description: 在用户要求提取、校对或导出抖音作品、本地音视频的逐字稿、字幕时使用。明确调用承意也可校对现成文字和字幕。剪辑、下载、创作和无关写作由各自入口处理。
license: MIT
---

# CY-transcribe · 转写与校对

先用本目录 `scripts/invoke.ps1 guide`，失败即报错停止。成功后读返回的 `references.suite`，后续通过同一入口执行。单条视频按 `references.runtime` 用 `listen --emit` 把原声逐段传给宿主并听写，无需预先分离音轨。批量、字幕导出看 `references.tasks`，校对版用 `export-srt --reviewed`。已有 SRT 按共享目录 `references/content-writing.md` 另存并保留原时码。
