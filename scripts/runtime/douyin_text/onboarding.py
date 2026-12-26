"""Local first-use guidance. Never submits media, reads keys, or infers user intent."""
from .common import ROOT, SKILL_ROOT, now, read_json, write_json


def catalog():
    return read_json(SKILL_ROOT / 'assets/capabilities.json')


def status(root=ROOT):
    revision = catalog()['revision']
    path = root / '.local/onboarding.json'
    try:
        saved = read_json(path) if path.is_file() else {}
    except (ValueError, OSError):
        saved = {}
    return {'revision': revision, 'due': saved.get('presented_revision') != revision,
            'guide_file': str(SKILL_ROOT / 'references/onboarding.md'),
            'welcome_command': 'welcome', 'state_file': '.local/onboarding.json',
            'meaning': 'presentation_record_only_not_user_comprehension'}


def acknowledge(root=ROOT, *, language='zh'):
    value = status(root)
    write_json(root / value['state_file'], {'presented_revision': value['revision'],
        'presented_at': now(), 'language': language,
        'meaning': 'Agent reports that the introduction was shown in chat; not user acceptance'})
    return {'status': 'introduction_recorded', 'onboarding': status(root), 'cloud_asr_called': False}


def welcome(diagnostics, root=ROOT, *, language='zh', full=False):
    from .personal_vault import state as vault_state
    if language not in ('zh', 'en'):
        raise ValueError('language must be zh or en')
    data = catalog()
    entries = [{'id': c['id'], **c[language]} for c in data['capabilities']] if full else []
    message = [data['intro'][language], '']
    if full:
        for entry in entries:
            message += [entry['title'] + ' — ' + entry['example'], entry['outcome'], '']
        message += data['notes'][language]
    else:
        message += data['start'][language]
    checks = diagnostics.get('checks', {})
    acquisition = all(checks.get(k, False) for k in ('ffmpeg', 'ffprobe', 'playwright', 'chromium'))
    audio = all(checks.get(k, False) for k in ('ffmpeg', 'ffprobe'))
    personal = vault_state(root)
    enabled = bool(personal and personal.get('vault_root') == diagnostics.get('vault_root'))
    destination = ('enabled_scope_paused' if personal.get('collection_paused') else 'enabled_scope') if enabled else (
        'configured_not_write_authorized' if diagnostics.get('vault_root') else 'choose_when_requested')
    onboarding = status(root)
    return {'status': 'welcome', 'language': language, 'message': '\n'.join(message),
            'capabilities': entries, 'full_command': 'welcome --full', 'onboarding': onboarding,
            'readiness': {'existing_text': 'available_to_agent',
                'direct_video': 'check_current_agent_video_and_audio_tools',
                'download_environment': 'ready' if acquisition else 'needs_dependencies',
                'new_speech': 'host_listening' if audio else 'needs_ffmpeg',
                'speech_scope': 'Host audio input required. No separate speech model or service.',
                'knowledge_destination': destination,
                'knowledge_modules': personal.get('modules', []) if enabled else [],
                'visual_review': 'check_current_agent_image_tools',
                'cloud_access': 'not_tested', 'douyin_login': 'not_tested_not_a_setup_requirement'},
            'next_action_for_agent': ('Present the introduction, then acknowledge and continue the current request.'
                                      if onboarding['due'] else
                                      'Continue the request. Show the introduction only if requested.'),
            'cloud_asr_called': False}
