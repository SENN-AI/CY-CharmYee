from __future__ import annotations

import argparse
import importlib.util
import shutil
import sys
from pathlib import Path

from . import media, vault, workflow, content, setup, review
from . import creator_cli, onboarding, work, continuation, personal_vault_cli, subtitles, lexicon
from . import quick, messages, selftest, search, decisions, proof, astra
from .identity import ENTRYPOINT
from .common import ROOT, RESOURCE_ROOT, SKILL_ROOT, config


def doctor() -> dict:
    checks = {name: bool(shutil.which(name)) for name in ("ffmpeg", "ffprobe")}
    checks["playwright"] = importlib.util.find_spec("playwright") is not None
    checks["yt_dlp"] = importlib.util.find_spec("yt_dlp") is not None
    checks["chromium"] = False
    if checks["playwright"] and (ROOT / ".local/browsers").is_dir():
        from playwright.sync_api import sync_playwright
        with sync_playwright() as driver:
            executable = Path(driver.chromium.executable_path)
            checks["chromium"] = executable.is_file() and executable.resolve().is_relative_to(
                (ROOT / ".local/browsers").resolve())
    cfg = config()
    from export_sync import inspect
    installation = inspect(ROOT, SKILL_ROOT)
    assistant = Path(cfg["assistant_root"]) if cfg.get("assistant_root") else None
    return {"status": "environment_ready" if all(checks.values()) else "environment_incomplete",
            "agent": astra.profile(), "workspace": str(ROOT), "resource_root": str(RESOURCE_ROOT), "checks": checks,
            "installation": installation, "transcription": "current_host",
            "login_status": "not_checked_by_doctor", "vault_root": cfg.get("vault_root"),
            "native_vault_entry_present": bool(assistant and (assistant / "scripts/vault.py").is_file()),
            "entrypoint": str(SKILL_ROOT / ENTRYPOINT), "runtime_python": sys.executable,
            "execution_route": {"mode": "bundled_local_engine",
                                "single_video": "listen", "asr_provider": "current_host",
                                "external_speech_service": False,
                                "browser_role": "douyin_login_and_media_acquisition_only",
                                "acquisition": "anonymous_browser_then_public_share_then_existing_profile",
                                "acquisition_headless": True, "computer_use_required": False,
                                "review_capabilities": "reported_from_current_agent_tools_not_agent_name",
                                "web_transcription_fallback": False},
            "onboarding": onboarding.status(ROOT),
            "next": "用 listen 交给当前宿主，只有收到并听到声音才可转写"}


