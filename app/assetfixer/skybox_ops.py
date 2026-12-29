# -*- coding: utf-8 -*-
"""Skybox repair: equirectangular panorama <-> cubemap six faces.

Convention: right-handed Y-up; panorama center column (u=0.5) faces +Z (front),
u increases toward +X (right). Cubemap faces use OpenGL-style orientation, sized
square. Sampling is analytic in direction space, so geometric seams are continuous.
"""
import re
import numpy as np
from pathlib import Path
from PIL import Image

from .common import tmp_path_for, commit_tmp

INPUT_EXTS = {'.png', '.jpg', '.jpeg', '.bmp', '.tga', '.tif', '.tiff', '.webp'}
FACE_KEYS = ['+x', '-x', '+y', '-y', '+z', '-z']
FACE_LABELS = {'+x': '+X 右 (Right)', '-x': '-X 左 (Left)', '+y': '+Y 上 (Top)',
               '-y': '-Y 下 (Bottom)', '+z': '+Z 前 (Front)', '-z': '-Z 后 (Back)'}

DEFAULT_SKY_PARAMS = {
    'width': 4096,
    'height': 2048,
    'quality': 90,
    'yaw_offset': 0.0,
    'seam_fix': True,
    'seam_width': 16,
    'flip_h': False,
    'flip_v': False,
    'export_faces': False,
    'face_size': 1024,
    'faces': {},          # {'+x': path, ...}
}


def classify_face_name(filename):
    """Guess cube face from filename. Returns key or None."""
    stem = Path(filename).stem.lower()
    # strip common separators
    tokens = re.split(r'[^a-z0-9+]+', stem)
    compact = re.sub(r'[^a-z0-9+]', '', stem)
    patterns = [
        ('+x', [r'(^|[^a-z])px([^a-z]|$)', r'posx', r'xpos', r'x\+', r'right', r'(^|[^a-z])r([^a-z]|$)', r'\+x']),
        ('-x', [r'(^|[^a-z])nx([^a-z]|$)', r'negx', r'xneg', r'x-', r'left', r'(^|[^a-z])l([^a-z]|$)', r'-x']),
        ('+y', [r'(^|[^a-z])py([^a-z]|$)', r'posy', r'ypos', r'y\+', r'top', r'(^|[^a-z])up([^a-z]|$)', r'\+y']),
        ('-y', [r'(^|[^a-z])ny([^a-z]|$)', r'negy', r'yneg', r'y-', r'bottom', r'(^|[^a-z])down([^a-z]|$)', r'-y']),
        ('+z', [r'(^|[^a-z])pz([^a-z]|$)', r'posz', r'zpos', r'z\+', r'front', r'(^|[^a-z])f([^a-z]|$)', r'\+z']),
        ('-z', [r'(^|[^a-z])nz([^a-z]|$)', r'negz', r'zneg', r'z-', r'back', r'backward', r'(^|[^a-z])bk?([^a-z]|$)', r'-z']),
    ]
    for key, pats in patterns:
        for pat in pats:
            if re.search(pat, stem) or (pat.startswith(r'(^') and re.search(pat, compact)):
                return key
    # direct token match against face keys e.g. "sky_+x"
    for key in FACE_KEYS:
        if key in stem or key.replace('+', 'p').replace('-', 'n') in tokens:
            return key
    return None


def auto_assign_faces(paths):
    """Map a list of image paths to face slots by filename; leftovers in sorted order."""
    res = {}
    rest = []
    for p in paths:
        k = classify_face_name(p)
        if k and k not in res:
            res[k] = str(p)
        else:
            rest.append(str(p))
    for k in FACE_KEYS:
        if k not in res and rest:
            res[k] = rest.pop(0)
    return res


def _load_rgb(path, size=None):
    im = Image.open(path)
    im = im.convert('RGB')
    if size and im.size != size:
        im = im.resize(size, Image.Resampling.LANCZOS)
    return im


