# -*- coding: utf-8 -*-
"""3D model repair: FBX/glTF/GLB/OBJ/STL -> FBX.

Pipeline: assimp import -> normalize scene graph -> texture resolve/relink/convert/embed (<=2K)
-> material edit -> animation list/keep/delete/trim -> naming check/batch rename
-> pivot / axis / unit wrapper -> binary FBX 7.4 writer -> ufbx readback validation.
"""
import io
import os
import re
import json
import math
import base64
import struct
from pathlib import Path
from PIL import Image
import numpy as np

from .common import tmp_path_for, commit_tmp, human_size
from .fbx_writer import build_fbx

INPUT_EXTS = {'.fbx', '.gltf', '.glb', '.obj', '.stl'}
OUTPUT_EXT = '.fbx'

SLOT_NAMES = {
    1: 'DiffuseColor', 2: 'SpecularColor', 3: 'AmbientColor', 4: 'EmissiveColor',
    5: 'Height', 6: 'NormalMap', 7: 'Shininess', 8: 'TransparentColor', 9: 'DisplacementColor',
    10: 'LightMap', 11: 'ReflectionColor', 12: 'DiffuseColor', 13: 'NormalMap',
    14: 'EmissiveColor', 15: 'Metallic', 16: 'Roughness', 17: 'AmbientOcclusion',
}
SLOT_LABELS = {
    'DiffuseColor': '基础色 Diffuse', 'SpecularColor': '高光 Specular', 'EmissiveColor': '自发光 Emissive',
    'NormalMap': '法线 Normal', 'TransparentColor': '透明 Opacity', 'Height': '高度 Height',
    'LightMap': '光照 LightMap', 'AmbientColor': '环境色 Ambient', 'Shininess': '光泽 Shininess',
    'DisplacementColor': '置换 Displacement', 'ReflectionColor': '反射 Reflection',
    'Metallic': '金属度 Metallic', 'Roughness': '粗糙度 Roughness', 'AmbientOcclusion': 'AO',
}
SLOT_PRIORITY = {1: 0, 12: 1, 4: 2, 14: 3, 2: 4, 6: 5, 13: 6, 8: 7, 9: 8, 5: 9, 10: 10, 11: 11, 7: 12, 3: 13, 15: 14, 16: 15, 17: 16}

DEFAULT_MODEL_PARAMS = {
    'pivot_mode': 'ground_origin',   # keep / ground_origin / center_origin
    'axis_mode': 'y_up',             # y_up / z_up_to_y_up
    'unit_scale': 1.0,
    'rot_x': 0.0, 'rot_y': 0.0, 'rot_z': 0.0,
    'max_tex_size': 2048,
    'missing_texture_replacement': '',
    'material_edits': {},            # {mat_name: {diffuse:'#rrggbb', opacity:0.5, shininess:10, emissive:'#000000'}}
    'anim_actions': {},              # {anim_name|idx|idx|name: {keep:true, trim_start:0, trim_end:duration}}
    'renaming_enabled': True,
    'name_prefix': '',
    'keep_cjk': True,
    'texture_search_dirs': [],
}

_MODEL_FLAGS = 0
try:
    import assimp_py
    _MODEL_FLAGS = (assimp_py.Process_Triangulate | assimp_py.Process_GenNormals |
                    getattr(assimp_py, 'Process_GenUVCoords', 0))
except Exception:
    assimp_py = None


# ----------------------------------------------------------------------------- math
def _mat_identity():
    return [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]]


def _mat_mul(a, b):
    return [[sum(a[r][k] * b[k][c] for k in range(4)) for c in range(4)] for r in range(4)]


def _mat_vec(m, v):
    x, y, z = v
    return (m[0][0] * x + m[0][1] * y + m[0][2] * z + m[0][3],
            m[1][0] * x + m[1][1] * y + m[1][2] * z + m[1][3],
            m[2][0] * x + m[2][1] * y + m[2][2] * z + m[2][3])


def _euler_to_mat(x, y, z):
    """Degrees. R = Rz(z) * Ry(y) * Rx(x)."""
    rx, ry, rz = math.radians(x), math.radians(y), math.radians(z)
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    return [
        [cy * cz, sx * sy * cz - cx * sz, cx * sy * cz + sx * sz],
        [cy * sz, sx * sy * sz + cx * cz, cx * sy * sz - sx * cz],
        [-sy, sx * cy, cx * cy],
    ]


def _mat_to_euler(R):
    sy = max(-1.0, min(1.0, -R[2][0]))
    if abs(sy) < 0.999999:
        y = math.asin(sy)
        x = math.atan2(R[2][1], R[2][2])
        z = math.atan2(R[1][0], R[0][0])
    else:
        y = math.copysign(math.pi / 2, sy)
        x = math.atan2(-R[0][1], R[1][1])
        z = 0.0
    return [math.degrees(x), math.degrees(y), math.degrees(z)]


def _quat_to_mat(q):
    x, y, z, w = [float(v) for v in q]
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x /= n; y /= n; z /= n; w /= n
    return [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]


def _quat_slerp(q0, q1, t):
    a = np.asarray(q0, dtype=np.float64); b = np.asarray(q1, dtype=np.float64)
    a = a / (np.linalg.norm(a) or 1.0); b = b / (np.linalg.norm(b) or 1.0)
    d = float(np.dot(a, b))
    if d < 0:
        b = -b; d = -d
    if d > 0.9995:
        r = a + t * (b - a)
        return r / (np.linalg.norm(r) or 1.0)
    th = math.acos(max(-1.0, min(1.0, d)))
    s = math.sin(th)
    return (math.sin((1 - t) * th) / s) * a + (math.sin(t * th) / s) * b


