"""Agent-facing commands for personal-vault operations (no interactive CLI wizard)."""
from pathlib import Path

from . import personal_vault as kb
from .common import ROOT, artifact_lock, inside, read_json
from .knowledge_naming import KINDS, page_title


def add_parser(sub):
    parser = sub.add_parser('kb', help='个人知识库建档、上下文、主动积累与续办')
    commands = parser.add_subparsers(dest='kb_command', required=True)
    from . import creative
    creative.add_parser(commands)
    commands.add_parser('status')
    name = commands.add_parser('name', help='仅生成知识页标题和 Markdown 文件名')
    name.add_argument('--title', default='', help='材料原题')
    name.add_argument('--kind', choices=KINDS, default='auto')
    name.add_argument('--subject', default='', help='项目、工具、流程或问题')
    name.add_argument('--topic', default='', help='主题、用途、场景或处理方法')
    audit = commands.add_parser('audit', help='只读检查授权知识页')
    audit.add_argument('--deep', action='store_true', help='增加相似度、状态和来源分析')
    preview = commands.add_parser('preview', help='只读生成逐页治理建议')
    for command in (audit, preview):
        command.add_argument('--navigation-structure', action='store_true', help='只分析已声明总入口的结构')
    sources = commands.add_parser('sources', help='按问题选择候选依据，只读')
    sources.add_argument('question')
    sources.add_argument('--topic', default='', help='限定主题关键词')
    history = commands.add_parser('experience', help='只读核对个人经历、决定与复盘')
    history.add_argument('--file', help='知识库相对路径')
    history.add_argument('--query', default='')
    history.add_argument('--decision', help='承意决定 ID')
    commands.add_parser('history', help='只读核对历史依据与原话归属').add_argument('--file', help='知识库相对路径')
    sync = commands.add_parser('sync-check', help='离线比对基线、本地与飞书的正文快照')
    sync.add_argument('--file', required=True, help='工作区内的快照清单')
    sync.add_argument('--expect', help='再次核验上次计划指纹')
    adapter = commands.add_parser('sync-adapter', help='核对历史追加与本地、飞书共同基线')
    adapter.add_argument('operation', choices=['preview', 'prepare', 'baseline'])
    adapter.add_argument('--file', required=True, help='工作区内的同步清单')
    adapter.add_argument('--expect', help='准备片段或保存基线时必填预览指纹')
    govern = commands.add_parser('govern', help='预览、确认、续办、核验或回滚本地治理')
    actions = govern.add_subparsers(dest='operation', required=True)
    for name in ('plan', 'apply', 'resume', 'verify', 'rollback'):
        action = actions.add_parser(name)
        if name != 'plan':
            action.add_argument('plan_id')
        if name in {'apply', 'resume', 'rollback'}:
            action.add_argument('--evidence', required=True, help='用户对本次操作的明确授权')
        if name in {'plan', 'apply'}:
            action.add_argument('--navigation-structure', action='store_true')
            selection = action.add_mutually_exclusive_group()
            selection.add_argument('--only', action='append', help='仅选择指定的库内相对路径，可重复')
            selection.add_argument('--relation', nargs=3, action='append', metavar=('类型', '起点', '终点'))
            selection.add_argument('--experience', type=Path, help='工作区内的本人经历或历史依据 JSON 清单')
    context = commands.add_parser('context')
    context.add_argument('--query', default='')
    context.add_argument('--task')
    enable = commands.add_parser('enable')
    enable.add_argument('--vault', type=Path, required=True)
    enable.add_argument('--create', action='store_true')
    enable.add_argument('--scope', choices=['workspace', 'agent'], required=True)
    enable.add_argument('--host', choices=['codex', 'claude', 'custom'], default='custom')
    enable.add_argument('--entry-file', type=Path)
    enable.add_argument('--profile-entry', type=Path)
    enable.add_argument('--evidence', required=True)
    enable.add_argument('--focus', '--selected', choices=kb.LEGACY_MODULES, default='life')
    enable.add_argument('--all-domains', action='store_true', help='明确授权已有工作区开启全部方向')
    profile = commands.add_parser('profile', help='登记、更换或取消只读外部画像')
    selection = profile.add_mutually_exclusive_group(required=True)
    selection.add_argument('--external', type=Path, help='知识库和工作区外的已有画像文件')
    selection.add_argument('--none', action='store_true', help='取消外部画像引用，恢复库内档案')
    profile.add_argument('--evidence', required=True, help='用户实际原话')
    module = commands.add_parser('module')
    module.add_argument('module', choices=kb.LEGACY_MODULES)
    module.add_argument('--evidence', default='')
    module.add_argument('--off', action='store_true', help='关闭该方向的自动参与与积累')
    for name in ('pause', 'resume'):
        action = commands.add_parser(name)
        action.add_argument('area', choices=['collection', 'interview'])
    for name in ('skip-task', 'unskip-task'):
        action = commands.add_parser(name)
        action.add_argument('task')
        action.add_argument('--evidence', default='')
    answer = commands.add_parser('answer')
    answer.add_argument('--file', type=Path, required=True)
    stage = commands.add_parser('stage')
    stage.add_argument('--manifest', type=Path, required=True)
    stage.add_argument('--prepare-only', action='store_true')
    for name in ('apply', 'record'):
        commands.add_parser(name).add_argument('transaction')
    commands.add_parser('retry')
    revise = commands.add_parser('revise')
    revise.add_argument('transaction')
    revise.add_argument('--file', type=Path, required=True)
    collect = commands.add_parser('collect')
    collect.add_argument('task')
    collect.add_argument('--module', choices=kb.LEGACY_MODULES, required=True)
    rules = commands.add_parser('rules-reviewed')
    rules.add_argument('--evidence', required=True, help='Agent 已读规则的具体结论，不索要重复用户确认')
    rules.add_argument('--writer', choices=['local', 'target_rules'], required=True)
    migration = commands.add_parser('migrate', help='预览、执行或恢复已确认的三方向重分类')
    migration_commands = migration.add_subparsers(dest='migration_command', required=True)
    migration_commands.add_parser('plan').add_argument('--file', type=Path, required=True)
    migration_apply = migration_commands.add_parser('apply')
    migration_apply.add_argument('migration')
    migration_apply.add_argument('--evidence', required=True)
    migration_commands.add_parser('rollback').add_argument('migration')