def _bilinear(arr, cols, rows, wrap_x=False, wrap_y=False):
    """Bilinear sample float32 HxWxC array at float pixel coordinates. Returns Nx3."""
    H, W = arr.shape[:2]
    if wrap_x:
        cols = np.mod(cols, W)
    else:
        cols = np.clip(cols, 0, W - 1)
    if wrap_y:
        rows = np.mod(rows, H)
    else:
        rows = np.clip(rows, 0, H - 1)
    x0 = np.floor(cols).astype(np.int64)
    y0 = np.floor(rows).astype(np.int64)
    x1 = x0 + 1
    y1 = y0 + 1
    if wrap_x:
        x0 = np.mod(x0, W); x1 = np.mod(x1, W)
    else:
        x0 = np.clip(x0, 0, W - 1); x1 = np.clip(x1, 0, W - 1)
    if wrap_y:
        y0 = np.mod(y0, H); y1 = np.mod(y1, H)
    else:
        y0 = np.clip(y0, 0, H - 1); y1 = np.clip(y1, 0, H - 1)
    fx = (cols - np.floor(cols))[..., None]
    fy = (rows - np.floor(rows))[..., None]
    a = arr[y0, x0]; b = arr[y0, x1]; c = arr[y1, x0]; d = arr[y1, x1]
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


def _dir_cube(u, v, face):
    """u,v in [-1,1], v down. Returns dx,dy,dz arrays for face key."""
    if face == '+x':
        return np.ones_like(u), -v, -u
    if face == '-x':
        return -np.ones_like(u), -v, u
    if face == '+y':
        return u, np.ones_like(u), v
    if face == '-y':
        return u, -np.ones_like(u), -v
    if face == '+z':
        return u, -v, np.ones_like(u)
    return -u, -v, -np.ones_like(u)


def _dir_to_face(dx, dy, dz):
    """Return face index array (0..5 in FACE_KEYS order), and local u,v arrays."""
    ax, ay, az = np.abs(dx), np.abs(dy), np.abs(dz)
    fx = (ax >= ay) & (ax >= az)
    fy = (~fx) & (ay >= az)
    fz = (~fx) & (~fy)
    face_idx = np.zeros(dx.shape, dtype=np.int32)
    u = np.zeros_like(dx, dtype=np.float32)
    v = np.zeros_like(dx, dtype=np.float32)
    # +X / -X
    m = fx & (dx >= 0)
    face_idx[m] = 0
    u[m] = -dz[m] / ax[m]; v[m] = -dy[m] / ax[m]
    m = fx & (dx < 0)
    face_idx[m] = 1
    u[m] = dz[m] / ax[m]; v[m] = -dy[m] / ax[m]
    # +Y / -Y
    m = fy & (dy >= 0)
    face_idx[m] = 2
    u[m] = dx[m] / ay[m]; v[m] = dz[m] / ay[m]
    m = fy & (dy < 0)
    face_idx[m] = 3
    u[m] = dx[m] / ay[m]; v[m] = -dz[m] / ay[m]
    # +Z / -Z
    m = fz & (dz >= 0)
    face_idx[m] = 4
    u[m] = dx[m] / az[m]; v[m] = -dy[m] / az[m]
    m = fz & (dz < 0)
    face_idx[m] = 5
    u[m] = -dx[m] / az[m]; v[m] = -dy[m] / az[m]
    return face_idx, u, v


def cubemap_to_panorama(faces, width=4096, height=2048, yaw=0.0, chunk=128):
    """faces: dict key -> path or PIL image. Returns PIL RGB image."""
    arrays = {}
    size = 1024
    for k in FACE_KEYS:
        im = faces[k]
        if not isinstance(im, Image.Image):
            im = Image.open(im)
        im = im.convert('RGB')
        size = max(size, im.width, im.height) if False else size
        arrays[k] = im
    # use the largest common face size = max of first face (all should match); resize others
    first = arrays[FACE_KEYS[0]]
    fsize = first.width if first.width == first.height else min(first.width, first.height)
    fsize = max(64, fsize)
    arrs = []
    for k in FACE_KEYS:
        im = arrays[k]
        if im.width != fsize or im.height != fsize:
            im = im.resize((fsize, fsize), Image.Resampling.LANCZOS)
        arrs.append(np.asarray(im, dtype=np.float32))

    out = np.zeros((height, width, 3), dtype=np.uint8)
    yaw = np.deg2rad(float(yaw))
    cos_lat = np.cos
    xs = (np.arange(width, dtype=np.float32) + 0.5) / width - 0.5
    lon_row = xs * (2.0 * np.pi) + yaw
    sin_lon = np.sin(lon_row); cos_lon = np.cos(lon_row)
    for r0 in range(0, height, chunk):
        r1 = min(height, r0 + chunk)
        ys = 0.5 - (np.arange(r0, r1, dtype=np.float32) + 0.5) / height
        lat = ys * np.pi
        cl = np.cos(lat)[:, None]
        dy = np.sin(lat)[:, None] * np.ones((1, width), dtype=np.float32)
        dx = cl * sin_lon[None, :]
        dz = cl * cos_lon[None, :]
        # normalize not required for direction->cube (ratios), but normalize to keep u,v in range
        norm = np.sqrt(dx * dx + dy * dy + dz * dz) + 1e-12
        fidx, u, v = _dir_to_face(dx / norm, dy / norm, dz / norm)
        # u,v in [-1,1]; outside by numerical epsilon -> clip
        u = np.clip(u, -1.0, 1.0); v = np.clip(v, -1.0, 1.0)
        cols = (u * 0.5 + 0.5) * fsize - 0.5
        rows = (v * 0.5 + 0.5) * fsize - 0.5
        block = np.zeros((r1 - r0, width, 3), dtype=np.float32)
        for fi in range(6):
            mask = fidx == fi
            if not mask.any():
                continue
            sampled = _bilinear(arrs[fi], cols[mask], rows[mask], wrap_x=False, wrap_y=False)
            block[mask] = sampled
        out[r0:r1] = np.clip(block + 0.5, 0, 255).astype(np.uint8)
    return Image.fromarray(out, 'RGB')


