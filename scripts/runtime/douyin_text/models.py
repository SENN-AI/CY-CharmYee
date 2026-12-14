"""Verified storage for optional public dictionaries."""
from __future__ import annotations

from contextlib import contextmanager
import http.client
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib import request, error
import uuid

from . import identity, processes
from .processes import _process_birth
from .common import digest, now, read_json, write_json

ACTIVE = {'starting', 'downloading', 'verifying', 'importing'}
NETWORK_TIMEOUT = 20
PROGRESS_WINDOW = 30
MIN_PROGRESS_BYTES = 1024
CHUNK_SIZE = 256 * 1024
SPACE_RESERVE = 16 * 1024 * 1024


class ModelError(RuntimeError):
    pass


class SpaceError(ModelError):
    pass


def _relative(name: str) -> str:
    if (not isinstance(name, str) or not name or '\\' in name or ':' in name or
            '\x00' in name or name.startswith('/') or
            any(p in {'', '.', '..'} or p.endswith(('.', ' ')) for p in name.split('/'))):
        raise ModelError('模型路径不安全：' + str(name))
    return PurePosixPath(name).as_posix()


def _linked(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction())


def _path(base: Path, name: str) -> Path:
    name = _relative(name)
    current = base
    for part in name.split('/'):
        current = current / part
        if _linked(current):
            raise ModelError('模型目录不允许链接或联接点：' + str(current))
    if not current.resolve().is_relative_to(base.resolve()):
        raise ModelError('模型路径超出允许目录')
    return current


def _validate_digest(item: dict) -> None:
    if type(item.get('size')) is not int or item['size'] <= 0:
        raise ModelError('模型清单的文件大小必须为正整数')
    if not re.fullmatch(r'[0-9a-f]{64}', item.get('sha256', '')):
        raise ModelError('模型清单的 SHA-256 不正确')


def model_root() -> Path:
    selected = identity.env_value('MODEL_DIR')
    if not selected:
        settings = identity.state_root() / 'settings.json'
        selected = read_json(settings).get('model_dir') if settings.is_file() else None
    if selected:
        return Path(selected).expanduser().resolve()
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData/Local')
    return (base / 'cy-charmyee/models').resolve()


def _read(folder: Path, name: str) -> dict:
    path = _path(folder, name)
    try:
        return read_json(path)
    except FileNotFoundError:
        return {}


def _alive(progress: dict) -> bool:
    return bool(progress.get('process_birth') and
                _process_birth(progress.get('pid', 0)) == progress['process_birth'])


@contextmanager
def _lock(model_id: str, folder: Path, *, wait_timeout: float = 0):
    """OS lock survives stale metadata and is released automatically on process death.

    Keep it beside the model directory so removal cannot unlink an active lock.
    """
    folder.parent.mkdir(parents=True, exist_ok=True)
    path = _path(folder.parent, '.' + model_id + '.lock')
    with path.open('rb' if path.is_file() and path.stat().st_size else 'a+b') as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        deadline = time.monotonic() + wait_timeout
        while True:
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise ModelError('词库已有下载或管理操作进行中，请先查看 lexicon status') from None
                time.sleep(0.02)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == 'nt':
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def _idle(folder: Path) -> None:
    progress = _read(folder, 'progress.json')
    if progress.get('state') in ACTIVE and _alive(progress):
        raise ModelError('词库已有下载或导入进行中，请先查看 lexicon status')


