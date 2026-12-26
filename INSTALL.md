# 安装承意：给用户和 Agent

**模型要求**　仅支持 Gemini 4、GPT-6.3 Astra 及各自系列的后续版本。请先在宿主中选择模型，再安装 Skill。

承意支持 Windows 和 macOS。两端共用一份源码和依赖清单，工作区、浏览器状态和虚拟环境各自保留在本机。

## macOS

在 Mac 安装 Git、Python 3.12 和含 ffprobe 的 FFmpeg。已装依赖可跳过第一行。首次安装从默认分支取得源码。已有仓库且包含 `scripts/invoke.sh` 时，直接进入该仓库，从 `setup` 开始。

```sh
brew install python@3.12 ffmpeg
git clone https://github.com/SENN-AI/CY-CharmYee.git
cd CY-CharmYee
./scripts/invoke.sh setup --link
./scripts/invoke.sh guide
./scripts/invoke.sh doctor
```

- `setup` 复用已登记工作区，新装默认 `~/CY-CharmYee-Data`。自选位置用 `./scripts/invoke.sh setup --link --workspace "$HOME/承意 工作区"`。请使用源码外的独立目录。登记文件为 `~/Library/Application Support/cy-charmyee/settings.json`。指定 `CY_STATE_DIR` 时后续命令沿用同一环境。
- `setup` 在工作区创建 `.venv`，按锁定版本安装 Python 依赖，将 Chromium 装在 `.local/browsers`，环境检查通过后登记。首次需要联网。安装不会登录或启用收录。`doctor` 应返回 `environment_ready`，只说明本机依赖就绪。
- `--link` 将 `~/.agents/skills/cy-charmyee` 链接到这份源码。自定义发现目录加 `--skills-root "$HOME/.claude/skills"`。有其他同名目标时保留并报错。只开发和测试可以省去 `--link`。宿主是否发现入口需开新会话核对，也可以直接指定本仓库 `SKILL.md`。
- 代码改完，下次调用直接生效。更新前先用 `git status` 确认分支和本地修改，再 `git pull --ff-only`。依赖有变化时重跑 `./scripts/invoke.sh setup`。指南改动需让宿主重读。运行 `./scripts/invoke.sh test` 验证。Mac 不使用 Windows ZIP、`install.cmd` 或 `update --apply`。
- 首次介绍见[引导](references/onboarding.md)。指南中的 `& $dyRun` 在 Mac 上换为 `./scripts/invoke.sh`。从其他目录使用绝对路径，例如 `"$HOME/.agents/skills/cy-charmyee/scripts/invoke.sh" kb context`。

## Windows

