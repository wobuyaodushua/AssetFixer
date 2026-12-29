# -*- coding: utf-8 -*-
"""Binary FBX 7.4 writer for AssetFixer.

Supports: node hierarchy, triangle/quad polygon meshes with normals and UVs,
Phong materials, external or embedded textures, and per-node TRS animation curves.
Geometry is written in Y-up right-handed meters with UnitScaleFactor=100.
"""
import struct
import time
import math

FBX_TICKS_PER_SEC = 46186158000
DEBUG_SKIP = set()


def _encode_scalar(v):
    if isinstance(v, bool):
        return b'C' + struct.pack('<B', 1 if v else 0)
    if isinstance(v, int):
        if -2**31 <= v < 2**31:
            return b'I' + struct.pack('<i', v)
        return b'L' + struct.pack('<q', v)
    if isinstance(v, float):
        return b'D' + struct.pack('<d', v)
    if isinstance(v, str):
        b = v.encode('utf-8')
        return b'S' + struct.pack('<I', len(b)) + b
    if isinstance(v, bytes):
        return b'R' + struct.pack('<I', len(v)) + v
    raise TypeError(type(v))


def _encode_prop(p):
    if isinstance(p, tuple):
        if len(p) == 3 and p[0] == 'ARR':
            code, vals = p[1], p[2]
            if code == 'd':
                raw = struct.pack('<%dd' % len(vals), *vals)
                item = 8
            elif code == 'l':
                raw = struct.pack('<%dq' % len(vals), *vals)
                item = 8
            elif code == 'f':
                raw = struct.pack('<%df' % len(vals), *vals)
                item = 4
            elif code == 'i':
                raw = struct.pack('<%di' % len(vals), *vals)
                item = 4
            elif code == 'b':
                raw = bytes(1 if x else 0 for x in vals)
                item = 1
            else:
                raise ValueError(code)
            return code.encode() + struct.pack('<III', len(vals), 0, len(raw)) + raw
        if len(p) == 2:
            t, val = p
            if t == 'Y':
                return b'Y' + struct.pack('<h', val)
            if t == 'I':
                return b'I' + struct.pack('<i', val)
            if t == 'F':
                return b'F' + struct.pack('<f', val)
            if t == 'D':
                return b'D' + struct.pack('<d', val)
            if t == 'L':
                return b'L' + struct.pack('<q', val)
            if t == 'S':
                b = val.encode('utf-8')
                return b'S' + struct.pack('<I', len(b)) + b
            if t == 'R':
                return b'R' + struct.pack('<I', len(val)) + val
            if t == 'C':
                return b'C' + struct.pack('<B', 1 if val else 0)
            raise ValueError(t)
    return _encode_scalar(p)


class _Node:
    __slots__ = ('name', 'props', 'children')

    def __init__(self, name, props=None, children=None):
        self.name = name
        self.props = props or []
        self.children = children or []

    def add(self, name, props=None, children=None):
        n = _Node(name, props, children)
        self.children.append(n)
        return n

    def P(self, name, typ='', label='', flags='', *values):
        props = [('S', name), ('S', typ), ('S', label), ('S', flags)]
        for v in values:
            if isinstance(v, float):
                props.append(('D', v))
            elif isinstance(v, str):
                props.append(('S', v))
            else:
                props.append(('I', int(v)))
        return self.add('P', props)


class _Writer:
    def __init__(self):
        self.buf = bytearray()

    def tell(self):
        return len(self.buf)

    def node(self, node):
        start = self.tell()
        name_b = node.name.encode('ascii')
        props_b = b''.join(_encode_prop(p) for p in node.props)
        header_len = 4 + 4 + 4 + 1 + len(name_b)
        self.buf += b'\x00' * (header_len + len(props_b))
        for ch in node.children:
            self.node(ch)
        if node.children:
            self.buf += b'\x00' * 13
        end = self.tell()
        self.buf[start:start + header_len] = struct.pack(
            '<IIIB', end, len(node.props), len(props_b), len(name_b)) + name_b
        self.buf[start + header_len:start + header_len + len(props_b)] = props_b