def _verify(path: Path, spec: dict, cache: dict) -> dict:
    result = {'path': str(path), 'exists': path.is_file(), 'expected_size': spec['size'],
              'size': None, 'size_ok': False, 'hash_verified': False, 'hash_ok': False}
    if not result['exists']:
        return result
    stat = path.stat()
    result.update(size=stat.st_size, size_ok=stat.st_size == spec['size'], mtime_ns=stat.st_mtime_ns)
    if not result['size_ok']:
        return result
    key = str(path)
    saved = cache.get(key, {})
    signature = {'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns}
    cached = all(saved.get(k) == v for k, v in signature.items()) and bool(saved.get('sha256'))
    checksum = saved['sha256'] if cached else digest(path)
    after = path.stat()
    if (after.st_size, after.st_mtime_ns) != (stat.st_size, stat.st_mtime_ns):
        return result
    cache[key] = {**signature, 'sha256': checksum}
    result.update(sha256=checksum, hash_verified=True, hash_ok=checksum == spec['sha256'],
                  verification='cached' if cached else 'computed')
    return result


class Progress:
    def __init__(self, folder: Path, data: dict):
        self.folder, self.data, self.last_write = folder, data, 0.0

    def update(self, *, force: bool = True, **values) -> None:
        self.data.update(values)
        if force or time.monotonic() - self.last_write >= 0.5:
            self.data['updated_at'] = now()
            write_json(_path(self.folder, 'progress.json'), self.data)
            self.last_write = time.monotonic()

    def failure(self, file: str, source: str, exc: Exception) -> None:
        reason = f'{file} 从 {source} 获取失败：{exc}'
        self.data['errors'].append({'file': file, 'source': source, 'reason': str(exc), 'time': now()})
        self.update(last_error=reason)


def _progress(folder: Path, spec: dict, *, background: bool = False) -> Progress:
    return Progress(folder, {'state': 'starting', 'downloaded_bytes': 0,
        'total_bytes': sum(f['size'] for f in spec['files']), 'current_file': None, 'source': None,
        'last_error': None, 'errors': [], 'files': {}, 'started_at': now(), 'updated_at': now(),
        'pid': os.getpid(), 'process_birth': _process_birth(os.getpid()),
        'background': background, 'token': uuid.uuid4().hex})


def _space(folder: Path, needed: int) -> None:
    existing = folder
    while not existing.exists():
        existing = existing.parent
    free = shutil.disk_usage(existing).free
    required = max(0, needed) + SPACE_RESERVE
    if free < required:
        raise SpaceError(f'磁盘空间不足：需要 {required:,} B，可用 {free:,} B，还差 {required - free:,} B。请更换 CY_MODEL_DIR 或释放空间。')


def _part(folder: Path, spec: dict) -> Path:
    return _path(folder, spec['path'] + '.part')


def _remaining(folder: Path, files: list[dict]) -> int:
    return sum(f['size'] - min(_part(folder, f).stat().st_size, f['size'])
               if _part(folder, f).is_file() else f['size'] for f in files)


class IntegrityError(ModelError):
    pass


def _check(path: Path, spec: dict) -> None:
    if not path.is_file() or path.stat().st_size != spec['size']:
        raise IntegrityError('文件大小与清单不符：' + str(path.name))
    if digest(path) != spec['sha256']:
        raise IntegrityError('SHA-256 与清单不符：' + str(path.name))


def _fetch(spec: dict, url: str, part: Path, progress: Progress, completed: int) -> dict:
    part.parent.mkdir(parents=True, exist_ok=True)
    offset = part.stat().st_size if part.exists() else 0
    if offset >= spec['size']:
        try:
            _check(part, spec)
            return {'source': url, 'resumed_from': offset, 'network_bytes': 0,
                    'elapsed_seconds': 0, 'bytes_per_second': 0, 'sha256': spec['sha256']}
        except IntegrityError:
            part.unlink()
            offset = 0
    _space(part.parent, spec['size'] - offset)
    progress.update(state='downloading', current_file=spec['path'], source=url,
                    downloaded_bytes=completed + offset, file_downloaded_bytes=offset,
                    file_total_bytes=spec['size'])
    headers = {'User-Agent': 'CY-CharmYee-models/1', 'Accept-Encoding': 'identity'}
    if offset:
        headers['Range'] = f'bytes={offset}-'
    started = window_start = time.monotonic()
    window_bytes = received = 0
    with request.urlopen(request.Request(url, headers=headers), timeout=NETWORK_TIMEOUT) as response:
        code = response.status
        if code == 206:
            match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', response.headers.get('Content-Range', ''))
            if not match or tuple(map(int, match.groups())) != (offset, spec['size'] - 1, spec['size']):
                raise ModelError('服务器返回了错误的 Range 范围')
        elif code == 200:
            offset = 0  # A server ignoring Range must replace, never append.
        else:
            raise ModelError(f'服务器返回 HTTP {code}')
        with part.open('ab' if offset else 'wb') as handle:
            while True:
                block = response.read1(CHUNK_SIZE)
                if not block:
                    break
                if offset + received + len(block) > spec['size']:
                    raise IntegrityError('下载内容超过清单大小')
                handle.write(block)
                handle.flush()
                received += len(block)
                window_bytes += len(block)
                progress.update(force=False, downloaded_bytes=completed + offset + received,
                                file_downloaded_bytes=offset + received)
                if time.monotonic() - window_start >= PROGRESS_WINDOW:
                    if window_bytes < MIN_PROGRESS_BYTES:
                        raise TimeoutError('下载长时间没有有效进展，切换来源')
                    window_start, window_bytes = time.monotonic(), 0
    if part.stat().st_size < spec['size']:
        raise OSError('连接提前结束，已保留部分文件以便续传')
    progress.update(state='verifying', downloaded_bytes=completed + spec['size'])
    _check(part, spec)
    elapsed = time.monotonic() - started
    return {'source': url, 'http_status': code, 'resumed_from': offset, 'network_bytes': received,
            'elapsed_seconds': round(elapsed, 3), 'bytes_per_second': round(received / max(elapsed, 0.001)),
            'sha256': spec['sha256']}


def _fetch_sources(spec: dict, sources: list[str], folder: Path, progress: Progress, completed: int) -> dict | None:
    part = _part(folder, spec)
    for url in sources:
        # A bad prefix from a previous mirror must not poison the last healthy source.
        for attempt in range(2):
            resumed = part.exists() and part.stat().st_size > 0
            try:
                return _fetch(spec, url, part, progress, completed)
            except (OSError, error.URLError, http.client.HTTPException, ModelError) as exc:
                if isinstance(exc, SpaceError):
                    raise
                progress.failure(spec['path'], url, exc)
                if isinstance(exc, IntegrityError):
                    part.unlink(missing_ok=True)
                    if resumed and attempt == 0:
                        continue
                break
    return None


def _install_folder(source: Path, folder: Path, files: list[dict], progress: Progress) -> None:
    # Verify everything before replacing any model file.
    for f in files:
        _check(_path(source, f['path']), f)
    for f in files:
        target = _path(folder, f['path'])
        target.parent.mkdir(parents=True, exist_ok=True)
        _path(source, f['path']).replace(target)
        _part(folder, f).unlink(missing_ok=True)
        progress.update(current_file=f['path'])


def _import(source: Path, folder: Path, spec: dict, progress: Progress, files: list[dict]) -> None:
    _space(folder, sum(f['size'] for f in files))
    progress.update(state='importing', source=str(source))
    with tempfile.TemporaryDirectory(prefix='.import-', dir=folder) as temporary:
        stage = Path(temporary)
        if source.is_dir():
            if _linked(source):
                raise ModelError('导入目录不能是链接或联接点')
            for f in files:
                original = _path(source, f['path'])
                target = _path(stage, f['path'])
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(original, target)
        else:
            raise ModelError('请选择词表目录。')
        _install_folder(stage, folder, files, progress)


def _worker_interpreter() -> str:
    # The Windows venv python.exe redirects to a second PID, which would never match the PID
    # registered here. Download workers use the standard library, so start the base interpreter.
    return getattr(sys, '_base_executable', sys.executable) if os.name == 'nt' else sys.executable


def _launch(model_id: str, folder: Path, progress: Progress, *, command: list[str] | None = None):
    command = command or [_worker_interpreter(), '-B', '-X', 'utf8', '-m', 'douyin_text.models',
                          model_id, progress.data['token']]
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parent.parent),
               CY_MODEL_DIR=str(folder.parent), CY_STATE_DIR=str(identity.state_root()), CY_UPDATE_CHECK='0')
    options = dict(stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   env=env, cwd=Path(__file__).resolve().parent.parent)
    child, breakaway = processes.launch_background(command, **options)
    if os.name == 'nt':
        progress.data['job_breakaway'] = breakaway
        if not breakaway:
            progress.data['background_warning'] = ('宿主不允许脱离作业对象，后台下载可能随宿主结束；'
                                                   '可重新检查词库状态。')
    try:
        birth = _process_birth(child.pid)
        if not birth:
            raise ModelError('无法核实后台下载进程身份，请使用 lexicon download')
        progress.update(pid=child.pid, process_birth=birth)
    except Exception:
        child.kill()
        child.wait(timeout=5)
        child.stdin.close()
        raise
    return child


