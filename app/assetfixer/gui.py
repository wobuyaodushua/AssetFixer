# -*- coding: utf-8 -*-
"""PySide6 desktop GUI for AssetFixer."""
import os
import json
import traceback
from pathlib import Path

from PySide6.QtCore import (Qt, QThread, Signal, QSize, QPointF, QRectF, QPropertyAnimation,
                            QEasingCurve, QParallelAnimationGroup, QTimer)
from PySide6.QtGui import (QPixmap, QImage, QPainter, QColor, QPen, QBrush, QFont, QPolygonF, QAction,
                           QKeySequence, QShortcut, QRadialGradient)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QFormLayout,
    QLabel, QPushButton, QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox,
    QCheckBox, QFileDialog, QMessageBox, QGroupBox, QTableWidget, QTableWidgetItem,
    QStackedWidget, QTabWidget, QListWidget, QSplitter, QScrollArea, QFrame, QColorDialog,
    QGraphicsOpacityEffect, QAbstractItemView, QHeaderView, QSizePolicy, QProgressBar, QToolButton,
    QSlider, QTextEdit, QMenu, QStyle, QAbstractButton, QAbstractSpinBox, QTabBar,
)
from PIL import Image
import numpy as np

from .common import (APP_TITLE, APP_VERSION, DEFAULT_LOG_DIR, human_size, ffmpeg_exe)
from . import audio_ops, image_ops, skybox_ops, model_ops, jobs
from . import theme as ui_theme
from .theme import THEMES, build_qss, palette_for, make_icon, bind_icon, set_icon, refresh_icons, repolish


# ============================================================================= helpers
if os.name == 'nt':
    import ctypes as _ct
    from ctypes import wintypes as _wt
    class _WIN_MSG(_ct.Structure):
        _fields_ = [('hwnd', _wt.HWND), ('message', _wt.UINT), ('wParam', _wt.WPARAM),
                    ('lParam', _wt.LPARAM), ('time', _wt.DWORD), ('pt', _wt.POINT)]
else:
    _WIN_MSG = None

def pil_to_qimage(pil_img):
    """PIL RGB/RGBA -> QImage deep copy."""
    if pil_img.mode == 'RGBA':
        data = pil_img.tobytes('raw', 'RGBA')
        qim = QImage(data, pil_img.width, pil_img.height, pil_img.width * 4, QImage.Format_RGBA8888)
    else:
        im = pil_img.convert('RGB')
        data = im.tobytes('raw', 'RGB')
        qim = QImage(data, im.width, im.height, im.width * 3, QImage.Format_RGB888)
    return qim.copy()


def read_log_lines(jsonl_path):
    lines = []
    try:
        with open(jsonl_path, 'r', encoding='utf-8') as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rec = json.loads(ln)
                except Exception:
                    continue
                t = str(rec.get('time', ''))[-12:-5] if rec.get('time') else ''
                typ = rec.get('type')
                if typ == 'task_start':
                    lines.append('── 开始任务：%s' % rec.get('task', ''))
                elif typ == 'input':
                    size = human_size(rec.get('size', 0)) if rec.get('size') is not None else ''
                    note = ('（%s）' % rec['note']) if rec.get('note') else ''
                    lines.append('  输入：%s %s%s' % (rec.get('name', ''), size, note))
                elif typ == 'operation':
                    detail = ('：%s' % rec.get('detail')) if rec.get('detail') else ''
                    lines.append('  [%s] %s·%s%s' % (t, rec.get('module', ''), rec.get('action', ''), detail))
                elif typ == 'output':
                    size = human_size(rec.get('size', 0)) if rec.get('size') is not None else ''
                    lines.append('  [%s] 输出：%s（%s）%s' % (t, rec.get('path', ''), size, (' ' + rec['note']) if rec.get('note') else ''))
                elif typ == 'exception':
                    lines.append('  [%s] ✖ 异常(%s) %s: %s' % (t, rec.get('stage', ''), rec.get('type', ''), rec.get('message', '')))
                elif typ == 'event':
                    lv = rec.get('level', 'info')
                    if lv == 'error':
                        lines.append('  [%s] ✖ %s' % (t, rec.get('message', '')))
                    elif lv in ('warn', 'warning'):
                        lines.append('  [%s] ⚠ %s' % (t, rec.get('message', '')))
                elif typ == 'task_end':
                    mark = '✔ 完成' if rec.get('status') == 'success' else ('⚠ 完成(有警告)' if rec.get('status') == 'warning' else '✖ 失败')
                    lines.append('── %s：%s' % (mark, rec.get('summary', '')))
    except Exception:
        pass
    return lines


class JobThread(QThread):
    done = Signal(dict)

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs

    def run(self):
        try:
            res = self.fn(*self.args, **self.kwargs)
        except Exception as e:
            res = {'success': False, 'error': str(e) + '\n' + traceback.format_exc()[-1000:]}
        self.done.emit(res or {'success': False, 'error': '无返回结果'})


def section_label(text):
    l = QLabel(text)
    l.setProperty('role', 'section')
    return l


def hint_label(text, wrap=True):
    l = QLabel(text)
    l.setProperty('role', 'hint')
    l.setWordWrap(wrap)
    return l


def style_result(label, error=False):
    label.setProperty('state', 'error' if error else 'ok')
    label.setStyleSheet('')  # clear any legacy inline style
    repolish(label)


HINT_MODEL = '① 选择模型  →  ② 检查材质与贴图  →  ③ 开始修复并导出 FBX'
HINT_AUDIO = '① 选择音频  →  ② 设置裁剪 / 增益 / 拼接  →  ③ 转换并导出 WAV'
HINT_IMAGE = '① 选择图片  →  ② 裁剪 / 缩放 / 绘制  →  ③ 处理并导出图片'
HINT_SKY = '① 选择全景图或六面图  →  ② 设置输出参数  →  ③ 生成 JPG 全景图'


def idle_result(label, text):
    label.setText(text)
    label.setProperty('state', 'idle')
    label.setStyleSheet('')
    repolish(label)


def wrap_scroll(widget):
    """Put a tab/config body into a vertical-only scroll area so layout never squashes on small screens."""
    sc = QScrollArea()
    sc.setWidgetResizable(True)
    sc.setFrameShape(QFrame.NoFrame)
    sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    sc.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    sc.setWidget(widget)
    return sc


def fade_in(widget, duration=240):
    """Smooth opacity + slight upward slide when switching pages / showing panels."""
    try:
        eff = getattr(widget, '_fade_effect', None)
        if eff is None:
            eff = QGraphicsOpacityEffect(widget)
            widget._fade_effect = eff
            widget.setGraphicsEffect(eff)
        old = getattr(widget, '_fade_anim', None)
        if old is not None:
            try:
                old.stop()
            except Exception:
                pass
        eff.setOpacity(0.0)
        anim = QPropertyAnimation(eff, b'opacity', widget)
        anim.setDuration(duration)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        # keep a reference to avoid GC before finishing
        widget._fade_anim = anim
        anim.start()
    except Exception:
        pass


def make_output_row(page, label='输出目录'):
    row = QHBoxLayout(); row.setSpacing(10)
    lab = QLabel(label); lab.setProperty('role', 'section'); lab.setMinimumWidth(64)
    row.addWidget(lab)
    edit = QLineEdit(); edit.setReadOnly(True)
    edit.setPlaceholderText('选择输入文件后自动设置为 输入目录/AssetFixer_Output，可手动更改')
    btn = QPushButton('选择目录'); btn.setCursor(Qt.PointingHandCursor)
    bind_icon(btn, 'folder', 'ghost', 16)
    row.addWidget(edit, 1); row.addWidget(btn)
    def pick():
        d = QFileDialog.getExistingDirectory(page, '选择输出目录', edit.text() or str(Path.home()))
        if d:
            edit.setText(d)
    btn.clicked.connect(pick)
    return row, edit


def make_input_row(page, label, placeholder, browse_fn, btn_text='选择文件…'):
    row = QHBoxLayout()
    row.addWidget(QLabel(label))
    edit = QLineEdit(); edit.setReadOnly(True); edit.setPlaceholderText(placeholder)
    btn = QPushButton(btn_text)
    row.addWidget(edit, 1); row.addWidget(btn)
    return row, edit, btn, browse_fn


