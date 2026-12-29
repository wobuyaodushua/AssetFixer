# -*- coding: utf-8 -*-
"""Shared infrastructure: logging, report, paths, atomic output, ffmpeg lookup."""
import os
import sys
import json
import time
import shutil
import tempfile
import traceback
import subprocess
from datetime import datetime
from pathlib import Path

APP_NAME = 'AssetFixer'
APP_TITLE = '素材修复工坊 AssetFixer'
APP_VERSION = '1.0.0'

DEFAULT_LOG_DIR = Path(os.environ.get('LOCALAPPDATA', tempfile.gettempdir())) / 'AssetFixer' / 'logs'


def app_root():
    """Directory containing the executable (frozen) or project root (source)."""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource_path(rel):
    base = getattr(sys, '_MEIPASS', None)
    if base:
        p = Path(base) / rel
        if p.exists():
            return p
    return app_root() / rel


def ffmpeg_exe():
    """Locate ffmpeg: bundled vendor/ffmpeg.exe, PyInstaller datas, imageio-ffmpeg package."""
    cand = [
        app_root() / 'vendor' / 'ffmpeg.exe',
        resource_path('vendor/ffmpeg.exe'),
        resource_path('imageio_ffmpeg/binaries'),
    ]
    for c in cand:
        if c.is_file():
            return str(c)
        if c.is_dir():
            exes = sorted(c.glob('ffmpeg*.exe'))
            if exes:
                return str(exes[0])
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:
        pass
    found = shutil.which('ffmpeg')
    if found:
        return found
    raise RuntimeError('未找到 FFmpeg 可执行文件（vendor/ffmpeg.exe）')


def run_cmd(args, timeout=1800):
    """Run a subprocess capturing output, no console window on Windows."""
    flags = 0
    if os.name == 'nt':
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=timeout, creationflags=flags)
    out = p.stdout.decode('utf-8', 'replace')
    err = p.stderr.decode('utf-8', 'replace')
    if p.returncode != 0:
        tail = '\n'.join(err.strip().splitlines()[-12:])
        raise RuntimeError('命令执行失败(code=%d): %s\n%s' % (p.returncode, Path(str(args[0])).name, tail))
    return out, err


def unique_output_path(out_dir, stem, suffix):
    """Never overwrite existing files: name.ext, name_fixed_001.ext ..."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / (stem + suffix)
    if not p.exists():
        return p
    i = 1
    while True:
        p = out_dir / ('%s_fixed_%03d%s' % (stem, i, suffix))
        if not p.exists():
            return p
        i += 1


def tmp_path_for(out_path):
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.af_tmp_', suffix=out_path.suffix, dir=str(out_path.parent))
    os.close(fd)
    return Path(name)


def commit_tmp(tmp_path, final_path):
    """Replace final path with temp file atomically on same volume."""
    tmp_path = Path(tmp_path)
    final_path = Path(final_path)
    if final_path.exists():
        final_path.unlink()
    os.replace(str(tmp_path), str(final_path))


def human_size(n):
    n = float(n)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return ('%.0f %s' if unit == 'B' else '%.1f %s') % (n, unit)
        n /= 1024.0
    return '%.1f GB' % n


class TaskLogger:
    """JSONL operation log + per-task report.json under log root."""

    def __init__(self, log_root=None, task_name='task'):
        self.log_root = Path(log_root) if log_root else DEFAULT_LOG_DIR
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        safe = ''.join(ch if ch.isalnum() or ch in '-_.' else '_' for ch in task_name)[:40] or 'task'
        self.task_dir = self.log_root / ('%s_%s_%d' % (stamp, safe, int(time.time() * 1000) % 1000))
        self.task_dir.mkdir(parents=True, exist_ok=True)
        self.jsonl_path = self.task_dir / 'operations.jsonl'
        self.report_path = self.task_dir / 'report.json'
        self.report = {
            'app': APP_TITLE,
            'version': APP_VERSION,
            'task': task_name,
            'started_at': datetime.now().isoformat(timespec='seconds'),
            'finished_at': None,
            'status': 'running',
            'inputs': [],
            'outputs': [],
            'operations': [],
            'exceptions': [],
            'settings': {},
        }
        self._log({'type': 'task_start', 'task': task_name})

    def _log(self, obj):
        obj = dict(obj)
        obj.setdefault('time', datetime.now().isoformat(timespec='milliseconds'))
        with open(self.jsonl_path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(obj, ensure_ascii=False) + '\n')

    def event(self, level, message, **extra):
        entry = {'type': 'event', 'level': level, 'message': message}
        entry.update(extra)
        self._log(entry)
        ts = datetime.now().isoformat(timespec='milliseconds')
        if level in ('info', 'success'):
            self.report['operations'].append({'time': ts, 'message': message},)

    def op(self, module, action, params=None, detail=''):
        entry = {'type': 'operation', 'module': module, 'action': action,
                 'params': params or {}, 'detail': detail}
        entry['time'] = datetime.now().isoformat(timespec='milliseconds')
        self._log(entry)
        text = '%s·%s' % (module, action) + (('：' + str(detail)) if detail else '')
        self.report['operations'].append({'time': entry['time'], 'message': text})

    def input(self, path, size=None, sha256=None, note=''):
        item = {'path': str(path), 'name': Path(path).name,
                'size': size if size is not None else os.path.getsize(path),
                'sha256': sha256 or '', 'note': note}
        self.report['inputs'].append(item)
        self._log({'type': 'input', **item})

    def output(self, path, size=None, note=''):
        item = {'path': str(path), 'name': Path(path).name,
                'size': size if size is not None else os.path.getsize(path), 'note': note}
        self.report['outputs'].append(item)
        self._log({'type': 'output', **item})

    def exception(self, exc, stage=''):
        if isinstance(exc, BaseException):
            etype = type(exc).__name__
            msg = str(exc)
            tb = ''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-4000:]
        else:
            etype, msg, tb = 'Error', str(exc), ''
        item = {'stage': stage, 'type': etype, 'message': msg, 'traceback': tb,
                'time': datetime.now().isoformat(timespec='seconds')}
        self.report['exceptions'].append(item)
        self._log({'type': 'exception', **item})

    def finish(self, status='success', summary=''):
        self.report['status'] = status
        self.report['finished_at'] = datetime.now().isoformat(timespec='seconds')
        if summary:
            self.report['summary'] = summary
        self.report['log_jsonl'] = str(self.jsonl_path)
        with open(self.report_path, 'w', encoding='utf-8') as f:
            json.dump(self.report, f, ensure_ascii=False, indent=2)
        self._log({'type': 'task_end', 'status': status, 'summary': summary})
        return self.report_path


def sha256_file(path, limit_mb=None):
    import hashlib
    h = hashlib.sha256()
    read = 0
    limit = limit_mb * 1024 * 1024 if limit_mb else None
    with open(path, 'rb') as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            h.update(b)
            read += len(b)
            if limit and read >= limit:
                break
    return h.hexdigest()