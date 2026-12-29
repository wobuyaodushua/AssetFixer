# -*- coding: utf-8 -*-
"""Audio processing through bundled FFmpeg: convert / trim / concat / fade / normalize."""
import re
from pathlib import Path
from .common import ffmpeg_exe, run_cmd, tmp_path_for, commit_tmp

INPUT_EXTS = {'.wav', '.mp3', '.flac', '.ogg'}
OUTPUT_EXT = '.wav'

DEFAULT_AUDIO_PARAMS = {
    'sample_rate': 48000,
    'channels': 2,
    'bit_depth': 16,
    'normalize': True,
    'target_lufs': -16.0,
    'true_peak': -1.0,
    'trim_start': 0.0,
    'trim_end': 0.0,      # 0 = keep to end
    'fade_in': 0.0,
    'fade_out': 0.0,
    'concat': [],          # extra audio files appended after main input
    'extra_trims': {},     # optional {path: [start, end]}
}

_CH_LAYOUT = {1: 'mono', 2: 'stereo', 4: 'quad', 6: '5.1', 8: '7.1'}


def probe_audio(path):
    """Parse FFmpeg banner for duration / sample rate / channels. Returns dict."""
    exe = ffmpeg_exe()
    flags = 0
    import subprocess, os
    if os.name == 'nt':
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    p = subprocess.run([exe, '-hide_banner', '-i', str(path)], stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, creationflags=flags)
    text = p.stderr.decode('utf-8', 'replace')
    info = {'duration': 0.0, 'sample_rate': 0, 'channels': 0, 'codec': '', 'bit_depth': 0}
    m = re.search(r'Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)', text)
    if m:
        info['duration'] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = re.search(r'Audio:\s*([a-zA-Z0-9_]+).*?,\s*(\d+)\s*Hz,\s*([^,]+)', text)
    if m:
        info['codec'] = m.group(1)
        info['sample_rate'] = int(m.group(2))
        ch = m.group(3).strip().split()[0]
        cmap = {'mono': 1, 'stereo': 2, '2.1': 3, '3.0': 3, '4.0': 4, 'quad': 4,
                '5.0': 5, '5.1': 6, '6.1': 7, '7.1': 8}
        if ch in cmap:
            info['channels'] = cmap[ch]
        else:
            mm = re.search(r'(\d+)\s*channels?', text)
            info['channels'] = int(mm.group(1)) if mm else 2
    m = re.search(r'Audio:.*?(pcm_[a-z0-9_]+|[a-z0-9]+).*?, (\d+) kb/s', text)
    if 'pcm_s16' in text:
        info['bit_depth'] = 16
    elif 'pcm_s24' in text:
        info['bit_depth'] = 24
    elif 'pcm_s32' in text or 'pcm_f32' in text:
        info['bit_depth'] = 32
    elif 'pcm_u8' in text or 'pcm_s8' in text:
        info['bit_depth'] = 8
    if not info['codec']:
        m = re.search(r'Input #0.*?Audio:\s*([a-zA-Z0-9_]+)', text)
        if m:
            info['codec'] = m.group(1)
    return info


def _fmt(v):
    return ('%.3f' % float(v)).rstrip('0').rstrip('.') or '0'


def _trim_chain(src_label, start, end, dst_sr, layout):
    parts = ['aresample=%d' % dst_sr, 'aformat=sample_rates=%d:channel_layouts=%s' % (dst_sr, layout)]
    if start and start > 0:
        parts.insert(0, 'atrim=start=%s' % _fmt(start))
        parts.append('asetpts=PTS-STARTPTS')
    elif end and end > 0:
        parts.insert(0, 'atrim=end=%s' % _fmt(end))
        parts.append('asetpts=PTS-STARTPTS')
    # above only handles one case; combine both explicitly below
    if start and start > 0 and end and end > start:
        parts = ['atrim=start=%s:end=%s' % (_fmt(start), _fmt(end)), 'asetpts=PTS-STARTPTS'] + parts[2:]
    return '[%s]%s[s%s]' % (src_label, ','.join(parts), src_label)