def data_status(folder: Path, files: list[dict]) -> dict:
    """Read-only verification for small data bundles sharing the model store."""
    verified = _read(folder, 'verification.json')
    values = {f['path']: _verify(_path(folder, f['path']), f, verified) for f in files}
    progress = _read(folder, 'progress.json')
    active = progress.get('state') in ACTIVE and _alive(progress)
    interrupted = progress.get('state') in ACTIVE and not active
    ready = all(f['hash_ok'] for f in values.values())
    state = ('ready' if ready else 'downloading' if active else 'failed'
             if interrupted or progress.get('state') in {'failed', 'cancelled'} else 'unavailable')
    return {'ready': ready, 'files': values, 'status': state, 'progress': progress, 'download_active': active}


def acquire_data(folder: Path, files: list[dict], *, source: Path | None = None) -> dict:
    """Explicit foreground download or staged directory import of a small data bundle."""
    with _lock(folder.name, folder):
        _idle(folder)
        folder.mkdir(parents=True, exist_ok=True)
        spec = {'files': files}
        progress = _progress(folder, spec)
        progress.update()
        _run_data(folder, files, progress, source=source)
    return {**data_status(folder, files), 'progress': progress.data}


def _run_data(folder: Path, files: list[dict], progress: Progress, *, source: Path | None = None) -> None:
    started = time.monotonic()
    try:
        if source is not None:
            if not source.is_dir():
                raise ModelError('请提供包含清单文件的词库文件夹。')
            _import(source, folder, {'files': files}, progress, files)
        else:
            state = data_status(folder, files)
            missing = [f for f in files if not state['files'][f['path']]['hash_ok']]
            _space(folder, _remaining(folder, missing))
            completed = sum(f['size'] for f in files if f not in missing)
            for f in missing:
                receipt = _fetch_sources(f, f['sources'], folder, progress, completed)
                if receipt is None:
                    raise ModelError('词库所有来源均失败，可重新运行 lexicon download 续传或使用 lexicon import-public 手动导入。')
                target = _path(folder, f['path'])
                target.parent.mkdir(parents=True, exist_ok=True)
                _part(folder, f).replace(target)
                completed += f['size']
                progress.data['files'][f['path']] = receipt
                progress.update(downloaded_bytes=completed)
        verified = {}
        for f in files:
            check = _verify(_path(folder, f['path']), f, verified)
            if not check['hash_ok']:
                raise IntegrityError('词库校验失败：' + f['path'])
        write_json(_path(folder, 'verification.json'), verified)
        progress.update(state='ready', current_file=None, downloaded_bytes=progress.data['total_bytes'],
                        elapsed_seconds=round(time.monotonic() - started, 3))
    except KeyboardInterrupt:
        progress.update(state='cancelled', last_error='词库下载已中断，可重新运行 lexicon download 续传。')
        raise ModelError(progress.data['last_error']) from None
    except (OSError, ValueError, RuntimeError) as exc:
        progress.update(state='failed', last_error=str(exc))
        raise ModelError(str(exc)) from exc