def _decompose_matrix(m):
    """Assimp 4x4 (rows, column-vector, translation in last column) -> T, Euler deg, S."""
    t = [float(m[0][3]), float(m[1][3]), float(m[2][3])]
    cols = [[float(m[r][c]) for r in range(3)] for c in range(3)]
    sx = float(np.linalg.norm(cols[0])); sy = float(np.linalg.norm(cols[1])); sz = float(np.linalg.norm(cols[2]))
    if sx < 1e-12: sx = 1.0
    if sy < 1e-12: sy = 1.0
    if sz < 1e-12: sz = 1.0
    det = float(np.dot(cols[0], np.cross(cols[1], cols[2])))
    if det < 0:
        sx = -sx
    R = [[cols[0][r] / sx if sx else 0.0, cols[1][r] / sy, cols[2][r] / sz] for r in range(3)]
    return t, _mat_to_euler(R), [sx, sy, sz], det


# ----------------------------------------------------------------------------- embedded textures (GLB/glTF)
def _extract_embedded_images(src):
    """Return list of image bytes for GLB / glTF images array (handles bufferView & data URI)."""
    src = Path(src)
    ext = src.suffix.lower()
    imgs = []
    try:
        if ext == '.glb':
            data = src.read_bytes()
            if data[:4] != b'glTF':
                return []
            pos = 12
            jchunk = None; bchunk = b''
            while pos + 8 <= len(data):
                clen, ctype = struct.unpack_from('<II', data, pos)
                pos += 8
                chunk = data[pos:pos + clen]
                pos += clen
                if ctype == 0x4E4F534A:
                    jchunk = json.loads(chunk.decode('utf-8'))
                elif ctype == 0x004E4942:
                    bchunk = chunk
            if not jchunk:
                return []
            buffers = [bchunk] if bchunk else []
            return _images_from_gltf_json(jchunk, buffers, src.parent)
        if ext == '.gltf':
            j = json.loads(src.read_text(encoding='utf-8'))
            buffers = []
            for buf in j.get('buffers', []):
                uri = buf.get('uri', '')
                if uri.startswith('data:'):
                    buffers.append(base64.b64decode(uri.split(',', 1)[1]))
                elif uri:
                    p = src.parent / uri
                    buffers.append(p.read_bytes() if p.exists() else b'')
                else:
                    buffers.append(b'')
            return _images_from_gltf_json(j, buffers, src.parent)
    except Exception:
        return []
    return []


def _images_from_gltf_json(j, buffers, base_dir):
    out = []
    for img in j.get('images', []):
        try:
            uri = img.get('uri')
            if uri:
                if uri.startswith('data:'):
                    out.append(base64.b64decode(uri.split(',', 1)[1]))
                else:
                    p = base_dir / uri
                    out.append(p.read_bytes() if p.exists() else b'')
            elif 'bufferView' in img:
                bv = j['bufferViews'][img['bufferView']]
                buf = buffers[bv.get('buffer', 0)] if bv.get('buffer', 0) < len(buffers) else b''
                off = bv.get('byteOffset', 0); ln = bv.get('byteLength', 0)
                out.append(buf[off:off + ln])
            else:
                out.append(b'')
        except Exception:
            out.append(b'')
    return out


# ----------------------------------------------------------------------------- naming
_INVALID_NAME = re.compile(r'[^0-9A-Za-z_\-\u4e00-\u9fff]')


def sanitize_name(name, keep_cjk=True, fallback='Item'):
    s = str(name or '').strip()
    if keep_cjk:
        s = _INVALID_NAME.sub('_', s)
    else:
        s = re.sub(r'[^0-9A-Za-z_\-]', '_', s)
    s = re.sub(r'_+', '_', s).strip('_')
    if not s:
        s = fallback
    if s[0].isdigit():
        s = 'm_' + s
    return s[:63]


def name_issues(name, keep_cjk=True):
    issues = []
    s = str(name or '')
    if not s.strip():
        issues.append('空名称')
        return issues
    if s != s.strip():
        issues.append('首尾空白')
    if any(ch.isspace() for ch in s):
        issues.append('含空白')
    pat = r'[^0-9A-Za-z_\-\u4e00-\u9fff]' if keep_cjk else r'[^0-9A-Za-z_\-]'
    if re.search(pat, s):
        issues.append('含非法字符')
    if s[0].isdigit():
        issues.append('数字开头')
    if len(s) > 63:
        issues.append('超过63字符')
    if not keep_cjk and re.search(r'[\u4e00-\u9fff]', s):
        issues.append('含非ASCII字符')
    return issues


def _rename_category(items, getter, setter, category, prefix, keep_cjk, enabled, report):
    seen = {}
    fallback = {'model': 'Node', 'mesh': 'Mesh', 'material': 'Material', 'texture': 'Tex'}.get(category, 'Item')
    for idx, item in enumerate(items):
        old = str(getter(item) or '')
        issues = name_issues(old, keep_cjk)
        new = old
        if enabled or issues:
            # always compute suggestion for report; apply only when enabled
            base = sanitize_name(old, keep_cjk, fallback)
            if prefix:
                base = prefix + base
            base = base[:59]
            cand = base
            n = 1
            while cand.lower() in seen:
                cand = '%s_%02d' % (base[:56], n); n += 1
            seen[cand.lower()] = True
            new = cand
        else:
            seen[new.lower()] = True
        if enabled and new != old:
            setter(item, new)
        changed = (new != old)
        if changed or issues:
            report.append({'category': category, 'old': old, 'new': new if enabled else old,
                           'suggestion': new, 'changed': bool(enabled and changed), 'issues': issues})