# ============================================================================= Image Canvas
class ImageCanvas(QWidget):
    opsChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(420, 360)
        self.setMouseTracking(True)
        self.base_image = None       # PIL image (geometry applied)
        self.qimage = None
        self.ops = []
        self.redo_ops = []
        self.tool = None             # None / erase_rect / erase_ellipse / brush / text
        self.brush_color = '#ff3b30'
        self.brush_size = 8
        self.brush_opacity = 1.0
        self.text_value = '文字'
        self.text_size = 32
        self.text_color = '#ffffff'
        self._drag_start = None
        self._pending = None
        self._draw_rect = QRectF()
        self._scale = 1.0
        self._ox = 0.0
        self._oy = 0.0
        self._W = 0
        self._H = 0

    def set_base(self, pil_img):
        new_size = pil_img.size if pil_img is not None else (0, 0)
        old_size = (self._W, self._H)
        self.base_image = pil_img
        self.qimage = pil_to_qimage(pil_img) if pil_img is not None else None
        if pil_img is not None:
            self._W, self._H = pil_img.size
        else:
            self._W, self._H = 0, 0
        if old_size != new_size:
            self.ops = []
            self.redo_ops = []
            self.opsChanged.emit()
        self.update()

    def set_tool(self, tool):
        self.tool = tool
        self.setCursor(Qt.CrossCursor if tool else Qt.ArrowCursor)
        self._drag_start = None; self._pending = None
        self.update()

    def undo(self):
        if self.ops:
            self.redo_ops.append(self.ops.pop())
            self.opsChanged.emit(); self.update()

    def redo(self):
        if self.redo_ops:
            self.ops.append(self.redo_ops.pop())
            self.opsChanged.emit(); self.update()

    def clear_ops(self):
        if self.ops:
            self.ops = []; self.redo_ops = []
            self.opsChanged.emit(); self.update()

    # ---- coordinate mapping ----
    def _calc_rect(self):
        if self.qimage is None or self._W <= 0:
            return QRectF(0, 0, 0, 0)
        m = 14
        aw = max(1, self.width() - 2 * m); ah = max(1, self.height() - 2 * m)
        k = min(aw / float(self._W), ah / float(self._H))
        dw, dh = self._W * k, self._H * k
        ox = m + (aw - dw) / 2.0; oy = m + (ah - dh) / 2.0
        self._scale = k; self._ox = ox; self._oy = oy
        return QRectF(ox, oy, dw, dh)

    def _to_img(self, pos):
        if self._W <= 0:
            return None
        x = (pos.x() - self._ox) / max(self._scale, 1e-9)
        y = (pos.y() - self._oy) / max(self._scale, 1e-9)
        x = max(0.0, min(float(self._W), x)); y = max(0.0, min(float(self._H), y))
        return (x, y)

    def _to_widget(self, pt):
        return QPointF(self._ox + pt[0] * self._scale, self._oy + pt[1] * self._scale)

    # ---- painting ----
    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor('#252a33'))
        # subtle checker
        p.setPen(Qt.NoPen); p.setBrush(QColor('#2b313c'))
        step = 24
        for y in range(0, self.height(), step):
            for x in range(0, self.width(), step):
                if ((x // step) + (y // step)) % 2 == 0:
                    p.drawRect(x, y, step, step)
        if self.qimage is None:
            p.setPen(QColor('#94a3b8'))
            p.setFont(QFont('Microsoft YaHei UI', 11))
            p.drawText(self.rect(), Qt.AlignCenter, '选择图片后在此预览\n区域透明 · 画笔 · 文字叠加')
            p.end(); return
        rect = self._calc_rect()
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.drawImage(rect, self.qimage)
        p.save()
        p.setClipRect(rect)
        # existing ops
        for op in self.ops:
            self._paint_op(p, op, rect)
        if self._pending:
            self._paint_op(p, self._pending, rect)
        p.restore()
        # border around image
        p.setPen(QPen(QColor('#60a5fa'), 1.5)); p.setBrush(Qt.NoBrush)
        p.drawRect(rect)
        p.end()

    def _img_rect_from_op(self, rect):
        r = op = rect
        return r

    def _paint_op(self, p, op, rect):
        t = op.get('type')
        r = op.get('rect')
        if t in ('erase_rect', 'erase_ellipse'):
            if not r or len(r) < 4:
                return
            x, y, w, h = r
            wr = QRectF(self._ox + x * self._scale, self._oy + y * self._scale, w * self._scale, h * self._scale)
            p.setPen(QPen(QColor('#ffffff'), 1.2, Qt.DashLine))
            p.setBrush(QColor(255, 64, 64, 110))
            if t == 'erase_rect':
                p.drawRect(wr)
            else:
                p.drawEllipse(wr)
        elif t == 'brush':
            pts = op.get('points') or []
            if not pts:
                return
            col = QColor(op.get('color', '#ff3b30'))
            a = int(round(255 * float(op.get('opacity', 1.0))))
            col.setAlpha(max(20, a))
            px_w = max(1.0, float(op.get('size', 8)) * self._scale)
            pen = QPen(col, px_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            p.setPen(pen); p.setBrush(Qt.NoBrush)
            if len(pts) == 1:
                wp = self._to_widget(pts[0])
                p.setBrush(col); p.drawEllipse(wp, px_w / 2, px_w / 2)
            else:
                poly = QPolygonF([self._to_widget(pt) for pt in pts])
                p.drawPolyline(poly)
                p.setBrush(col)
                for pt in (pts[0], pts[-1]):
                    wp = self._to_widget(pt); p.drawEllipse(wp, px_w / 2, px_w / 2)
        elif t == 'text':
            text = str(op.get('text', ''))
            if not text:
                return
            px = max(8.0, float(op.get('size', 32)) * self._scale)
            font = QFont('Microsoft YaHei UI')
            font.setPixelSize(max(6, int(round(px))))
            p.setFont(font)
            col = QColor(op.get('color', '#ffffff'))
            col.setAlpha(int(round(255 * float(op.get('opacity', 1.0)))))
            wp = self._to_widget((float(op.get('x', 0)), float(op.get('y', 0))))
            sw = float(op.get('stroke_width', 0) or 0) * self._scale
            if sw > 0.1:
                pen = QPen(QColor(0, 0, 0, col.alpha()), max(1.0, sw))
                p.setPen(pen)
                path_off = QPointF(0, 0)
                # draw outline via multiple offsets
                for dx in (-sw, 0, sw):
                    for dy in (-sw, 0, sw):
                        if dx or dy:
                            p.drawText(QPointF(wp.x() + dx, wp.y() + dy), text)
            p.setPen(QPen(col))
            p.drawText(wp, text)

    # ---- mouse ----
    def mousePressEvent(self, ev):
        if self.qimage is None or not self.tool or ev.button() != Qt.LeftButton:
            return
        pt = self._to_img(ev.position())
        if pt is None:
            return
        if self.tool in ('erase_rect', 'erase_ellipse'):
            self._drag_start = pt
            self._pending = {'type': self.tool, 'rect': [pt[0], pt[1], 0, 0]}
        elif self.tool == 'brush':
            self._drag_start = pt
            self._pending = {'type': 'brush', 'points': [pt], 'size': int(self.brush_size),
                             'color': self.brush_color, 'opacity': float(self.brush_opacity)}
        elif self.tool == 'text':
            if self.text_value:
                op = {'type': 'text', 'text': self.text_value, 'x': float(round(pt[0])), 'y': float(round(pt[1])),
                      'size': int(self.text_size), 'color': self.text_color, 'opacity': float(self.brush_opacity),
                      'stroke_width': 2}
                self.ops.append(op); self.redo_ops = []
                self.opsChanged.emit()
        self.update()

    def mouseMoveEvent(self, ev):
        if not self._pending or not self.tool:
            return
        pt = self._to_img(ev.position())
        if pt is None:
            return
        if self.tool in ('erase_rect', 'erase_ellipse') and self._drag_start:
            x0, y0 = self._drag_start
            self._pending['rect'] = [min(x0, pt[0]), min(y0, pt[1]), abs(pt[0] - x0), abs(pt[1] - y0)]
        elif self.tool == 'brush':
            pts = self._pending['points']
            if not pts or abs(pts[-1][0] - pt[0]) + abs(pts[-1][1] - pt[1]) >= 1.0:
                pts.append(pt)
        self.update()

    def mouseReleaseEvent(self, ev):
        if not self._pending or ev.button() != Qt.LeftButton:
            return
        op = self._pending
        self._pending = None; self._drag_start = None
        keep = False
        if op['type'] in ('erase_rect', 'erase_ellipse'):
            r = op['rect']
            if r[2] >= 1.0 and r[3] >= 1.0:
                op['rect'] = [round(v, 2) for v in r]; keep = True
        elif op['type'] == 'brush':
            if op.get('points'):
                op['points'] = [(round(x, 2), round(y, 2)) for x, y in op['points']]
                keep = True
        if keep:
            self.ops.append(op); self.redo_ops = []
            self.opsChanged.emit()
        self.update()


# ============================================================================= Model page
class ModelPage(QWidget):
    job_started = Signal(str)
    job_finished = Signal(dict)

    def __init__(self):
        super().__init__()
        self.src = None
        self.scene = None
        self.material_edits = {}
        self._sel_mat = None
        self._busy = False
        self._thread = None
        self._build()

    def _build(self):
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(12)
        top = QHBoxLayout(); top.setSpacing(10)
        lbl = QLabel('输入模型'); lbl.setProperty('role', 'section'); lbl.setMinimumWidth(64)
        top.addWidget(lbl)
        self.src_edit = QLineEdit(); self.src_edit.setReadOnly(True)
        self.src_edit.setPlaceholderText('支持 FBX / glTF / GLB / OBJ / STL，单个模型算一个任务')
        self.btn_pick = QPushButton('选择模型'); self.btn_pick.setCursor(Qt.PointingHandCursor)
        bind_icon(self.btn_pick, 'file', 'ghost', 16)
        top.addWidget(self.src_edit, 1); top.addWidget(self.btn_pick)
        lay.addLayout(top)
        orow, self.out_edit = make_output_row(self); lay.addLayout(orow)

        self.info_label = QLabel('尚未选择模型')
        self.info_label.setObjectName('InfoBanner')
        self.info_label.setWordWrap(True)
        lay.addWidget(self.info_label)

        self.inner = QTabWidget()
        self.inner.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        lay.addWidget(self.inner, 1)

        # ---- tab 1: materials & textures ----
        t1 = QWidget(); l1 = QVBoxLayout(t1); l1.setContentsMargins(0, 8, 6, 4); l1.setSpacing(6)
        l1.addWidget(section_label('① 材质列表 · 选中一行后在下方查看与修改'))
        self.mat_table = QTableWidget(0, 6)
        self.mat_table.setHorizontalHeaderLabels(['材质名', '基础色', '不透明度', '光泽', '贴图引用', '缺失'])
        self.mat_table.verticalHeader().setVisible(False)
        self.mat_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.mat_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.mat_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.mat_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.mat_table.setMinimumHeight(96)
        self.mat_table.setMaximumHeight(170)
        l1.addWidget(self.mat_table)

        edit_box = QGroupBox('材质修改（丢失贴图可只保留基础色，或在下方统一替换缺失贴图）')
        edit_box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        edit_box.setMinimumHeight(112)
        eg = QGridLayout(edit_box); eg.setContentsMargins(4, 0, 4, 4); eg.setHorizontalSpacing(12); eg.setVerticalSpacing(10)
        eg.setColumnStretch(3, 1); eg.setColumnStretch(5, 1)
        lab_base = QLabel('基础色')
        eg.addWidget(lab_base, 0, 0)
        self.btn_diffuse = QPushButton('#CCCCCC'); self.btn_diffuse.setFixedWidth(112); self.btn_diffuse.setMinimumHeight(32)
        self.btn_diffuse.setCursor(Qt.PointingHandCursor)
        eg.addWidget(self.btn_diffuse, 0, 1)
        eg.addWidget(QLabel('不透明度'), 0, 2)
        self.sp_opacity = QDoubleSpinBox(); self.sp_opacity.setRange(0.0, 1.0); self.sp_opacity.setSingleStep(0.05); self.sp_opacity.setDecimals(2)
        self.sp_opacity.setMinimumWidth(104); self.sp_opacity.setMinimumHeight(32)
        eg.addWidget(self.sp_opacity, 0, 3)
        eg.addWidget(QLabel('光泽度'), 0, 4)
        self.sp_shininess = QDoubleSpinBox(); self.sp_shininess.setRange(0.0, 500.0); self.sp_shininess.setSingleStep(5.0)
        self.sp_shininess.setMinimumWidth(104); self.sp_shininess.setMinimumHeight(32)
        eg.addWidget(self.sp_shininess, 0, 5)
        eg.addWidget(QLabel('自发光'), 1, 0)
        self.btn_emissive = QPushButton('#000000'); self.btn_emissive.setFixedWidth(112); self.btn_emissive.setMinimumHeight(32)
        self.btn_emissive.setCursor(Qt.PointingHandCursor)
        eg.addWidget(self.btn_emissive, 1, 1)
        self.btn_apply_mat = QPushButton('应用材质修改'); self.btn_apply_mat.setMinimumHeight(32)
        self.btn_apply_mat.setCursor(Qt.PointingHandCursor)
        bind_icon(self.btn_apply_mat, 'check', 'secondary', 16)
        eg.addWidget(self.btn_apply_mat, 1, 2, 1, 2)
        self.lbl_mat_applied = QLabel('已修改 0 个材质'); self.lbl_mat_applied.setProperty('role', 'hint')
        eg.addWidget(self.lbl_mat_applied, 1, 4, 1, 2)
        l1.addWidget(edit_box)

        sec2 = section_label('② 贴图检测与重链接结果（输入预览；实际解析在导出时执行并写入日志）')
        l1.addWidget(sec2)
        self.tex_table = QTableWidget(0, 5)
        self.tex_table.setHorizontalHeaderLabels(['材质', '槽位', '原始引用', '预期状态', '说明'])
        self.tex_table.verticalHeader().setVisible(False)
        self.tex_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tex_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tex_table.setMinimumHeight(82)
        self.tex_table.setMaximumHeight(150)
        l1.addWidget(self.tex_table)
        rrow = QHBoxLayout(); rrow.setSpacing(8)
        rlab = QLabel('缺失贴图统一替换为'); rlab.setProperty('role', 'section')
        rrow.addWidget(rlab)
        self.repl_edit = QLineEdit(); self.repl_edit.setReadOnly(True); self.repl_edit.setPlaceholderText('可选：留空则剔除缺失引用并保留基础色')
        self.btn_repl = QPushButton('选择图片'); self.btn_repl.setCursor(Qt.PointingHandCursor)
        bind_icon(self.btn_repl, 'image', 'ghost', 16)
        self.btn_clear_repl = QPushButton('清除'); self.btn_clear_repl.setCursor(Qt.PointingHandCursor)
        bind_icon(self.btn_clear_repl, 'trash', 'ghost', 16)
        rrow.addWidget(self.repl_edit, 1); rrow.addWidget(self.btn_repl); rrow.addWidget(self.btn_clear_repl)
        l1.addLayout(rrow)
        l1.addStretch(1)
        self.inner.addTab(wrap_scroll(t1), '材质与贴图')

        # ---- tab 2: animations ----
        t2 = QWidget(); l2 = QVBoxLayout(t2); l2.setContentsMargins(0, 12, 6, 4); l2.setSpacing(10)
        hint = hint_label('勾选保留的动画片段，并可为每段设置裁剪区间（秒）。裁剪会自动在边界插值关键帧并平移时间轴到 0 起始。')
        l2.addWidget(hint)
        self.anim_table = QTableWidget(0, 6)
        self.anim_table.setHorizontalHeaderLabels(['保留', '片段名称', '原时长(s)', '通道/键数', '裁剪开始(s)', '裁剪结束(s)'])
        self.anim_table.verticalHeader().setVisible(False)
        self.anim_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.anim_table.setMinimumHeight(180)
        l2.addWidget(self.anim_table, 1)
        arow = QHBoxLayout()
        self.btn_anim_all = QPushButton('全部保留'); self.btn_anim_none = QPushButton('全部删除')
        self.btn_anim_full = QPushButton('裁剪区间恢复全长'); self.btn_anim_list = QPushButton('重新读取动画列表')
        arow.addWidget(self.btn_anim_all); arow.addWidget(self.btn_anim_none)
        arow.addWidget(self.btn_anim_full); arow.addWidget(self.btn_anim_list); arow.addStretch(1)
        for b, ic in ((self.btn_anim_all, 'check'), (self.btn_anim_none, 'trash'), (self.btn_anim_full, 'refresh'), (self.btn_anim_list, 'refresh')):
            b.setCursor(Qt.PointingHandCursor); bind_icon(b, ic, 'ghost', 16)
        l2.addLayout(arow)
        self.anim_empty = hint_label('该模型未包含动画片段。')
        l2.addWidget(self.anim_empty); l2.addStretch(1)
        self.inner.addTab(wrap_scroll(t2), '动画片段')

        # ---- tab 3: options ----
        t3 = QWidget(); l3 = QVBoxLayout(t3); l3.setContentsMargins(0, 12, 6, 4); l3.setSpacing(12)
        opt_box = QGroupBox('修复选项'); l3.addWidget(opt_box)
        form = QGridLayout(opt_box); form.setContentsMargins(4, 0, 4, 4); form.setHorizontalSpacing(14); form.setVerticalSpacing(12)
        form.setColumnStretch(1, 1); form.setColumnStretch(3, 1)
        form.addWidget(QLabel('Pivot 修复'), 0, 0)
        self.cb_pivot = QComboBox()
        self.cb_pivot.addItem('落地居中：包围盒底边贴 Y=0，XZ 居中（推荐）', 'ground_origin')
        self.cb_pivot.addItem('几何中心对齐世界原点', 'center_origin')
        self.cb_pivot.addItem('保持原 Pivot / 位置', 'keep')
        form.addWidget(self.cb_pivot, 0, 1, 1, 3)
        form.addWidget(QLabel('坐标朝向统一'), 1, 0)
        self.cb_axis = QComboBox()
        self.cb_axis.addItem('输入已是 Y-up 右手（glTF/GLB/FBX 常用）', 'y_up')
        self.cb_axis.addItem('输入为 Z-up（如部分 OBJ/STL）→ 转 Y-up', 'z_up_to_y_up')
        form.addWidget(self.cb_axis, 1, 1, 1, 3)
        form.addWidget(QLabel('单位统一（输出 1 单位 = 1 米）'), 2, 0)
        self.cb_unit = QComboBox()
        self.cb_unit.addItem('× 1（源单位已是米）', 1.0)
        self.cb_unit.addItem('× 0.01（源为厘米 cm）', 0.01)
        self.cb_unit.addItem('× 0.001（源为毫米 mm）', 0.001)
        self.cb_unit.addItem('× 100（源为分米/放大）', 100.0)
        form.addWidget(self.cb_unit, 2, 1)
        form.addWidget(QLabel('附加旋转（度，XYZ）'), 2, 2)
        rr = QHBoxLayout()
        self.sp_rx = QDoubleSpinBox(); self.sp_rx.setRange(-360, 360); self.sp_rx.setSuffix('° X')
        self.sp_ry = QDoubleSpinBox(); self.sp_ry.setRange(-360, 360); self.sp_ry.setSuffix('° Y')
        self.sp_rz = QDoubleSpinBox(); self.sp_rz.setRange(-360, 360); self.sp_rz.setSuffix('° Z')
        for s in (self.sp_rx, self.sp_ry, self.sp_rz):
            s.setFixedWidth(92); rr.addWidget(s)
        form.addLayout(rr, 2, 3)

        form.addWidget(QLabel('贴图上限'), 3, 0)
        tr = QHBoxLayout()
        self.sp_texmax = QSpinBox(); self.sp_texmax.setRange(64, 8192); self.sp_texmax.setSingleStep(256); self.sp_texmax.setValue(2048)
        tr.addWidget(self.sp_texmax); tr.addWidget(QLabel('像素（最长边，超过则等比缩小到 2K，统一转 PNG 并内嵌 FBX）')); tr.addStretch(1)
        form.addLayout(tr, 3, 1, 1, 3)
        form.addWidget(QLabel('命名检查/批量重命名'), 4, 0)
        nr = QHBoxLayout()
        self.chk_rename = QCheckBox('启用批量重命名'); self.chk_rename.setChecked(True)
        self.chk_cjk = QCheckBox('保留中文'); self.chk_cjk.setChecked(True)
        self.ed_prefix = QLineEdit(); self.ed_prefix.setPlaceholderText('可选统一前缀，如 SM_'); self.ed_prefix.setMaximumWidth(180)
        nr.addWidget(self.chk_rename); nr.addWidget(self.chk_cjk); nr.addWidget(QLabel('前缀')); nr.addWidget(self.ed_prefix); nr.addStretch(1)
        form.addLayout(nr, 4, 1, 1, 3)
        l3.addLayout(form)
        note = QLabel('说明：\n• 导出为二进制 FBX 7.4（Y-up、右手、单位米），贴图以内嵌 PNG 形式写入并控制最长边 ≤ 上限。\n'
                      '• 贴图优先按原相对路径重链接；GLB/glTF 内嵌贴图会直接提取；找不到时为缺失，可统一替换或剔除。\n'
                      '• Pivot / 轴向 / 单位 / 附加旋转通过顶层包装节点实现，不破坏原节点动画；无操作时保持原层级。\n'
                      '• 动画：逐节点 TRS 曲线写入 AnimStack/AnimationLayer；旋转关键帧自动四元数→欧拉角并保持连续性。\n'
                      '• 源文件只读；先写同盘临时文件，经 ufbx 回读校验后原子替换为目标文件。')
        note.setObjectName('NoteCard')
        note.setWordWrap(True)
        l3.addWidget(note); l3.addStretch(1)
        self.inner.addTab(wrap_scroll(t3), '修复选项')

        # ---- bottom export bar ----
        bar_frame = QFrame(); bar_frame.setObjectName('ActionBar')
        bar = QHBoxLayout(bar_frame); bar.setContentsMargins(16, 10, 14, 10); bar.setSpacing(10)
        self.lbl_result = QLabel(HINT_MODEL); self.lbl_result.setProperty('role', 'result'); self.lbl_result.setProperty('state', 'idle')
        self.lbl_result.setWordWrap(True)
        self.btn_export = QPushButton('开始修复并导出 FBX'); self.btn_export.setObjectName('PrimaryModel')
        self.btn_export.setCursor(Qt.PointingHandCursor); bind_icon(self.btn_export, 'export', 'primary', 18)
        self.btn_export.setEnabled(False)
        self.btn_open_out = QPushButton('打开输出目录'); self.btn_open_out.setCursor(Qt.PointingHandCursor)
        bind_icon(self.btn_open_out, 'folder', 'ghost', 16)
        self.btn_open_out.setEnabled(False)
        bar.addWidget(self.lbl_result, 1); bar.addWidget(self.btn_open_out); bar.addWidget(self.btn_export)
        lay.addWidget(bar_frame)

        self.btn_pick.clicked.connect(self.pick_file)
        self.btn_export.clicked.connect(self.start_export)
        self.btn_open_out.clicked.connect(lambda: self._open_dir(self.out_edit.text()))
        self.mat_table.itemSelectionChanged.connect(self._on_mat_selected)
        self.btn_diffuse.clicked.connect(lambda: self._pick_color(self.btn_diffuse, '选择基础色'))
        self.btn_emissive.clicked.connect(lambda: self._pick_color(self.btn_emissive, '选择自发光颜色'))
        self.btn_apply_mat.clicked.connect(self._apply_mat_edit)
        self.btn_repl.clicked.connect(self._pick_replacement)
        self.btn_clear_repl.clicked.connect(lambda: self.repl_edit.clear())
        self.btn_anim_all.clicked.connect(lambda: self._set_all_anims(True))
        self.btn_anim_none.clicked.connect(lambda: self._set_all_anims(False))
        self.btn_anim_full.clicked.connect(self._reset_anim_trims)
        self.btn_anim_list.clicked.connect(self.reload_analysis)

    def _open_dir(self, d):
        try:
            if d and os.path.isdir(d):
                os.startfile(d)
        except Exception:
            pass

    def _pick_color(self, btn, title):
        cur = QColor(btn.text())
        c = QColorDialog.getColor(cur, self, title)
        if c.isValid():
            btn.setText(c.name().upper()); btn.setStyleSheet('background:%s;color:%s;border:1px solid #94a3b8;' % (
                c.name(), '#000' if c.lightness() > 130 else '#fff'))

    def pick_file(self):
        p, _ = QFileDialog.getOpenFileName(self, '选择 3D 模型', '', '3D 模型 (*.fbx *.gltf *.glb *.obj *.stl);;所有文件 (*.*)')
        if p:
            self.load_file(p)

    def load_file(self, p):
        self.src = Path(p)
        self.src_edit.setText(str(self.src))
        default_out = str(self.src.parent / 'AssetFixer_Output')
        self.out_edit.setText(default_out)
        self.material_edits = {}; self._sel_mat = None
        idle_result(self.lbl_result, HINT_MODEL); self.btn_open_out.setEnabled(False)
        self.repl_edit.clear()
        self.reload_analysis()

    def reload_analysis(self):
        if not self.src:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            scene = model_ops.analyze_model(self.src)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            self.scene = None; self.inner.setEnabled(False); self.btn_export.setEnabled(False)
            self.info_label.setText('读取失败：%s' % e)
            QMessageBox.warning(self, '模型读取失败', str(e))
            return
        QApplication.restoreOverrideCursor()
        self.scene = scene
        self.inner.setEnabled(True)
        st = scene['stats']
        warn = ('；警告 %d 条' % len(scene['warnings'])) if scene['warnings'] else ''
        self.info_label.setText(
            '模型：%s ｜ 节点 %d（网格节点 %d）｜ 顶点 %d ｜ 三角面 %d ｜ 材质 %d ｜ 动画片段 %d ｜ 贴图引用 %d%s\n'
            '当前包围盒：X[%.3f, %.3f]  Y[%.3f, %.3f]  Z[%.3f, %.3f]' % (
                self.src.name, st['nodes'], st['mesh_nodes'], st['vertices'], st['triangles'], st['materials'],
                st['animations'], st['textures_referenced'], warn,
                st['bounds_min'][0], st['bounds_max'][0], st['bounds_min'][1], st['bounds_max'][1],
                st['bounds_min'][2], st['bounds_max'][2]))
        self._fill_materials()
        self._fill_animations()
        self.btn_export.setEnabled(True)
        idle_result(self.lbl_result, HINT_MODEL)

    def _fill_materials(self):
        mats = self.scene['materials']
        self.mat_table.setRowCount(len(mats))
        self.tex_table.setRowCount(0)
        self._tex_rows = []
        embedded = model_ops._extract_embedded_images(self.src)
        for i, m in enumerate(mats):
            self.mat_table.setItem(i, 0, QTableWidgetItem(m['name']))
            self.mat_table.setItem(i, 1, QTableWidgetItem('#%02X%02X%02X' % tuple(int(round(c * 255)) for c in m['diffuse'][:3])))
            self.mat_table.setItem(i, 2, QTableWidgetItem('%.2f' % m['opacity']))
            self.mat_table.setItem(i, 3, QTableWidgetItem('%.0f' % m['shininess']))
            refs = m.get('slot_refs') or []
            self.mat_table.setItem(i, 4, QTableWidgetItem(str(len(refs))))
            missing = []
            for sr in refs:
                im, status, srcinfo = model_ops._resolve_texture_ref(
                    sr['ref'], self.src.parent, [], embedded)
                if status == 'missing':
                    missing.append(sr['ref'])
                self._tex_rows.append((m['name'], sr['slot'], sr['ref'], '缺失' if status == 'missing' else '可读取（重链接）' if status == 'relinked' else '内嵌', srcinfo))
            self.mat_table.setItem(i, 5, QTableWidgetItem('; '.join(missing) if missing else '无'))
        self.tex_table.setRowCount(len(self._tex_rows))
        for r, row in enumerate(self._tex_rows):
            for c, v in enumerate(row):
                self.tex_table.setItem(r, c, QTableWidgetItem(str(v)))
        if mats:
            self.mat_table.selectRow(0)

    def _on_mat_selected(self):
        r = self.mat_table.currentRow()
        if r < 0 or not self.scene or r >= len(self.scene['materials']):
            return
        m = self.scene['materials'][r]
        self._sel_mat = m['name']
        ed = self.material_edits.get(self._sel_mat, {})
        col = ed.get('diffuse') or m['diffuse']
        cs = col if isinstance(col, str) else '#%02X%02X%02X' % tuple(int(round(float(c) * 255)) for c in col[:3])
        self.btn_diffuse.setText(cs.upper())
        c = QColor(cs); self.btn_diffuse.setStyleSheet('background:%s;color:%s;border:1px solid #94a3b8;' % (cs, '#000' if c.lightness() > 130 else '#fff'))
        self.sp_opacity.setValue(float(ed.get('opacity', m['opacity'])))
        self.sp_shininess.setValue(float(ed.get('shininess', m['shininess'])))
        em = ed.get('emissive') or m.get('emissive') or [0, 0, 0]
        es = em if isinstance(em, str) else '#%02X%02X%02X' % tuple(int(round(float(c) * 255)) for c in em[:3])
        self.btn_emissive.setText(es.upper())
        ce = QColor(es); self.btn_emissive.setStyleSheet('background:%s;color:%s;border:1px solid #94a3b8;' % (es, '#000' if ce.lightness() > 130 else '#fff'))

    def _apply_mat_edit(self):
        if not self._sel_mat:
            return
        self.material_edits[self._sel_mat] = {
            'diffuse': self.btn_diffuse.text(), 'opacity': float(self.sp_opacity.value()),
            'shininess': float(self.sp_shininess.value()), 'emissive': self.btn_emissive.text(),
        }
        self.lbl_mat_applied.setText('已修改 %d 个材质' % len(self.material_edits))
        self.lbl_result.setText('已记录材质修改：%s（导出时生效）' % self._sel_mat); style_result(self.lbl_result, False)

    def _pick_replacement(self):
        p, _ = QFileDialog.getOpenFileName(self, '选择缺失贴图替换图片', '', '图片 (*.png *.jpg *.jpeg *.bmp *.tga *.tif *.tiff *.webp)')
        if p:
            self.repl_edit.setText(p)

    def _fill_animations(self):
        anims = self.scene['animations'] if self.scene else []
        self.anim_table.setRowCount(len(anims))
        self.anim_empty.setVisible(len(anims) == 0)
        for i, a in enumerate(anims):
            chk = QCheckBox(); chk.setChecked(True)
            w = QWidget(); hl = QHBoxLayout(w); hl.setContentsMargins(12, 0, 0, 0); hl.addWidget(chk); hl.addStretch(1)
            self.anim_table.setCellWidget(i, 0, w)
            chk.setProperty('anim_index', i)
            keys = sum(c['keys'] for c in a['channels'])
            self.anim_table.setItem(i, 1, QTableWidgetItem(a['name']))
            self.anim_table.setItem(i, 2, QTableWidgetItem('%.3f' % a['duration']))
            self.anim_table.setItem(i, 3, QTableWidgetItem('%d / %d' % (len(a['channels']), keys)))
            s1 = QDoubleSpinBox(); s1.setRange(0.0, max(0.01, a['duration'])); s1.setDecimals(3); s1.setSingleStep(0.1); s1.setValue(0.0)
            s2 = QDoubleSpinBox(); s2.setRange(0.0, max(0.01, a['duration'])); s2.setDecimals(3); s2.setSingleStep(0.1); s2.setValue(a['duration'])
            self.anim_table.setCellWidget(i, 4, s1)
            self.anim_table.setCellWidget(i, 5, s2)
        if anims:
            self.anim_table.resizeColumnsToContents()

    def _set_all_anims(self, keep):
        for i in range(self.anim_table.rowCount()):
            w = self.anim_table.cellWidget(i, 0)
            if w:
                chk = w.findChild(QCheckBox)
                if chk: chk.setChecked(keep)

    def _reset_anim_trims(self):
        if not self.scene:
            return
        for i, a in enumerate(self.scene['animations']):
            s1 = self.anim_table.cellWidget(i, 4); s2 = self.anim_table.cellWidget(i, 5)
            if s1: s1.setValue(0.0)
            if s2: s2.setValue(a['duration'])

    def collect_params(self):
        anim_actions = {}
        for i in range(self.anim_table.rowCount()):
            w = self.anim_table.cellWidget(i, 0)
            keep = True
            if w:
                chk = w.findChild(QCheckBox)
                keep = chk.isChecked() if chk else True
            s1 = self.anim_table.cellWidget(i, 4); s2 = self.anim_table.cellWidget(i, 5)
            name = self.anim_table.item(i, 1).text()
            anim_actions[name] = {'keep': bool(keep),
                                  'trim_start': float(s1.value()) if s1 else 0.0,
                                  'trim_end': float(s2.value()) if s2 else 0.0}
        return {
            'pivot_mode': self.cb_pivot.currentData(),
            'axis_mode': self.cb_axis.currentData(),
            'unit_scale': float(self.cb_unit.currentData()),
            'rot_x': float(self.sp_rx.value()), 'rot_y': float(self.sp_ry.value()), 'rot_z': float(self.sp_rz.value()),
            'max_tex_size': int(self.sp_texmax.value()),
            'missing_texture_replacement': self.repl_edit.text().strip(),
            'material_edits': dict(self.material_edits),
            'anim_actions': anim_actions,
            'renaming_enabled': bool(self.chk_rename.isChecked()),
            'name_prefix': self.ed_prefix.text().strip(),
            'keep_cjk': bool(self.chk_cjk.isChecked()),
        }

    def start_export(self):
        if self._busy or not self.src or not self.scene:
            return
        out_dir = self.out_edit.text().strip()
        if not out_dir:
            QMessageBox.warning(self, '提示', '请选择输出目录'); return
        params = self.collect_params()
        # validate animation trims
        for i, a in enumerate(self.scene['animations']):
            act = params['anim_actions'].get(a['name'])
            if act and act['keep'] and act['trim_end'] <= act['trim_start'] + 1e-6:
                QMessageBox.warning(self, '动画裁剪区间无效', '动画片段「%s」裁剪结束时间必须大于开始时间。' % a['name'])
                return
        self._busy = True; self.btn_export.setEnabled(False); self.btn_export.setText('正在修复模型…')
        self.job_started.emit('正在处理 3D 模型：%s' % self.src.name)
        self._thread = JobThread(jobs.run_model_job, str(self.src), out_dir, params)
        self._thread.done.connect(self._on_done)
        self._thread.start()

    def _on_done(self, res):
        self._busy = False; self.btn_export.setEnabled(True); self.btn_export.setText('开始修复并导出 FBX')
        if res.get('success'):
            r = res['result']
            self.lbl_result.setText('✔ ' + res['summary'])
            style_result(self.lbl_result, False)
            self.btn_open_out.setEnabled(True)
        else:
            self.lbl_result.setText('✖ 处理失败：%s' % res.get('error', '未知错误'))
            style_result(self.lbl_result, True)
        self.job_finished.emit(res)


# ============================================================================= Audio page
class AudioPage(QWidget):
    job_started = Signal(str)
    job_finished = Signal(dict)

    def __init__(self):
        super().__init__()
        self.src = None; self._busy = False; self._thread = None
        self._build()

    def _build(self):
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(12)
        row = QHBoxLayout(); row.setSpacing(10)
        lab = QLabel('输入音频'); lab.setProperty('role', 'section'); lab.setMinimumWidth(64)
        row.addWidget(lab)
        self.src_edit = QLineEdit(); self.src_edit.setReadOnly(True)
        self.src_edit.setPlaceholderText('支持 WAV / MP3 / FLAC / OGG，统一导出 WAV')
        btn = QPushButton('选择音频'); btn.setCursor(Qt.PointingHandCursor)
        bind_icon(btn, 'file', 'ghost', 16)
        row.addWidget(self.src_edit, 1); row.addWidget(btn)
        lay.addLayout(row)
        orow, self.out_edit = make_output_row(self); lay.addLayout(orow)
        self.info = QLabel('尚未选择音频'); self.info.setWordWrap(True); self.info.setObjectName('InfoBanner')
        self.info.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lay.addWidget(self.info)

        # scrollable configuration body so small screens / high DPI never squash cards
        body = QWidget(); body_l = QVBoxLayout(body); body_l.setContentsMargins(0, 2, 6, 2); body_l.setSpacing(12)

        g1 = QGroupBox('输出标准化'); g1.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        f1 = QGridLayout(g1); f1.setContentsMargins(4, 0, 4, 4); f1.setHorizontalSpacing(12); f1.setVerticalSpacing(10)
        f1.setColumnStretch(1, 1); f1.setColumnStretch(3, 1); f1.setColumnStretch(5, 1)
        f1.addWidget(QLabel('采样率'), 0, 0)
        self.cb_sr = QComboBox()
        for sr in (48000, 44100, 96000, 22050, 16000):
            self.cb_sr.addItem('%d Hz' % sr, sr)
        f1.addWidget(self.cb_sr, 0, 1)
        f1.addWidget(QLabel('声道'), 0, 2)
        self.cb_ch = QComboBox(); self.cb_ch.addItem('立体声 (2)', 2); self.cb_ch.addItem('单声道 (1)', 1)
        f1.addWidget(self.cb_ch, 0, 3)
        f1.addWidget(QLabel('位深'), 0, 4)
        self.cb_bits = QComboBox(); self.cb_bits.addItem('16-bit PCM', 16); self.cb_bits.addItem('24-bit PCM', 24)
        f1.addWidget(self.cb_bits, 0, 5)
        f1.addWidget(QLabel('音量归一化'), 1, 0)
        self.chk_norm = QCheckBox('启用响度归一化（FFmpeg loudnorm）'); self.chk_norm.setChecked(True)
        f1.addWidget(self.chk_norm, 1, 1, 1, 2)
        f1.addWidget(QLabel('目标响度'), 1, 3)
        self.sp_lufs = QDoubleSpinBox(); self.sp_lufs.setRange(-30.0, -8.0); self.sp_lufs.setSingleStep(0.5); self.sp_lufs.setValue(-16.0); self.sp_lufs.setSuffix(' LUFS')
        f1.addWidget(self.sp_lufs, 1, 4)
        f1.addWidget(QLabel('真峰值上限'), 1, 5)
        self.sp_tp = QDoubleSpinBox(); self.sp_tp.setRange(-6.0, 0.0); self.sp_tp.setSingleStep(0.5); self.sp_tp.setValue(-1.0); self.sp_tp.setSuffix(' dBTP')
        f1.addWidget(self.sp_tp, 1, 6)
        body_l.addWidget(g1)

        g2 = QGroupBox('裁剪 / 淡入淡出 / 拼接'); g2.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        f2 = QGridLayout(g2); f2.setContentsMargins(4, 0, 4, 4); f2.setHorizontalSpacing(12); f2.setVerticalSpacing(10)
        f2.setColumnStretch(1, 1); f2.setColumnStretch(3, 1); f2.setColumnStretch(5, 1); f2.setColumnStretch(7, 1)
        f2.addWidget(QLabel('裁剪开始'), 0, 0)
        self.sp_start = QDoubleSpinBox(); self.sp_start.setRange(0, 36000); self.sp_start.setDecimals(3); self.sp_start.setSuffix(' s')
        f2.addWidget(self.sp_start, 0, 1)
        f2.addWidget(QLabel('裁剪结束'), 0, 2)
        self.sp_end = QDoubleSpinBox(); self.sp_end.setRange(0, 36000); self.sp_end.setDecimals(3); self.sp_end.setSuffix(' s（0=到结尾）')
        f2.addWidget(self.sp_end, 0, 3)
        f2.addWidget(QLabel('淡入时长'), 0, 4)
        self.sp_fin = QDoubleSpinBox(); self.sp_fin.setRange(0, 600); self.sp_fin.setDecimals(2); self.sp_fin.setSuffix(' s')
        f2.addWidget(self.sp_fin, 0, 5)
        f2.addWidget(QLabel('淡出时长'), 0, 6)
        self.sp_fout = QDoubleSpinBox(); self.sp_fout.setRange(0, 600); self.sp_fout.setDecimals(2); self.sp_fout.setSuffix(' s')
        f2.addWidget(self.sp_fout, 0, 7)

        f2.addWidget(QLabel('拼接追加音频'), 1, 0)
        self.concat_list = QListWidget(); self.concat_list.setMinimumHeight(86); self.concat_list.setMaximumHeight(120)
        self.concat_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        f2.addWidget(self.concat_list, 1, 1, 1, 4)
        cbtn = QVBoxLayout(); cbtn.setSpacing(6)
        self.btn_add_concat = QPushButton('添加音频'); self.btn_add_concat.setCursor(Qt.PointingHandCursor)
        bind_icon(self.btn_add_concat, 'plus', 'ghost', 16)
        self.btn_del_concat = QPushButton('移除选中'); self.btn_del_concat.setCursor(Qt.PointingHandCursor)
        bind_icon(self.btn_del_concat, 'trash', 'ghost', 16)
        cbtn.addWidget(self.btn_add_concat); cbtn.addWidget(self.btn_del_concat); cbtn.addStretch(1)
        f2.addLayout(cbtn, 1, 5, 1, 1)
        l2 = hint_label('追加的音频会按列表顺序依次拼接到主音频之后（统一重采样/声道后再拼接），再统一做淡入淡出与响度归一化。')
        f2.addWidget(l2, 1, 6, 1, 2)
        body_l.addWidget(g2)
        body_l.addStretch(1)
        scroll = wrap_scroll(body); scroll.setObjectName('ConfigScroll')
        lay.addWidget(scroll, 1)

        bar_frame = QFrame(); bar_frame.setObjectName('ActionBar')
        bar = QHBoxLayout(bar_frame); bar.setContentsMargins(16, 10, 14, 10); bar.setSpacing(10)
        self.lbl_result = QLabel(HINT_AUDIO); self.lbl_result.setProperty('role', 'result'); self.lbl_result.setProperty('state', 'idle'); self.lbl_result.setWordWrap(True)
        self.btn_open_out = QPushButton('打开输出目录'); self.btn_open_out.setCursor(Qt.PointingHandCursor)
        bind_icon(self.btn_open_out, 'folder', 'ghost', 16); self.btn_open_out.setEnabled(False)
        self.btn_export = QPushButton('转换并导出 WAV'); self.btn_export.setObjectName('PrimaryAudio')
        self.btn_export.setCursor(Qt.PointingHandCursor); bind_icon(self.btn_export, 'export', 'primary', 18)
        self.btn_export.setEnabled(False)
        bar.addWidget(self.lbl_result, 1); bar.addWidget(self.btn_open_out); bar.addWidget(self.btn_export)
        lay.addWidget(bar_frame)

        btn.clicked.connect(self.pick_file)
        self.btn_export.clicked.connect(self.start_export)
        self.btn_add_concat.clicked.connect(self._add_concat)
        self.btn_del_concat.clicked.connect(self._del_concat)
        self.btn_open_out.clicked.connect(lambda: self._open_dir(self.out_edit.text()))
        self.chk_norm.toggled.connect(lambda on: (self.sp_lufs.setEnabled(on), self.sp_tp.setEnabled(on)))

    def _open_dir(self, d):
        try:
            if d and os.path.isdir(d): os.startfile(d)
        except Exception:
            pass

    def pick_file(self):
        p, _ = QFileDialog.getOpenFileName(self, '选择音频文件', '', '音频 (*.wav *.mp3 *.flac *.ogg);;所有文件 (*.*)')
        if p:
            self.load_file(p)

    def load_file(self, p):
        self.src = Path(p); self.src_edit.setText(str(self.src))
        self.out_edit.setText(str(self.src.parent / 'AssetFixer_Output'))
        self.concat_list.clear(); self.sp_start.setValue(0.0); self.sp_end.setValue(0.0)
        self.sp_fin.setValue(0.0); self.sp_fout.setValue(0.0)
        idle_result(self.lbl_result, HINT_AUDIO); self.btn_open_out.setEnabled(False)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            info = audio_ops.probe_audio(self.src)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            self.info.setText('读取失败：%s' % e); self.btn_export.setEnabled(False); return
        QApplication.restoreOverrideCursor()
        self.audio_info = info
        self.sp_start.setMaximum(max(0.1, info['duration'])); self.sp_end.setMaximum(max(0.1, info['duration']))
        dur = info['duration']
        self.info.setText('音频：%s ｜ 时长 %.3f 秒 ｜ 采样率 %d Hz ｜ 声道 %d ｜ 编码 %s ｜ 位深 %s ｜ 大小 %s\n'
                          '输出统一为 WAV（默认 48kHz / 16-bit / 立体声，-16 LUFS / -1 dBTP，可调）' % (
                              self.src.name, dur, info['sample_rate'], info['channels'], info['codec'] or '未知',
                              str(info['bit_depth']) + '-bit' if info['bit_depth'] else '压缩格式',
                              human_size(self.src.stat().st_size)))
        self.btn_export.setEnabled(True)

    def _add_concat(self):
        ps, _ = QFileDialog.getOpenFileNames(self, '选择要拼接到末尾的音频（可多选）', '', '音频 (*.wav *.mp3 *.flac *.ogg)')
        for p in ps:
            if self.src and Path(p).resolve() == self.src.resolve():
                QMessageBox.information(self, '提示', '追加列表已跳过主输入文件本身：%s' % Path(p).name)
                continue
            self.concat_list.addItem(p)

    def _del_concat(self):
        for item in self.concat_list.selectedItems():
            self.concat_list.takeItem(self.concat_list.row(item))

    def start_export(self):
        if self._busy or not self.src:
            return
        if not self.out_edit.text().strip():
            QMessageBox.warning(self, '提示', '请选择输出目录'); return
        st, en = float(self.sp_start.value()), float(self.sp_end.value())
        if en > 0 and en <= st:
            QMessageBox.warning(self, '裁剪区间无效', '裁剪结束时间必须大于开始时间（结束为 0 表示保留到结尾）。'); return
        concat = [self.concat_list.item(i).text() for i in range(self.concat_list.count())]
        params = {
            'sample_rate': int(self.cb_sr.currentData()), 'channels': int(self.cb_ch.currentData()),
            'bit_depth': int(self.cb_bits.currentData()), 'normalize': bool(self.chk_norm.isChecked()),
            'target_lufs': float(self.sp_lufs.value()), 'true_peak': float(self.sp_tp.value()),
            'trim_start': st, 'trim_end': en, 'fade_in': float(self.sp_fin.value()),
            'fade_out': float(self.sp_fout.value()), 'concat': concat,
        }
        self._busy = True; self.btn_export.setEnabled(False); self.btn_export.setText('正在处理音频…')
        self.job_started.emit('正在处理音频：%s' % self.src.name)
        self._thread = JobThread(jobs.run_audio_job, str(self.src), self.out_edit.text().strip(), params)
        self._thread.done.connect(self._on_done); self._thread.start()

    def _on_done(self, res):
        self._busy = False; self.btn_export.setEnabled(True); self.btn_export.setText('转换并导出 WAV')
        if res.get('success'):
            self.lbl_result.setText('✔ ' + res['summary']); style_result(self.lbl_result, False); self.btn_open_out.setEnabled(True)
        else:
            self.lbl_result.setText('✖ 处理失败：%s' % res.get('error', '未知错误')); style_result(self.lbl_result, True)
        self.job_finished.emit(res)


# ============================================================================= Image page
class ImagePage(QWidget):
    job_started = Signal(str)
    job_finished = Signal(dict)

    def __init__(self):
        super().__init__()
        self.src = None; self._busy = False; self._thread = None
        self._loading = False; self._alpha_used = False; self._base_im = None
        self._tool = None
        self._build()

    def _build(self):
        root = QHBoxLayout(self); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(0)
        self._split = QSplitter(Qt.Horizontal); self._split.setChildrenCollapsible(False); self._split.setHandleWidth(14)
        # ---- left: controls ----
        left = QWidget(); left.setMinimumWidth(540); left.setMaximumWidth(640)
        lv = QVBoxLayout(left); lv.setContentsMargins(0, 0, 0, 0); lv.setSpacing(12)
        row = QHBoxLayout(); row.setSpacing(10)
        lbl = QLabel('输入图片'); lbl.setProperty('role', 'section'); lbl.setMinimumWidth(56)
        row.addWidget(lbl)
        self.src_edit = QLineEdit(); self.src_edit.setReadOnly(True); self.src_edit.setPlaceholderText('PNG / JPG / BMP / TGA / TIFF / WebP')
        btn = QPushButton('选择图片'); btn.setCursor(Qt.PointingHandCursor); bind_icon(btn, 'file', 'ghost', 16)
        row.addWidget(self.src_edit, 1); row.addWidget(btn)
        lv.addLayout(row)
        orow, self.out_edit = make_output_row(self, '输出目录')
        # compact label width on the narrow left column
        lv.addLayout(orow)
        self.info = QLabel('尚未选择图片'); self.info.setWordWrap(True); self.info.setObjectName('InfoBanner')
        self.info.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lv.addWidget(self.info)

        scroll = QScrollArea(); scroll.setObjectName('ConfigScroll'); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget(); il = QVBoxLayout(inner); il.setContentsMargins(0, 2, 6, 6); il.setSpacing(12)

        # transform group
        g1 = QGroupBox('几何变换与输出'); g1.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        f = QGridLayout(g1); f.setContentsMargins(4, 0, 4, 4); f.setHorizontalSpacing(7); f.setVerticalSpacing(6)
        f.setColumnStretch(5, 1)
        f.addWidget(QLabel('裁剪像素'), 0, 0)
        self.sp_cx = QSpinBox(); self.sp_cy = QSpinBox(); self.sp_cw = QSpinBox(); self.sp_ch = QSpinBox()
        for s in (self.sp_cx, self.sp_cy, self.sp_cw, self.sp_ch):
            s.setRange(0, 20000); s.setFixedWidth(64)
        f.addWidget(self.sp_cx, 0, 1); f.addWidget(self.sp_cy, 0, 2); f.addWidget(self.sp_cw, 0, 3); f.addWidget(self.sp_ch, 0, 4)
        self.btn_crop_reset = QPushButton('重置'); self.btn_crop_reset.setFixedWidth(60); f.addWidget(self.btn_crop_reset, 0, 5)

        f.addWidget(QLabel('旋转角度'), 1, 0)
        self.sp_rot = QSpinBox(); self.sp_rot.setRange(-360, 360); self.sp_rot.setSingleStep(90); self.sp_rot.setFixedWidth(64)
        f.addWidget(self.sp_rot, 1, 1)
        self.btn_rot_l = QPushButton('↺90°'); self.btn_rot_r = QPushButton('↻90°')
        self.btn_rot_l.setFixedWidth(62); self.btn_rot_r.setFixedWidth(62)
        f.addWidget(self.btn_rot_l, 1, 2); f.addWidget(self.btn_rot_r, 1, 3)
        f.addWidget(QLabel('翻转'), 1, 4)
        self.cb_flip = QComboBox(); self.cb_flip.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); self.cb_flip.setMinimumContentsLength(2); self.cb_flip.setFixedWidth(84); self.cb_flip.addItem('无', 'none'); self.cb_flip.addItem('水平', 'h'); self.cb_flip.addItem('垂直', 'v')
        f.addWidget(self.cb_flip, 1, 5)

        f.addWidget(QLabel('缩放方式'), 2, 0)
        self.cb_resize = QComboBox(); self.cb_resize.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); self.cb_resize.setMinimumContentsLength(6); self.cb_resize.setFixedWidth(132); self.cb_resize.addItem('保持原尺寸', 'none'); self.cb_resize.addItem('按百分比', 'percent'); self.cb_resize.addItem('指定宽高', 'size')
        f.addWidget(self.cb_resize, 2, 1, 1, 2)
        self.sp_percent = QDoubleSpinBox(); self.sp_percent.setRange(1.0, 800.0); self.sp_percent.setDecimals(1); self.sp_percent.setValue(100.0); self.sp_percent.setSuffix(' %'); self.sp_percent.setFixedWidth(88)
        f.addWidget(self.sp_percent, 2, 3)
        self.chk_aspect = QCheckBox('保持宽高比'); self.chk_aspect.setChecked(True); f.addWidget(self.chk_aspect, 2, 4, 1, 2)
        f.addWidget(QLabel('目标宽 / 高'), 3, 0)
        self.sp_w = QSpinBox(); self.sp_w.setRange(1, 20000); self.sp_w.setValue(512); self.sp_w.setFixedWidth(68)
        self.sp_h = QSpinBox(); self.sp_h.setRange(1, 20000); self.sp_h.setValue(512); self.sp_h.setFixedWidth(68)
        f.addWidget(self.sp_w, 3, 1); f.addWidget(QLabel('×'), 3, 2, Qt.AlignCenter); f.addWidget(self.sp_h, 3, 3)

        f.addWidget(QLabel('输出格式'), 4, 0)
        self.cb_fmt = QComboBox(); self.cb_fmt.addItem('自动（有透明→PNG，否则 JPG）', 'auto'); self.cb_fmt.addItem('强制 PNG', 'png'); self.cb_fmt.addItem('强制 JPG', 'jpg')
        f.addWidget(self.cb_fmt, 4, 1, 1, 5)
        f.addWidget(QLabel('最大字节'), 5, 0)
        self.sp_maxbytes = QSpinBox(); self.sp_maxbytes.setRange(50000, 20000000); self.sp_maxbytes.setSingleStep(100000); self.sp_maxbytes.setValue(1000000); self.sp_maxbytes.setGroupSeparatorShown(True)
        f.addWidget(self.sp_maxbytes, 5, 1, 1, 2)
        lv_reset = QPushButton('重置全部'); f.addWidget(lv_reset, 5, 3, 1, 3)
        self.btn_reset_img = lv_reset
        il.addWidget(g1)

        # draw group
        g2 = QGroupBox('区域透明 / 画笔 / 文字叠加'); g2.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        f2 = QGridLayout(g2); f2.setContentsMargins(4, 0, 4, 4); f2.setHorizontalSpacing(4); f2.setVerticalSpacing(6)
        tools = QHBoxLayout(); tools.setSpacing(5)
        self.btn_tool_none = QPushButton('浏览'); self.btn_tool_none.setCheckable(True); self.btn_tool_none.setChecked(True)
        self.btn_tool_rect = QPushButton('透明矩形'); self.btn_tool_rect.setCheckable(True)
        self.btn_tool_ell = QPushButton('透明椭圆'); self.btn_tool_ell.setCheckable(True)
        self.btn_tool_brush = QPushButton('画笔'); self.btn_tool_brush.setCheckable(True)
        self.btn_tool_text = QPushButton('文字'); self.btn_tool_text.setCheckable(True)
        for b, ic in ((self.btn_tool_none, 'eye'), (self.btn_tool_rect, 'eraser'), (self.btn_tool_ell, 'eraser'),
                      (self.btn_tool_brush, 'brush'), (self.btn_tool_text, 'text')):
            b.setObjectName('ToolBtn'); b.setCursor(Qt.PointingHandCursor); bind_icon(b, ic, 'secondary', 14)
        self.tool_group = [self.btn_tool_none, self.btn_tool_rect, self.btn_tool_ell, self.btn_tool_brush, self.btn_tool_text]
        for b in self.tool_group:
            b.setCheckable(True); tools.addWidget(b)
        tools.addStretch(1)
        f2.addLayout(tools, 0, 0, 1, 8)

        f2.addWidget(QLabel('笔色'), 1, 0)
        self.btn_brush_color = QPushButton('#FF3B30'); self.btn_brush_color.setFixedWidth(64)
        f2.addWidget(self.btn_brush_color, 1, 1)
        f2.addWidget(QLabel('字色'), 1, 2)
        self.btn_text_color = QPushButton('#FFFFFF'); self.btn_text_color.setFixedWidth(64)
        f2.addWidget(self.btn_text_color, 1, 3)
        f2.addWidget(QLabel('粗细'), 1, 4)
        self.sp_brush_size = QSpinBox(); self.sp_brush_size.setRange(1, 200); self.sp_brush_size.setValue(8); self.sp_brush_size.setFixedWidth(58)
        self.sp_text_size = QSpinBox(); self.sp_text_size.setRange(8, 300); self.sp_text_size.setValue(36); self.sp_text_size.setFixedWidth(58)
        f2.addWidget(self.sp_brush_size, 1, 5)
        f2.addWidget(QLabel('字号'), 1, 6)
        f2.addWidget(self.sp_text_size, 1, 7)
        f2.addWidget(QLabel('不透明度'), 2, 0)
        self.sp_alpha = QDoubleSpinBox(); self.sp_alpha.setRange(0.1, 1.0); self.sp_alpha.setSingleStep(0.1); self.sp_alpha.setValue(1.0)
        f2.addWidget(self.sp_alpha, 2, 1)
        f2.addWidget(QLabel('文字内容'), 2, 2)
        self.ed_text = QLineEdit('示例文字'); self.ed_text.setPlaceholderText('点击画布放置文字')
        f2.addWidget(self.ed_text, 2, 3, 1, 5)
        btns = QHBoxLayout(); btns.setSpacing(6)
        self.btn_undo = QPushButton('撤销'); self.btn_redo = QPushButton('重做'); self.btn_clear_ops = QPushButton('清空绘制')
        for b, ic in ((self.btn_undo, 'undo'), (self.btn_redo, 'redo'), (self.btn_clear_ops, 'trash')):
            b.setCursor(Qt.PointingHandCursor); bind_icon(b, ic, 'ghost', 15)
        btns.addWidget(self.btn_undo); btns.addWidget(self.btn_redo); btns.addWidget(self.btn_clear_ops); btns.addStretch(1)
        f2.addLayout(btns, 3, 0, 1, 8)
        tip = hint_label('透明矩形/椭圆：在画布上拖拽（红色区域表示将变为透明）；画笔：按住拖动；文字：点击画布放置。')
        f2.addWidget(tip, 4, 0, 1, 8)
        il.addWidget(g2)
        il.addStretch(1)
        scroll.setWidget(inner)
        lv.addWidget(scroll, 1)

        bar_frame = QFrame(); bar_frame.setObjectName('ActionBar')
        bar = QHBoxLayout(bar_frame); bar.setContentsMargins(14, 9, 12, 9); bar.setSpacing(8)
        self.lbl_result = QLabel(HINT_IMAGE); self.lbl_result.setProperty('role', 'result'); self.lbl_result.setProperty('state', 'idle'); self.lbl_result.setWordWrap(True)
        self.btn_open_out = QPushButton('打开'); self.btn_open_out.setCursor(Qt.PointingHandCursor); self.btn_open_out.setEnabled(False)
        bind_icon(self.btn_open_out, 'folder', 'ghost', 16)
        self.btn_export = QPushButton('处理并导出图片'); self.btn_export.setObjectName('PrimaryImage')
        self.btn_export.setCursor(Qt.PointingHandCursor); bind_icon(self.btn_export, 'export', 'primary', 18)
        self.btn_export.setEnabled(False)
        bar.addWidget(self.lbl_result, 1); bar.addWidget(self.btn_open_out); bar.addWidget(self.btn_export)
        lv.addWidget(bar_frame)
        self._split.addWidget(left)

        # ---- right: canvas ----
        right_w = QWidget(); right_w.setMinimumWidth(330)
        right = QVBoxLayout(right_w); right.setContentsMargins(4, 0, 0, 0); right.setSpacing(8)
        cbar = QHBoxLayout(); cbar.setSpacing(8)
        self.lbl_canvas = QLabel('画布：未加载图片'); self.lbl_canvas.setObjectName('PreviewTitle')
        self.lbl_ops = QLabel('绘制操作 0 项'); self.lbl_ops.setProperty('role', 'hint')
        cbar.addWidget(self.lbl_canvas, 1); cbar.addWidget(self.lbl_ops)
        right.addLayout(cbar)
        self.canvas = ImageCanvas(); self.canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        right.addWidget(self.canvas, 1)
        self.preview_note = hint_label('提示：预览即时反映几何变换与绘制操作；导出时再按目标格式与 1MB 上限自动压缩。')
        right.addWidget(self.preview_note)
        self._split.addWidget(right_w)
        self._split.setStretchFactor(0, 0); self._split.setStretchFactor(1, 1)
        self._split.setSizes([540, 760])
        root.addWidget(self._split, 1)

        # signals
        btn.clicked.connect(self.pick_file)
        self.btn_export.clicked.connect(self.start_export)
        self.btn_open_out.clicked.connect(lambda: self._open_dir(self.out_edit.text()))
        for s in (self.sp_cx, self.sp_cy, self.sp_cw, self.sp_ch):
            s.valueChanged.connect(self._on_geometry_changed)
        self.sp_rot.valueChanged.connect(self._on_geometry_changed)
        self.cb_flip.currentIndexChanged.connect(self._on_geometry_changed)
        self.cb_resize.currentIndexChanged.connect(self._on_geometry_changed)
        self.sp_percent.valueChanged.connect(self._on_geometry_changed)
        self.sp_w.valueChanged.connect(self._on_geometry_changed)
        self.sp_h.valueChanged.connect(self._on_geometry_changed)
        self.chk_aspect.toggled.connect(self._on_geometry_changed)
        self.cb_fmt.currentIndexChanged.connect(self._update_labels)
        self.sp_maxbytes.valueChanged.connect(self._update_labels)
        self.btn_crop_reset.clicked.connect(self._reset_crop)
        self.btn_rot_l.clicked.connect(lambda: self.sp_rot.setValue(self.sp_rot.value() - 90))
        self.btn_rot_r.clicked.connect(lambda: self.sp_rot.setValue(self.sp_rot.value() + 90))
        self.btn_reset_img.clicked.connect(self._reset_all)
        for b, t in ((self.btn_tool_none, None), (self.btn_tool_rect, 'erase_rect'), (self.btn_tool_ell, 'erase_ellipse'),
                     (self.btn_tool_brush, 'brush'), (self.btn_tool_text, 'text')):
            b.clicked.connect(lambda checked=False, bb=b, tt=t: self._select_tool(bb, tt))
        self.btn_brush_color.clicked.connect(lambda: self._pick_color(self.btn_brush_color))
        self.btn_text_color.clicked.connect(lambda: self._pick_color(self.btn_text_color))
        self.sp_brush_size.valueChanged.connect(lambda v: setattr(self.canvas, 'brush_size', int(v)))
        self.sp_text_size.valueChanged.connect(lambda v: setattr(self.canvas, 'text_size', int(v)))
        self.sp_alpha.valueChanged.connect(self._sync_canvas_settings)
        self.ed_text.textChanged.connect(self._sync_canvas_settings)
        self.btn_undo.clicked.connect(self.canvas.undo)
        self.btn_redo.clicked.connect(self.canvas.redo)
        self.btn_clear_ops.clicked.connect(self.canvas.clear_ops)
        self.canvas.opsChanged.connect(self._on_ops_changed)

    def _open_dir(self, d):
        try:
            if d and os.path.isdir(d): os.startfile(d)
        except Exception:
            pass

    def _sync_canvas_settings(self):
        self.canvas.brush_color = self.btn_brush_color.text()
        self.canvas.text_color = self.btn_text_color.text()
        self.canvas.brush_opacity = float(self.sp_alpha.value())
        self.canvas.text_value = self.ed_text.text()
        self.canvas.brush_size = int(self.sp_brush_size.value())
        self.canvas.text_size = int(self.sp_text_size.value())
        self.canvas.update()

    def _pick_color(self, btn):
        c = QColorDialog.getColor(QColor(btn.text()), self, '选择颜色')
        if c.isValid():
            btn.setText(c.name().upper()); self._style_color_btn(btn)
            self._sync_canvas_settings()

    @staticmethod
    def _style_color_btn(btn):
        c = QColor(btn.text())
        btn.setStyleSheet('background:%s;color:%s;border:1px solid #94a3b8;' % (c.name(), '#000' if c.lightness() > 130 else '#fff'))

    def _select_tool(self, btn, tool):
        for b in self.tool_group:
            b.setChecked(b is btn)
        self._tool = tool
        self.canvas.set_tool(tool)
        self._sync_canvas_settings()

    def pick_file(self):
        p, _ = QFileDialog.getOpenFileName(self, '选择图片', '', '图片 (*.png *.jpg *.jpeg *.bmp *.tga *.tif *.tiff *.webp)')
        if p:
            self.load_file(p)

    def load_file(self, p):
        self.src = Path(p); self.src_edit.setText(str(self.src))
        self.out_edit.setText(str(self.src.parent / 'AssetFixer_Output'))
        idle_result(self.lbl_result, HINT_IMAGE); self.btn_open_out.setEnabled(False)
        self._loading = True
        try:
            im, alpha_used, info = image_ops.load_image(self.src)
            W, H = im.size
            self._alpha_used = alpha_used; self._src_info = info; self._src_size = (W, H)
            self.sp_cx.setMaximum(W); self.sp_cy.setMaximum(H); self.sp_cw.setMaximum(W); self.sp_ch.setMaximum(H)
            self.sp_cx.setValue(0); self.sp_cy.setValue(0); self.sp_cw.setValue(W); self.sp_ch.setValue(H)
            self.sp_rot.setValue(0); self.cb_flip.setCurrentIndex(0); self.cb_resize.setCurrentIndex(0)
            self.sp_percent.setValue(100.0); self.sp_w.setValue(W); self.sp_h.setValue(H)
            self.cb_fmt.setCurrentIndex(0); self.sp_maxbytes.setValue(1000000)
            self._select_tool(self.btn_tool_none, None)
            self.canvas.clear_ops()
            self._sync_canvas_settings()
        except Exception as e:
            self._loading = False
            QMessageBox.warning(self, '图片读取失败', str(e)); self.btn_export.setEnabled(False); return
        self._loading = False
        self.btn_export.setEnabled(True)
        self.refresh_base(reset_dims=False)
        self.info.setText('图片：%s ｜ 源格式 %s ｜ 源模式 %s ｜ 源尺寸 %dx%d ｜ 透明通道：%s\n自动输出格式：%s（源使用透明或存在透明擦除→PNG，否则 JPG）' % (
            self.src.name, info.get('source_format') or self.src.suffix.lstrip('.').upper(), info.get('source_mode'),
            info['source_size'][0], info['source_size'][1], '是' if self._alpha_used else '否',
            'PNG' if self._alpha_used else 'JPG'))

    def _reset_crop(self):
        if not self.src: return
        self._loading = True
        W, H = self._src_size
        self.sp_cx.setValue(0); self.sp_cy.setValue(0); self.sp_cw.setValue(W); self.sp_ch.setValue(H)
        self._loading = False
        self._on_geometry_changed()

    def _reset_all(self):
        if not self.src: return
        self._loading = True
        W, H = self._src_size
        self.sp_cx.setValue(0); self.sp_cy.setValue(0); self.sp_cw.setValue(W); self.sp_ch.setValue(H)
        self.sp_rot.setValue(0); self.cb_flip.setCurrentIndex(0); self.cb_resize.setCurrentIndex(0)
        self.sp_percent.setValue(100.0); self.sp_w.setValue(W); self.sp_h.setValue(H)
        self.cb_fmt.setCurrentIndex(0); self.sp_maxbytes.setValue(1000000)
        self._loading = False
        self.canvas.clear_ops()
        self._on_geometry_changed()

    def _geom_params(self):
        return {
            'crop': [int(self.sp_cx.value()), int(self.sp_cy.value()), int(self.sp_cw.value()), int(self.sp_ch.value())],
            'rotate': int(self.sp_rot.value()), 'flip': self.cb_flip.currentData(),
            'resize_mode': self.cb_resize.currentData(), 'resize_percent': float(self.sp_percent.value()),
            'width': int(self.sp_w.value()), 'height': int(self.sp_h.value()),
            'keep_aspect': bool(self.chk_aspect.isChecked()),
        }

    def _on_geometry_changed(self, *args):
        if self._loading or not self.src:
            return
        self.refresh_base(reset_dims=False)

    def refresh_base(self, reset_dims=False):
        if not self.src:
            return
        try:
            im, alpha_used, info = image_ops.load_image(self.src)
            im2 = image_ops.geometry_transform(im, self._geom_params())
            self._base_im = im2
            self.canvas.set_base(im2)
            self.canvas._sync_dims = None
        except Exception as e:
            self.lbl_canvas.setText('预览失败：%s' % e); return
        self._update_labels()

    def _on_ops_changed(self):
        self._update_labels()

    def _update_labels(self):
        if self._base_im is not None:
            W, H = self._base_im.size
            ops = self.canvas.ops
            has_erase = any(o.get('type', '').startswith('erase') for o in ops)
            fmt = self.cb_fmt.currentData()
            if fmt == 'auto':
                out_fmt = 'PNG' if (self._alpha_used or has_erase) else 'JPG'
            else:
                out_fmt = 'PNG' if fmt == 'png' else 'JPG'
            self.lbl_canvas.setText('画布：输出 %dx%d → %s ｜ 上限 %s' % (W, H, out_fmt, human_size(self.sp_maxbytes.value())))
            self.lbl_ops.setText('绘制操作 %d 项%s' % (len(ops), '（含透明擦除，将输出 PNG）' if has_erase else ''))
        else:
            self.lbl_ops.setText('绘制操作 %d 项' % len(self.canvas.ops))

    def start_export(self):
        if self._busy or not self.src:
            return
        if not self.out_edit.text().strip():
            QMessageBox.warning(self, '提示', '请选择输出目录'); return
        params = self._geom_params()
        params.update({
            'draw_ops': list(self.canvas.ops), 'max_bytes': int(self.sp_maxbytes.value()),
            'format': self.cb_fmt.currentData(),
        })
        self._busy = True; self.btn_export.setEnabled(False); self.btn_export.setText('正在处理图片…')
        self.job_started.emit('正在处理图片：%s' % self.src.name)
        self._thread = JobThread(jobs.run_image_job, str(self.src), self.out_edit.text().strip(), params)
        self._thread.done.connect(self._on_done); self._thread.start()

    def _on_done(self, res):
        self._busy = False; self.btn_export.setEnabled(True); self.btn_export.setText('处理并导出图片')
        if res.get('success'):
            self.lbl_result.setText('✔ ' + res['summary']); style_result(self.lbl_result, False); self.btn_open_out.setEnabled(True)
        else:
            self.lbl_result.setText('✖ 处理失败：%s' % res.get('error', '未知错误')); style_result(self.lbl_result, True)
        self.job_finished.emit(res)


# ============================================================================= Skybox page
class SkyboxPage(QWidget):
    job_started = Signal(str)
    job_finished = Signal(dict)

    def __init__(self):
        super().__init__()
        self.mode = None            # 'panorama' / 'cubemap'
        self.files = []
        self.faces = {}
        self._busy = False; self._thread = None
        self._build()

    def _build(self):
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(12)
        row = QHBoxLayout(); row.setSpacing(10)
        lab = QLabel('天空盒输入'); lab.setProperty('role', 'section'); lab.setMinimumWidth(72)
        row.addWidget(lab)
        self.src_edit = QLineEdit(); self.src_edit.setReadOnly(True)
        self.src_edit.setPlaceholderText('选择 1 张全景图，或 6 张六面图（单个天空盒 = 一个任务）')
        self.btn_pano = QPushButton('选择全景图'); self.btn_pano.setCursor(Qt.PointingHandCursor); bind_icon(self.btn_pano, 'image', 'ghost', 16)
        self.btn_cube = QPushButton('选择六面体'); self.btn_cube.setCursor(Qt.PointingHandCursor); bind_icon(self.btn_cube, 'cube', 'ghost', 16)
        row.addWidget(self.src_edit, 1); row.addWidget(self.btn_pano); row.addWidget(self.btn_cube)
        lay.addLayout(row)
        orow, self.out_edit = make_output_row(self); lay.addLayout(orow)
        self.info = QLabel('尚未选择天空盒素材'); self.info.setWordWrap(True); self.info.setObjectName('InfoBanner')
        self.info.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lay.addWidget(self.info)

        mid = QHBoxLayout(); mid.setSpacing(14)
        # ---- left config ----
        cfg = QWidget(); cv = QVBoxLayout(cfg); cv.setContentsMargins(0, 2, 6, 2); cv.setSpacing(12)
        g1 = QGroupBox('输出参数（统一输出 JPG 全景图）'); g1.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        gv = QVBoxLayout(g1); gv.setContentsMargins(4, 0, 4, 4); gv.setSpacing(9)
        r0 = QHBoxLayout(); r0.setSpacing(8)
        r0.addWidget(QLabel('分辨率'))
        self.sp_w = QSpinBox(); self.sp_w.setRange(256, 16384); self.sp_w.setSingleStep(256); self.sp_w.setValue(4096); self.sp_w.setFixedWidth(84)
        r0.addWidget(self.sp_w); r0.addWidget(QLabel('×'))
        self.sp_h = QSpinBox(); self.sp_h.setRange(128, 8192); self.sp_h.setSingleStep(128); self.sp_h.setValue(2048); self.sp_h.setFixedWidth(84)
        r0.addWidget(self.sp_h)
        self.btn_2to1 = QPushButton('2:1 联动'); r0.addWidget(self.btn_2to1); r0.addStretch(1)
        gv.addLayout(r0)
        r1 = QHBoxLayout(); r1.setSpacing(8)
        r1.addWidget(QLabel('JPG 质量'))
        self.sp_q = QSpinBox(); self.sp_q.setRange(40, 100); self.sp_q.setValue(90); self.sp_q.setFixedWidth(66)
        r1.addWidget(self.sp_q)
        r1.addWidget(QLabel('Yaw 偏转'))
        self.sp_yaw = QDoubleSpinBox(); self.sp_yaw.setRange(-180, 180); self.sp_yaw.setSingleStep(15); self.sp_yaw.setSuffix(' °'); self.sp_yaw.setFixedWidth(92)
        r1.addWidget(self.sp_yaw)
        self.chk_seam = QCheckBox('接缝处理'); self.chk_seam.setChecked(100 if False else True)
        r1.addWidget(self.chk_seam); r1.addStretch(1)
        gv.addLayout(r1)
        r2 = QHBoxLayout(); r2.setSpacing(8)
        r2.addWidget(QLabel('接缝羽化'))
        self.sp_seam = QSpinBox(); self.sp_seam.setRange(0, 256); self.sp_seam.setValue(16); self.sp_seam.setSuffix(' px'); self.sp_seam.setFixedWidth(84)
        r2.addWidget(self.sp_seam)
        self.chk_fh = QCheckBox('水平翻转'); r2.addWidget(self.chk_fh)
        self.chk_fv = QCheckBox('垂直翻转'); r2.addWidget(self.chk_fv); r2.addStretch(1)
        gv.addLayout(r2)
        r3 = QHBoxLayout(); r3.setSpacing(8)
        r3.addWidget(QLabel('拆面尺寸'))
        self.sp_fsize = QSpinBox(); self.sp_fsize.setRange(128, 4096); self.sp_fsize.setSingleStep(128); self.sp_fsize.setValue(1024); self.sp_fsize.setFixedWidth(84)
        r3.addWidget(self.sp_fsize)
        self.chk_export_faces = QCheckBox('同时拆分导出六面图'); r3.addWidget(self.chk_export_faces); r3.addStretch(1)
        gv.addLayout(r3)
        cv.addWidget(g1)

        # face assignment panel (cubemap only)
        self.face_box = QGroupBox('六面体面位映射（文件名自动识别 + 可逐面更换）')
        self.face_box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        fb = QGridLayout(self.face_box); fb.setContentsMargins(4, 0, 4, 4); fb.setHorizontalSpacing(8); fb.setVerticalSpacing(6)
        fb.setColumnStretch(1, 1)
        self.face_edits = {}
        self.face_thumbs = {}
        for i, k in enumerate(skybox_ops.FACE_KEYS):
            lab = QLabel(skybox_ops.FACE_LABELS[k]); lab.setMinimumWidth(104); fb.addWidget(lab, i, 0)
            ed = QLineEdit(); ed.setReadOnly(True); ed.setPlaceholderText('未指定')
            self.face_edits[k] = ed
            fb.addWidget(ed, i, 1)
            b = QPushButton('更换'); b.setMinimumWidth(68); b.setCursor(Qt.PointingHandCursor); bind_icon(b, 'refresh', 'ghost', 14)
            b.clicked.connect(lambda checked=False, kk=k: self._replace_face(kk))
            fb.addWidget(b, i, 2)
        self.face_box.setVisible(False)
        cv.addWidget(self.face_box)

        g2 = QFrame(); g2.setObjectName('Card'); g2.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tv = QVBoxLayout(g2); tv.setContentsMargins(18, 14, 18, 14); tv.setSpacing(8)
        t2 = QLabel('说明与约定'); t2.setObjectName('PreviewTitle'); tv.addWidget(t2)
        tip = hint_label('• 六面命名自动识别：right/px、left/nx、top/py、bottom/ny、front/pz、back/nz。\n'
                     '• 约定：右手 Y-up，全景中心列(u=0.5)朝 +Z(front)，u 增大朝 +X(right)。\n'
                     '• 方向空间解析采样，接缝连续；u=0/1 边界按羽化宽度融合亮度/色差。\n'
                     '• 默认 4096×2048；可调分辨率与 JPG 质量，可同时拆分六面 JPG。')
        tip.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        tip.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.MinimumExpanding)
        tv.addWidget(tip); cv.addWidget(g2)
        cv.addStretch(1)
        cfg_scroll = wrap_scroll(cfg); cfg_scroll.setObjectName('ConfigScroll')
        cfg_scroll.setMinimumWidth(420); cfg_scroll.setMaximumWidth(500)
        cfg_scroll.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        mid.addWidget(cfg_scroll, 0)

        # ---- right preview ----
        rv = QVBoxLayout(); rv.setSpacing(10)
        ptitle = QLabel('输入预览与输出小样'); ptitle.setObjectName('PreviewTitle')
        rv.addWidget(ptitle)
        self.pano_preview = QLabel('全景小样将显示在此'); self.pano_preview.setAlignment(Qt.AlignCenter)
        self.pano_preview.setMinimumSize(320, 190)
        self.pano_preview.setObjectName('MediaWell')
        self.pano_preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        rv.addWidget(self.pano_preview, 1)
        self.face_grid_widget = QWidget(); self.face_grid = QGridLayout(self.face_grid_widget)
        self.face_grid.setContentsMargins(0, 0, 0, 0); self.face_grid.setSpacing(8)
        for i, k in enumerate(skybox_ops.FACE_KEYS):
            lab = QLabel('—'); lab.setAlignment(Qt.AlignCenter); lab.setFixedSize(110, 78)
            lab.setObjectName('MediaThumb')
            self.face_thumbs[k] = lab
            self.face_grid.addWidget(lab, i // 3, i % 3)
        self.face_grid_widget.setVisible(False)
        rv.addWidget(self.face_grid_widget)
        pbtn_row = QHBoxLayout()
        self.btn_preview = QPushButton('生成小样预览（512×256）'); self.btn_preview.setEnabled(False); self.btn_preview.setCursor(Qt.PointingHandCursor)
        bind_icon(self.btn_preview, 'eye', 'ghost', 16)
        pbtn_row.addWidget(self.btn_preview); pbtn_row.addStretch(1)
        rv.addLayout(pbtn_row)
        mid.addLayout(rv, 1)
        lay.addLayout(mid, 1)

        bar_frame = QFrame(); bar_frame.setObjectName('ActionBar')
        bar = QHBoxLayout(bar_frame); bar.setContentsMargins(16, 10, 14, 10); bar.setSpacing(10)
        self.lbl_result = QLabel(HINT_SKY); self.lbl_result.setProperty('role', 'result'); self.lbl_result.setProperty('state', 'idle'); self.lbl_result.setWordWrap(True)
        self.btn_open_out = QPushButton('打开'); self.btn_open_out.setCursor(Qt.PointingHandCursor); self.btn_open_out.setEnabled(False)
        bind_icon(self.btn_open_out, 'folder', 'ghost', 16)
        self.btn_export = QPushButton('生成 JPG 全景图'); self.btn_export.setObjectName('PrimarySky')
        self.btn_export.setCursor(Qt.PointingHandCursor); bind_icon(self.btn_export, 'export', 'primary', 18)
        self.btn_export.setEnabled(False)
        bar.addWidget(self.lbl_result, 1); bar.addWidget(self.btn_open_out); bar.addWidget(self.btn_export)
        lay.addWidget(bar_frame)

        self.btn_pano.clicked.connect(self.pick_panorama)
        self.btn_cube.clicked.connect(self.pick_cubemap)
        self.btn_preview.clicked.connect(self.make_preview)
        self.btn_export.clicked.connect(self.start_export)
        self.btn_open_out.clicked.connect(lambda: self._open_dir(self.out_edit.text()))
        self.sp_w.valueChanged.connect(self._w_changed)
        self.sp_h.valueChanged.connect(self._h_changed)
        self.btn_2to1.clicked.connect(lambda: self.sp_h.setValue(max(128, int(self.sp_w.value() // 2))))
        self.chk_seam.toggled.connect(self.sp_seam.setEnabled)

    def _open_dir(self, d):
        try:
            if d and os.path.isdir(d): os.startfile(d)
        except Exception:
            pass

    def _w_changed(self, v):
        pass

    def _h_changed(self, v):
        pass

    def pick_panorama(self):
        p, _ = QFileDialog.getOpenFileName(self, '选择全景图（1 张）', '', '图片 (*.png *.jpg *.jpeg *.bmp *.tga *.tif *.tiff *.webp)')
        if not p:
            return
        self.mode = 'panorama'; self.files = [p]; self.faces = {}
        self.src_edit.setText('全景图：' + p)
        self.out_edit.setText(str(Path(p).parent / 'AssetFixer_Output'))
        self.face_box.setVisible(False); self.face_grid_widget.setVisible(False); self.face_box.setVisible(False)
        try:
            im = Image.open(p); im.load()
            W, H = im.size
            self.info.setText('模式：全景图（等距柱状投影）｜ %s ｜ %dx%d ｜ 输出统一为 %dx%d JPG 全景图' % (Path(p).name, W, H, self.sp_w.value(), self.sp_h.value()))
            self._show_thumb(self.pano_preview, p, 480, 240)
            # default width 4096 if source smaller? keep defaults; adapt height 2:1 hint
            if abs(W / float(H) - 2.0) > 0.15:
                self.info.setText(self.info.text() + '\n提示：源图宽高比不是 2:1，导出时将拉伸到设定分辨率（默认 4096×2048）。')
        except Exception as e:
            QMessageBox.warning(self, '图片读取失败', str(e)); return
        idle_result(self.lbl_result, HINT_SKY); self.btn_open_out.setEnabled(False)
        self.btn_export.setEnabled(True); self.btn_preview.setEnabled(True)

    def pick_cubemap(self):
        ps, _ = QFileDialog.getOpenFileNames(self, '选择六面体图片（请选 6 张）', '', '图片 (*.png *.jpg *.jpeg *.bmp *.tga *.tif *.tiff *.webp)')
        if not ps:
            return
        if len(ps) != 6:
            QMessageBox.warning(self, '需要 6 张图', '六面体模式需要一次选择 6 张图片，当前选择了 %d 张。' % len(ps)); return
        self.mode = 'cubemap'; self.files = list(ps)
        assigned = skybox_ops.auto_assign_faces(ps)
        self.faces = {k: assigned.get(k, '') for k in skybox_ops.FACE_KEYS}
        self._set_cube_ui()

    def _set_cube_ui(self):
        first = self.files[0]
        self.src_edit.setText('六面体：' + Path(first).parent.as_posix())
        self.out_edit.setText(str(Path(first).parent / 'AssetFixer_Output'))
        self.face_box.setVisible(True); self.face_grid_widget.setVisible(True)
        for k in skybox_ops.FACE_KEYS:
            ed = self.face_edits[k]; ed.setText(str(self.faces.get(k, '')))
            p = self.faces.get(k, '')
            lab = self.face_thumbs[k]
            if p and Path(p).is_file():
                self._show_thumb(lab, p, 110, 78, label_prefix=skybox_ops.FACE_LABELS[k])
            else:
                lab.setPixmap(QPixmap()); lab.setText(skybox_ops.FACE_LABELS[k] + '\n未指定')
        self.info.setText('模式：六面体 6 图 → 等距柱状全景图 ｜ 输出 %dx%d JPG ｜ 面位已按文件名自动识别，如不正确可逐面“更换…”' % (self.sp_w.value(), self.sp_h.value()))
        self.pano_preview.setPixmap(QPixmap()); self.pano_preview.setText('点击“生成小样预览”查看拼接结果')
        idle_result(self.lbl_result, HINT_SKY); self.btn_open_out.setEnabled(False)
        self.btn_export.setEnabled(True); self.btn_preview.setEnabled(True)

    def _replace_face(self, key):
        p, _ = QFileDialog.getOpenFileName(self, '为 %s 选择图片' % skybox_ops.FACE_LABELS[key], '', '图片 (*.png *.jpg *.jpeg *.bmp *.tga *.tif *.tiff *.webp)')
        if p:
            self.faces[key] = p
            self._set_cube_ui()

    @staticmethod
    def _show_thumb(label, path, w, h, label_prefix=''):
        try:
            im = Image.open(path); im.load(); im = im.convert('RGB')
            im.thumbnail((w, h), Image.Resampling.LANCZOS)
            qim = pil_to_qimage(im)
            label.setPixmap(QPixmap.fromImage(qim))
            if label_prefix:
                label.setToolTip('%s\n%s' % (label_prefix, Path(path).name))
        except Exception:
            label.setText('无法预览')

    def collect_params(self):
        p = {
            'width': int(self.sp_w.value()), 'height': int(self.sp_h.value()),
            'quality': int(self.sp_q.value()), 'yaw_offset': float(self.sp_yaw.value()),
            'seam_fix': bool(self.chk_seam.isChecked()), 'seam_width': int(self.sp_seam.value()),
            'flip_h': bool(self.chk_fh.isChecked()), 'flip_v': bool(self.chk_fv.isChecked()),
            'export_faces': bool(self.chk_export_faces.isChecked()), 'face_size': int(self.sp_fsize.value()),
        }
        if self.mode == 'cubemap':
            p['faces'] = {k: self.faces.get(k, '') for k in skybox_ops.FACE_KEYS}
        return p

    def _validate(self):
        if not self.mode or not self.files:
            QMessageBox.warning(self, '提示', '请先选择全景图或六面体图片'); return False
        if self.mode == 'cubemap':
            missing = [skybox_ops.FACE_LABELS[k] for k in skybox_ops.FACE_KEYS if not self.faces.get(k) or not Path(self.faces[k]).is_file()]
            if missing:
                QMessageBox.warning(self, '面位缺失', '以下面位尚未指定有效图片：\n' + '\n'.join(missing)); return False
        return True

    def make_preview(self):
        if not self._validate():
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            p = self.collect_params()
            p['width'] = 512; p['height'] = 256; p['quality'] = 88; p['export_faces'] = False
            if self.mode == 'panorama':
                res = skybox_ops.process_skybox([self.files[0]], str(Path(self.out_edit.text() or Path.home()) / '_preview_tmp'), p, 'preview')
            else:
                res = skybox_ops.process_skybox([], str(Path(self.out_edit.text() or Path.home()) / '_preview_tmp'), p, 'preview')
            # use in-memory preview directly instead of leaving files: remove temp preview files
            im = Image.open(res['output']); im.load()
            qim = pil_to_qimage(im)
            self.pano_preview.setPixmap(QPixmap.fromImage(qim).scaled(self.pano_preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
            for fp in res.get('outputs', []):
                try: os.remove(fp)
                except Exception: pass
            try:
                d = Path(res['output']).parent
                if d.name == '_preview_tmp' and not any(d.iterdir()): d.rmdir()
            except Exception:
                pass
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, '预览失败', str(e)); return
        QApplication.restoreOverrideCursor()

    def start_export(self):
        if self._busy or not self._validate():
            return
        out_dir = self.out_edit.text().strip()
        if not out_dir:
            QMessageBox.warning(self, '提示', '请选择输出目录'); return
        params = self.collect_params()
        if self.mode == 'panorama':
            stem = Path(self.files[0]).stem
            srcs = self.files
        else:
            stem = 'skybox'
            srcs = list(self.files)
        self._busy = True; self.btn_export.setEnabled(False); self.btn_export.setText('正在生成全景图…')
        self.job_started.emit('正在处理天空盒：%s' % ('六面体 6 图' if self.mode == 'cubemap' else Path(self.files[0]).name))
        self._thread = JobThread(jobs.run_skybox_job, srcs, out_dir, params, None, stem)
        self._thread.done.connect(self._on_done); self._thread.start()

    def _on_done(self, res):
        self._busy = False; self.btn_export.setEnabled(True); self.btn_export.setText('生成 JPG 全景图')
        if res.get('success'):
            self.lbl_result.setText('✔ ' + res['summary']); style_result(self.lbl_result, False); self.btn_open_out.setEnabled(True)
            try:
                im = Image.open(res['output']); im.load(); im.thumbnail((640, 320), Image.Resampling.LANCZOS)
                self.pano_preview.setPixmap(QPixmap.fromImage(pil_to_qimage(im.convert('RGB'))))
            except Exception:
                pass
        else:
            self.lbl_result.setText('✖ 处理失败：%s' % res.get('error', '未知错误')); style_result(self.lbl_result, True)
        self.job_finished.emit(res)


# ============================================================================= Backdrop + Main Window
NAV_ITEMS = [
    ('3D 模型', 'cube', 'model'),
    ('音频处理', 'wave', 'audio'),
    ('图片修复', 'image', 'image'),
    ('天空盒', 'globe', 'sky'),
]
PAGE_META = [
    ('3D ASSET · REPAIR', '3D 模型修复', 'FBX / glTF / GLB / OBJ / STL → 修复并导出二进制 FBX 7.4'),
    ('AUDIO · MASTER', '音频处理', 'WAV / MP3 / FLAC / OGG → 裁剪、拼接、淡入淡出、归一化并规范化为 WAV'),
    ('IMAGE · STUDIO', '图片修复', 'PNG / JPG / BMP / TGA / TIFF / WebP → 缩放裁剪旋转翻转、区域透明、画笔文字、≤1MB 导出'),
    ('SKYBOX · CONVERT', '天空盒转换', '全景图 / 六面体 → 统一 JPG 全景图（默认 4096×2048），支持六面↔全景互转与接缝处理'),
]


class BackdropWidget(QWidget):
    """Soft aurora gradient backdrop inspired by the memo app's dark card aesthetic."""

    def __init__(self):
        super().__init__()
        self.setObjectName('AppRoot')
        self._theme = 'dark'

    def set_theme(self, name):
        self._theme = 'dark' if name == 'dark' else 'light'
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = self.rect()
        w = max(1, r.width()); h = max(1, r.height())
        if self._theme == 'dark':
            base = QColor('#07080c')
            blobs = [
                ((108, 92, 255, 105), 0.10, 0.00, 0.62),
                ((37, 99, 235, 78), 0.94, 0.10, 0.55),
                ((217, 70, 239, 46), 0.74, 1.04, 0.52),
                ((20, 184, 166, 42), 0.00, 0.96, 0.48),
            ]
        else:
            base = QColor('#f3f4f9')
            blobs = [
                ((129, 140, 248, 78), 0.10, -0.02, 0.60),
                ((244, 114, 182, 52), 0.94, 0.10, 0.52),
                ((56, 189, 248, 58), 0.78, 1.04, 0.55),
                ((167, 139, 250, 56), 0.00, 0.94, 0.48),
            ]
        p.fillRect(r, base)
        for (cr, cg, cb, ca), fx, fy, fr in blobs:
            rad = fr * max(w, h)
            g = QRadialGradient(QPointF(fx * w, fy * h), rad)
            g.setColorAt(0.0, QColor(cr, cg, cb, ca))
            g.setColorAt(0.55, QColor(cr, cg, cb, int(ca * 0.38)))
            g.setColorAt(1.0, QColor(cr, cg, cb, 0))
            p.setBrush(QBrush(g)); p.setPen(Qt.NoPen)
            p.drawRect(r)
        p.end()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('%s v%s — 本地离线素材修复工具' % (APP_TITLE, APP_VERSION))
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.resize(1440, 940)
        self.setMinimumSize(1000, 660)
        self._is_max = False
        self._normal_geo = None
        self.last_report = None
        self._last_page = None
        self._theme = 'dark'
        self._log_expanded = False
        self._log_anim = None
        self._build()
        self.apply_theme('dark', initial=True)

    # ------------------------------------------------------------------ build
    def _build(self):
        self.backdrop = BackdropWidget()
        self.setCentralWidget(self.backdrop)
        outer = QVBoxLayout(self.backdrop); outer.setContentsMargins(0, 0, 0, 0); outer.setSpacing(0)

        # centered responsive column (max width keeps ultrawide screens comfortable)
        wrap = QHBoxLayout(); wrap.setContentsMargins(0, 0, 0, 0); wrap.setSpacing(0)
        center = QWidget(); center.setObjectName('PageBody'); center.setMaximumWidth(1560)
        wrap.addStretch(1); wrap.addWidget(center, 100); wrap.addStretch(1)
        outer.addLayout(wrap)

        self.col = QVBoxLayout(center); self.col.setContentsMargins(30, 12, 30, 6); self.col.setSpacing(0)

        # ---------------- top bar ----------------
        top = QWidget(); top.setObjectName('TopBar')
        tl = QHBoxLayout(top); tl.setContentsMargins(2, 0, 2, 0); tl.setSpacing(10)

        self.brand_mark = QLabel(); self.brand_mark.setObjectName('BrandMark')
        self.brand_mark.setFixedSize(42, 42); self.brand_mark.setAlignment(Qt.AlignCenter)
        self.brand_mark.setPixmap(make_icon('sparkles', '#ffffff', 21).pixmap(21, 21))
        tl.addWidget(self.brand_mark)

        bt = QVBoxLayout(); bt.setContentsMargins(0, 0, 0, 0); bt.setSpacing(1)
        brand = QLabel('素材修复工坊'); brand.setObjectName('Brand')
        bsub = QLabel('ASSETFIXER · LOCAL STUDIO'); bsub.setObjectName('BrandSub')
        bt.addWidget(brand); bt.addWidget(bsub)
        tl.addLayout(bt)
        tl.addSpacing(6)
        tl.addStretch(1)

        nav_track = QFrame(); nav_track.setObjectName('NavTrack')
        nl = QHBoxLayout(nav_track); nl.setContentsMargins(4, 4, 4, 4); nl.setSpacing(3)
        self.nav_buttons = []
        for idx, (name, icon, role) in enumerate(NAV_ITEMS):
            b = QPushButton(name); b.setObjectName('NavBtn')
            b.setCheckable(True); b.setAutoExclusive(True); b.setCursor(Qt.PointingHandCursor)
            b.setMinimumHeight(34); b.setProperty('mtab', role)
            bind_icon(b, icon, role, 16)
            b.clicked.connect(lambda checked=False, i=idx: self.switch_page(i))
            nl.addWidget(b); self.nav_buttons.append(b)
        tl.addWidget(nav_track, 0, Qt.AlignVCenter)
        tl.addSpacing(8)

        self.btn_fs = QPushButton(); self.btn_fs.setObjectName('IconBtn')
        self.btn_fs.setFixedSize(38, 38); self.btn_fs.setCursor(Qt.PointingHandCursor)
        self.btn_fs.setToolTip('全屏显示 / 退出（F11）')
        bind_icon(self.btn_fs, 'expand', 'secondary', 17)
        self.btn_fs.clicked.connect(self._toggle_fullscreen)
        tl.addWidget(self.btn_fs)

        self.btn_theme = QPushButton(); self.btn_theme.setObjectName('IconBtn')
        self.btn_theme.setFixedSize(38, 38); self.btn_theme.setCursor(Qt.PointingHandCursor)
        bind_icon(self.btn_theme, 'moon', 'secondary', 17)
        self.btn_theme.clicked.connect(self._toggle_theme)
        tl.addWidget(self.btn_theme)
        tl.addSpacing(4)
        wbox = QWidget(); wl = QHBoxLayout(wbox); wl.setContentsMargins(0, 0, 0, 0); wl.setSpacing(2)
        self.btn_min = QPushButton('−'); self.btn_min.setObjectName('WinBtn')
        self.btn_min.setFixedSize(34, 34); self.btn_min.setCursor(Qt.PointingHandCursor); self.btn_min.setToolTip('最小化')
        self.btn_min.clicked.connect(self.showMinimized); wl.addWidget(self.btn_min)
        self.btn_max = QPushButton('□'); self.btn_max.setObjectName('WinBtn')
        self.btn_max.setFixedSize(34, 34); self.btn_max.setCursor(Qt.PointingHandCursor); self.btn_max.setToolTip('最大化')
        self.btn_max.clicked.connect(self._toggle_max); wl.addWidget(self.btn_max)
        self.btn_close = QPushButton('✕'); self.btn_close.setObjectName('WinClose')
        self.btn_close.setFixedSize(34, 34); self.btn_close.setCursor(Qt.PointingHandCursor); self.btn_close.setToolTip('关闭')
        self.btn_close.clicked.connect(self.close); wl.addWidget(self.btn_close)
        tl.addWidget(wbox)
        self.col.addWidget(top)
        self.col.addSpacing(16)

        # ---------------- page header ----------------
        self.header_box = QWidget(); self.header_box.setObjectName('HeaderBox')
        hl = QVBoxLayout(self.header_box); hl.setContentsMargins(2, 0, 2, 0); hl.setSpacing(7)
        self.header_eyebrow = QLabel(PAGE_META[0][0]); self.header_eyebrow.setObjectName('Eyebrow')
        self.header_eyebrow.setProperty('mtab', 'model')
        self.header_eyebrow.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        hl.addWidget(self.header_eyebrow, 0, Qt.AlignLeft)
        self.header_title = QLabel(PAGE_META[0][1]); self.header_title.setObjectName('HeaderTitle')
        self.header_sub = QLabel(PAGE_META[0][2]); self.header_sub.setObjectName('HeaderSub')
        self.header_sub.setWordWrap(True)
        hl.addWidget(self.header_title)
        hl.addWidget(self.header_sub)
        self.col.addWidget(self.header_box)
        self.col.addSpacing(12)

        # ---------------- pages ----------------
        self.pages = QStackedWidget()
        self.page_model = ModelPage(); self.page_audio = AudioPage(); self.page_image = ImagePage(); self.page_sky = SkyboxPage()
        for pg in (self.page_model, self.page_audio, self.page_image, self.page_sky):
            self.pages.addWidget(pg)
            pg.job_started.connect(self.on_job_started)
            pg.job_finished.connect(self.on_job_finished)
        self.col.addWidget(self.pages, 1)
        self.col.addSpacing(8)

        # ---------------- collapsible log dock ----------------
        self.log_panel = QFrame(); self.log_panel.setObjectName('LogPanel')
        lv = QVBoxLayout(self.log_panel); lv.setContentsMargins(18, 10, 12, 10); lv.setSpacing(0)
        lrow = QHBoxLayout(); lrow.setSpacing(7)
        ldot = QLabel('●'); ldot.setObjectName('LogDot'); lrow.addWidget(ldot)
        lt = QLabel('运行日志'); lt.setObjectName('LogTitle'); lrow.addWidget(lt)
        self.lbl_logpath = QLabel('自动保存到本地日志目录'); self.lbl_logpath.setObjectName('LogPath')
        self.lbl_logpath.setToolTip('日志目录：%s' % DEFAULT_LOG_DIR)
        lrow.addWidget(self.lbl_logpath)
        lrow.addStretch(1)
        self.btn_clear_log = QPushButton('清空'); self.btn_open_report = QPushButton('最近报告'); self.btn_open_logs = QPushButton('日志目录')
        self.btn_open_report.setEnabled(False)
        for b, ic in ((self.btn_clear_log, 'trash'), (self.btn_open_report, 'file'), (self.btn_open_logs, 'folder')):
            b.setObjectName('Ghost'); b.setCursor(Qt.PointingHandCursor); bind_icon(b, ic, 'ghost', 14)
        lrow.addWidget(self.btn_clear_log); lrow.addWidget(self.btn_open_report); lrow.addWidget(self.btn_open_logs)
        self.btn_log_toggle = QPushButton(); self.btn_log_toggle.setObjectName('IconBtnSm')
        self.btn_log_toggle.setFixedSize(28, 28); self.btn_log_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_log_toggle.setToolTip('展开运行日志')
        bind_icon(self.btn_log_toggle, 'chevron-down', 'ghost', 15)
        self.btn_log_toggle.clicked.connect(lambda: self._set_log_expanded(not self._log_expanded))
        lrow.addWidget(self.btn_log_toggle)
        lv.addLayout(lrow)

        self.log_body = QWidget()
        lb = QVBoxLayout(self.log_body); lb.setContentsMargins(0, 8, 0, 0); lb.setSpacing(0)
        self.log_edit = QPlainTextEdit(); self.log_edit.setObjectName('LogBox'); self.log_edit.setReadOnly(True)
        self.log_edit.setFixedHeight(104)
        self.log_edit.setPlainText('就绪。选择素材并执行任务后，这里实时显示输入、执行操作、输出与异常日志。')
        lb.addWidget(self.log_edit)
        self.log_body.setMaximumHeight(0); self.log_body.setVisible(False)
        lv.addWidget(self.log_body)
        self.col.addWidget(self.log_panel)

        # ---------------- slim status row ----------------
        srow = QHBoxLayout(); srow.setContentsMargins(6, 6, 6, 0); srow.setSpacing(7)
        sdot = QLabel('●'); sdot.setObjectName('StatusDot'); srow.addWidget(sdot)
        self.status_label = QLabel('就绪'); self.status_label.setObjectName('StatusText'); srow.addWidget(self.status_label)
        srow.addStretch(1)
        self.progress = QProgressBar(); self.progress.setRange(0, 0); self.progress.setFixedWidth(130); self.progress.setVisible(False)
        srow.addWidget(self.progress)
        self.col.addLayout(srow)

        self.btn_open_logs.clicked.connect(self._open_logs)
        self.btn_open_report.clicked.connect(self._open_report)
        self.btn_clear_log.clicked.connect(lambda: self.log_edit.clear())

        # shortcuts
        self._sc_fs = QShortcut(QKeySequence('F11'), self); self._sc_fs.activated.connect(self._toggle_fullscreen)
        self._sc_esc = QShortcut(QKeySequence('Esc'), self); self._sc_esc.activated.connect(self._exit_fullscreen)
        self._sc_theme = QShortcut(QKeySequence('Ctrl+Shift+D'), self); self._sc_theme.activated.connect(self._toggle_theme)

        self.switch_page(0)

    # ------------------------------------------------------------------ theme
    def apply_theme(self, name, initial=False):
        self._theme = name if name in THEMES else 'dark'
        self.backdrop.set_theme(self._theme)
        self._apply_windows_frame()
        app = QApplication.instance()
        if app is not None:
            app.setStyle('Fusion')
            app.setPalette(palette_for(self._theme))
            app.setStyleSheet(build_qss(self._theme))
        refresh_icons(self._theme)
        self._update_nav_icons()
        dark = (self._theme == 'dark')
        set_icon(self.btn_theme, 'sun' if dark else 'moon', 'secondary', 17)
        self.btn_theme.setToolTip('切换到亮色模式（Ctrl+Shift+D）' if dark else '切换到夜间模式（Ctrl+Shift+D）')
        self.brand_mark.setPixmap(make_icon('sparkles', '#ffffff', 21).pixmap(21, 21))
        for pg in (self.page_model, self.page_audio, self.page_image, self.page_sky):
            pg.update()

    def _apply_windows_frame(self):
        """Make the native Windows title bar / window border follow the app theme (Win10 2004+ / Win11)."""
        if os.name != 'nt':
            return
        try:
            import ctypes
            hwnd = int(self.winId())
            dwm = ctypes.windll.dwmapi
            dark = ctypes.c_int(1 if self._theme == 'dark' else 0)
            for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new / legacy)
                dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(dark), ctypes.sizeof(dark))
            # Win11: rounded window corners = 2 (DWMWA_WINDOW_CORNER_PREFERENCE = 33)
            corner = ctypes.c_int(2)
            dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner), ctypes.sizeof(corner))
            # remove the native window border entirely (DWMWA_BORDER_COLOR = 34, DWMWA_COLOR_NONE = 0xFFFFFFFE)
            bc = ctypes.c_int(0xFFFFFFFE)
            dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(bc), ctypes.sizeof(bc))
            # also drop the caption icon border accent color if present (DWMWA_CAPTION_COLOR = 35 -> match title bar)
            cap = 0x00170F0E if self._theme == 'dark' else 0x00F7F6F4  # COLORREF 0x00BBGGRR
            cc = ctypes.c_int(cap)
            dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(cc), ctypes.sizeof(cc))
        except Exception:
            pass

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_windows_frame()

    def _update_nav_icons(self):
        for i, (_name, icon, role) in enumerate(NAV_ITEMS):
            btn = self.nav_buttons[i]
            set_icon(btn, icon, 'primary' if btn.isChecked() else role, 16)

    def _toggle_theme(self):
        self.apply_theme('dark' if self._theme == 'light' else 'light')

    # ------------------------------------------------------------------ window
    def _toggle_max(self):
        if self.isFullScreen():
            return
        if self._is_max:
            self._is_max = False
            if self._normal_geo is not None:
                self.setGeometry(self._normal_geo)
            self.btn_max.setText('□'); self.btn_max.setToolTip('最大化')
        else:
            self._normal_geo = self.geometry()
            self._is_max = True
            scr = self.screen() or QApplication.primaryScreen()
            self.setGeometry(scr.availableGeometry())
            self.btn_max.setText('❐'); self.btn_max.setToolTip('还原')

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _exit_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()

    def nativeEvent(self, eventType, message):
        """Frameless window: native edge resize + caption drag/snap via WM_NCHITTEST."""
        if os.name == 'nt' and eventType == b'windows_generic_MSG':
            try:
                import ctypes
                from ctypes import wintypes
                msg = ctypes.cast(int(message), ctypes.POINTER(_WIN_MSG)).contents
                if msg.message in (0x0084, 0x00A1, 0x00A3):  # WM_NCHITTEST / WM_NCLBUTTONDOWN / DBLCLK
                    # Windows gives physical pixels; Qt expects device-independent coordinates.
                    dpr = self.devicePixelRatioF() or 1.0
                    gx = ctypes.c_short(msg.lParam & 0xFFFF).value / dpr
                    gy = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value / dpr
                    local = self.mapFromGlobal(QPoint(int(round(gx)), int(round(gy))))
                    if msg.message == 0x0084:
                        if not (self._is_max or self.isMaximized() or self.isFullScreen()):
                            w, h, b = self.width(), self.height(), 7
                            L, R, T, B = local.x() < b, local.x() >= w - b, local.y() < b, local.y() >= h - b
                            if T and L: return True, 13
                            if T and R: return True, 14
                            if B and L: return True, 16
                            if B and R: return True, 17
                            if L: return True, 10
                            if R: return True, 11
                            if T: return True, 12
                            if B: return True, 15
                        # drag zone: top bar area, excluding every interactive child
                        if 0 <= local.y() <= 58 and not self._is_interactive_at(local):
                            return True, 2  # HTCAPTION
                        return False, 0
                    # double-click on caption toggles maximize
                    if msg.message == 0x00A3:
                        self._toggle_max()
                        return True, 0
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def _is_interactive_at(self, local):
        child = self.childAt(local)
        if child is None:
            return False
        w = child
        while w is not None and w is not self:
            if isinstance(w, (QAbstractButton, QAbstractSpinBox, QLineEdit, QComboBox, QAbstractItemView,
                              QTabBar, QTextEdit, QPlainTextEdit, QSlider)):
                return True
            w = w.parentWidget()
        return False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'col'):
            m = 18 if self.width() < 1160 else 30
            self.col.setContentsMargins(m, 12, m, 6)

    def moveEvent(self, event):
        super().moveEvent(event)
        # when the user drags the caption while our custom-maximized, restore to the previous normal geometry
        if getattr(self, '_is_max', False):
            scr = self.screen() or QApplication.primaryScreen()
            av = scr.availableGeometry() if scr is not None else None
            if av is not None and self.pos() != av.topLeft():
                self._is_max = False
                if self._normal_geo is not None:
                    self.setGeometry(self._normal_geo)
                if hasattr(self, 'btn_max'):
                    self.btn_max.setText('□'); self.btn_max.setToolTip('最大化')

    # ------------------------------------------------------------------ log dock
    def _set_log_expanded(self, expanded, animate=True):
        if self._log_expanded == expanded:
            return
        self._log_expanded = expanded
        set_icon(self.btn_log_toggle, 'chevron-up' if expanded else 'chevron-down', 'ghost', 15)
        self.btn_log_toggle.setToolTip('收起运行日志' if expanded else '展开运行日志')
        if not hasattr(self, 'log_body'):
            return
        if not animate:
            self.log_body.setVisible(expanded)
            self.log_body.setMaximumHeight(132 if expanded else 0)
            return
        self.log_body.setVisible(True)
        anim = QPropertyAnimation(self.log_body, b'maximumHeight', self)
        anim.setDuration(220); anim.setEasingCurve(QEasingCurve.OutCubic)
        if expanded:
            anim.setStartValue(0); anim.setEndValue(132)
        else:
            anim.setStartValue(max(self.log_body.height(), 1)); anim.setEndValue(0)
            anim.finished.connect(self._on_log_collapsed)
        self._log_anim = anim
        anim.start()

    def _on_log_collapsed(self):
        if not self._log_expanded:
            self.log_body.setVisible(False)

    # ------------------------------------------------------------------ pages
    def switch_page(self, idx):
        self.pages.setCurrentIndex(idx)
        eyebrow, title, sub = PAGE_META[idx]
        self.header_eyebrow.setText(eyebrow)
        self.header_eyebrow.setProperty('mtab', NAV_ITEMS[idx][2])
        repolish(self.header_eyebrow)
        self.header_title.setText(title); self.header_sub.setText(sub)
        self._last_page = idx
        if 0 <= idx < len(self.nav_buttons):
            self.nav_buttons[idx].setChecked(True)
        self._update_nav_icons()
        fade_in(self.pages.currentWidget(), 240)
        fade_in(self.header_box, 220)

    # ------------------------------------------------------------------ jobs / log
    def on_job_started(self, text):
        self.status_label.setText(text)
        self.progress.setVisible(True)
        self.log_edit.appendPlainText('\n▶ ' + text)
        if not self._log_expanded:
            self._set_log_expanded(True)

    def on_job_finished(self, res):
        self.progress.setVisible(False)
        self.status_label.setText('任务完成' if res.get('success') else '任务失败')
        logp = res.get('log')
        if logp and Path(logp).exists():
            for ln in read_log_lines(logp):
                self.log_edit.appendPlainText(ln)
        elif not res.get('success'):
            self.log_edit.appendPlainText('✖ 失败：%s' % res.get('error', '未知错误'))
        self.last_report = res.get('report')
        self.btn_open_report.setEnabled(bool(self.last_report and Path(self.last_report).exists()))
        sb = self.log_edit.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())
        if not res.get('success'):
            QMessageBox.warning(self, '处理失败', str(res.get('error', '未知错误'))[:1500])
        else:
            QMessageBox.information(self, '处理完成', res.get('summary', '任务完成') + '\n\n报告：' + str(res.get('report', '')))

    def _open_logs(self):
        try:
            DEFAULT_LOG_DIR.mkdir(parents=True, exist_ok=True)
            os.startfile(str(DEFAULT_LOG_DIR))
        except Exception:
            QMessageBox.information(self, '日志目录', str(DEFAULT_LOG_DIR))

    def _open_report(self):
        try:
            if self.last_report and Path(self.last_report).exists():
                os.startfile(self.last_report)
        except Exception:
            pass


def run_gui():
    app = QApplication.instance() or QApplication([])
    app.setStyle('Fusion')
    font = QFont('Microsoft YaHei UI', 10)
    app.setFont(font)
    app.setPalette(palette_for('dark'))
    app.setStyleSheet(build_qss('dark'))
    win = MainWindow()
    scr = win.screen() or QApplication.primaryScreen()
    av = scr.availableGeometry()
    nw = min(1440, max(1000, av.width() - 80))
    nh = min(940, max(660, av.height() - 80))
    win.resize(nw, nh)
    win.move(av.x() + (av.width() - nw) // 2, av.y() + (av.height() - nh) // 2)
    win.show()
    QTimer.singleShot(0, win._toggle_max)
    return app.exec()