def parser() -> argparse.ArgumentParser:
    root = messages.ArgumentParser(description="cy-charmyee：需求路由、原文留底、校对与口播、知识归档")
    sub = root.add_subparsers(dest="command", required=True)
    creator_cli.add_parser(sub)
    proof.add_parser(sub)
    astra.add_parser(sub)
    work.add_parser(sub)
    continuation.add_parser(sub)
    personal_vault_cli.add_parser(sub)
    lexicon.add_parser(sub)
    decide = sub.add_parser('decide', help='记录决定、复盘及查找相关资料')
    decision_commands = decide.add_subparsers(dest='decide_command', required=True)
    decision_commands.add_parser('routes', help='只读核对决定目录、方向和写入模式')
    decision_commands.add_parser('new').add_argument('--file', type=Path, required=True)
    decision_list = decision_commands.add_parser('list')
    decision_list.add_argument('--due', action='store_true', help='只列到期未复盘的决定，仍列出待修正文件')
    decision_list.add_argument('--domain', help='生活、工作、学习或 life、work、learning')
    decision_review = decision_commands.add_parser('review')
    decision_review.add_argument('decision', help='决定的 ID、库内路径或唯一标题')
    decision_review.add_argument('--file', type=Path, required=True)
    decision_commands.add_parser('related').add_argument('--query', required=True)
    find = sub.add_parser('search', allow_abbrev=False, help='搜索机器原稿、校对稿和已开启方向的知识库页面')
    find.add_argument('terms', nargs='+', help='多个词用空格分开，全部命中才返回')
    find.add_argument('--limit', type=int, default=10, help='结果条数，默认为 10，上限为 50')
    find.add_argument('--kind', choices=tuple(search.KINDS), help='只搜索指定类型')
    find.add_argument('--read-only', action='store_true', help='仅在内存中检索已授权知识页，不刷新索引或缓存')
    find.add_argument('--rebuild', action='store_true', help='从当前文件重建本地搜索缓存')
    sub.add_parser("doctor")
    sub.add_parser('workspace', help='刷新中文工作区清单，保留手工编辑过的页面')
    welcome = sub.add_parser('welcome', help='显示功能与首次使用引导，不调用语音识别')
    welcome.add_argument('--full', action='store_true', help='展开全部功能、例子和交付物')
    welcome.add_argument('--lang', choices=('zh', 'en'), default='zh')
    welcome.add_argument('--acknowledge', action='store_true', help='仅在 Agent 已在聊天展示介绍后记录；不代表用户已理解')
    sub.add_parser("login", help="用户明确要求后登录抖音")
    attach = sub.add_parser('attach', help='给已听完的普通或博主任务登记宿主转写稿')
    attach.add_argument('task')
    attach.add_argument('--item', required=True)
    attach.add_argument('--file', type=Path, required=True)
    check = sub.add_parser('selftest', help='用本机样本分别探测 4 种获取方式，不调用识别')
    sample = check.add_mutually_exclusive_group()
    sample.add_argument('--sample', action='append', default=[], help='添加自己的公开作品链接，最多保存 2 条')
    sample.add_argument('--clear-samples', action='store_true', help='清空本机自检样本，本次不探测')
    sub.add_parser('listen', help='按时间窗把音视频原声交给当前 Agent')
    direct = sub.add_parser('direct', help='只取一条原视频交给当前 Agent 直接听看，不拆音轨或调用识别服务')
    direct.add_argument('video')
    direct.add_argument('--cached-only', action='store_true', help='只用本地文件或已经核对的原视频缓存')
    inspect = sub.add_parser("inspect-source", help="只检查单条视频链接或本地素材获取，不调用语音识别")
    inspect.add_argument("inputs", nargs="+")
    inspect.add_argument("--anonymous-only", action="store_true", help="不使用已保存的账号或浏览器状态")
    inspect.add_argument('--download-audio', action='store_true', help='下载素材并验证新音轨；仍不调用语音识别')
    evidence = sub.add_parser("prepare-review", help="按当前 Agent 的实际能力准备画面／音轨，准备不等于已校对")
    evidence.add_argument("task")
    evidence.add_argument("--images", action="store_true", help="当前 Agent 有可用的图片查看及理解工具")
    evidence.add_argument("--audio", action="store_true", help="当前 Agent 有可用的音频输入／听音工具")
    evidence.add_argument("--item", type=int, help="任务成功结果中的序号，从 1 开始")
    evidence.add_argument("--start", type=float, default=0, help="原视频时间，单位秒")
    evidence.add_argument("--end", type=float, help="原视频结束时间，单位秒；帧图包含恰好位于结束点的帧")
    evidence.add_argument("--every-frame", action="store_true", help="提取指定范围全部视频帧，仍须 Agent 实际逐帧查看")
    evidence.add_argument("--max-frames", type=int, default=120)
    evidence.add_argument('--cached-only', action='store_true', help='只使用已有音画缓存；缺失时报告，不联网补取')
    plan = sub.add_parser("plan", help="创建待确认任务，不下载、不调用识别")
    plan.add_argument("inputs", nargs="+")
    fast = sub.add_parser('quick', help='一条作品链接或一个本地文件直接出稿，沿用现有任务与缓存')
    fast.add_argument('inputs', nargs='+')
    fast.add_argument('--evidence', default='', help='用户原话；省略时记录 quick 默认用途说明')
    confirm = sub.add_parser("confirm", help="记录用户本次明确选择")
    confirm.add_argument("task")
    confirm.add_argument("--purpose", choices=workflow.PURPOSES, required=True)
    confirm.add_argument("--evidence", required=True, help="用户确认用途的实际原话")
    scope = confirm.add_mutually_exclusive_group()
    scope.add_argument("--latest", type=int)
    scope.add_argument("--all", action="store_true")
    scope.add_argument("--start", help="日期范围起点 YYYY-MM-DD")
    confirm.add_argument("--end", help="日期范围终点 YYYY-MM-DD")
    confirm.add_argument("--instruction", default="")
    confirm.add_argument("--category", choices=["reference", "benchmark", "own"], default="reference")
    confirm.add_argument("--retranscribe", action="store_true", help="用户明确要求重新识别，另存新版本")
    run = sub.add_parser("run")
    run.add_argument("task")
    run.add_argument('--anonymous-only', action='store_true', help='获取素材时不使用已保存的账号或浏览器状态')
    run.add_argument('--saved-scope', action='store_true', help='只处理 jobs.json 已保存的作品，不重新发现输入或主页')
    offline = sub.add_parser('reanalyze', help='基于普通任务的已有文稿建立独立离线分析')
    offline.add_argument('task')
    offline.add_argument('--instruction', required=True)
    redisplay = sub.add_parser('redisplay', help='用本地模型原文重算数字与间距，另存新版本')
    redisplay.add_argument('task')
    redisplay.add_argument('--numbers', choices=('on', 'off'), help='开启或关闭数字转换；省略时沿用当前配置')
    redisplay.add_argument('--spacing', choices=('on', 'off'), help='开启或关闭间距；省略时沿用当前配置')
    sub.add_parser('suspects', help='按当前词库和记忆重算所有结果的疑点，不改原稿').add_argument('task')
    for name in ("show", "preview"):
        sub.add_parser(name).add_argument("task")
    srt = sub.add_parser("export-srt", help="用已存的识别分句时间导出字幕，不调用识别")
    srt.add_argument("task")
    srt.add_argument("--reviewed", action="store_true", help="改用已登记的校对稿文字，沿用识别分句时间")
    srt.add_argument("--max-chars", type=int, help="每条字幕最多几个字（标点不计）；超出时按标点和字数拆开，时间按字数比例估算")
    srt.add_argument("--strip-end-punct", action="store_true", help="去掉每条字幕首尾的逗号、句号等，保留问号和感叹号")
    finish = sub.add_parser("finish-analysis")
    finish.add_argument("task")
    finish.add_argument("--file", type=Path, required=True)
    publish = sub.add_parser("publish")
    publish.add_argument("task")
    publish.add_argument('--stage-only', action='store_true', help='在工作区准备独立暂存包，不写入目标库')
    publish.add_argument("--page", action="append", type=Path, default=[])
    publish.add_argument("--target", action="append", default=[])
    publish.add_argument("--expected-sha256", action="append", default=[],
                         help="每页对应一个值；新增页填 -，更新页填读取原页时的 SHA-256")
    init = sub.add_parser("init", help="配置工作目录及已有或新建的知识库")
    init.add_argument("--vault", type=Path)
    init.add_argument("--create-vault", action="store_true")
    init.add_argument("--assistant", type=Path)
    init.add_argument("--register", action="store_true")
    sub.add_parser("plan-text", help="将一条或多条已有文稿原样快照，不调用 ASR").add_argument("file", type=Path, nargs="+")
    for command in ("register-review", "register-spoken"):
        edit = sub.add_parser(command, help="登记 Agent 已实际完成的独立正文")
        edit.add_argument("task")
        edit.add_argument("--file", action="append", type=Path, required=True)
        edit.add_argument("--evidence", default="")
        edit.add_argument('--item', action='append', help='按此顺序仅登记这些成功素材，保留其他条目的有效成果')
    deliver = sub.add_parser("deliver", help="按原顺序合并正文，每条一段")
    deliver.add_argument("task")
    deliver.add_argument("--kind", choices=["review", "spoken", "raw"], default="review")
    archive = sub.add_parser("archive", help="准备或登记互相链接的原文和校对稿")
    archive.add_argument("task")
    archive.add_argument("--target-prefix", default="")
    archive.add_argument("--raw-file", type=Path)
    archive.add_argument("--reviewed-file", type=Path)
    archive.add_argument("--include-spoken", action="store_true")
    archive.add_argument("--spoken-file", type=Path)
    archive.add_argument("--evidence", default="")
    record = sub.add_parser("record-publication", help="按目标库规则写入后，读回核对实际文件")
    record.add_argument("task")
    record.add_argument("--receipt", type=Path, required=True)
    return root