def panorama_to_cubemap(im, face_size=1024, yaw=0.0):
    """im: PIL panorama. Returns dict face key -> PIL RGB image."""
    im = im.convert('RGB')
    arr = np.asarray(im, dtype=np.float32)
    H, W = arr.shape[:2]
    yaw = np.deg2rad(float(yaw))
    out = {}
    lin = np.linspace(-1, 1, face_size, dtype=np.float32)
    uu, vv = np.meshgrid(lin, lin)
    for k in FACE_KEYS:
        dx, dy, dz = _dir_cube(uu, vv, k)
        norm = np.sqrt(dx * dx + dy * dy + dz * dz)
        dx, dy, dz = dx / norm, dy / norm, dz / norm
        lon = np.arctan2(dx, dz) - yaw
        lat = np.arcsin(np.clip(dy, -1.0, 1.0))
        cols = (lon / (2.0 * np.pi) + 0.5) * W - 0.5
        rows = (0.5 - lat / np.pi) * H - 0.5
        sampled = _bilinear(arr, cols.reshape(-1), rows.reshape(-1), wrap_x=True, wrap_y=False)
        out[k] = Image.fromarray(np.clip(sampled.reshape(face_size, face_size, 3) + 0.5, 0, 255).astype(np.uint8), 'RGB')
    return out


def _blend_wrap_seam(arr, band=16):
    """Blend the equirectangular left/right border so u=0 and u=1 join smoothly."""
    if band <= 0 or arr.shape[1] < band * 4:
        return arr
    out = arr.astype(np.float32).copy()
    left = out[:, :band].copy()
    right = out[:, -band:].copy()
    # right[-1] is adjacent to left[0]
    for k in range(band):
        t = (k + 0.5) / band  # 0 at outer edge -> 1 toward inside
        # target shared boundary = weighted average near seam
        target = 0.5 * (left[:, 0] + right[:, -1])
        w = (1.0 - t) ** 1.5
        out[:, k] = left[:, k] * (1 - w) + target * w
        out[:, -band + k] = right[:, k] * (1 - w) + target * w
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def _rotate_yaw(arr, yaw_deg):
    if abs(yaw_deg) < 1e-6:
        return arr
    W = arr.shape[1]
    shift = int(round(yaw_deg / 360.0 * W))
    if shift == 0:
        return arr
    return np.roll(arr, shift, axis=1)


