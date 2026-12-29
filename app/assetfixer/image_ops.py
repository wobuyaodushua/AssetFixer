# -*- coding: utf-8 -*-
"""Image repair pipeline: crop / rotate / flip / resize / transparency / brush / text,
then encode to PNG (source used alpha or transparency edits) or JPG under a size cap."""
import io
import os
import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter

from .common import tmp_path_for, commit_tmp

INPUT_EXTS = {'.png', '.jpg', '.jpeg', '.bmp', '.tga', '.tif', '.tiff', '.webp'}
DEFAULT_MAX_BYTES = 1_000_000

DEFAULT_IMAGE_PARAMS = {
    'crop': None,            # [x, y, w, h] in source pixels
    'rotate': 0,             # degrees counter-clockwise, expand canvas
    'flip': 'none',          # none / h / v
    'resize_mode': 'none',   # none / percent / size
    'resize_percent': 100.0,
    'width': 0,
    'height': 0,
    'keep_aspect': True,
    'draw_ops': [],          # list of {type: erase_rect|erase_ellipse|brush|text, ...} in FINAL px
    'max_bytes': DEFAULT_MAX_BYTES,
    'format': 'auto',        # auto / png / jpg
}


def _has_alpha_used(im):
    if im.mode in ('RGBA', 'LA'):
        a = im.getchannel('A')
        mn, _ = a.getextrema()
        return mn < 250
    if im.mode == 'P' and 'transparency' in im.info:
        return True
    return False


def load_image(src):
    """Load image applying EXIF orientation. Returns (RGB/RGBA image, alpha_used bool, info)."""
    im = Image.open(src)
    info = {'source_mode': im.mode, 'source_size': im.size, 'source_format': im.format}
    try:
        im = ImageOps.exif_transpose(im)
    except Exception:
        pass
    alpha_used = _has_alpha_used(im)
    if im.mode in ('RGBA', 'LA', 'P', 'PA') or 'transparency' in im.info:
        im = im.convert('RGBA')
    elif im.mode in ('I;16', 'I;16B', 'I;16L', 'I', 'F'):
        # 16-bit grayscale / float -> 8-bit
        import numpy as np
        arr = np.asarray(im).astype('float32')
        mx = float(arr.max()) or 1.0
        arr = (arr / mx * 255.0).clip(0, 255).astype('uint8')
        im = Image.fromarray(arr, 'L').convert('RGB')
    else:
        im = im.convert('RGB')
    return im, alpha_used, info


def geometry_transform(im, params):
    """Apply crop -> rotate -> flip -> resize. Returns transformed image."""
    p = params
    crop = p.get('crop')
    if crop:
        x, y, w, h = [int(round(float(v))) for v in crop]
        W, H = im.size
        x = max(0, min(x, W - 1)); y = max(0, min(y, H - 1))
        w = max(1, min(w, W - x)); h = max(1, min(h, H - y))
        im = im.crop((x, y, x + w, y + h))
    rot = float(p.get('rotate') or 0)
    if rot:
        im = im.rotate(rot, expand=True, resample=Image.Resampling.BICUBIC)
    flip = p.get('flip', 'none')
    if flip == 'h':
        im = ImageOps.mirror(im)
    elif flip == 'v':
        im = ImageOps.flip(im)
    mode = p.get('resize_mode', 'none')
    W, H = im.size
    tw, th = W, H
    if mode == 'percent':
        sc = max(1.0, float(p.get('resize_percent') or 100.0)) / 100.0
        tw, th = max(1, int(round(W * sc))), max(1, int(round(H * sc)))
    elif mode == 'size':
        rw = int(p.get('width') or 0); rh = int(p.get('height') or 0)
        if rw > 0 and rh > 0:
            if p.get('keep_aspect', True):
                k = min(rw / W, rh / H)
                tw, th = max(1, int(round(W * k))), max(1, int(round(H * k)))
            else:
                tw, th = rw, rh
        elif rw > 0:
            tw = rw; th = max(1, int(round(H * rw / W)))
        elif rh > 0:
            th = rh; tw = max(1, int(round(W * rh / H)))
    if (tw, th) != (W, H):
        im = im.resize((tw, th), Image.Resampling.LANCZOS)
    return im