def main(argv: list[str] | None = None) -> int:
    values = sys.argv[1:] if argv is None else argv
    command = values[0] if values else ''
    args = None
    try:
        args = parser().parse_args(values)
        if args.command in {'creator', 'kb', 'decide'} and len(values) > 1:
            command = ' '.join(values[:2])
        if args.command in {'prepare', 'finish'}:
            result = proof.dispatch(args)
        elif args.command == 'crosscheck':
            result = astra.crosscheck(args.task, args.file)
        elif args.command == 'attach':
            from .host_transcript import attach
            result = attach(args.task, args.item, args.file, ROOT)
        elif args.command == 'lexicon':
            result = lexicon.dispatch(args)
        elif args.command == 'kb':
            result = personal_vault_cli.dispatch(args)
            if args.kb_command == 'module' and args.off:
                from . import auto_index
                auto_index.refresh(ROOT)
        elif args.command == 'decide':
            result = decisions.dispatch(args, ROOT)
        elif args.command == 'search':
            result = search.query(' '.join(args.terms), root=ROOT, limit=args.limit,
                                  kind=args.kind, rebuild=args.rebuild, read_only=args.read_only)
        elif args.command == 'resume':
            result = continuation.resume(task_id=args.task, inputs=args.input, purpose=args.purpose,
                                         instruction=args.instruction, request=args.request)
        elif args.command == 'work':
            result = work.dispatch(args)
        elif args.command == 'creator':
            result = creator_cli.dispatch(args)
        elif args.command == 'workspace':
            from .workspace import initialize
            result = {'status': 'ready', **initialize(ROOT)}
        elif args.command == "doctor":
            result = doctor()
        elif args.command == 'welcome':
            result = onboarding.acknowledge(language=args.lang) if args.acknowledge else onboarding.welcome(doctor(), language=args.lang, full=args.full)
        elif args.command == "login":
            return media.douyin_browser.login(ROOT / ".local" / "douyin-profile")
        elif args.command == 'selftest':
            result = selftest.run(args.sample, clear=args.clear_samples, root=ROOT)
        elif args.command == 'direct':
            result = review.direct(args.video, ROOT, cached_only=args.cached_only)
        elif args.command == "inspect-source":
            result = review.inspect_source(args.inputs, anonymous_only=args.anonymous_only, download_audio=args.download_audio)
        elif args.command == "prepare-review":
            result = review.prepare(args.task, images=args.images, audio=args.audio, item_number=args.item,
                                    start=args.start, end=args.end, every_frame=args.every_frame,
                                    max_frames=args.max_frames, cached_only=args.cached_only)
        elif args.command == "init":
            result = setup.initialize(vault=args.vault, create_vault=args.create_vault,
                                      assistant=args.assistant, register=args.register)
        elif args.command == "plan-text":
            result = content.plan_text(args.file)
        elif args.command in {"register-review", "register-spoken"}:
            result = content.register_content(args.task, args.file,
                "review" if args.command == "register-review" else "spoken", evidence=args.evidence, item_ids=args.item)
        elif args.command == "deliver":
            result = content.deliver(args.task, args.kind)
        elif args.command == "archive":
            result = content.archive(args.task, prefix=args.target_prefix,
                raw_file=args.raw_file, reviewed_file=args.reviewed_file, include_spoken=args.include_spoken,
                spoken_file=args.spoken_file, evidence=args.evidence)
        elif args.command == "record-publication":
            result = content.record_publication(args.task, args.receipt)
        elif args.command == "plan":
            result = workflow.plan(args.inputs)
        elif args.command == 'quick':
            result = quick.run(args.inputs, args.evidence, root=ROOT)
        elif args.command == "confirm":
            scope = {key: value for key, value in {"all": args.all, "latest": args.latest,
                                                  "start": args.start, "end": args.end}.items() if value}
            result = workflow.confirm(args.task, args.purpose, args.evidence, scope=scope,
                                      instruction=args.instruction, category=args.category,
                                      retranscribe=args.retranscribe)
        elif args.command == "run":
            result = workflow.run(args.task, anonymous_only=args.anonymous_only,
                                  saved_scope=args.saved_scope)
        elif args.command == 'reanalyze':
            result = workflow.reanalyze(args.task, args.instruction)
        elif args.command == 'redisplay':
            result = workflow.redisplay(args.task,
                number_conversion=None if args.numbers is None else args.numbers == 'on',
                cjk_spacing=None if args.spacing is None else args.spacing == 'on')
        elif args.command == "show":
            result = workflow.show(args.task)
        elif args.command == 'suspects':
            result = workflow.recalculate_suspects(args.task)
        elif args.command == "preview":
            result = {"sources": vault.publication_plan(workflow.load(args.task))}
        elif args.command == "export-srt":
            if args.reviewed or args.max_chars is not None or args.strip_end_punct:
                result = subtitles.export(args.task, reviewed=args.reviewed, max_chars=args.max_chars,
                                          strip_end_punct=args.strip_end_punct)
            else:  # unchanged machine-text export beside the recognition result
                result = {"files": workflow.export_srt(args.task)}
        elif args.command == "finish-analysis":
            result = workflow.finish_analysis(args.task, args.file)
        elif args.command == "publish":
            if len(args.page) != len(args.target) or len(args.page) != len(args.expected_sha256):
                raise ValueError("每个知识页都需要对应的 --page、--target 和 --expected-sha256")
            pages = [{"file": file, "target": target, "expected_sha256": checksum if checksum != "-" else None}
                     for file, target, checksum in zip(args.page, args.target, args.expected_sha256)]
            result = (vault.stage(args.task, pages=pages) if args.stage_only else vault.publish(args.task, pages=pages))
        else:
            raise ValueError(f"未处理的命令 {args.command}")
        if args.command in {'attach', 'plan', 'plan-text', 'confirm', 'run', 'prepare', 'quick', 'finish', 'deliver',
                            'finish-analysis', 'reanalyze', 'publish', 'record-publication'} or command in {
                                'creator export', 'creator plan', 'kb enable'}:
            from .workspace import MARKER, refresh
            if (ROOT / MARKER).is_file():
                try:
                    view = refresh(ROOT)
                    if view['preserved'] or view['skipped']:
                        result['workspace_index'] = view
                except (OSError, ValueError) as exc:
                    result['workspace_index_error'] = str(exc)
        # Recorded file paths are workspace-relative; name the workspace so they can be opened.
        notice = '' if getattr(args, 'cached_only', False) else None
        messages.emit_json(result, command=command, update_notice=notice, root=ROOT)
        return int(result.get("status") in {"incomplete", "failed", "publish_failed", "publication_unknown",
                                           "environment_incomplete"} or
                   (args.command in {'quick', 'prepare'} and result.get('status') in {'error', 'needs_scope'}))
    except (ValueError, RuntimeError, OSError, KeyError) as exc:
        notice = '' if getattr(args, 'cached_only', False) else None
        messages.emit_json(messages.error_result(exc, command), command=command, update_notice=notice, root=ROOT)
        return 1
