# -*- coding: utf-8 -*-
"""Entry point for AssetFixer desktop app."""
import os
import sys
import json
from pathlib import Path

if getattr(sys, 'frozen', False):
    sys.path.insert(0, str(Path(sys.executable).resolve().parent))

from assetfixer import jobs
from assetfixer.common import app_root, ffmpeg_exe
from assetfixer.gui import run_gui


def run_selftest(out_dir):
    """Headless backend self-check used to verify a packaged build."""
    base = Path(getattr(sys, '_MEIPASS', app_root()))
    root = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else app_root()
    samples = root / 'samples'
    if not samples.is_dir():
        samples = base / 'samples'
    out_dir = Path(out_dir)
    log_root = out_dir / 'logs'
    out_dir.mkdir(parents=True, exist_ok=True)
    result = {'ffmpeg': ffmpeg_exe(), 'results': {}}
    faces = sorted((samples / 'skybox' / 'faces').glob('*.jpg'))
    plan = [
        ('model', lambda d: jobs.run_model_job(samples / 'model' / 'cube.obj', d, {}, log_root)),
        ('model_anim', lambda d: jobs.run_model_job(samples / 'model' / 'anim.gltf', d, {}, log_root)),
        ('audio', lambda d: jobs.run_audio_job(samples / 'audio' / 'voice.wav', d, {}, log_root)),
        ('image', lambda d: jobs.run_image_job(samples / 'image' / 'alpha.png', d, {}, log_root)),
        ('skybox', lambda d: jobs.run_skybox_job([samples / 'skybox' / 'pano.jpg'], d, {}, log_root)),
    ]
    if faces:
        plan.append(('skybox_faces', lambda d: jobs.run_skybox_job(faces, d, {}, log_root, main_stem='cube_faces')))
    for name, fn in plan:
        d = out_dir / name
        d.mkdir(parents=True, exist_ok=True)
        try:
            r = fn(d)
            result['results'][name] = {k: r.get(k) for k in ('success', 'output', 'outputs', 'size', 'summary', 'error') if k in r}
        except Exception as e:
            result['results'][name] = {'success': False, 'error': repr(e)}
    (out_dir / 'selftest_result.json').write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=lambda o: o.decode('utf-8', 'replace') if isinstance(o, (bytes, bytearray)) else str(o)),
        encoding='utf-8')
    return 0 if all(v.get('success') for v in result['results'].values()) else 1


def main():
    if '--selftest' in sys.argv:
        i = sys.argv.index('--selftest')
        out = sys.argv[i + 1] if i + 1 < len(sys.argv) else str(Path(os.environ.get('TEMP', '.')) / 'assetfixer_selftest')
        sys.exit(run_selftest(out))
    if os.name == 'nt':
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('AssetFixer.Desktop.1')
        except Exception:
            pass
    sys.exit(run_gui())


if __name__ == '__main__':
    main()