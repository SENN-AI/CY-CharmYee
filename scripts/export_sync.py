from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import uuid

from release_assets import verify_archive, version_tuple
from runtime.douyin_text.common import artifact_lock, read_json, write_json


def manifest_hash(bundle: dict) -> str:
    return hashlib.sha256(json.dumps(bundle, sort_keys=True).encode()).hexdigest()


def _regular(path: Path) -> Path:
    if path.resolve() != path.absolute() or path.is_symlink() or path.is_junction():
        raise ValueError('交付目录或文件经过链接，已停止同步。')
    return path


def _pair(directory: Path, version: str) -> tuple[Path, Path]:
    version_tuple(version)
    archive = _regular(directory / f'cy-charmyee-windows-v{version}.zip')
    return archive, _regular(archive.with_suffix('.zip.sha256'))


def _install(source: Path, destination: Path) -> None:
    data = source.read_bytes()
    if destination.exists():
        if destination.read_bytes() != data:
            raise ValueError(f'保留内容不同的同名文件 {destination.name}')
        return
    temporary = destination.with_name(f'.{uuid.uuid4().hex}.part')
    with temporary.open('xb') as stream:
        stream.write(data)
    temporary.rename(destination)


def sync(workspace: Path, archive: Path, version: str) -> dict:
    workspace = workspace.resolve()
    state = _regular(workspace / '.local' / 'cy-releases')
    marker = _regular(state / 'current.json')
    if not marker.is_file():
        return {'status': 'not_managed'}
    with artifact_lock(state, wait_timeout=2):
        previous = read_json(marker)
        prior = previous['version']
        if version_tuple(prior) > version_tuple(version):
            raise ValueError('交付目录已有更高版本，保留原文件。')
        exports = _regular(workspace / 'exports')
        trash = _regular(workspace / '.trash')
        old, checksum = _pair(exports, prior)
        expected = previous['sha256']
        if old.exists() and hashlib.sha256(old.read_bytes()).hexdigest() != expected:
            raise ValueError('原交付包已变化，保留现有文件。')
        if checksum.exists() and checksum.read_text(encoding='ascii').split() != [expected, old.name]:
            raise ValueError('原校验文件已变化，保留现有文件。')
        verified = verify_archive(archive, expected_version=version)
        target, target_sum = _pair(exports, version)
        exports.mkdir(exist_ok=True)
        pairs = ((archive, target), (archive.with_suffix('.zip.sha256'), target_sum))
        for source, dest in pairs:
            if dest.exists() and dest.read_bytes() != source.read_bytes():
                raise ValueError(f'保留内容不同的同名文件 {dest.name}')
        for source, dest in pairs:
            _install(source, dest)
        result = verify_archive(target, expected_version=version, expected_manifest=verified['manifest'])
        today = datetime.now(timezone(timedelta(hours=8))).date()
        moved = []
        if prior != version:
            trash.mkdir(exist_ok=True)
            for path in (old, checksum):
                if not path.exists():
                    continue
                dest = trash / f'{today}_{path.name}'
                if dest.exists():
                    dest = trash / f'{today}_{uuid.uuid4().hex}_{path.name}'
                path.rename(dest)
                moved.append(dest.name)
        receipt = {'version': version, 'sha256': result['sha256'],
                   'manifest_sha256': manifest_hash(result['manifest']),
                   'archived': moved if prior != version else previous.get('archived', []),
                   'retain_through': str(today + timedelta(days=30)) if prior != version else previous.get('retain_through')}
        if prior != version:
            history = state / 'history' / (prior + '-' + expected + '.json')
            if not history.exists():
                write_json(history, previous)
        write_json(marker, receipt)
        return {'status': 'verified', **receipt, 'archived': moved}


def inspect(workspace: Path, skill: Path) -> dict:
    version = (skill / 'VERSION').read_text(encoding='utf-8-sig').strip()
    result = {'version': version, 'exports': 'not_managed'}
    try:
        state = _regular(workspace.resolve() / '.local' / 'cy-releases' / 'current.json')
        if not state.is_file():
            return result
        current = read_json(state)
        archive, checksum = _pair(workspace.resolve() / 'exports', current['version'])
        result['export_version'] = current['version']
        if (current['version'] != version or not archive.is_file() or not checksum.is_file()
                or checksum.read_text(encoding='ascii').split() != [current['sha256'], archive.name]
                or hashlib.sha256(archive.read_bytes()).hexdigest() != current['sha256']):
            result['exports'] = 'out_of_sync'
        else:
            result['exports'] = 'verified'
        bundle = json.loads((skill / 'bundle.json').read_text(encoding='utf-8-sig'))
        identity = manifest_hash(bundle)
        result['manifest_sha256'] = identity
        result['installed_manifest'] = ('release' if current.get('manifest_sha256') == identity
                                        else 'different_from_export')
        if result['installed_manifest'] == 'different_from_export':
            marker = _regular(state.parent / 'local-build.json')
            if marker.is_file():
                build = read_json(marker)
                if build['manifest_sha256'] == identity and build['version'] == version:
                    result['local_build'] = build['label']
    except (ValueError, TypeError, OSError, KeyError, AttributeError):
        result['exports'] = 'out_of_sync'
    return result
