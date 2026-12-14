from pathlib import Path

from .common import artifact_lock, read_json


def folder(task_id: str, root: Path) -> Path:
    from .workflow import task_path
    return task_path(task_id, root).parent


def record(task_id: str, root: Path) -> dict:
    path = folder(task_id, root) / 'asr-run.json'
    return read_json(path) if path.is_file() else {}


def task_lock(task_id: str, root: Path, *, wait_timeout=0):
    return artifact_lock(folder(task_id, root) / 'asr-lock', wait_timeout=wait_timeout)
