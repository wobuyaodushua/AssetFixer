# -*- coding: utf-8 -*-
"""Task orchestration: single asset = one task, full JSONL log + report.json, atomic outputs."""
import os
import time
from pathlib import Path

from .common import TaskLogger, unique_output_path, sha256_file, human_size
from . import audio_ops, image_ops, skybox_ops, model_ops


def _hash(path):
    try:
        return sha256_file(path)
    except Exception:
        return ''


def _start_log(task_type, src, params, log_root):
    log = TaskLogger(log_root=log_root, task_name='%s_%s' % (task_type, Path(src).stem))
    log.input(src, sha256=_hash(src))
    log.event('info', '开始 %s 任务：%s（%s）' % (task_type, Path(src).name, human_size(os.path.getsize(src))))
    log.report['settings'] = params
    return log


def run_audio_job(src, out_dir, params=None, log_root=None):
    src = Path(src)
    p = dict(audio_ops.DEFAULT_AUDIO_PARAMS)
    p.update(params or {})
    ext = '.wav'
    out = unique_output_path(out_dir, src.stem + '_fixed', ext)
    log = _start_log('音频', src, p, log_root)
    try:
        # also log extra concat inputs
        for ex in p.get('concat') or []:
            if ex and Path(ex).exists():
                log.input(ex, sha256=_hash(ex), note='拼接追加')
        res = audio_ops.process_audio_file(src, out, p, log)
        log.output(out, res['size'], 'WAV %dHz/%dch/%dbit' % (res['sample_rate'], res['channels'], res['bit_depth']))
        summary = '输出 %s（%s，%.2fs，%dHz/%dch/%dbit）' % (
            out.name, human_size(res['size']), res.get('duration', 0), res['sample_rate'], res['channels'], res['bit_depth'])
        log.event('success', summary)
        rp = log.finish('success', summary)
        return {'success': True, 'output': str(out), 'outputs': [str(out)], 'size': res['size'],
                'report': str(rp), 'log': str(log.jsonl_path), 'result': res, 'summary': summary}
    except Exception as e:
        log.exception(e, 'audio')
        log.event('error', '处理失败：%s' % e)
        rp = log.finish('failed', str(e))
        return {'success': False, 'error': str(e), 'report': str(rp), 'log': str(log.jsonl_path)}


def run_image_job(src, out_dir, params=None, log_root=None):
    src = Path(src)
    p = dict(image_ops.DEFAULT_IMAGE_PARAMS)
    p.update(params or {})
    log = _start_log('图片', src, p, log_root)
    try:
        # predict output extension
        im, alpha_used, info = image_ops.load_image(src)
        touched_alpha = any(o.get('type', '').startswith('erase') for o in (p.get('draw_ops') or []))
        fmt = p.get('format', 'auto')
        use_png = (alpha_used or touched_alpha) if fmt == 'auto' else (fmt == 'png')
        ext = '.png' if use_png else '.jpg'
        out = unique_output_path(out_dir, src.stem + '_fixed', ext)
        res = image_ops.process_image_file(src, out, p, log)
        log.output(out, res['size_bytes'], '%s %dx%d' % (res['format'], res['final_size'][0], res['final_size'][1]))
        summary = '输出 %s（%s，%dx%d，≤%s 上限%s）' % (
            out.name, human_size(res['size_bytes']), res['final_size'][0], res['final_size'][1],
            human_size(res['max_bytes']), '' if res['within_limit'] else '【未达标】')
        log.event('success' if res['within_limit'] else 'warn', summary)
        rp = log.finish('success' if res['within_limit'] else 'warning', summary)
        return {'success': True, 'output': str(out), 'outputs': [str(out)], 'size': res['size_bytes'],
                'report': str(rp), 'log': str(log.jsonl_path), 'result': res, 'summary': summary}
    except Exception as e:
        log.exception(e, 'image')
        log.event('error', '处理失败：%s' % e)
        rp = log.finish('failed', str(e))
        return {'success': False, 'error': str(e), 'report': str(rp), 'log': str(log.jsonl_path)}


def run_skybox_job(srcs, out_dir, params=None, log_root=None, main_stem=None):
    srcs = [Path(s) for s in srcs]
    p = dict(skybox_ops.DEFAULT_SKY_PARAMS)
    p.update(params or {})
    if main_stem is None:
        main_stem = srcs[0].stem if len(srcs) == 1 else 'skybox'
    log = TaskLogger(log_root=log_root, task_name='天空盒_%s' % main_stem)
    for s in srcs:
        log.input(s, sha256=_hash(s), note='六面体' if len(srcs) == 6 else '全景图')
    log.event('info', '开始 天空盒任务：%d 个输入（%s）' % (len(srcs), '六面体 6 图' if len(srcs) == 6 else '全景图'))
    log.report['settings'] = {k: v for k, v in p.items() if k != 'faces'}
    if len(srcs) == 6:
        log.report['settings']['faces'] = {k: str(v) for k, v in (p.get('faces') or {}).items()}
    try:
        res = skybox_ops.process_skybox([str(s) for s in srcs], out_dir, p, main_stem=main_stem, log=log)
        for op in res.get('outputs', []):
            size = os.path.getsize(op)
            log.output(op, size, 'JPG 全景' if op == res.get('output') else '六面图')
        summary = '输出 %s（%s，%dx%d）' % (
            Path(res['output']).name, human_size(res['size']), res['width'], res['height'])
        if res.get('faces'):
            summary += '，另拆分六面图 6 张'
        log.event('success', summary)
        rp = log.finish('success', summary)
        return {'success': True, 'output': res['output'], 'outputs': res.get('outputs', [res['output']]),
                'size': res['size'], 'report': str(rp), 'log': str(log.jsonl_path), 'result': res, 'summary': summary}
    except Exception as e:
        log.exception(e, 'skybox')
        log.event('error', '处理失败：%s' % e)
        rp = log.finish('failed', str(e))
        return {'success': False, 'error': str(e), 'report': str(rp), 'log': str(log.jsonl_path)}


def run_model_job(src, out_dir, params=None, log_root=None):
    src = Path(src)
    p = dict(model_ops.DEFAULT_MODEL_PARAMS)
    p.update(params or {})
    out = unique_output_path(out_dir, src.stem + '_fixed', '.fbx')
    log = _start_log('模型', src, p, log_root)
    try:
        res = model_ops.process_model_file(src, out, p, log)
        log.output(out, res['size'], 'FBX 7.4 binary；%d 网格 / %d 材质 / %d 动画' % (
            len(res['scene']['meshes']), len(res['scene']['materials']), len(res['scene']['animations'])))
        summary = '输出 %s（%s）：%d 网格节点，%d 材质，内嵌贴图 %d 张，动画 %d 段' % (
            out.name, human_size(res['size']), res['stats']['mesh_nodes'],
            len(res['scene']['materials']), len(res['scene']['textures']), len(res['scene']['animations']))
        log.event('success', summary)
        rp = log.finish('success', summary)
        return {'success': True, 'output': str(out), 'outputs': [str(out)], 'size': res['size'],
                'report': str(rp), 'log': str(log.jsonl_path), 'result': res, 'summary': summary}
    except Exception as e:
        log.exception(e, 'model')
        log.event('error', '处理失败：%s' % e)
        rp = log.finish('failed', str(e))
        return {'success': False, 'error': str(e), 'report': str(rp), 'log': str(log.jsonl_path)}