def _load_font(size):
    font_candidates = [
        r'C:\Windows\Fonts\msyh.ttc', r'C:\Windows\Fonts\msyhbd.ttc',
        r'C:\Windows\Fonts\simhei.ttf', r'C:\Windows\Fonts\simsun.ttc',
        r'C:\Windows\Fonts\arial.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
    ]
    for fp in font_candidates:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _hex_to_rgba(color, opacity=1.0):
    """color '#RRGGBB' or tuple. Returns RGBA tuple with alpha = opacity*255."""
    if isinstance(color, str):
        c = color.lstrip('#')
        if len(c) == 3:
            c = ''.join(ch * 2 for ch in c)
        r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    else:
        r, g, b = [int(x) for x in color[:3]]
    a = int(round(max(0.0, min(1.0, float(opacity))) * 255))
    return (r, g, b, a)


def draw_ops(im, ops):
    """Apply erase rect/ellipse/brush and paint brush / text. Returns (image, touched_alpha)."""
    touched_alpha = False
    needs_alpha = any(o.get('type', '').startswith('erase') for o in ops or [])
    if needs_alpha and im.mode != 'RGBA':
        im = im.convert('RGBA')
    W, H = im.size
    for op in ops or []:
        t = op.get('type')
        if t in ('erase_rect', 'erase_ellipse'):
            overlay = Image.new('RGBA', im.size, (0, 0, 0, 0))
            d = ImageDraw.Draw(overlay)
            x, y, w, h = [int(round(float(v))) for v in op.get('rect', [0, 0, 10, 10])]
            box = (x, y, x + w, y + h)
            if t == 'erase_rect':
                d.rectangle(box, fill=(0, 0, 0, 255))
            else:
                d.ellipse(box, fill=(0, 0, 0, 255))
            r, g, b, a = im.split()
            from PIL import ImageChops
            a = ImageChops.subtract(a, overlay.getchannel('A'))
            im = Image.merge('RGBA', (r, g, b, a))
            touched_alpha = True
        elif t == 'brush':
            overlay = Image.new('RGBA', im.size, (0, 0, 0, 0))
            d = ImageDraw.Draw(overlay)
            pts = [(float(px), float(py)) for px, py in op.get('points', [])]
            width = max(1, int(op.get('size', 8)))
            col = _hex_to_rgba(op.get('color', '#ff3b30'), op.get('opacity', 1.0))
            if len(pts) == 1:
                x, y = pts[0]
                d.ellipse((x - width / 2, y - width / 2, x + width / 2, y + width / 2), fill=col)
            elif len(pts) > 1:
                d.line(pts, fill=col, width=width, joint='curve')
                for (x, y) in (pts[0], pts[-1]):
                    d.ellipse((x - width / 2, y - width / 2, x + width / 2, y + width / 2), fill=col)
            if im.mode == 'RGBA':
                im = Image.alpha_composite(im, overlay)
            else:
                im = Image.alpha_composite(im.convert('RGBA'), overlay).convert('RGB')
        elif t == 'text':
            overlay = Image.new('RGBA', im.size, (0, 0, 0, 0))
            d = ImageDraw.Draw(overlay)
            text = str(op.get('text', ''))
            size = max(6, int(op.get('size', 32)))
            font = _load_font(size)
            col = _hex_to_rgba(op.get('color', '#ffffff'), op.get('opacity', 1.0))
            x, y = float(op.get('x', 10)), float(op.get('y', 10))
            stroke_w = int(op.get('stroke_width', 0) or 0)
            stroke_col = _hex_to_rgba(op.get('stroke_color', '#000000'), op.get('opacity', 1.0))
            d.text((x, y), text, font=font, fill=col, stroke_width=stroke_w,
                   stroke_fill=stroke_col if stroke_w > 0 else None)
            if im.mode == 'RGBA':
                im = Image.alpha_composite(im, overlay)
            else:
                im = Image.alpha_composite(im.convert('RGBA'), overlay).convert('RGB')
    return im, touched_alpha


def render_image(src, params):
    """Full pipeline. Returns (PIL image, meta dict) without encoding."""
    p = dict(DEFAULT_IMAGE_PARAMS)
    if params:
        p.update({k: v for k, v in params.items() if v is not None})
    im, alpha_used, info = load_image(src)
    im = geometry_transform(im, p)
    im, touched_alpha = draw_ops(im, p.get('draw_ops') or [])
    has_alpha = (im.mode == 'RGBA') and (alpha_used or touched_alpha)
    meta = {'source_info': info, 'alpha_used': alpha_used, 'touched_alpha': touched_alpha,
            'has_alpha': has_alpha, 'size': im.size}
    return im, meta