def dispatch(args, root=ROOT):
    action = args.kb_command
    if action == 'name':
        title = page_title(args.title, {'kind': args.kind, 'subject': args.subject, 'topic': args.topic})
        return {'title': title, 'filename': title + '.md'}
    if action == 'sync-adapter':
        from . import sync_adapter
        if args.operation == 'baseline':
            return sync_adapter.baseline(root, args.file, args.expect)
        if args.operation == 'prepare':
            return sync_adapter.prepare(root, args.file, args.expect)[0]
        return sync_adapter.preview(root, args.file, expected=args.expect)
    if action == 'sync-check':
        from . import record_sync
        return record_sync.compare(root, args.file, expected=args.expect)
    if action == 'history':
        from . import experience
        return experience.preview_history(root, args.file)
    if action == 'experience':
        from . import experience
        return experience.lookup(root, file=args.file, query=args.query, decision=args.decision)
    if action == 'govern':
        from . import vault_execution
        return vault_execution.dispatch(root, args)
    from . import creative
    if action in {'audit', 'preview', 'sources'}:
        from . import vault_audit
        if action == 'sources':
            return vault_audit.sources(root, args.question, args.topic)
        return vault_audit.inspect(root, deep=action == 'preview' or args.deep,
                                   preview=action == 'preview', navigation=args.navigation_structure)
    if action == 'style':
        return creative.style(args.project, args.task, args.limit, root)
    if action == 'brief':
        if args.library:
            from .library import lookup
            return lookup(args, root)
        if args.related:
            raise ValueError('相关词只用于指定目录的只读查询。')
        return creative.brief(args.query, args.project, args.task, args.limit, root)
    if action == 'status':
        return kb.status(root)
    if action == 'context':
        return kb.context(root, query=args.query, task=args.task)
    with artifact_lock(kb.home(root) / 'control'):
        if action == 'insight':
            return creative.save(args.file, args.prepare_only, root)
        if action == 'migrate':
            from . import vault_migration
            if args.migration_command == 'plan':
                return vault_migration.plan(root, inside(root, args.file))
            if args.migration_command == 'apply':
                return vault_migration.apply(root, args.migration, args.evidence)
            return vault_migration.rollback(root, args.migration)
        if action == 'enable':
            return kb.enable(root, vault=args.vault, create=args.create, scope=args.scope, host=args.host,
                             entry=args.entry_file, profile=args.profile_entry, evidence=args.evidence,
                             focus=args.focus, all_domains=args.all_domains)
        if action == 'profile':
            return kb.configure_profile(root, external=args.external, none=args.none, evidence=args.evidence)
        if action == 'module':
            if args.off:
                return kb.configure(root, disable_module=args.module)
            return kb.configure(root, module=args.module, evidence=args.evidence)
        if action in {'pause', 'resume'}:
            return kb.configure(root, **{action: args.area})
        if action in {'skip-task', 'unskip-task'}:
            return kb.configure(root, **{action.replace('-', '_'): args.task}, evidence=args.evidence)
        if action == 'answer':
            return kb.answer(read_json(inside(root, args.file)), root)
        if action == 'stage':
            item = kb.stage(read_json(inside(root, args.manifest)), root)
            return item if args.prepare_only or item.get('reused') else kb.apply(item['id'], root)
        if action in {'apply', 'record'}:
            return kb.apply(args.transaction, root, external=action == 'record')
        if action == 'retry':
            return kb.retry(root)
        if action == 'revise':
            return kb.revise(args.transaction, read_json(inside(root, args.file)), root)
        if action == 'collect':
            return kb.collect(args.task, args.module, root)
        if action == 'rules-reviewed':
            value = kb.require(root, collection=False)
            if not args.evidence.strip():
                raise ValueError('需要具体的规则核对结论')
            value.update(rules=kb.rules(Path(value['vault_root'])), write_mode=args.writer,
                         rules_review={'evidence': args.evidence, 'at': kb.now()})
            kb.save(value, root)
            return kb.status(root)
    raise ValueError('Unknown personal-vault command')
