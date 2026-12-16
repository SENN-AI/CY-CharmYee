# 首次配置与迁移

## 安装和位置

首次安装或配置前，先按[首次介绍](onboarding.md)在聊天里问好并简述三个方向；用户已有明确目标时介绍后继续该目标。安装器的终端介绍不是聊天展示，也不会自动登记已展示。安装完成后读取结果指向的 `skill_file`，用 `welcome` 核对本机状态；实际展示介绍后再 `welcome --acknowledge`。这只登记展示，不代表用户理解或已授权其他操作。

macOS 走[源码安装](../INSTALL.md#macos)，用 `./scripts/invoke.sh setup --link`，沿用已有登记或使用 `~/CY-CharmYee-Data`，用户指定其他独立目录时传 `--workspace`。通过 `./scripts/invoke.sh guide` 和 `doctor` 核对入口及环境。无需盘符和 PowerShell。

## Windows 安装

使用仓库源码根目录或 Release 安装 ZIP，按 [INSTALL.md](../INSTALL.md) 运行 `scripts/install.ps1`；手动安装可双击 `install.cmd`。默认 `-Agent auto` 使用共享 `.agents/skills`，检测到已有 Claude 配置时尝试桥接，保留同名独立安装；也可选择受支持的 Agent 或通过 `-SkillsRoot` 指定 Skill 父目录。所有入口使用相同核心引擎。自动发现取决于 Agent 的实际配置；当前对话可直接读取安装结果中的 `skill_file`。

安装后只发现 [cy-charmyee](../SKILL.md)。运行主目录的 `scripts/invoke.ps1 guide` 检查 `public_skill`、`modules` 和 `entrypoint`。按用户目标读取对应指南，共用配置、工作目录和介绍状态。安装验证和宿主实际发现分别核对。

安装准备 Python、虚拟环境、FFmpeg、Chromium 及获取工具。听写交给宿主，无需配置语音服务。

沿用已登记工作区。新装未指定目录时先运行 `scripts/install.ps1`。返回 `needs_workspace_drive` 时展示 `question` 和实际可选的 D、E、F 盘及剩余空间。等用户选定后，把 `choices` 中对应完整路径作为 `-Workspace` 重跑。仅一个可用盘也要问。`workspace_drive_unavailable` 表示没有合适的盘，停止安装。不得代选，不用系统文档目录、C 盘或临时目录兜底。用户已明确指定合规路径时不重复询问。`-DataDirectory` 是显式指定的父目录，仅用于用户已选好位置的情况。

新工作区的“开始使用.md”链接素材、成果、任务和独立知识库入口。`workspace` 能刷新清单，`preserved` 表示保留手改页面，`skipped` 表示跳过异常任务。已有任务不搬动。按需保存的分析、博主研究放到“我的成果”对应目录。默认不建库。创建空库不授权收录历史任务；已有库按其现行规则和入口使用，不能覆盖已有内容。

新安装的非秘密位置设置在 `%LOCALAPPDATA%/cy-charmyee/settings.json`；已有旧品牌登记时可继续使用 `%LOCALAPPDATA%/dyb-douyinbrain`。实际状态目录由安装回执及 `CY_STATE_DIR`（兼容 `DYB_STATE_DIR`）确定，结果见同目录 `install-result.json`。程序与工作数据分开，换电脑时重新安装并配置，不沿用其他电脑的登录状态或凭据。

同一 Windows 用户从 `dyb-douyinbrain` / `douyin-brain` 迁移时，安装器发现单套旧设置后沿用原 workspace 和任务，保留旧凭据，备份原配置与旧 Skill，为旧主入口和已确认归属的子脚本保留转发。发现多个不同 workspace 时返回 `needs_workspace_choice` 与候选项：向用户展示并询问一次，再用所选 `-Workspace` 重跑；不要自动合并数据。首次迁移与命名对照见[品牌迁移](brand-migration.md)，操作见 [INSTALL.md](../INSTALL.md#从旧名称迁移)。

## 指定工作目录或知识库

安装器接受 `-Workspace` 和 `-Vault`；用户明确给出路径时使用实际路径。已有库不要通过创建新库参数覆盖，按目标库规则操作。需要独立的新库时可使用 `-CreateVault`：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\scripts\install.ps1' -Workspace 'D:\MyBrain' -Vault 'D:\MyKnowledge'
# 为明确指定的新目录创建空库：
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\scripts\install.ps1' -Workspace 'D:\MyBrain' -Vault 'D:\NewKnowledge' -CreateVault
```

如只调整现有 workspace 的知识库，先读取目标库现行规则，再使用安装后入口的 `init`。不要因缺少某个约定文件擅自改造既有库；新库与现有库分别按[知识库适配](knowledge.md)处理。

## 登录

抖音登录不是安装前置。常规获取在后台尝试公开素材并报告实际原因；普通登录按钮不能证明必须登录。只有用户明确要求登录、验证或界面排障时使用对应系统入口的 `login`，由用户在可见的项目专用浏览器完成登录或验证码。`doctor` 只检查本地依赖和登记，不登录，也不能证明宿主实际听到了原声。实际可用性以用户选择的任务结果为准。

## 个人知识库

可选的个人知识库 提供对话建档、模块增配与正常任务中的主动积累，见[个人知识库指南](personal-vault.md)。安装本身不启用收录；开启时选定工作区或当前 Agent 范围，沿用已有权威档案，创建新的轻量库才使用模板。

## 知识库入口

已有受控发布入口时，只有 workspace 配置的 `assistant_root`、知识库路径与入口职责实际匹配才能使用 `publish`。其他电脑不要求安装个人助手；遵循目标库现有入口，新建轻量库按其规则写入并用 `record-publication` 读回核对。详情见 [knowledge.md](knowledge.md)。

## 迁移与隔离

安装包不包含工作数据、历史媒体、缓存、浏览器登录状态或凭据。换电脑后重新安装并检查宿主是否支持听音；抖音登录仅在用户明确要求时进行。`-StateDirectory` 供隔离测试使用，正常安装不需要；隔离结果不能证明真实用户目录已配置。

依赖来源与许可见 [sources.md](sources.md) 和项目的 [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)。