def _encode_jpg(im, max_bytes, allow_downscale=True):
    """Encode JPG <= max_bytes, lowering quality then optionally downscaling."""
    cur = im.convert('RGB')
    steps = []
    for _ in range(8):
        lo, hi = 30, 95
        best = None
        while lo <= hi:
            q = (lo + hi) // 2
            buf = io.BytesIO()
            cur.save(buf, format='JPEG', quality=q, optimize=True, progressive=True, subsampling=2)
            data = buf.getvalue()
            if len(data) <= max_bytes:
                best = (data, q)
                lo = q + 1
            else:
                hi = q - 1
        if best:
            return best[0], cur, steps + [('jpeg_quality', best[1])]
        # quality 30 still too large -> downscale
        if not allow_downscale:
            break
        nw, nh = max(1, int(cur.width * 0.9)), max(1, int(cur.height * 0.9))
        if nw == cur.width and nh == cur.height:
            break
        cur = cur.resize((nw, nh), Image.Resampling.LANCZOS)
        steps.append(('downscale', (nw, nh)))
    buf = io.BytesIO()
    cur.save(buf, format='JPEG', quality=30, optimize=True, progressive=True, subsampling=2)
    return buf.getvalue(), cur, steps


def _encode_png(im, max_bytes, allow_downscale=True):
    cur = im
    steps = []
    def save_png(img):
        buf = io.BytesIO()
        img.save(buf, format='PNG', optimize=True)
        return buf.getvalue()
    data = save_png(cur)
    if len(data) <= max_bytes:
        return data, cur, steps
    steps.append(('png_optimize', len(data)))
    # try palette quantize with alpha (PNG8)
    try:
        q = cur.quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
        buf = io.BytesIO(); q.save(buf, format='PNG', optimize=True)
        if len(buf.getvalue()) < len(data):
            data = buf.getvalue(); cur = q
            steps.append(('png_quantize', 256, len(data)))
            if len(data) <= max_bytes:
                return data, cur, steps
    except Exception:
        pass
    if allow_downscale:
        for _ in range(12):
            nw, nh = max(1, int(cur.width * 0.9)), max(1, int(cur.height * 0.9))
            if nw == cur.width and nh == cur.height:
                break
            cur = cur.resize((nw, nh), Image.Resampling.LANCZOS)
            steps.append(('downscale', (nw, nh)))
            data = save_png(cur)
            if len(data) <= max_bytes:
                return data, cur, steps
    return data, cur, steps


def process_image_file(src, dst, params=None, log=None):
    """Process image and write to dst (final path). Returns meta dict."""
    src = Path(src)
    dst = Path(dst)
    p = dict(DEFAULT_IMAGE_PARAMS)
    if params:
        p.update({k: v for k, v in params.items() if v is not None})
    max_bytes = int(p.get('max_bytes') or DEFAULT_MAX_BYTES)
    im, meta = render_image(src, p)
    fmt = p.get('format', 'auto')
    use_png = meta['has_alpha'] or fmt == 'png'
    if fmt == 'jpg':
        use_png = False
    if use_png:
        if im.mode == 'RGB':
            im = im.convert('RGBA') if meta['alpha_used'] or meta['touched_alpha'] else im
        data, final_im, steps = _encode_png(im, max_bytes, p.get('allow_downscale', True))
        ext = '.png'
    else:
        data, final_im, steps = _encode_jpg(im, max_bytes, p.get('allow_downscale', True))
        ext = '.jpg'
    tmp = tmp_path_for(dst)
    try:
        with open(tmp, 'wb') as f:
            f.write(data)
        commit_tmp(tmp, dst)
    except Exception:
        try:
            if tmp.exists(): tmp.unlink()
        except Exception:
            pass
        raise
    meta.update({'format': 'PNG' if use_png else 'JPEG', 'size_bytes': len(data),
                 'final_size': final_im.size, 'encode_steps': steps,
                 'within_limit': len(data) <= max_bytes, 'max_bytes': max_bytes})
    if log:
        log.op('图片', '处理并导出',
               {'输出格式': meta['format'], '尺寸': meta['final_size'], '字节': len(data),
                '裁剪': p.get('crop'), '旋转': p.get('rotate'), '翻转': p.get('flip'),
                '缩放': [p.get('resize_mode'), p.get('resize_percent'), p.get('width'), p.get('height')],
                '绘制操作数': len(p.get('draw_ops') or [])},
               '%s %s ≤%s 字节' % (meta['format'], 'x'.join(map(str, meta['final_size'])), max_bytes))
    return meta


def make_thumbnail(src, box=(320, 240)):
    im, alpha, info = load_image(src)
    im.thumbnail(box, Image.Resampling.LANCZOS)
    return im, info