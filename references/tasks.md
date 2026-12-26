# 完整任务流程与续办

批量、正式留档和已有稿校对读本页。普通视频按[直听](runtime.md)处理。

## 建立与执行任务

`quick` 或 `prepare --astra` 复用可验证旧稿。新素材返回 `needs_listening` 时按下文登记。已有正文用 `--text`。

```powershell
& $dyRun quick '<作品链接、分享文案或本地文件>'
& $dyRun quick '<本地录音.wav>' --evidence '<用户原话>'
```

省略 `--evidence` 时记录默认用途说明。多个输入、主页、合集或需要选范围的链接返回 `needs_scope`、`next_command` 和中文说明，改用下方完整流程。成功时返回任务编号、状态、正文路径、疑点数量和清单路径；缓存沿原流程核对并复用，`reused=true` 时明确告知是旧结果。疑点未生成时 `missing` 标明缺口，数量为 0 不代表没有疑点。任务仍可用原命令续做、校对、导出。

### 登记宿主听稿

对 `listening` 清单逐条按[直听](runtime.md)听完整条原声，再将这一条的听稿写到任务目录的独立 JSON 文件。把该条 `source_sha256` 原样填入，`heard_until` 为实际听到的音轨末尾秒数，`text` 为正文。未听全时禁止登记完整稿。画面没有声音或全程无可辨认语音时，明确说明，不能虚构内容。只有可靠原始时码时才可附 `timing_source` 和 `segments`，每句包含 `start`、`end` 和 `text`，单位秒。默认分句从音轨开头计时，登记时自动加上 `audio_offset`。已有原片时间码时填 `"timebase": "video"`，无需手动平移。`heard_until` 始终从音轨开头计时。

仅博主分析可在听完全程并确认无口播后，用 `"no_speech": true` 代替正文，仍需 `source_sha256` 和 `heard_until`，不要附分句。听不清、未听完或无法播放时保留缺口。

```powershell
& $dyRun attach <task> --item <id> --file '<听稿.json>'
& $dyRun prepare --astra --task <task> --cached-only
```

清单仍有缺项时继续原任务。只在登记完成后校对。不需要校对时用 `deliver <task> --kind raw` 并说明是初稿。

### 统一的 tell_user

任务进入 `needs_listening` 后按待听数量继续，不重复询问已确认的用途。部分交付后状态可能变为 `incomplete`，先看 [resume 返回的动作](continuation.md)，仍有 `listen` 时按剩余清单续听。

更新检查沿用原缓存及会话机制，在 `prepare`、`quick`、`plan`、`plan-text`、`creator plan` 和 `kb context` 的 JSON 中提醒，不再写 stderr。更新按版本对、获取退路按固定话术在同一会话最多提醒一次；命令自己的疑点和等待提示不受影响。会话沿用 `--session-id`／`CY_SESSION_ID`／Codex 线程编号；没有真实会话编号或无法保存去重记录时，程序不能保证跨命令去重；仍按入口要求原样转告 `tell_user`，不虚构会话编号。全局提醒只加入输出，不写入任务话术，避免续做时重复提醒。

```powershell
& $dyRun plan '<链接、分享文案、本地媒体或 TXT 链接清单>'
# 已有文稿；正文不是链接清单：
& $dyRun plan-text '<UTF-8 文稿1.txt>' '<文稿2.txt>'
& $dyRun confirm <task> --purpose transcribe --evidence '<用户实际原话>'
# 分析或改稿时，把用户已给出的具体要求同时传入；不重新询问已明确的目标：
& $dyRun confirm <task> --purpose rewrite --evidence '<用户实际原话>' --instruction '<具体改稿要求>'
# 上面两条 confirm 按实际用途选择其一，分析时 purpose 使用 analyze。
& $dyRun run <task>
# 或仅使用匿名路径（二选一）：
# & $dyRun run <task> --anonymous-only
& $dyRun show <task>
```

`plan` 不获取媒体、不调用语音识别；入口会进行上述可关闭的版本检查。`run --anonymous-only` 不使用已保存的账号或浏览器状态。批量任务逐条隔离失败，保留成功结果和原始序号，交付时说明未成功的条目。明确指令与后续用途回复都可以作为真实 evidence，不需要机械等待第二次确认。`purpose` 为 `transcribe`、`analyze`、`rewrite`、`ingest`、`compile`；分析与改写还需 `--instruction '<实际要求>'`。多个交付目标可记录在 instruction 中，涉及入库时 purpose 选择 ingest 或 compile。

作者主页在 confirm 选择 `--latest N`、`--start YYYY-MM-DD --end YYYY-MM-DD` 或 `--all`。短链解析后才发现是主页时，只补范围。日期含起止日，置顶顺序不代表发布时间。

