<div align="center">
  <img src="assets/hero.png" alt="承意 · CY-CharmYee：承你所想，会你所意" width="100%">
  <h1>承意 · CY-CharmYee</h1>
  <p>承你所想，会你所意。</p>
  <p>在你电脑上运行的个人知识与决策伙伴。</p>
</div>

[![CI](https://github.com/SENN-AI/CY-CharmYee/actions/workflows/check.yml/badge.svg)](https://github.com/SENN-AI/CY-CharmYee/actions/workflows/check.yml)
[![License](https://img.shields.io/github/license/SENN-AI/CY-CharmYee)](https://github.com/SENN-AI/CY-CharmYee/blob/main/LICENSE)
[![Release](https://img.shields.io/github/v/release/SENN-AI/CY-CharmYee)](https://github.com/SENN-AI/CY-CharmYee/releases/latest)

> [!IMPORTANT]
> **模型要求**　仅支持 Gemini 4、GPT-6.3 Astra 及各自系列的后续版本。
> 由当前宿主听写音视频。无需独立语音模型、额外语音账号或预先导出音频文件。

在你电脑上运行的个人知识与决策伙伴，把你看到、听到、经历的变成随时能查的资料，做决定时调出相关依据，事后陪你复盘。

资料可以来自链接、音视频、已有文稿和日常对话；视频文稿只是资料入口之一。你可以建立或接入知识库，搜索转写稿、校对稿和知识库索引中的页面（含决策记录），记录重要决定，并在复盘时回看预期与实际。已登记的外部个人画像只读引用，新了解到的情况可记入承意自己的知识库并标注来源。

既有媒体流程和版本记录仍可查：[校对版字幕](docs/releases/v1.8.0.md)、[生活、工作、学习知识库](docs/releases/v1.7.0.md)、[品牌迁移](references/brand-migration.md)及[恢复与复用](references/continuation.md)。

日常只要叫“承意”，直接说目标。在 Codex 里输入 `$`，本套工具只有 **`$cy-charmyee`** 一个入口。宿主根据你的原话和已有材料选择所需步骤。

| 你可以这样说 | 承意会怎样处理 |
|---|---|
| 这条视频讲了什么 | 听看原片，先给要点 |
| 把录音转成文字，再压成一分钟口播 | 保留逐字稿，另写精简版 |
| 只看这个博主的标题，别下载视频 | 用标题研究选题，说明样本范围 |
| 只下载这个主页的前十条 | 保存原片和发布文案，报告实际结果 |
| 接着改上次那篇口播 | 先定位上次成果，保留你的手改 |
| 查找承意里的旧决定，把这次复盘归档 | 查资料，按授权范围整理并核对保存结果 |

具体分流见[承意入口](SKILL.md)。旧脚本与任务记录的兼容方式见[迁移说明](references/brand-migration.md)。

![从素材到交付的流程](assets/workflow.svg)

## 能做什么

### 资料入口

抖音链接、分享文案、作者主页、本地音视频和已有文稿都能成为资料入口。可转写、校对、分析或改写；机器原稿和校对稿分开保留。博主分析、批量下载和字幕处理等媒体能力见[博主任务指南](references/creator.md)及上方版本说明。

### 知识库

单条视频直接用原片听写、分析或改稿，按需要回听疑点。完整稿件校对先独立通读原稿，再对照程序疑点和可用的音画证据，最后核对改动与交付。详见[两轮校对流程](references/runtime.md)。支持[项目词库](references/lexicon.md#项目词库)和[分级疑点](references/suspects.md)。实际看图、回听、确认改动和标疑由当前 Agent 负责。已授权的工作知识库还可[整理账号研究，检索历史口播与明确反馈](references/creative.md)。

可以在[已有知识库中按目录只读查阅](references/creative.md)，无需迁移或启用自动收录。建立或接入知识库后，可在已开启的范围内查找资料、积累明确的新事实和可复用成果、整理主题；新建库不会自动扫描历史任务。`search <词>` 可搜索转写稿、校对稿和知识库索引中的页面（含决策记录），按相关程度返回出处与片段。个人资料若登记为外部画像，只读引用；新增情况记入承意自己的知识库并标注来源。详见[个人知识库指南](references/personal-vault.md)和[全文搜索说明](references/search.md)。

新建和收录知识页时，承意会按项目、工具、流程或问题[自动命名](references/knowledge.md#新建与收录命名)，例如“画板工具：批量导出图标”。保留指定名称和已有页面路径。可以用 `kb name` 预览标题和文件名。

[知识库体检、关联与治理](references/governance.md)支持只读检查、逐篇预览与模拟导航覆盖率。明确授权后，支持本地受管库的备份、局部写入、断点续办、验证与回滚。已有外部库遵循其写入规则。

[同步预检](references/sync.md)只需一个本地知识库和飞书。macOS 与 Windows 共用同一套接口，保留本地换行和编码标记。历史依据展示摘录和短编号，校验数据集中在末尾。承意在本机核对快照、编号与冲突，准备核准的追加片段。实际传输交给已授权的同步程序。

已有库可按需开启[本机增量索引](references/search.md#可选的本机增量索引)。普通调用时检查指定目录，新增笔记可直接搜索。支持自定义目录方向和当前导航，完整标题或文件名优先。只想查询已有索引时用 `search <词> --read-only`，在内存中检索知识页，不刷新知识库或正式缓存。自动检索与保存聊天、成果的授权相互独立。

### 决策

可以问「这个方法我只是看过，还是用过？当时为什么选它，后来效果如何？」承意按主题和场景列出[个人经历与复盘](references/decisions.md#个人经历与复盘)，区分本人明确记录、旧文线索和未核实信息。验证未达到预期、后续放弃和换场景再用都可分别记录。

已有库可[按方向指定决策目录](references/decisions.md#自定义决策目录)。用 `decide routes` 核对目标，用 `kb history` 预览[历史依据](references/decisions.md#核对历史依据)。本人引文、已有确认和项目日志分别展示。助手整理的摘要不能替代本人原话。

每个决定可保存为知识库对应方向下的一份记录，写下问题、选项、选择、理由、预期、复盘日期和状态。到了复盘日期，下次你在对话里用承意时，Agent 会在开头提醒一次；承意不在后台运行，没开对话时不会提醒。复盘追加“预期和实际差在哪”“下次保持什么”“改进什么”。做新决定时可以先调出相关旧决定和资料；还没有知识库时，会引导你建立一个，空库也可以。详见[决策记录说明](references/decisions.md)。

安装后可以直接跟 Agent 说：

> 把这个抖音链接转成逐字稿，校对人名和数字，只交稿，不入库：［链接］

> 分析这个博主可访问的全部作品，按时间讲清选题和内容怎么变化：［主页链接］

> 把这条视频转成字幕，校对人名和数字后导出，每行不超过 14 个字、去掉句尾标点：［链接］

> 帮我建立个人知识库，从工作方向开始；把这份原文和校对稿存下来：［素材］

> 搜一下我以前关于“换岗”的转写稿、校对稿、知识页和决定，列出出处和片段。

> 记下这个决定：问题是……选项是……我选……理由是……我预计……在……复盘。

> 复盘上次换岗的决定，比较预期与实际，再记录下次保持什么和要改进什么。

> 我要决定是否换岗，先找出相关旧决定和知识库资料，再跟我一起梳理选项。

首次使用时，承意只介绍三个方向。说“展开全部功能”可查看更多例子。只发单条作品时先概括要点。主页缺少目标或范围时才追问。分析会先在聊天中给结论、例子和范围，转写或改稿会先给正文或标明节选，再附完整文件。详见[首次介绍](references/onboarding.md)和[套件路由](references/suite.md)。

## 安装

需要 Windows 或 macOS、网络和能操作本地文件、终端的 Agent。听写需要宿主支持声音输入。仅安装 Skill 不会给纯文字宿主增加听音能力。

### 在 Mac 上运行与开发

从包含 Mac 入口的 Git 分支检出源码，在仓库根目录执行以下命令。已有 Python 3.12、FFmpeg 和 ffprobe 时跳过第一行。

```sh
brew install python@3.12 ffmpeg
./scripts/invoke.sh setup --link
./scripts/invoke.sh doctor
```

开发时直接改这份源码。`./scripts/invoke.sh test` 运行测试。首次配置、工作区选择和换机拉取见 [macOS 指南](INSTALL.md#macos)。

### Windows 方式一：交给 Agent

把下面这段发给 Agent。它可以从[官方 Release](https://github.com/SENN-AI/CY-CharmYee/releases/latest)获取承意安装包，也可以使用你提供的源码目录：

```text
请在我的 Windows 电脑安装并启用承意 CY-CharmYee（Skill ID：cy-charmyee）。从 https://github.com/SENN-AI/CY-CharmYee/releases/latest 获取承意安装 ZIP 和对应 SHA-256，或使用我提供的源码根目录；核对 bundle.json 的 name 为 cy-charmyee。阅读 INSTALL.md，先简短介绍承意，校验安装包。新装时列出可用的 D、E、F 盘和剩余空间，等我选定再安装并配置依赖，并在当前对话加载安装后的 SKILL.md。沿用已有工作区，不另建一套任务或凭据；旧 dyb 版本首次迁移请运行新安装器。抖音登录不是安装前置；只有我明确要求登录、验证或界面排障时才打开可见的抖音浏览器。
```

### Windows 方式二：自己安装

1. 从[官方 Release](https://github.com/SENN-AI/CY-CharmYee/releases/latest)下载 `cy-charmyee-windows-v<版本>.zip` 和对应校验文件，核验 SHA-256 后解压；也可使用仓库源码根目录。1.6.0 起的包内根目录和产品 ID 均为 `cy-charmyee`，历史 `dyb-*` 包保留原名。
2. 双击 `install.cmd`。安装器会尝试自动准备 Python、运行依赖、FFmpeg 和浏览器环境。
3. 让 Agent 读取安装后的 `SKILL.md`，然后直接发送素材和要求。首次使用时它会介绍功能并检查本机状态。
4. 发送素材和目标。只要答案就直接问，需要逐字稿时明确说“听完整段并转成文字”。

首次安装由你选择数据盘，例如 `F:\承意工作区`。没有可用的 D、E、F 盘就暂停，不回退到“文档”。升级沿用已登记的位置。

打开“开始使用.md”可找到“我的素材”“我的成果”“我的任务”和“知识库入口.md”。可直接发文件或路径。需要另存时告诉承意，正式任务的文稿、字幕和报告可从分类目录或清单找回。知识库单独设置，默认不开启。

安装参数、工作目录和状态说明见[安装指南](INSTALL.md)。

### 更新已有 Windows 安装

**从官方 1.x 升级到 2.0**　旧版更新器可能只接受更名前的仓库地址。请从[正式发行页](https://github.com/SENN-AI/CY-CharmYee/releases/latest)下载并校验新包，在原账户下运行新安装器，继续使用原工作区。依赖自动语音识别的脚本请先读[不兼容变更](docs/releases/v2.0.0.md)。

**从 `dyb-douyinbrain` 切换到承意也需要运行一次新安装器。** 下载并校验承意安装包后，让 Agent 使用其中的 `scripts/install.ps1`，沿用原 Windows 用户及自定义安装参数。安装器会查找已有登记；找到单一工作区时自动复用，存在多个时再选择。旧版更新器固定校验旧包名与产品标识，即使是已有更新功能的 1.1.0–1.5.0，也不能直接通过旧 `update --apply` 跨品牌升级。完成本地 `doctor` 与功能检查后，重新读取安装后的 `SKILL.md`，或开启新会话。

旧名称 `dyb-douyinbrain`、`dyb-*` 和更早的 `douyin-brain` 仅保留已有 PowerShell 脚本的转发。迁移保留已登记的工作目录、Key 和任务，并备份被替换的程序与配置；发现多个不同工作目录时列出候选项，不会自动合并。详见[安装与迁移说明](INSTALL.md)。

完成迁移后，新任务会检查最新正式版，有新版时提醒，不会擅自安装。需要更新时可以说“使用承意更新自己”，或在支持的宿主中调用 `$cy-charmyee 更新`。Agent 会在你明确要求后验证官方包并更新。检查暂时无法联网时不会阻断原任务；下载素材需要网络，音视频处理遵循当前宿主的联网与隐私设置。详见[升级步骤](docs/RELEASING.md#已有用户如何升级)。

## 如何听视频

本地文件只按需要读取声音。分享链接先取原片，分段把声音交给当前 Agent，全程无需另外的识别模型。没有实际听到的部分会明确标出来。出现传输限制时只重试缺失区间。有可靠时码才导出精确字幕。批量或正式留档按[任务说明](references/tasks.md)操作。

## 支持的模型与安装入口

承意仅支持 Gemini 4、GPT-6.3 Astra 及各自系列的后续版本。以 **GPT-6.3 Astra** 为开发和回归基线，保留两轮校对、证据核查、项目隔离和授权检查。后续模型沿用[同一套回归标准](docs/RELEASING.md#升级-agent-模型)。

安装参数 `-Agent` 只决定安装位置和宿主如何发现 Skill。模型由宿主选择，承意不会自动切换。若 `doctor.agent.active_model` 为空，请在宿主中核对实际型号。

| Agent 或方式 | 安装选择 | 说明 |
|---|---|---|
| 自动选择 | `auto` | 默认共享 `.agents/skills`；检测到已有 Claude 配置时尝试桥接，保留同名独立安装。 |
| 共享 Skill 目录 | `shared` | 适合读取共享目录的 Agent。 |
| DeepSeek Harness | `deepseek` | 提供安装适配。 |
| Codex | `codex` | 提供安装适配。 |
| Claude Code | `claude` | 提供安装适配。 |
| Gemini CLI | `gemini` | 提供安装适配。 |
| Cursor | `cursor` | 提供安装适配。 |
| OpenCode | `opencode` | 提供安装适配。 |
| 全部或自定义 | `all`／`custom` | 使用共享目录并尝试 Claude 桥接，或通过 `-SkillsRoot` 指定目录。 |

使用方法和 `-Agent` 示例见 [INSTALL.md](INSTALL.md)。

## 数据与限制

媒体和工作区数据默认保存在本机。当前宿主可能接收你交给它的音视频内容。仅允许本地处理时要求宿主确认支持离线输入。详情见[运行限制](docs/limits.md)。

## 开源与贡献

承意自有代码由 [ScarfaceAI](https://github.com/ScarfaceAI) 以 [MIT License](LICENSE) 发布。安装时使用的第三方组件遵循各自许可证，见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)；来源与历史见 [references/sources.md](references/sources.md)。欢迎阅读[贡献指南](CONTRIBUTING.md)、[维护与发布指南](docs/RELEASING.md)和[安全说明](SECURITY.md)。