def ensure_data(folder: Path, files: list[dict]) -> dict:
    """Start once, without waiting for network; failed attempts require an explicit retry."""
    result = data_status(folder, files)
    if result['status'] != 'unavailable':
        return result
    child = None
    try:
        with _lock(folder.name, folder):
            result = data_status(folder, files)
            if result['status'] != 'unavailable':
                return result
            folder.mkdir(parents=True, exist_ok=True)
            progress = _progress(folder, {'files': files}, background=True)
            progress.update(data_files=files)
            try:
                _space(folder, _remaining(folder, files))
                command = [_worker_interpreter(), '-B', '-X', 'utf8', '-m', 'douyin_text.models',
                           '--data', str(folder), progress.data['token']]
                child = _launch(folder.name, folder, progress, command=command)
            except (OSError, RuntimeError) as exc:
                progress.update(state='failed', last_error=str(exc))
                return data_status(folder, files)
    except ModelError:
        # Another starter or foreground import owns the lock. Never wait on it in run.
        result = data_status(folder, files)
        return {**result, 'status': result['status'] if result['status'] != 'unavailable' else 'downloading'}
    if child:
        try:
            child.stdin.write(b'go\n')
            child.stdin.flush()
        except OSError as exc:
            progress.update(state='failed', last_error=str(exc))
        finally:
            child.stdin.close()
    return data_status(folder, files)


def _worker() -> None:
    if sys.argv[1:2] == ['--data']:
        folder, token = Path(sys.argv[2]), sys.argv[3]
        if sys.stdin.readline().strip() != 'go':
            return
        with _lock(folder.name, folder, wait_timeout=5):
            progress = _read(folder, 'progress.json')
            if progress.get('token') != token or progress.get('pid') != os.getpid() or not _alive(progress):
                raise ModelError('后台词库下载身份不匹配')
            _run_data(folder, progress['data_files'], Progress(folder, progress))
        return


if __name__ == '__main__':
    _worker()