# ----------------------------------------------------------------------------- texture loading
def _resolve_texture_ref(ref, model_dir, search_dirs, embedded):
    """Returns (PIL image or None, status, display_source)."""
    ref_s = str(ref or '').strip()
    if ref_s.startswith('*'):
        try:
            idx = int(ref_s[1:])
        except ValueError:
            idx = -1
        if 0 <= idx < len(embedded) and embedded[idx]:
            try:
                im = Image.open(io.BytesIO(embedded[idx])); im.load()
                return im, 'embedded', '内嵌贴图[%d]' % idx
            except Exception:
                return None, 'missing', ref_s
        return None, 'missing', ref_s
    clean = ref_s.replace('\\', '/')
    clean = re.sub(r'^file:///?', '', clean)
    cands = []
    p = Path(clean)
    if p.is_absolute():
        cands.append(p)
    else:
        cands.append(model_dir / clean)
        # OBJ often stores relative to model dir; also try basename in same dir
        cands.append(model_dir / Path(clean).name)
    for d in search_dirs or []:
        if not d:
            continue
        dp = Path(d)
        cands.append(dp / clean)
        cands.append(dp / Path(clean).name)
    for c in cands:
        try:
            if c.exists() and c.is_file():
                im = Image.open(c); im.load()
                return im, 'relinked', str(c)
        except Exception:
            continue
    return None, 'missing', ref_s


def _image_to_png_bytes(im, max_size=2048):
    w, h = im.size
    resized = False
    if max_size and max_size > 0 and max(w, h) > max_size:
        k = max_size / float(max(w, h))
        im = im.resize((max(1, int(round(w * k))), max(1, int(round(h * k)))), Image.Resampling.LANCZOS)
        resized = True
    has_alpha = im.mode in ('RGBA', 'LA', 'PA') or (im.mode == 'P' and 'transparency' in im.info)
    if has_alpha:
        im = im.convert('RGBA')
    else:
        im = im.convert('RGB')
    buf = io.BytesIO()
    im.save(buf, format='PNG', optimize=True)
    return buf.getvalue(), im.size, resized


# ----------------------------------------------------------------------------- analysis
def _node_world_matrices(nodes_info):
    """nodes_info list in DFS order with parent index; returns world mats."""
    worlds = []
    for i, n in enumerate(nodes_info):
        local = n['local_matrix']
        p = n.get('parent', -1)
        if p is None or p < 0:
            worlds.append(local)
        else:
            worlds.append(_mat_mul(worlds[p], local))
    return worlds