def _ensure_tri_or_poly(verts, polygons, normals_pv, uvs_pv, material_ids_pv):
    """Returns validated flat arrays and per-polygon-vertex normals/uvs."""
    n = len(verts)
    normals = list(normals_pv) if normals_pv is not None and len(normals_pv) == sum(len(p) for p in polygons) else []
    uvs = list(uvs_pv) if uvs_pv is not None and len(uvs_pv) == sum(len(p) for p in polygons) else []
    # generate face normals if missing
    if not normals:
        for poly in polygons:
            a = verts[poly[0]]
            b = verts[poly[1]]
            c = verts[poly[2]] if len(poly) > 2 else poly[1]
            ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
            vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            l = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            nx, ny, nz = nx / l, ny / l, nz / l
            for _ in poly:
                normals.append((nx, ny, nz))
    pv_count = sum(len(p) for p in polygons)
    if not uvs:
        uvs = [(0.0, 0.0)] * pv_count
    if not material_ids_pv or len(material_ids_pv) != len(polygons):
        material_ids_pv = [0] * len(polygons)
    return normals, uvs, list(material_ids_pv)


def build_fbx(scene):
    """scene dict keys: name, models[], meshes[], materials[], textures[], animations[].

    model:  {name, parent(-1), translation[3], rotation[3] (deg), scaling[3],
             mesh_index(-1)}
    mesh:   {name, vertices[[x,y,z]], polygons[[i,...]], normals_pv, uvs_pv,
             material_ids_pv, mesh_names?}
    material: {name, diffuse[3], opacity, emissive[3], specular[3], shininess}
    texture:  {name, filename (relative), content(bytes|None), mat_index, slot}
    animation: {name, duration, channels[{model_index, times[], translation[]|None,
                rotation_euler[]|None, scaling[]|None}]}
    """
    name = scene.get('name', 'Asset')
    models = scene.get('models') or [{
        'name': name, 'parent': -1, 'translation': [0, 0, 0],
        'rotation': [0, 0, 0], 'scaling': [1, 1, 1], 'mesh_index': 0}]
    meshes = scene.get('meshes') or []
    materials = scene.get('materials') or [{'name': 'Default', 'diffuse': [0.8, 0.8, 0.8], 'opacity': 1.0}]
    textures = scene.get('textures') or []
    animations = scene.get('animations') or []

    root = _Node('')

    # ---- header ----
    hdr = _Node('FBXHeaderExtension')
    hdr.add('FBXHeaderVersion', [('I', 1003)])
    hdr.add('FBXVersion', [('I', 7400)])
    hdr.add('EncryptionType', [('I', 0)])
    ts = hdr.add('CreationTimeStamp')
    lt = time.localtime()
    for k, v in (('Version', 1000), ('Year', lt.tm_year), ('Month', lt.tm_mon),
                 ('Day', lt.tm_mday), ('Hour', lt.tm_hour), ('Minute', lt.tm_min),
                 ('Second', lt.tm_sec), ('Millisecond', 0)):
        ts.add(k, [('I', v)])
    hdr.add('Creator', [('S', 'AssetFixer 1.0')])
    root.children.append(hdr)

    # FileId (binary magic + creation timestamp + 16 zero bytes)
    if 'header_extra' not in DEBUG_SKIP:
        file_id = _Node('FileId', [('R', bytes.fromhex(
            'f8 5a 8c 6a de f5 d9 7e ec e9 0c e3 75 8f 29 0b') + (b'\x00' * 16))])
        root.children.append(file_id)
        root.add('CreationTime', [('S', time.strftime('%Y-%m-%d %H:%M:%S') + '.000')])
        root.add('Creator', [('S', 'AssetFixer 1.0')])
        scene_info = root.add('SceneInfo', [('S', 'UserData'), ('S', '')])
        scene_info.add('Type', [('S', 'UserData')])
        scene_info.add('Version', [('I', 100)])
        scene_info.add('MetaData')
        scene_info.add('Properties70', [])

    # ---- global settings ----
    gs = _Node('GlobalSettings')
    gs.add('Version', [('I', 1000)])
    p70 = gs.add('Properties70')
    def gs_p(nm, typ, label, flags, *vals):
        props = [('S', nm), ('S', typ), ('S', label), ('S', flags)]
        for v in vals:
            if nm in ('TimeSpanStart', 'TimeSpanStop'):
                props.append(('L', int(v)))
            elif isinstance(v, float):
                props.append(('D', v))
            elif isinstance(v, str):
                props.append(('S', v))
            else:
                props.append(('I', int(v)))
        p70.add('P', props)
    gs_p('UpAxis', 'int', 'Integer', '', 1)
    gs_p('UpAxisSign', 'int', 'Integer', '', 1)
    gs_p('FrontAxis', 'int', 'Integer', '', 2)
    gs_p('FrontAxisSign', 'int', 'Integer', '', 1)
    gs_p('CoordAxis', 'int', 'Integer', '', 0)
    gs_p('CoordAxisSign', 'int', 'Integer', '', 1)
    gs_p('OriginalUpAxis', 'int', 'Integer', '', 1)
    gs_p('OriginalUpAxisSign', 'int', 'Integer', '', 1)
    gs_p('UnitScaleFactor', 'double', 'Number', '', 100.0)
    gs_p('OriginalUnitScaleFactor', 'double', 'Number', '', 100.0)
    gs_p('AmbientColor', 'ColorRGB', 'Color', '', 0.0, 0.0, 0.0)
    gs_p('DefaultCamera', 'KString', '', '', 'Producer Perspective')
    if 'gs_extra' not in DEBUG_SKIP:
        gs_p('TimeMode', 'enum', '', '', 6)
        gs_p('TimeSpanStart', 'KTime', 'Time', '', 0)
        maxdur = max([a.get('duration', 0.0) for a in animations], default=0.0)
        gs_p('TimeSpanStop', 'KTime', 'Time', '', int(maxdur * FBX_TICKS_PER_SEC))
    root.children.append(gs)

    # ---- documents ----
    docs = _Node('Documents')
    docs.add('Count', [('I', 1)])
    d = docs.add('Document', [('L', 1000000), ('S', 'Scene'), ('S', 'Scene')])
    dp = d.add('Properties70')
    dp.add('P', [('S', 'SourceObject'), ('S', ''), ('S', ''), ('S', '')])
    active_anim = animations[0]['name'] if animations else ''
    dp.add('P', [('S', 'ActiveAnimStackName'), ('S', ''), ('S', ''), ('S', active_anim)])
    d.add('RootNode', [('L', 0)])
    root.children.append(docs)
    root.add('References')

    # ---- ids ----
    ID_MODEL = 100000
    ID_GEOM = 200000
    ID_MAT = 300000
    ID_TEX = 400000
    ID_VID = 500000
    ID_ANIM = 600000
    ID_LAYER = 610000
    ID_CURVENODE = 620000
    ID_CURVE = 700000

    # ---- definitions ----
    defs = _Node('Definitions')
    defs.add('Version', [('I', 100)])
    total = len(models) + len(meshes) + len(materials) + len(textures) * 2 + len(animations) * 2
    for anim in animations:
        for ch in anim.get('channels', []):
            for key in ('translation', 'rotation_euler', 'scaling'):
                if ch.get(key):
                    total += 4
    defs.add('Count', [('I', max(total, 1))])
    def add_def(obj_type, count):
        if count > 0:
            ot = defs.add('ObjectType', [('S', obj_type)])
            ot.add('Count', [('I', count)])
    add_def('Model', len(models))
    add_def('Geometry', len(meshes))
    add_def('Material', len(materials))
    add_def('Texture', len(textures))
    add_def('Video', len(textures))
    add_def('AnimationStack', len(animations))
    add_def('AnimationLayer', len(animations))
    cn_count = sum(1 for a in animations for c in a.get('channels', [])
                   for k in ('translation', 'rotation_euler', 'scaling') if c.get(k))
    cv_count = sum(1 for a in animations for c in a.get('channels', [])
                   for k in ('translation', 'rotation_euler', 'scaling') if c.get(k))
    add_def('AnimationCurveNode', cn_count)
    add_def('AnimationCurve', cv_count * 3)
    root.children.append(defs)

    # ---- objects ----
    objects = _Node('Objects')

    # Models
    for i, m in enumerate(models):
        mid = ID_MODEL + i
        mo = objects.add('Model', [('L', mid), ('S', 'Model::' + m.get('name', 'Node%d' % i)), ('S', 'Mesh')])
        mo.add('Version', [('I', 232)])
        mp = mo.add('Properties70')
        tr = m.get('translation', [0.0, 0.0, 0.0])
        rot = m.get('rotation', [0.0, 0.0, 0.0])
        sc = m.get('scaling', [1.0, 1.0, 1.0])
        mp.P('Lcl Translation', 'Lcl Translation', '', 'A', float(tr[0]), float(tr[1]), float(tr[2]))
        mp.P('Lcl Rotation', 'Lcl Rotation', '', 'A', float(rot[0]), float(rot[1]), float(rot[2]))
        mp.P('Lcl Scaling', 'Lcl Scaling', '', 'A', float(sc[0]), float(sc[1]), float(sc[2]))
        if 'model_extra' not in DEBUG_SKIP:
            mp.P('Visibility', 'Visibility', '', 'A', 1.0)
            mp.P('DefaultAttributeIndex', 'int', 'Integer', '', 0)
            mp.P('InheritType', 'enum', '', '', 1)
            mp.P('RotationOrder', 'enum', '', '', 0)

    # Geometries
    for i, mesh in enumerate(meshes):
        gid = ID_GEOM + i
        geom = objects.add('Geometry', [('L', gid), ('S', 'Geometry::' + mesh.get('name', 'Mesh%d' % i)), ('S', 'Mesh')])
        verts = mesh['vertices']
        polys = mesh['polygons']
        normals_pv, uvs_pv, mat_ids = _ensure_tri_or_poly(
            verts, polys, mesh.get('normals_pv'), mesh.get('uvs_pv'), mesh.get('material_ids_pv'))
        gp = geom.add('Properties70')
        gp.P('Color', 'ColorRGB', 'Color', '', 0.8, 0.8, 0.8)
        vflat = []
        bmin = [float('inf')] * 3
        bmax = [float('-inf')] * 3
        for v in verts:
            for k in range(3):
                vflat.append(float(v[k]))
                if v[k] < bmin[k]: bmin[k] = v[k]
                if v[k] > bmax[k]: bmax[k] = v[k]
        if not verts:
            bmin = [0.0, 0.0, 0.0]; bmax = [0.0, 0.0, 0.0]
        gp.P('BBoxMin', 'Vector3D', 'Vector', '', float(bmin[0]), float(bmin[1]), float(bmin[2]))
        gp.P('BBoxMax', 'Vector3D', 'Vector', '', float(bmax[0]), float(bmax[1]), float(bmax[2]))
        geom.add('GeometryVersion', [('I', 124)])
        geom.add('Vertices', [('ARR', 'd', vflat)])
        pvi = []
        for poly in polys:
            for j, idx in enumerate(poly):
                pvi.append(int(idx) if j < len(poly) - 1 else (~int(idx)))
        geom.add('PolygonVertexIndex', [('ARR', 'i', pvi)])
        ne = geom.add('LayerElementNormal', [('I', 0)])
        ne.add('Version', [('I', 101)])
        ne.add('Name', [('S', '')])
        ne.add('MappingInformationType', [('S', 'ByPolygonVertex')])
        ne.add('ReferenceInformationType', [('S', 'Direct')])
        nflat = []
        for n in normals_pv:
            nflat.extend([float(n[0]), float(n[1]), float(n[2])])
        ne.add('Normals', [('ARR', 'd', nflat)])

        ue = geom.add('LayerElementUV', [('I', 0)])
        ue.add('Version', [('I', 101)])
        ue.add('Name', [('S', 'UVMap')])
        ue.add('MappingInformationType', [('S', 'ByPolygonVertex')])
        ue.add('ReferenceInformationType', [('S', 'Direct')])
        uflat = []
        for uv in uvs_pv:
            uflat.extend([float(uv[0]), float(uv[1])])
        ue.add('UV', [('ARR', 'd', uflat)])

        me = geom.add('LayerElementMaterial', [('I', 0)])
        me.add('Version', [('I', 101)])
        me.add('Name', [('S', '')])
        me.add('MappingInformationType', [('S', 'ByPolygon')])
        me.add('ReferenceInformationType', [('S', 'IndexToDirect')])
        me.add('Materials', [('ARR', 'i', [int(x) for x in mat_ids])])

        layer = geom.add('Layer', [('I', 0)])
        layer.add('Version', [('I', 100)])
        for le_type in ('LayerElementNormal', 'LayerElementUV', 'LayerElementMaterial'):
            le = layer.add('LayerElement')
            le.add('Type', [('S', le_type)])
            le.add('TypedIndex', [('I', 0)])

    # Materials
    for i, m in enumerate(materials):
        mid = ID_MAT + i
        mo = objects.add('Material', [('L', mid), ('S', 'Material::' + m.get('name', 'Mat%d' % i)), ('S', '')])
        mo.add('Version', [('I', 102)])
        mo.add('ShadingModel', [('S', 'phong')])
        mo.add('MultiLayer', [('I', 0)])
        p = mo.add('Properties70')
        col = m.get('diffuse', [0.8, 0.8, 0.8])
        op = float(m.get('opacity', 1.0))
        emp = m.get('emissive', [0.0, 0.0, 0.0])
        spc = m.get('specular', [0.2, 0.2, 0.2])
        shin = float(m.get('shininess', 20.0))
        p.P('DiffuseColor', 'Color', 'Color', '', float(col[0]), float(col[1]), float(col[2]))
        p.P('DiffuseFactor', 'Number', '', 'A', 1.0)
        p.P('SpecularColor', 'Color', 'Color', '', float(spc[0]), float(spc[1]), float(spc[2]))
        p.P('SpecularFactor', 'Number', '', 'A', 0.5)
        p.P('ShininessExponent', 'Number', '', 'A', shin)
        p.P('EmissiveColor', 'Color', 'Color', '', float(emp[0]), float(emp[1]), float(emp[2]))
        p.P('EmissiveFactor', 'Number', '', 'A', 0.0)
        p.P('TransparencyFactor', 'Number', '', 'A', float(1.0 - op))
        p.P('Opacity', 'Number', '', 'A', op)
        # custom PBR hint
        p.P('AssetFixerRoughness', 'Number', '', 'A', 0.5)
        p.P('AssetFixerMetallic', 'Number', '', 'A', 0.0)

    # Textures + Videos
    for i, t in enumerate(textures):
        tid = ID_TEX + i
        vid = ID_VID + i
        tname = t.get('name', 'Tex%d' % i)
        fn = t.get('filename', tname)
        to = objects.add('Texture', [('L', tid), ('S', 'Texture::' + tname), ('S', '')])
        to.add('Type', [('S', 'TextureVideoClip')])
        to.add('Version', [('I', 202)])
        to.add('TextureName', [('S', 'Texture::' + tname)])
        to.add('Media', [('S', 'Video::' + tname)])
        to.add('FileName', [('S', fn)])
        to.add('RelativeFilename', [('S', fn)])
        tp = to.add('Properties70')
        tp.P('UVSet', 'KString', '', '', 'UVMap')
        tp.P('UseMaterial', 'bool', '', '', 1)
        vo = objects.add('Video', [('L', vid), ('S', 'Video::' + tname), ('S', 'Clip')])
        vo.add('Type', [('S', 'Clip')])
        vo.add('Version', [('I', 102)])
        vo.add('RelativeFilename', [('S', fn)])
        vo.add('FileName', [('S', fn)])
        vo.add('UseMipMap', [('I', 0)])
        if t.get('content') is not None:
            vo.add('Content', [('R', t['content'])])

    # Animations
    anim_objs = []  # (stack_id, layer_id, [curve_nodes])
    cn_id = ID_CURVENODE
    cv_id = ID_CURVE
    for ai, anim in enumerate(animations):
        sid = ID_ANIM + ai * 10
        lid = ID_LAYER + ai
        dur_ticks = int(round(anim.get('duration', 0.0) * FBX_TICKS_PER_SEC))
        so = objects.add('AnimationStack', [('L', sid), ('S', 'AnimStack::' + anim.get('name', 'Take%d' % ai)), ('S', '')])
        sp = so.add('Properties70')
        sp.add('P', [('S', 'LocalStart'), ('S', 'KTime'), ('S', 'Time'), ('S', ''), ('L', 0)])
        sp.add('P', [('S', 'LocalStop'), ('S', 'KTime'), ('S', 'Time'), ('S', ''), ('L', dur_ticks)])
        sp.add('P', [('S', 'ReferenceStart'), ('S', 'KTime'), ('S', 'Time'), ('S', ''), ('L', 0)])
        sp.add('P', [('S', 'ReferenceStop'), ('S', 'KTime'), ('S', 'Time'), ('S', ''), ('L', dur_ticks)])
        lo = objects.add('AnimationLayer', [('L', lid), ('S', 'AnimLayer::BaseLayer'), ('S', '')])
        cn_ids = []
        for ch in anim.get('channels', []):
            mi = ch.get('model_index', 0)
            if not (0 <= mi < len(models)):
                continue
            model = models[mi]
            m_id = ID_MODEL + mi
            base_map = {
                'translation': (model.get('translation', [0, 0, 0]), 'Lcl Translation', 'T'),
                'rotation_euler': (model.get('rotation', [0, 0, 0]), 'Lcl Rotation', 'R'),
                'scaling': (model.get('scaling', [1, 1, 1]), 'Lcl Scaling', 'S'),
            }
            for key, (base, fbx_prop, tag) in base_map.items():
                values = ch.get(key)
                times = ch.get(key + '_times') or ch.get('times') or []
                if not values or not times:
                    continue
                times = list(times)
                values = list(values)
                if len(values) != len(times):
                    continue
                cnid = cn_id
                cn_id += 10
                cno = objects.add('AnimationCurveNode', [('L', cnid), ('S', 'AnimCurveNode::' + tag), ('S', '')])
                cnp = cno.add('Properties70')
                cnp.P('d|X', 'Number', '', 'A', float(base[0]))
                cnp.P('d|Y', 'Number', '', 'A', float(base[1]))
                cnp.P('d|Z', 'Number', '', 'A', float(base[2]))
                cn_ids.append((cnid, m_id, fbx_prop))
                for axis in range(3):
                    cid = cv_id
                    cv_id += 10
                    co = objects.add('AnimationCurve', [('L', cid), ('S', 'AnimCurve::'), ('S', '')])
                    co.add('Default', [('D', float(base[axis]))])
                    co.add('KeyVer', [('I', 4008)])
                    kt = [int(round(t * FBX_TICKS_PER_SEC)) for t in times]
                    kv = [float(values[i][axis]) for i in range(len(times))]
                    co.add('KeyTime', [('ARR', 'l', kt)])
                    co.add('KeyValueFloat', [('ARR', 'f', kv)])
                    co.add('KeyAttrFlags', [('ARR', 'i', [24836])])
                    co.add('KeyAttrDataFloat', [('ARR', 'f', [0.0, 0.0, 0.0, 0.0])])
                    co.add('KeyAttrRefCount', [('ARR', 'i', [len(times)])])
                    # connection curve -> curveNode recorded via extra list
                    anim_objs.append(('curve', cid, cnid, ['d|X', 'd|Y', 'd|Z'][axis]))
        anim_objs.append(('layer', lid, sid, None))
        anim_objs.append(('stack', sid, 0, None))
        anim_objs.append(('cns', lid, cn_ids, None))

    root.children.append(objects)

    # ---- connections ----
    conns = _Node('Connections')

    def C_oo(a, b):
        conns.add('C', [('S', 'OO'), ('L', a), ('L', b)])

    def C_op(a, b, prop):
        conns.add('C', [('S', 'OP'), ('L', a), ('L', b), ('S', prop)])
    for i, m in enumerate(models):
        mid = ID_MODEL + i
        parent = m.get('parent', -1)
        parent_id = 0 if parent is None or parent < 0 else ID_MODEL + parent
        C_oo(mid, parent_id)
        gi = m.get('mesh_index', -1)
        if 0 <= gi < len(meshes):
            C_oo(ID_GEOM + gi, mid)
            # connect materials used by this mesh to the model
        mat_ids = set()
        if 0 <= gi < len(meshes):
            mat_ids = set(meshes[gi].get('material_ids_pv') or [0])
        elif letters := False:
            pass
        # always connect all materials to first model (multi-material geometry needs material order on model)
        if gi >= 0 and i == 0:
            for mi in range(len(materials)):
                C_oo(ID_MAT + mi, mid)
    # if first model has no mesh but models exist, connect materials to first model anyway
    if models:
        first_mid = ID_MODEL
        for mi in range(len(materials)):
            # avoid duplicate connections: track emitted
            pass
    # simpler: connect every material to first model only (FBX geometry is connected to model)
    # If multiple models share materials, Unity resolves material layer indices per model via connections;
    # connect materials to each model that has a mesh.
    # Clear previous material connections and rebuild cleanly.
    conns.children = [c for c in conns.children if not (
        len(c.props) == 3 and c.props[0] == ('S', 'OO') and
        isinstance(c.props[1], tuple) and c.props[1][0] == 'L' and
        ID_MAT <= c.props[1][1] < ID_MAT + max(len(materials), 1))]
    for i, m in enumerate(models):
        gi = m.get('mesh_index', -1)
        if 0 <= gi < len(meshes):
            mid = ID_MODEL + i
            used = meshes[gi].get('material_ids_pv') or [0]
            used_set = sorted(set(int(x) for x in used))
            for mi in used_set:
                if 0 <= mi < len(materials):
                    C_oo(ID_MAT + mi, mid)
    # textures
    for i, t in enumerate(textures):
        C_oo(ID_VID + i, ID_TEX + i)
        mi = t.get('mat_index', 0)
        if 0 <= mi < len(materials):
            C_op(ID_TEX + i, ID_MAT + mi, t.get('slot', 'DiffuseColor'))
    # animations
    for item in anim_objs:
        kind = item[0]
        if kind == 'layer':
            C_oo(item[1], item[2])
        elif kind == 'stack':
            C_oo(item[1], item[2])
        elif kind == 'curve':
            C_op(item[1], item[2], item[3])
        elif kind == 'cns':
            lid, cn_ids = item[1], item[2]
            for cnid, mid, prop in cn_ids:
                C_oo(cnid, lid)
                C_op(cnid, mid, prop)
    root.children.append(conns)

    # ---- takes ----
    takes = root.add('Takes')
    takes.add('Current', [('S', animations[0]['name'] if animations else '')])
    for ai, anim in enumerate(animations):
        tname = anim.get('name', 'Take%d' % ai)
        take = takes.add('Take', [('S', tname)])
        dur_ticks = int(round(anim.get('duration', 0.0) * FBX_TICKS_PER_SEC))
        take.add('FileName', [('S', tname)])
        take.add('LocalTime', [('L', 0), ('L', dur_ticks)])
        take.add('ReferenceTime', [('L', 0), ('L', dur_ticks)])

    # ---- serialize ----
    w = _Writer()
    w.buf += b'Kaydara FBX Binary  \x00\x1a\x00' + struct.pack('<I', 7400)
    for ch in root.children:
        w.node(ch)
    w.buf += b'\x00' * 13
    pad = (16 - (len(w.buf) % 16)) % 16
    w.buf += b'\x00' * pad
    w.buf += bytes.fromhex('fabcab09d0c8d466b176fb831cf7267e')
    w.buf += struct.pack('<I', 7400)
    w.buf += b'\x00' * 120
    w.buf += bytes.fromhex('f85a8c6adef5d97eece90ce3758f290b')
    w.buf += b'\x00' * 4
    return bytes(w.buf)