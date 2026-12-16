# 项目事实来源

- 产品能力和实际行为以本仓库 `scripts/` 的实现、运行结果及相关测试为准；`SKILL.md` 是 Agent 使用入口，`references/` 存放按需操作细节。
- Windows 安装参数以 `scripts/install.ps1` 为准，macOS 通过 `scripts/invoke.sh` 调用 `scripts/mac.py` 从 Git 源码运行，安装及用户使用说明为 `INSTALL.md`、`README.md` 与 `docs/`。涉及行为变更时同步相应文档。
- 当前本机 workspace 和知识库以用户设置和工作目录中的配置为准；安装状态以本机实际的 `install-result.json`、`settings.json` 和运行结果为准。公开源码不包含用户工作数据和密钥。
- 原声按 `references/runtime.md` 传递。听写由当前宿主完成，能否听到以实际收到的音频为准。
- 自有代码许可看 `LICENSE`，第三方组件、来源与许可看 `THIRD_PARTY_NOTICES.md` 和 `references/sources.md`。旧版历史只能说明来源，不能代替对公开版实际文件的检查。
- 测试、Release 构建和真实运行分别报告实际证据；本地安装或 `doctor` 成功不能证明当前会话实际听到原声，也不能代替抖音登录或其他 Agent 会话验收。
- 维护流程见 `docs/RELEASING.md`；版本由 `VERSION`、对应的 `docs/releases/v<版本>.md`、`CHANGELOG.md` 与 `bundle.json` 一致记录。GitHub `main` 及 `v*` 规则定义保存在 `.github/rulesets/`，生效状态以 GitHub API 为准。
- Windows 安装版自更新的发布来源固定为本项目官方 GitHub Release，代码在 `scripts/updates.py` 与 `scripts/release_assets.py`；用户更新不等于维护者发布。