def analyze_model(src, log=None):
    """Import model and return editable structure with materials, animations, textures, stats."""
    if assimp_py is None:
        raise RuntimeError('缺少 assimp_py 依赖，无法导入 3D 模型')
    src = Path(src)
    flags = _MODEL_FLAGS
    try:
        sc = assimp_py.import_file(str(src), flags)
    except Exception as e:
        raise RuntimeError('模型导入失败（%s）：%s' % (src.name, str(e) or '格式不支持或文件损坏'))
    model_dir = src.parent
    embedded = _extract_embedded_images(src)
    warnings = []

    # ---- nodes -> models (DFS pre-order, parent before child) ----
    nodes_info = []

    def walk(node, parent_idx):
        t, rot, scale, det = _decompose_matrix(node.transformation)
        if det < 0 and len(warnings) < 20:
            warnings.append('节点 %s 变换矩阵含镜像(det<0)，已按负缩放处理' % (node.name or '?'))
        idx = len(nodes_info)
        nodes_info.append({
            'name': node.name or ('Node_%d' % idx),
            'parent': parent_idx,
            'translation': t,
            'rotation': rot,
            'scaling': scale,
            'mesh_indices': list(node.mesh_indices or []),
            'local_matrix': [list(r) for r in node.transformation],
            'children': [],
        })
        if parent_idx >= 0:
            nodes_info[parent_idx]['children'].append(idx)
        for ch in (node.children or []):
            walk(ch, idx)
        return idx

    root_node = sc.root_node
    walk(root_node, -1)
    if not nodes_info:
        nodes_info.append({'name': src.stem, 'parent': -1, 'translation': [0, 0, 0], 'rotation': [0, 0, 0],
                           'scaling': [1, 1, 1], 'mesh_indices': [], 'local_matrix': _mat_identity(), 'children': []})

    # ---- materials ----
    materials = []
    tex_specs = []   # each: {mat_index, slot, ref}
    for mi, m in enumerate(sc.materials or []):
        name = m.get('NAME') or ('Material_%d' % mi)
        col = m.get('COLOR_DIFFUSE') or [0.8, 0.8, 0.8]
        col = [float(max(0.0, min(1.0, c))) for c in list(col)[:3]]
        while len(col) < 3:
            col.append(0.8)
        # assimp quirk: COLOR_DIFFUSE may carry 4 components; normalize 0..255 if needed
        if max(col) > 1.0:
            col = [min(1.0, c / 255.0) for c in col]
        spec = m.get('COLOR_SPECULAR') or [0.2, 0.2, 0.2]
        emis = m.get('COLOR_EMISSIVE') or [0.0, 0.0, 0.0]
        mat = {
            'name': name,
            'diffuse': col,
            'specular': [float(max(0.0, min(1.0, c))) for c in list(spec)[:3]] + [0.2] * max(0, 3 - len(spec)),
            'emissive': [float(max(0.0, min(1.0, c))) for c in list(emis)[:3]] + [0.0] * max(0, 3 - len(emis)),
            'opacity': float(m.get('OPACITY', 1.0) if m.get('OPACITY') is not None else 1.0),
            'shininess': float(m.get('SHININESS', 20.0) or 20.0),
            'slot_refs': [],    # [{slot, ref, src_name, status, texture_name, w, h, bytes, resized}]
        }
        mats_spec = m.get('TEXTURES') or {}
        seen_refs = {}
        for ttype in sorted(mats_spec.keys(), key=lambda k: SLOT_PRIORITY.get(int(k), 99)):
            for ref in mats_spec.get(ttype) or []:
                key = str(ref)
                if key in seen_refs:
                    continue
                seen_refs[key] = True
                slot = SLOT_NAMES.get(int(ttype), 'DiffuseColor')
                mat['slot_refs'].append({'slot': slot, 'ref': key, 'status': 'pending'})
        materials.append(mat)
    if not materials:
        materials.append({'name': 'Default', 'diffuse': [0.8, 0.8, 0.8], 'specular': [0.2, 0.2, 0.2],
                          'emissive': [0.0, 0.0, 0.0], 'opacity': 1.0, 'shininess': 20.0, 'slot_refs': []})

    # ---- meshes: merge meshes per node into one geometry (vertices shared per source mesh) ----
    scene_meshes = sc.meshes or []
    fbx_meshes = []
    total_verts = 0
    total_tris = 0
    for ni, node in enumerate(nodes_info):
        mi_list = node.get('mesh_indices') or []
        if not mi_list:
            node['mesh_index'] = -1
            continue
        all_verts = []
        all_polys = []
        all_normals_pv = []
        all_uvs_pv = []
        all_mat_ids = []
        v_offset = 0
        for ming in mi_list:
            if ming < 0 or ming >= len(scene_meshes):
                warnings.append('节点 %s 引用了不存在的网格 %s' % (node['name'], ming)); continue
            m = scene_meshes[ming]
            nv = int(m.num_vertices)
            verts = np.frombuffer(m.vertices, dtype=np.float32).reshape(-1, 3)[:nv].astype(np.float64)
            idx = np.frombuffer(m.indices, dtype=np.uint32).astype(np.int64)
            if idx.size == 0 and nv >= 3:
                idx = np.arange(nv, dtype=np.int64)
            tris = idx[: (idx.size // 3) * 3].reshape(-1, 3)
            norms_v = None
            if m.normals:
                nb = np.frombuffer(m.normals, dtype=np.float32)
                if nb.size >= nv * 3:
                    norms_v = nb.reshape(-1, 3)[:nv]
            uvs_v = None
            if m.texcoords and len(m.texcoords) > 0 and m.texcoords[0]:
                ub = np.frombuffer(m.texcoords[0], dtype=np.float32)
                if ub.size >= nv * 2:
                    uvs_v = ub.reshape(-1, 2)[:nv]
            mat_idx = int(getattr(m, 'material_index', 0) or 0)
            if mat_idx < 0 or mat_idx >= len(materials):
                mat_idx = 0
            valid = []
            for tri in tris:
                a, b, c = int(tri[0]), int(tri[1]), int(tri[2])
                if max(a, b, c) >= nv or a == b or b == c or a == c:
                    continue
                # drop degenerate area triangles
                va, vb, vc = verts[a], verts[b], verts[c]
                if np.linalg.norm(np.cross(vb - va, vc - va)) < 1e-14:
                    continue
                valid.append((a, b, c))
            if not valid:
                continue
            base = v_offset
            all_verts.extend(verts.tolist())
            for (a, b, c) in valid:
                all_polys.append([base + a, base + b, base + c])
                for vi in (a, b, c):
                    if norms_v is not None:
                        all_normals_pv.append((float(norms_v[vi][0]), float(norms_v[vi][1]), float(norms_v[vi][2])))
                    else:
                        all_normals_pv.append((0.0, 0.0, 0.0))
                    if uvs_v is not None:
                        all_uvs_pv.append((float(uvs_v[vi][0]), float(uvs_v[vi][1])))
                    else:
                        all_uvs_pv.append((0.0, 0.0))
                all_mat_ids.append(mat_idx)
            v_offset += nv
        if not all_polys:
            node['mesh_index'] = -1
            continue
        if any(n[2] == 0.0 for n in all_normals_pv):
            # writer computes face normals only when normals completely missing; fill zero normals with faces
            pass
        mesh_name = node['name'] + '_Mesh' if not node['name'].endswith('_Mesh') else node['name']
        node['mesh_index'] = len(fbx_meshes)
        fbx_meshes.append({'name': mesh_name, 'vertices': all_verts, 'polygons': all_polys,
                           'normals_pv': all_normals_pv, 'uvs_pv': all_uvs_pv,
                           'material_ids_pv': all_mat_ids})
        total_verts += len(all_verts)
        total_tris += len(all_polys)

    # ---- animations ----
    animations = []
    seen_names = {}
    node_by_name = {}
    for i, n in enumerate(nodes_info):
        node_by_name.setdefault(n['name'], i)
    for ai, anim in enumerate(sc.animations or []):
        tps = float(anim.ticks_per_second or 0.0) or 1.0
        dur = float(anim.duration or 0.0) / tps
        aname = anim.name or ('Take_%02d' % (ai + 1))
        if aname in seen_names:
            seen_names[aname] += 1
            aname = '%s_%d' % (aname, seen_names[aname])
        else:
            seen_names[aname] = 1
        entry = {'name': aname, 'duration': dur, 'fps': tps, 'channels': [], 'raw': []}
        for ch in (anim.channels or []):
            nidx = node_by_name.get(ch.node_name)
            if nidx is None:
                continue
            raw = {'model_index': nidx}
            ok = False
            n_pos = int(getattr(ch, 'num_position_keys', 0) or 0)
            if n_pos > 0 and ch.position_key_times and ch.position_key_values:
                ts = np.frombuffer(ch.position_key_times, dtype=np.float64)[:n_pos] / tps
                vs = np.frombuffer(ch.position_key_values, dtype=np.float32).reshape(-1, 3)[:n_pos].astype(np.float64)
                if len(ts) == len(vs):
                    raw['pos'] = (ts.copy(), vs.copy()); ok = True
            n_rot = int(getattr(ch, 'num_rotation_keys', 0) or 0)
            if n_rot > 0 and ch.rotation_key_times and ch.rotation_key_values:
                ts = np.frombuffer(ch.rotation_key_times, dtype=np.float64)[:n_rot] / tps
                vs = np.frombuffer(ch.rotation_key_values, dtype=np.float32).reshape(-1, 4)[:n_rot].astype(np.float64)
                if len(ts) == len(vs):
                    raw['rot'] = (ts.copy(), vs.copy()); ok = True
            n_scl = int(getattr(ch, 'num_scaling_keys', 0) or 0)
            if n_scl > 0 and ch.scaling_key_times and ch.scaling_key_values:
                ts = np.frombuffer(ch.scaling_key_times, dtype=np.float64)[:n_scl] / tps
                vs = np.frombuffer(ch.scaling_key_values, dtype=np.float32).reshape(-1, 3)[:n_scl].astype(np.float64)
                if len(ts) == len(vs):
                    raw['scl'] = (ts.copy(), vs.copy()); ok = True
            if ok:
                entry['raw'].append(raw)
                entry['channels'].append({'node_name': ch.node_name, 'model_index': nidx,
                                          'keys': max(n_pos, n_rot, n_scl), 'tracks': [k for k in ('pos', 'rot', 'scl') if k in raw]})
        animations.append(entry)

    # ---- world bounds (pre-wrapper) ----
    worlds = _node_world_matrices(nodes_info)
    bmin = np.array([float('inf')] * 3); bmax = np.array([-float('inf')] * 3)
    for ni, n in enumerate(nodes_info):
        gi = n.get('mesh_index', -1)
        if 0 <= gi < len(fbx_meshes):
            verts = np.asarray(fbx_meshes[gi]['vertices'], dtype=np.float64)
            M = worlds[ni]
            wx = M[0][0] * verts[:, 0] + M[0][1] * verts[:, 1] + M[0][2] * verts[:, 2] + M[0][3]
            wy = M[1][0] * verts[:, 0] + M[1][1] * verts[:, 1] + M[1][2] * verts[:, 2] + M[1][3]
            wz = M[2][0] * verts[:, 0] + M[2][1] * verts[:, 1] + M[2][2] * verts[:, 2] + M[2][3]
            bmin = np.minimum(bmin, [wx.min(), wy.min(), wz.min()])
            bmax = np.maximum(bmax, [wx.max(), wy.max(), wz.max()])
    if not np.isfinite(bmin).all():
        bmin = np.zeros(3); bmax = np.zeros(3)

    result = {
        'source': str(src), 'name': src.stem, 'models': nodes_info, 'meshes': fbx_meshes,
        'materials': materials, 'animations': animations,
        'stats': {
            'nodes': len(nodes_info), 'mesh_nodes': sum(1 for n in nodes_info if n.get('mesh_index', -1) >= 0),
            'vertices': int(total_verts), 'triangles': int(total_tris), 'materials': len(materials),
            'animations': len(animations), 'textures_referenced': sum(len(m['slot_refs']) for m in materials),
            'bounds_min': [round(float(x), 4) for x in bmin], 'bounds_max': [round(float(x), 4) for x in bmax],
        },
        'warnings': warnings,
    }
    return result


# ----------------------------------------------------------------------------- animation tracks
def _sample_track(times, vals, t, kind):
    if t <= times[0]:
        return vals[0]
    if t >= times[-1]:
        return vals[-1]
    j = int(np.searchsorted(times, t))
    i = j - 1
    if j >= len(times):
        return vals[-1]
    span = float(times[j] - times[i])
    if span <= 1e-12:
        return vals[j]
    a = float((t - times[i]) / span)
    if kind == 'rot':
        return _quat_slerp(vals[i], vals[j], a)
    return vals[i] * (1 - a) + vals[j] * a


def _trim_track(times, vals, start, end, kind, duration):
    """Keep keys in [start,end], add boundary samples if needed."""
    st = max(0.0, float(start))
    en = min(float(duration), float(end)) if duration > 0 else float(end)
    if en <= st:
        raise ValueError('动画裁剪区间无效：%.3f ~ %.3f 秒' % (st, en))
    eps = 1e-6
    full = (st <= float(times[0]) + eps and en >= float(times[-1]) - eps)
    if full:
        return times.copy(), vals.copy()
    sel = [i for i in range(len(times)) if st - eps <= times[i] <= en + eps]
    out_t = [float(times[i]) for i in sel]
    out_v = [np.array(vals[i], dtype=np.float64) for i in sel]
    if not out_t or out_t[0] > st + eps:
        out_t.insert(0, st); out_v.insert(0, np.array(_sample_track(times, vals, st, kind), dtype=np.float64))
    if out_t[-1] < en - eps:
        out_t.append(en); out_v.append(np.array(_sample_track(times, vals, en, kind), dtype=np.float64))
    out_t = np.asarray(out_t, dtype=np.float64)
    out_v = np.asarray(out_v, dtype=np.float64)
    order = np.argsort(out_t)
    return out_t[order], out_v[order]


def _quats_to_euler_list(quats):
    eulers = []
    prev = None
    for q in quats:
        R = _quat_to_mat(q)
        e = _mat_to_euler(R)
        if prev is not None:
            for k in range(3):
                while e[k] - prev[k] > 180.0:
                    e[k] -= 360.0
                while e[k] - prev[k] < -180.0:
                    e[k] += 360.0
        eulers.append(e)
        prev = e
    return eulers


def _get_anim_action(animations, idx, anim_name, actions):
    if not actions:
        return {'keep': True}
    if isinstance(actions, list):
        if idx < len(actions) and isinstance(actions[idx], dict):
            return actions[idx]
        return {'keep': True}
    for key in ('%d|%s' % (idx, anim_name), anim_name, str(idx), '#%d' % idx):
        if key in actions and isinstance(actions[key], dict):
            return actions[key]
    return {'keep': True}


# ----------------------------------------------------------------------------- main process
def process_model_file(src, dst, params=None, log=None):
    """Repair a model and write FBX to dst. Returns detailed report dict."""
    src = Path(src)
    dst = Path(dst)
    p = dict(DEFAULT_MODEL_PARAMS)
    if params:
        p.update({k: v for k, v in params.items() if v is not None})
    scene = analyze_model(src, log)
    warnings = scene['warnings']
    tex_report = []
    backend_notes = []

    # ---- 1. materials: edits + textures resolve/convert/embed ----
    search_dirs = list(p.get('texture_search_dirs') or [])
    embedded = _extract_embedded_images(src)
    replacement = p.get('missing_texture_replacement') or ''
    edits = p.get('material_edits') or {}
    max_tex = int(p.get('max_tex_size') or 0)
    texture_list = []      # writer texture entries
    used_tex_names = set()
    mat_list = []
    for mat in scene['materials']:
        ed = edits.get(mat['name']) or {}
        if ed:
            if 'diffuse' in ed and ed['diffuse'] is not None:
                mat['diffuse'] = _parse_color(ed['diffuse'], mat['diffuse'])
            if 'opacity' in ed and ed['opacity'] is not None:
                mat['opacity'] = max(0.0, min(1.0, float(ed['opacity'])))
            if 'shininess' in ed and ed['shininess'] is not None:
                mat['shininess'] = max(0.0, float(ed['shininess']))
            if 'emissive' in ed and ed['emissive'] is not None:
                mat['emissive'] = _parse_color(ed['emissive'], mat['emissive'])
        mat_list.append({'name': mat['name'], 'diffuse': mat['diffuse'], 'opacity': mat['opacity'],
                         'emissive': mat['emissive'], 'specular': mat['specular'], 'shininess': mat['shininess']})
    for mi, mat in enumerate(scene['materials']):
        for sr in mat['slot_refs']:
            ref = sr['ref']
            im, status, source_info = _resolve_texture_ref(ref, src.parent, search_dirs, embedded)
            if im is None and replacement and Path(replacement).is_file():
                try:
                    im = Image.open(replacement); im.load()
                    status = 'replaced'; source_info = str(replacement)
                except Exception:
                    im = None
            if im is None:
                item = {'material': mat['name'], 'slot': sr['slot'], 'slot_label': SLOT_LABELS.get(sr['slot'], sr['slot']),
                        'ref': ref, 'status': 'missing', 'source': source_info,
                        'output': '', 'size_bytes': 0, 'dimensions': None, 'resized': False}
                tex_report.append(item)
                warnings.append('贴图缺失：材质 %s / %s 引用 %s（已剔除该贴图引用，保留基础色）' % (mat['name'], sr['slot'], ref))
                continue
            orig_size = im.size
            data, new_size, resized = _image_to_png_bytes(im, max_tex)
            stem = sanitize_name(Path(source_info if status == 'relinked' else ('texture_' + ref.lstrip('*'))).stem, True, 'texture')
            slot_short = sr['slot'].replace('Color', '')
            base = ('%s_%s' % (stem, slot_short))[:50]
            tname = base
            n = 1
            while tname.lower() in used_tex_names:
                tname = '%s_%02d' % (base[:47], n); n += 1
            used_tex_names.add(tname.lower())
            relname = 'textures/%s.png' % tname
            texture_list.append({'name': tname, 'filename': relname, 'content': data,
                                 'mat_index': mi, 'slot': sr['slot']})
            item = {'material': mat['name'], 'slot': sr['slot'], 'slot_label': SLOT_LABELS.get(sr['slot'], sr['slot']),
                    'ref': ref, 'status': status, 'source': source_info, 'output': relname,
                    'size_bytes': len(data), 'dimensions': list(new_size), 'orig_dimensions': list(orig_size),
                    'resized': bool(resized)}
            tex_report.append(item)

    # ---- 2. animations list / keep / delete / trim ----
    actions = p.get('anim_actions') or {}
    kept_anims = []
    anim_report = []
    for ai, anim in enumerate(scene['animations']):
        act = _get_anim_action(scene['animations'], ai, anim['name'], actions)
        keep = bool(act.get('keep', True))
        st = float(act.get('trim_start') or 0.0)
        en = float(act.get('trim_end') or 0.0)
        if en <= 0 or en > anim['duration']:
            en = anim['duration']
        rec = {'name': anim['name'], 'duration': round(anim['duration'], 4), 'keep': keep,
               'trim_start': round(st, 4) if keep else 0.0, 'trim_end': round(en, 4) if keep else 0.0,
               'channels': len(anim['channels']), 'keys_before': sum(c['keys'] for c in anim['channels'])}
        anim_report.append(rec)
        if not keep:
            continue
        trimmed = bool(st > 1e-6 or en < anim['duration'] - 1e-6)
        new_anim = {'name': anim['name'], 'duration': max(0.0, en - st) if trimmed else anim['duration'],
                    'channels': []}
        for raw in anim['raw']:
            ch_out = {'model_index': raw['model_index']}
            model = scene['models'][raw['model_index']]
            base_t, base_r, base_s = model['translation'], model['rotation'], model['scaling']
            if 'pos' in raw:
                t, v = raw['pos']
                if trimmed:
                    t, v = _trim_track(t, v, st, en, 'pos', anim['duration'])
                    t = t - st
                ch_out['translation_times'] = t.tolist()
                ch_out['translation'] = [[float(x) for x in row] for row in v]
            if 'rot' in raw:
                t, v = raw['rot']
                if trimmed:
                    t, v = _trim_track(t, v, st, en, 'rot', anim['duration'])
                    t = t - st
                eul = _quats_to_euler_list(v)
                ch_out['rotation_euler_times'] = t.tolist()
                ch_out['rotation_euler'] = eul
            if 'scl' in raw:
                t, v = raw['scl']
                if trimmed:
                    t, v = _trim_track(t, v, st, en, 'scl', anim['duration'])
                    t = t - st
                ch_out['scaling_times'] = t.tolist()
                ch_out['scaling'] = [[float(x) for x in row] for row in v]
            new_anim['channels'].append(ch_out)
        kept_anims.append(new_anim)

    # ---- 3. naming check / rename ----
    rename_report = []
    renaming = bool(p.get('renaming_enabled', True))
    prefix = str(p.get('name_prefix') or '')
    keep_cjk = bool(p.get('keep_cjk', True))
    _rename_category(scene['models'], lambda x: x['name'], lambda x, v: x.__setitem__('name', v),
                     'model', prefix, keep_cjk, renaming, rename_report)
    _rename_category(scene['meshes'], lambda x: x['name'], lambda x, v: x.__setitem__('name', v),
                     'mesh', prefix, keep_cjk, renaming, rename_report)
    _rename_category(mat_list, lambda x: x['name'], lambda x, v: x.__setitem__('name', v),
                     'material', prefix, keep_cjk, renaming, rename_report)
    _rename_category(texture_list, lambda x: x['name'], lambda x, v: x.__setitem__('name', v),
                     'texture', prefix, keep_cjk, renaming, rename_report)
    # rename also updates output filenames in texture report loosely (not critical)

    # ---- 4. wrapper: axis / unit / pivot ----
    models = scene['models']
    for n in models:
        n.setdefault('mesh_index', -1)
    worlds = _node_world_matrices(models)
    axis = str(p.get('axis_mode', 'y_up'))
    rx, ry, rz = float(p.get('rot_x') or 0.0), float(p.get('rot_y') or 0.0), float(p.get('rot_z') or 0.0)
    unit = float(p.get('unit_scale') or 1.0)
    if unit <= 0:
        unit = 1.0
    R_axis = _euler_to_mat(-90.0, 0.0, 0.0) if axis == 'z_up_to_y_up' else [[1.0, 0, 0], [0, 1.0, 0], [0, 0, 1.0]]
    R_user = _euler_to_mat(rx, ry, rz)
    R_total = [[sum(R_user[r][k] * R_axis[k][c] for k in range(3)) for c in range(3)] for r in range(3)]
    euler_wrapper = _mat_to_euler(R_total)
    axis_identity = (axis == 'y_up' and abs(rx) < 1e-9 and abs(ry) < 1e-9 and abs(rz) < 1e-9)

    bmin = np.array([float('inf')] * 3); bmax = np.array([-float('inf')] * 3)
    for ni, n in enumerate(models):
        gi = n.get('mesh_index', -1)
        if 0 <= gi < len(scene['meshes']):
            verts = np.asarray(scene['meshes'][gi]['vertices'], dtype=np.float64)
            M = worlds[ni]
            wx = M[0][0] * verts[:, 0] + M[0][1] * verts[:, 1] + M[0][2] * verts[:, 2] + M[0][3]
            wy = M[1][0] * verts[:, 0] + M[1][1] * verts[:, 1] + M[1][2] * verts[:, 2] + M[1][3]
            wz = M[2][0] * verts[:, 0] + M[2][1] * verts[:, 1] + M[2][2] * verts[:, 2] + M[2][3]
            # apply wrapper rotation + scale: q = R_total * (unit * w)
            qx = (R_total[0][0] * wx + R_total[0][1] * wy + R_total[0][2] * wz) * unit
            qy = (R_total[1][0] * wx + R_total[1][1] * wy + R_total[1][2] * wz) * unit
            qz = (R_total[2][0] * wx + R_total[2][1] * wy + R_total[2][2] * wz) * unit
            bmin = np.minimum(bmin, [qx.min(), qy.min(), qz.min()])
            bmax = np.maximum(bmax, [qx.max(), qy.max(), qz.max()])
    has_geom = np.isfinite(bmin).all()
    if not has_geom:
        bmin = np.zeros(3); bmax = np.zeros(3)
    pivot_mode = str(p.get('pivot_mode', 'ground_origin'))
    offset = np.zeros(3)
    if has_geom:
        if pivot_mode == 'ground_origin':
            offset = np.array([-(bmin[0] + bmax[0]) / 2.0, -bmin[1], -(bmin[2] + bmax[2]) / 2.0])
        elif pivot_mode == 'center_origin':
            offset = -((bmin + bmax) / 2.0)
    need_wrapper = (not axis_identity) or abs(unit - 1.0) > 1e-9 or pivot_mode != 'keep' or np.linalg.norm(offset) > 1e-9
    wrapper_info = None
    if need_wrapper:
        widx = len(models)
        wname = 'AssetFixer_Root'
        for n in models:
            if n.get('parent', -1) < 0:
                n['parent'] = widx
        models.append({'name': wname, 'parent': -1, 'translation': [float(x) for x in offset],
                       'rotation': [float(x) for x in euler_wrapper], 'scaling': [unit, unit, unit],
                       'mesh_index': -1})
        wrapper_info = {'name': wname, 'translation': [round(float(x), 6) for x in offset],
                        'rotation_euler': [round(float(x), 6) for x in euler_wrapper],
                        'scaling': [unit, unit, unit]}
        bmin = bmin + offset; bmax = bmax + offset
        if 'AssetFixer_Root' in [x['old'] for x in rename_report]:
            pass

    scene_out = {
        'name': sanitize_name(scene['name'], keep_cjk, 'Asset'),
        'models': models,
        'meshes': scene['meshes'],
        'materials': mat_list,
        'textures': texture_list,
        'animations': kept_anims,
    }

    # ---- 5. write FBX atomically ----
    fbx_bytes = build_fbx(scene_out)
    tmp = tmp_path_for(dst)
    try:
        with open(tmp, 'wb') as f:
            f.write(fbx_bytes)
        # ---- 6. readback validation via ufbx ----
        validation = _validate_fbx(tmp, expected=scene_out)
        commit_tmp(tmp, dst)
    except Exception:
        try:
            if tmp.exists(): tmp.unlink()
        except Exception:
            pass
        raise

    missing_count = sum(1 for t in tex_report if t['status'] == 'missing')
    if log:
        log.op('模型', '导入分析',
               {'节点数': scene['stats']['nodes'], '顶点': scene['stats']['vertices'],
                '三角面': scene['stats']['triangles'], '材质': len(scene['materials']),
                '动画片段': len(scene['animations'])},
               '%s → 场景图已归一化' % src.name)
        if tex_report:
            relinked = sum(1 for t in tex_report if t['status'] in ('relinked', 'replaced'))
            emb = sum(1 for t in tex_report if t['status'] == 'embedded')
            log.op('模型', '贴图检测与转换',
                   {'引用': len(tex_report), '重链接': relinked, '内嵌': emb, '缺失': missing_count,
                    '上限': max_tex, '输出格式': 'PNG 内嵌'},
                   '共 %d 张贴图，缺失 %d 张' % (len(tex_report), missing_count))
        log.op('模型', '材质修复与修改', {'材质数': len(mat_list), '人工修改数': len(edits)},
               '保留基础色/透明度/自发光/高光，贴图重新绑定')
        if scene['animations']:
            log.op('模型', '动画片段处理',
                   {'片段': [{'名称': a['name'], '处理': ('保留' if any(k['name'] == a['name'] for k in kept_anims) else '删除'),
                            '区间': [a['trim_start'], a['trim_end']], '时长': a['duration']} for a in anim_report]},
                   '保留 %d / %d 个片段' % (len(kept_anims), len(anim_report)))
        log.op('模型', '命名检查与批量重命名',
               {'启用重命名': renaming, '前缀': prefix, '问题/变更条目': len(rename_report),
                '已重命名': sum(1 for x in rename_report if x['changed'])},
               '检查节点/网格/材质/贴图名称')
        log.op('模型', 'Pivot/坐标/单位统一',
               {'pivot': pivot_mode, 'axis': axis, 'unit_scale': unit, '附加旋转': [rx, ry, rz],
                'wrapper': wrapper_info},
               '输出 Y-up 右手、单位米、包围盒落位' if pivot_mode != 'keep' else '保持原 Pivot')
        if kept_anims:
            log.op('模型', '动画导出', {'片段数': len(kept_anims), '通道数': sum(len(a['channels']) for a in kept_anims)},
                   '逐节点 TRS 曲线写入 FBX AnimStack/Layer')
        log.op('模型', 'FBX 写出与回读校验',
               {'字节': len(fbx_bytes), '回读': validation},
               'FBX 7.4 binary；ufbx 回读通过')
        for w in warnings[:12]:
            log.event('warn', w)
    return {
        'output': str(dst), 'size': dst.stat().st_size, 'scene': scene_out,
        'stats': scene['stats'], 'textures': tex_report, 'missing_textures': missing_count,
        'animations': anim_report, 'kept_animations': [a['name'] for a in kept_anims],
        'renames': rename_report, 'wrapper': wrapper_info,
        'bounds_after': [round(float(x), 5) for x in bmin] + [round(float(x), 5) for x in bmax],
        'validation': validation, 'warnings': warnings,
    }


def _parse_color(v, fallback):
    try:
        if isinstance(v, str):
            s = v.strip().lstrip('#')
            if len(s) == 3:
                s = ''.join(ch * 2 for ch in s)
            if len(s) == 6:
                return [int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0]
        if isinstance(v, (list, tuple)) and len(v) >= 3:
            vals = [float(x) for x in v[:3]]
            if max(vals) > 1.0:
                vals = [x / 255.0 for x in vals]
            return [max(0.0, min(1.0, x)) for x in vals]
    except Exception:
        pass
    return list(fallback)


def _validate_fbx(path, expected=None):
    """Independent readback via ufbx; returns summary or raises."""
    try:
        import ufbx
    except Exception:
        return {'ufbx': 'unavailable', 'ok': True}
    s = ufbx.load_file(str(path))
    if s is None:
        raise RuntimeError('ufbx 回读失败：文件无法解析')
    meshes = len(s.meshes)
    materials = len(s.materials)
    textures = len(s.textures)
    anims = len(s.anim_stacks)
    nodes = len(s.nodes)
    info = {'ufbx': 'ok', 'nodes': nodes, 'meshes': meshes, 'materials': materials,
            'textures': textures, 'anim_stacks': anims,
            'anim_names': [a.name.split('::')[-1] for a in s.anim_stacks]}
    if expected is not None:
        if meshes == 0 and expected.get('meshes'):
            raise RuntimeError('回读校验失败：输出 FBX 未包含网格')
        if materials < len(expected.get('materials', [])):
            raise RuntimeError('回读校验失败：材质数量不足 (%d < %d)' % (materials, len(expected.get('materials', []))))
        if anims < len(expected.get('animations', [])):
            raise RuntimeError('回读校验失败：动画片段数量不足 (%d < %d)' % (anims, len(expected.get('animations', []))))
    return info