def process_skybox(srcs, out_dir, params=None, main_stem='skybox', log=None):
    """Convert cubemap (len(srcs)==6) or panorama (len==1) into a JPG panorama.

    Returns dict with output path(s) and metadata.
    """
    p = dict(DEFAULT_SKY_PARAMS)
    if params:
        p.update({k: v for k, v in params.items() if v is not None})
    srcs = [str(s) for s in srcs]
    width = int(p.get('width') or 4096)
    height = int(p.get('height') or 2048)
    width = max(16, width - width % 2)
    height = max(8, height - height % 2)
    quality = int(max(40, min(100, int(p.get('quality') or 90))))
    yaw = float(p.get('yaw_offset') or 0.0)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    res = {'mode': None, 'width': width, 'height': height, 'quality': quality, 'yaw': yaw,
           'seam_fix': bool(p.get('seam_fix', True)), 'outputs': []}

    if len(srcs) == 1:
        res['mode'] = 'panorama'
        im = _load_rgb(srcs[0])
        if im.size != (width, height):
            im = im.resize((width, height), Image.Resampling.LANCZOS)
        arr = np.asarray(im, dtype=np.float32).astype(np.uint8)
        arr = _rotate_yaw(arr, yaw)
        if p.get('flip_h'):
            arr = arr[:, ::-1]
        if p.get('flip_v'):
            arr = arr[::-1]
        if p.get('seam_fix', True):
            arr = _blend_wrap_seam(arr, int(p.get('seam_width') or 16))
        out_im = Image.fromarray(arr, 'RGB')
        if log:
            log.op('天空盒', '全景图规范化',
                   {'源尺寸': im.size, '输出尺寸': [width, height], '质量': quality,
                    'yaw': yaw, '接缝处理': bool(p.get('seam_fix', True)), '翻转': [bool(p.get('flip_h')), bool(p.get('flip_v'))]},
                   '%dx%d JPG' % (width, height))
    elif len(srcs) == 6 or (isinstance(p.get('faces'), dict) and len(p.get('faces') or {}) == 6):
        res['mode'] = 'cubemap'
        faces = p.get('faces') or auto_assign_faces(srcs)
        missing = [k for k in FACE_KEYS if k not in faces]
        if missing:
            raise ValueError('六面体缺少面: ' + ', '.join(missing))
        pano = cubemap_to_panorama(faces, width=width, height=height, yaw=yaw)
        arr = np.asarray(pano)
        if p.get('flip_h'):
            arr = arr[:, ::-1]
        if p.get('flip_v'):
            arr = arr[::-1]
        if p.get('seam_fix', True):
            arr = _blend_wrap_seam(arr, int(p.get('seam_width') or 16))
        out_im = Image.fromarray(arr, 'RGB')
        if log:
            log.op('天空盒', '六面体拼全景',
                   {'输出尺寸': [width, height], '质量': quality, 'yaw': yaw,
                    '接缝处理': bool(p.get('seam_fix', True)), '源': {k: Path(v).name for k, v in faces.items()}},
                   '6 面立方体映射 → 等距柱状投影 %dx%d' % (width, height))
    else:
        raise ValueError('天空盒输入应为 1 张全景图或 6 张六面图，当前为 %d 个文件' % len(srcs))

    out_path = out_dir / (main_stem + '_panorama.jpg')
    i = 1
    while out_path.exists():
        out_path = out_dir / ('%s_panorama_fixed_%03d.jpg' % (main_stem, i)); i += 1
    tmp = tmp_path_for(out_path)
    try:
        out_im.save(tmp, format='JPEG', quality=quality, optimize=True, progressive=True, subsampling=1)
        commit_tmp(tmp, out_path)
    except Exception:
        try:
            if tmp.exists(): tmp.unlink()
        except Exception:
            pass
        raise
    res['output'] = str(out_path)
    res['size'] = out_path.stat().st_size
    res['outputs'].append(str(out_path))

    # optional split panorama into six faces (+X,-X,+Y,-Y,+Z,-Z)
    if p.get('export_faces'):
        fs = int(p.get('face_size') or 1024)
        faces_imgs = panorama_to_cubemap(out_im, face_size=fs, yaw=-yaw * 0.0)
        fdir = out_dir / (main_stem + '_faces')
        fdir.mkdir(parents=True, exist_ok=True)
        names = {'+x': 'right_px', '-x': 'left_nx', '+y': 'top_py', '-y': 'bottom_ny', '+z': 'front_pz', '-z': 'back_nz'}
        exported = []
        for k in FACE_KEYS:
            fp = fdir / ('%s_%s.jpg' % (main_stem, names[k]))
            j = 1
            while fp.exists():
                fp = fdir / ('%s_%s_fixed_%03d.jpg' % (main_stem, names[k], j)); j += 1
            faces_imgs[k].save(fp, format='JPEG', quality=quality, optimize=True)
            exported.append(str(fp))
        res['faces'] = exported
        res['outputs'].extend(exported)
        if log:
            log.op('天空盒', '全景拆六面', {'面尺寸': fs, '数量': 6}, '导出 +X/-X/+Y/-Y/+Z/-Z')
    return res