def process_audio_file(src, dst, params=None, log=None):
    """Process main audio with optional concat extras. dst is final path; returns dict info."""
    src = Path(src)
    dst = Path(dst)
    p = dict(DEFAULT_AUDIO_PARAMS)
    if params:
        p.update({k: v for k, v in params.items() if v is not None})
    sr = int(p['sample_rate'])
    ch = int(p['channels'])
    bits = int(p['bit_depth'])
    layout = _CH_LAYOUT.get(ch, 'stereo')
    if bits not in (16, 24):
        bits = 16
    sample_fmt = 's16' if bits == 16 else 's32'
    codec = 'pcm_s16le' if bits == 16 else 'pcm_s24le'

    inputs = [str(src)]
    extras = [str(x) for x in (p.get('concat') or []) if Path(x).exists()]
    inputs += extras
    main_info = probe_audio(src)
    main_dur = main_info['duration']
    t_start = max(0.0, float(p.get('trim_start') or 0.0))
    t_end = float(p.get('trim_end') or 0.0)
    if t_end > 0 and main_dur > 0:
        t_end = min(t_end, main_dur)
    else:
        t_end = main_dur
    if t_end <= t_start:
        t_end = main_dur
    seg_dur = max(0.0, t_end - t_start)
    total_dur = seg_dur
    extra_dur = 0.0
    for ex in extras:
        ei = probe_audio(ex)
        tr = (p.get('extra_trims') or {}).get(ex)
        d = ei['duration']
        if tr:
            a = max(0.0, float(tr[0] or 0))
            b = float(tr[1] or 0)
            if b <= 0 or b > d:
                b = d
            d = max(0.0, b - a)
        extra_dur += d
    total_dur += extra_dur

    exe = ffmpeg_exe()
    args = [exe, '-hide_banner', '-y']
    for i in inputs:
        args += ['-i', i]

    fc = []
    n = len(inputs)
    # per-input normalization + trim
    ex_trims = p.get('extra_trims') or {}
    for idx in range(n):
        if idx == 0:
            a, b = t_start, t_end
        else:
            tr = ex_trims.get(inputs[idx]) or [0.0, 0.0]
            a = max(0.0, float(tr[0] or 0))
            b = float(tr[1] or 0)
            if b <= 0:
                b = probe_audio(inputs[idx])['duration']
            elif b > probe_audio(inputs[idx])['duration']:
                b = probe_audio(inputs[idx])['duration']
        segs = []
        if a > 0 or (b > 0 and b < probe_audio(inputs[idx])['duration'] - 1e-3):
            segs.append('atrim=start=%s:end=%s' % (_fmt(a), _fmt(b)))
            segs.append('asetpts=PTS-STARTPTS')
        segs.append('aresample=%d' % sr)
        segs.append('aformat=sample_rates=%d:channel_layouts=%s' % (sr, layout))
        fc.append('[%d:a]%s[a%d]' % (idx, ','.join(segs), idx))

    if n == 1:
        cur = 'a0'
        chain_in = '[a0]'
    else:
        cat_in = ''.join('[a%d]' % i for i in range(n))
        fc.append('%sconcat=n=%d:v=0:a=1[cat]' % (cat_in, n))
        cur = 'cat'
        chain_in = '[cat]'

    post = []
    fade_in = max(0.0, float(p.get('fade_in') or 0.0))
    fade_out = max(0.0, float(p.get('fade_out') or 0.0))
    if fade_in > 0:
        fade_in = min(fade_in, max(total_dur, 0.001))
        post.append('afade=t=in:st=0:d=%s' % _fmt(fade_in))
    if fade_out > 0 and total_dur > 0:
        fade_out = min(fade_out, total_dur)
        st = max(0.0, total_dur - fade_out)
        post.append('afade=t=out:st=%s:d=%s' % (_fmt(st), _fmt(fade_out)))
    if p.get('normalize', True):
        lufs = float(p.get('target_lufs', -16.0))
        tp = float(p.get('true_peak', -1.0))
        post.append('loudnorm=I=%s:TP=%s:LRA=11' % (_fmt(lufs), _fmt(tp)))
        # loudnorm outputs 192 kHz; bring back to target rate/layout
        post.append('aresample=%d' % sr)
        post.append('aformat=sample_rates=%d:channel_layouts=%s:sample_fmts=%s' % (sr, layout, sample_fmt))
    else:
        post.append('aformat=sample_rates=%d:channel_layouts=%s:sample_fmts=%s' % (sr, layout, sample_fmt))
    post.append('alimiter=limit=0.98:level=disabled') if False else None
    out_label = 'outa'
    fc.append('%s%s[%s]' % (chain_in, ','.join(post), out_label))

    tmp = tmp_path_for(dst)
    args += ['-filter_complex', ';'.join(fc), '-map', '[%s]' % out_label,
             '-ar', str(sr), '-ac', str(ch), '-c:a', codec, '-f', 'wav', str(tmp)]
    if log:
        log.op('音频', '转换/处理', {'输入数': n, '拼接数': len(extras), '裁剪': [t_start, t_end],
                                     '淡入': fade_in, '淡出': fade_out,
                                     '归一化': bool(p.get('normalize', True)),
                                     '响度目标': p.get('target_lufs')},
               '采样率%dHz / %d声道 / %dbit' % (sr, ch, bits))
    try:
        run_cmd(args)
        out_info = probe_audio(tmp)
        if tmp.stat().st_size == 0:
            raise RuntimeError('FFmpeg 输出为空文件')
        commit_tmp(tmp, dst)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except Exception:
            pass
        raise
    result = {'duration': out_info.get('duration', total_dur), 'sample_rate': sr,
              'channels': ch, 'bit_depth': bits, 'size': dst.stat().st_size,
              'input_info': main_info, 'total_duration': total_dur}
    return result


def trim_preview(src, dst, start, end):
    """Export a preview WAV clip (used by editor preview button)."""
    return process_audio_file(src, dst, {'normalize': False, 'trim_start': start, 'trim_end': end,
                                         'fade_in': 0, 'fade_out': 0}, None)