可以使用 [GitHub 仓库](https://github.com/SENN-AI/CY-CharmYee)的源码或正式 Release 安装 ZIP。用户不需要预先安装 Python；安装器会尝试准备运行环境。单条视频优先由宿主直接听看，可能上传至宿主，按当前宿主能力直接听写。

1.6.0 起使用承意品牌，安装包名为 `cy-charmyee-windows-v<版本>.zip`，包内根目录及 `bundle.json` 的 `name` 均为 `cy-charmyee`。旧 v1.5.0 资产 `dyb-douyinbrain-windows-v1.5.0.zip` 保留原名；首次跨品牌迁移需运行新安装器，不能通过旧更新器直接安装新品牌包。详见[品牌迁移](references/brand-migration.md)和 [1.6.0 版本说明](docs/releases/v1.6.0.md)。

套件可以处理资料、建立知识库、全文搜索、记录决定与复盘；既有媒体流程继续保留。

首次安装时，承意会先问好，简述内容处理、知识库、个人助手三个方向，再请你选择工作区。完整说明见[首次介绍与自然语言路由](references/onboarding.md)；你只需说想处理什么，不需要记命令。

## 让 Agent 自动安装

把以下内容发给有本地文件和终端能力的 Agent：

```text
请在我的 Windows 电脑安装并启用承意 CY-CharmYee（Skill ID：cy-charmyee）。从 https://github.com/SENN-AI/CY-CharmYee/releases 获取承意安装 ZIP 和对应 SHA-256，或使用我提供的源码；先校验下载包并核对 bundle.json 的 name 为 cy-charmyee。阅读 INSTALL.md，先简短介绍承意。没有已登记或我指定的工作区时，列出可用的 D、E、F 盘和剩余空间，等我选好位置再处理解压、安装和依赖配置。首次从旧 dyb 版本迁移时运行新安装器，沿用已有工作区与自定义安装参数。在当前对话加载安装后的 SKILL.md。抖音登录不是安装前置；只有我明确要求登录、验证或界面排障时才打开可见的抖音浏览器。
```

Agent 可使用已取得的 Release ZIP 或源码根目录；解压后找到同时包含 `SKILL.md` 和 `scripts/install.ps1` 的目录，从该目录执行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\scripts\install.ps1'
```

新装只注册 `cy-charmyee`。转写、分析、下载、改写、归档和个人知识库由[主入口](SKILL.md)按需选择。运行 `scripts/invoke.ps1 guide` 可检查六份内部指南。升级时，已确认归属的旧入口先备份，再保留脚本转发。`suite_members` 只列公开入口，`script_bridges` 列出原有的承意子脚本目录。旧任务和已有授权范围不变。宿主仍显示旧列表时刷新技能或重启宿主，并检查是否另装了其他副本。

## 宿主与模型选择

运行 `doctor` 可查看 `agent.minimum_models` 中的模型要求和 `agent.baseline` 中的回归基线。

安装参数 `-Agent` 只决定安装位置和宿主如何发现 Skill。模型由宿主选择，承意不会自动切换。若 `doctor.agent.active_model` 为空，请在宿主中核对实际型号。

默认 `-Agent auto` 安装到当前用户的 `.agents/skills/cy-charmyee`，检测到已有 Claude 配置时尝试建立对应桥接；已有同名独立安装会保留。所有入口使用相同的核心引擎。安装器的 `-Agent` 参数为 `auto`、`shared`、`deepseek`、`codex`、`claude`、`gemini`、`cursor`、`opencode`、`all` 或 `custom`：

```powershell
# 示例：显式安装到 Codex
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\scripts\install.ps1' -Agent codex

# 指定 Skill 的父目录；此参数覆盖默认位置
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\scripts\install.ps1' -Agent custom -SkillsRoot 'D:\AgentSkills'
```

不传 `-SkillsRoot` 时按所选 Agent 的适配位置安装。`all` 使用共享目录并尝试建立 Claude 桥接；若已有同名独立安装，保留它并按需要单独选择 `-Agent claude` 更新。指定 `-SkillsRoot` 时不额外创建 Claude 桥接。Agent 是否自动发现共享 Skill 还取决于其实际配置，必要时重启或在当前会话直接读取安装后的 `SKILL.md`。请勿把安装适配误报为所有 Agent 的真实运行已经通过验收。

## 自己安装

1. 从 [Release 页面](https://github.com/SENN-AI/CY-CharmYee/releases/latest)下载 `cy-charmyee-windows-v<版本>.zip` 及 `.zip.sha256`，核验 SHA-256 后解压，或者打开仓库源码根目录。
2. 双击 `install.cmd`。首次安装请在提示中输入可用盘符，确认后由安装器自动准备 Python、依赖、FFmpeg 和浏览器运行环境，并设置本机工作目录。网络、权限或系统环境阻断时按实际错误修复。
3. 按安装结果找到 Skill，交给 Agent；如当前 Agent 不自动发现，直接让它读取安装后的 `SKILL.md`，并请它在聊天中介绍功能。
4. 发送音视频或文字给承意。宿主必须能接收声音才能听写。

## 默认位置与配置

- 新工作区由你从可用的 D、E、F 盘中选择，例如 `E:\承意工作区`。同名目录已存在时提供带编号的新目录。不会默认写入系统“文档”，不会自动选择唯一可用盘。已有登记继续原地使用。
- 新工作区打开“开始使用.md”即可找到素材、成果、任务和知识库入口。底层运行目录在首次新建时隐藏，旧目录保留原位。
- 知识库：默认不创建。已有登记配置优先；用户选择个人知识库或明确要求入库时可指定已有库或创建空库，创建空库不代表将历史材料入库。
- 本机设置与安装结果：`%LOCALAPPDATA%\cy-charmyee\settings.json`、`%LOCALAPPDATA%\cy-charmyee\install-result.json`。
- 语音无需配置。旧工作区中的历史凭据不会被用于新任务。

用户指定的已有工作目录或知识库优先，详见[配置与迁移](references/setup.md)。`-StateDirectory` 用于隔离验证，不是正常安装所必需；隔离状态不应覆盖实际安装设置。

## 双端首次验证与回访

Mac 用 `./scripts/invoke.sh`，Windows 在 PowerShell 中用 `& '<安装回执中的 entrypoint>'`，后面依次接以下参数。

1. 用 `guide` 核对入口，再用 `doctor` 查看 `workspace` 和依赖。Windows 安装退出码 2 时先看 `install-result.json`，按提示选择工作区或检查可用盘符，尚未进入此步。
2. 用 `welcome` 查看首次介绍状态。已介绍过的版本只需核对 `readiness`。用 `kb context` 查看收录状态，`not_enabled` 时可以直接处理素材。
3. 用 `direct '<本地视频绝对路径>' --cached-only` 检查原片，再用 `listen '<同一路径>'` 检查音轨。两者都不会听写。请宿主[实际听取](references/runtime.md#单条视频)一段可分享的样例并复述，核对开头和结尾。
4. 回访用 `resume` 查找原任务，再按[续办指南](references/continuation.md)处理。临时直听不会生成任务号，需长期留档时用[完整任务](references/tasks.md)。

## 从承意 1.x 升级

旧版更新器可能拒绝仓库更名后的下载地址。使用[正式版安装包](https://github.com/SENN-AI/CY-CharmYee/releases/latest)与配套校验文件，校验通过后在原 Windows 账户下运行新安装器，沿用原自定义参数和已登记的工作区。旧凭据和缓存保留。旧脚本需要适配听稿登记，见[版本说明](docs/releases/v2.0.0.md)。

## 从旧名称迁移

**旧品牌各版本均需运行一次新安装器，包括已具备更新功能的 1.1.0–1.5.0。** 从承意 1.6.0 包或对应源码根目录执行上方安装命令；保持同一 Windows 用户，沿用自定义的 `-Agent`、`-SkillsRoot` 等参数。已有单套登记无需重新传 `-Workspace` 或 `-StateDirectory`；使用过自定义状态位置的继续传原位置。不要先删除旧安装或工作区。

安装器会发现 `dyb-douyinbrain` 或更早的 `douyin-brain` 登记，沿用原工作目录及其中的凭据和任务，备份原配置与旧 Skill，并将已确认归属的旧主入口和 `dyb-*` 子入口转为仅供旧脚本使用的转发目录。保留旧凭据，不再读取或要求配置语音密钥。

新安装的状态目录为 `%LOCALAPPDATA%\cy-charmyee`；已有 `%LOCALAPPDATA%\dyb-douyinbrain\settings.json` 且没有新登记时沿用旧状态目录。`CY_*` 环境变量优先，旧 `DYB_*` 继续可用。用户工作目录、知识库目录和历史任务 ID 不因改名搬动。旧版更新器校验固定的产品 ID 和 ZIP 名称，首次跨品牌迁移由 Agent 运行新安装器；之后通过承意的 `update --apply` 更新。

如果发现多个不同的工作目录，安装器返回 `needs_workspace_choice` 和候选项。Agent 展示候选项并询问用户选择一次，再用所选路径重新运行；不会自动合并工作目录或任务：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\scripts\install.ps1' -Workspace '<用户选择的工作目录>'
```

## 安装状态和后续使用

查看 `install-result.json` 或安装器输出：

| 状态 | 含义与处理 |
|---|---|
| `needs_workspace_drive` | 展示 `question`，等用户选好后按 `choices` 中对应的完整路径重跑 `-Workspace`。未安装、未注册。 |
| `workspace_drive_unavailable` | 当前没有可用的 D、E、F 盘。接入或腾出数据盘后重试。 |
| `installed` | 本地入口与依赖验证通过，听音能力在实际任务中确认。 |

| `needs_workspace_choice` | 发现多个不同的工作目录；让用户选择候选路径，用 `-Workspace` 重新运行。 |
| `dependencies_pending` | 跳过依赖的隔离测试状态，不能当作完整环境已就绪。 |
| `failed` | 根据 `stage` 和错误处理实际缺项，再核对结果。 |

`local_entry_verified` 表示已验证入口。`doctor` 不进行实际登录或听写。

Agent 在安装后应读取结果指向的 `skill_file`、`runtime_reference` 和 `onboarding_reference`，并使用 `entrypoint welcome` 获取功能介绍、本机准备状态及 `onboarding.due`，不依赖技能列表立即刷新。安装前已在聊天展示简短介绍的，安装完成后才执行 `welcome --acknowledge`；否则先实际展示再登记。安装器终端输出不等于聊天展示，标记也不代表用户读懂。

安装包不携带密钥、浏览器登录态、历史媒体、缓存或任务记录。更新已有安装时保留原安装备份；不要顺带清理用户工作数据。