`--category reference`（默认外部参考）、`benchmark`（明确对标）、`own`（用户明确说明本人原稿）决定素材类别。

输入清单只接受逐行链接或媒体路径，不能嵌套清单。已有普通正文用 plan-text，多条独立文稿按顺序一起传入，统一批次交付；粘贴稿先原样保存 UTF-8 文件再导入。源文稿快照和结果不能被校对覆盖。

`plan-text` 仅接受 UTF-8 `.txt`／`.md`。已有 `.srt` 由 Agent 直接按[字幕处理说明](content-writing.md#批量文字和已有字幕)读取、另存并检查时码，不通过 `plan-text` 假装已支持专用导入。

## Agent 接力

登记听稿或导入后，正常任务进入 `awaiting_review`。媒体任务自动准备[疑点清单](suspects.md)。用 `prepare --astra --task <task>` 复用成功项，按实际能力加 `--images`、`--audio`，完整分析加 `--mode analysis`。先按[共用规则](suite.md)独立通读和交叉核查，实际校对后按[校对单](content.md#校对检查记录)执行 `finish`。它已经登记校对并核对交付，后续分析、改写或编译按原任务目的继续。

以下旧流程保留给手工登记、历史稿和定点核查。`run`、`show` 返回 `results[].suspects` 的文件路径与各类数量，任务级 `suspects` 汇总计数；旧结果可用 `suspects <task>` 补算。先读清单和相关正文，按[三类校对边界](content.md#校对边界)及[当前会话的实际能力](review-capabilities.md)，针对需要的范围用 `prepare-review` 准备材料并实际完成校对；用户明确只看已有材料时加 `--cached-only`，缺失则报告，不联网补取。另存每条正文文件，再依 results 顺序传递多个 `--file`。准备材料不会将任务标记为已校对：

```powershell
& $dyRun register-review <task> --file '<校对1.txt>' --file '<校对2.txt>'
& $dyRun deliver <task> --kind review
# 改稿另存，后续指令作为证据：
& $dyRun register-spoken <task> --file '<口播1.txt>' --file '<口播2.txt>' --evidence '<实际改稿原话>'
& $dyRun deliver <task> --kind spoken
```

文件位于 workspace 内，内容只放正文。命令校验数量、顺序、源文件哈希与版本分离，不生成校对／改写内容；内容质量仍由 Agent 负责。

任务记录中的结果、正文、交付与归档路径相对 workspace 保存，命令输出附带 `workspace`，向用户报告时拼成完整路径。目录改名或移动后用 `init --register` 重新登记，用户输入、知识库目标和发布清单仍按实际路径核对。

其他参考中的 `$dyPython` 可取 doctor 的 `runtime_python`，`$dyBrain` 为 `<skill>\scripts\brain.py`。纯文稿处理尚未安装完整媒体环境时，可用已有 Python 执行 `brain.py --workspace '<实际工作目录>' plan-text ...`，无需安装浏览器。媒体任务默认仍使用上述已登记入口。

每批手工登记也要在任务目录 `checks/校对检查-vN.md` 写明原始序号、版本路径、含标点的全部改动及依据、实看实听范围、未解疑点和缺口。新流程由 `finish` 自动记录。压缩或明显删减时按[文稿改写的“压缩前后对照”](content-writing.md#压缩前后对照)使用 `scripts/compare_text.py` 计算并保存对照。常规处理直接完成，不增加确认轮次。

`deliver --kind raw` 用于明确需要原文的交付。合并稿使用 UTF-8 BOM、Windows 换行，每条一段；来源与日志不混进正文。新版文件以内容哈希区分，旧版保留。

分析稿按用户指定路径保存，未指定时放在 `我的成果/内容分析/<task>/` 下的独立 Markdown 中，再调用 `finish-analysis <task> --file '<分析稿.md>'`。用户已经授权分析而任务 purpose 兼含入库时，在任务目录留分析稿并继续对应入库阶段，不伪造 finish-analysis 的状态。

| 状态 | 接下来做什么 |
|---|---|
| needs_intent | 目标不清时问；已清楚则记录实际指令 |
| confirmed | 执行 run |
| needs_listening | 按 `listening` 逐条听取原片，完成后用 `attach` 登记 |
| awaiting_review | Agent 完成并登记校对 |
| ready_to_deliver | 生成并检查交付文件 |
| awaiting_analysis | 完成分析稿并登记 |
| awaiting_edit | 依当前协作阶段完成样稿或整批改稿 |
| ready_for_ingest / awaiting_compile | 按知识库参考完成成组归档／编译／实际发布 |
| incomplete / failed | 先查 `resume --task <task>`，有待听条目就续听。保留已交付成果和失败原因，实际重试前核对授权 |
| completed / published | 核对实际交付或发布回执，说明未验证部分 |

## 短视频工作台交接

普通 `dy-…` 任务用 `resume --task <task>` 核对进度，再用 `show <task>` 读任务。下表字段取自相应命令的 JSON。相对路径按 `workspace` 解析，交接前核对文件和 SHA-256。

| 需要的材料 | 现有入口 | 工作台读取 |
|---|---|---|
| 本地原片或已缓存的完整作品链接 | `direct '<路径或完整链接>' --cached-only` | `file`、`has_audio`、`duration`。缓存未命中先报告，按授权另取原片 |
| 已登记的口播或校对 TXT | `show <task>` | `delivery.kind` 为 `spoken` 或 `review`，取 `delivery.file`、`sha256`、`numbers`、`complete` 和 `gaps`。纯正文可读 `recovery.working_content` 下对应的 `spoken` 或 `review` 数组中 `state=valid` 的单条文件 |
| 分析 Markdown | `show <task>` | `analysis.file` 和 `analysis.sha256`，核对 `complete`、`gaps` 和 `stale` |
| 原声校对字幕 | `export-srt <task> --reviewed --max-chars 14 --strip-end-punct` | `items[].number/file/sha256/check_cues`，核对 `skipped`、`gaps` 与 `timing`。拆行时间为估算，改写口播需按新录音另做字幕 |

保留任务号、原序号和未覆盖项。部分交付可能返回非零退出码，仍要读取 JSON 核对已生成文件。只复制获准的成果和必要原片到工作台，保留原件，不传整个工作区、任务记录或个人知识库。导出不包含发布授权。

## 复用与导出

续跑先在本地检查成功缓存，符合媒体内容／ID、来源和版本时直接复用，再为未就绪素材联网。用户明确重新识别时，confirm 加 `--retranscribe`，另存版本。

历史语音服务的失败回执仅供追溯。缺少正文时由当前宿主听取原片，保留旧文件。

SRT 用 `export-srt <task>` 从已存时间生成转写初稿字幕，写在识别结果旁，不重新调用识别；原始文本没有时间信息时不能编造 SRT。用途改变可以建立新任务并复用成功缓存，用户真实后续指令已经足以记录用途，不重复问一遍。

```powershell
& $dyRun export-srt <task> --reviewed                                    # 校对版字幕，沿用识别分句时间
& $dyRun export-srt <task> --reviewed --max-chars 14 --strip-end-punct   # 竖屏短视频：短行、去首尾逗号句号
```

校对登记后，`--reviewed` 把已登记的校对稿按字对齐回识别分句，人名、数字等更正进入字幕，时间轴沿用原分句。`--max-chars` 是每条字幕的字数上限（标点不计，4–80），超长句按标点和字数拆成多条，拆分点的时间按字数比例估算；`--strip-end-punct` 去掉每条首尾的逗号、句号等，保留问号和感叹号。这两个参数也可单独用于转写初稿。已初始化工作区的字幕按内容哈希另存到 `我的成果/字幕文件/<task>/`，未初始化的旧工作区沿用原位置，不覆盖旧文件，也不改变任务状态。

只导出 `valid` 状态的校对稿；未登记、登记后又改过、文件缺失或依据过期的条目列在 `skipped`，不用转写初稿顶替，按提示重新登记后再导出。校对稿与识别原文能对上的字不足 60% 时（多半是改写稿或登记错了条目）拒绝沿用时间轴；校对稿或识别原文只有标点、没有文字时记为 `unalignable`。被跳过的条目不影响同批其他条目导出。拆行优先落在标点、引号书名号、语气词之后或常见起词字之前；附近没有这类断点时才按字数拆。英文单词和数字不会被拆开，100,000 这类千分位逗号也不当作断句标点。交付前逐条看 `items[].check_cues`：`mostly_corrected` 表示这条大多是校对改过的字，`fast_reading` 表示读速超过每秒 12 字，二者都要抽查时间是否对齐；`split_by_length` 表示这条与下一条之间按字数硬拆，要看是否拆开了词语；确实拆开时向用户点明是第几条，方便在剪辑软件里手动调整。`dropped_segments` 是校对后已没有文字的原分句。向用户说明拆分时间属于估算，剪映等软件中的显示效果以实际导入为准。

普通 `dy-...` 与博主 `creator-...` 是不同任务：普通 `export-srt`、`archive`、`publish` 等命令不能直接接 `creator-...`。组合处理时检查实际可用的源转写及目标库规则；没有直接入口就由 Agent 按请求准备和核验独立文件，不伪造调用结果。具体见[博主任务组合说明](creator.md#与普通文稿任务组合)。
