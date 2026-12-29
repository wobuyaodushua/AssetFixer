# -*- coding: utf-8 -*-
"""Visual theme system for AssetFixer: light / dark palettes, QSS and icons."""
from PySide6.QtCore import Qt, QRectF, QSize, QPointF
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QPalette, QPolygonF, QSyntaxHighlighter
from PySide6.QtWidgets import QPushButton, QWidget
import tempfile
from pathlib import Path

LIGHT = {
    'name': 'light',
    'bg': '#f4f5f9', 'surface': '#ffffff', 'surface2': '#f1f2f8', 'surface3': '#e8eaf3',
    'input': '#ffffff', 'hover': '#f3f4fa',
    'border': 'rgba(22,23,35,0.12)', 'borderSoft': 'rgba(22,23,35,0.08)', 'borderStrong': 'rgba(22,23,35,0.22)',
    'text': '#15161c', 'text2': '#5f6376', 'text3': '#9296a8',
    'accent': '#6c5ce7', 'accentHover': '#5b4bd6', 'accentSoft': 'rgba(108,92,231,0.12)', 'accentText': '#4b3fc4',
    'success': '#129a5b', 'warn': '#c2740a', 'danger': '#e0364f',
    'bannerBg': 'rgba(108,92,231,0.07)', 'bannerBorder': 'rgba(108,92,231,0.16)', 'bannerText': '#3b3480',
    'logBg': '#10121a', 'logText': '#cfd3e0', 'logBorder': 'rgba(22,23,35,0.12)',
    'scroll': 'rgba(22,23,35,0.20)', 'scrollHover': 'rgba(22,23,35,0.36)',
    'canvas': '#10121a', 'canvas2': '#1b1e2a', 'canvasText': '#9aa0b4',
    'media': '#10121a', 'mediaText': '#8a90a6',
    'tabTrack': 'rgba(22,23,35,0.06)', 'tabActive': '#ffffff', 'tableAlt': 'rgba(22,23,35,0.025)',
    'card': 'rgba(255,255,255,0.86)', 'glass': 'rgba(255,255,255,0.72)', 'glassBorder': 'rgba(255,255,255,0.85)',
    'navText': '#4f5263',
    'mod_model': '#4f6ef7', 'mod_model_soft': 'rgba(79,110,247,0.12)', 'mod_model_g1': '#4f6ef7', 'mod_model_g2': '#8b5cf6',
    'mod_audio': '#a142d8', 'mod_audio_soft': 'rgba(161,66,216,0.12)', 'mod_audio_g1': '#9b4dff', 'mod_audio_g2': '#ec4899',
    'mod_image': '#e8590c', 'mod_image_soft': 'rgba(232,89,12,0.12)', 'mod_image_g1': '#f43f5e', 'mod_image_g2': '#f97316',
    'mod_sky': '#0891b2', 'mod_sky_soft': 'rgba(8,145,178,0.12)', 'mod_sky_g1': '#06b6d4', 'mod_sky_g2': '#3b82f6',
}

DARK = {
    'name': 'dark',
    'bg': '#08090e', 'surface': '#141621', 'surface2': '#1a1d29', 'surface3': '#232738',
    'input': '#0f1118', 'hover': '#1e2231',
    'border': 'rgba(255,255,255,0.10)', 'borderSoft': 'rgba(255,255,255,0.07)', 'borderStrong': 'rgba(255,255,255,0.22)',
    'text': '#f3f4fa', 'text2': '#9ca1b5', 'text3': '#666b80',
    'accent': '#8f7dff', 'accentHover': '#a594ff', 'accentSoft': 'rgba(143,125,255,0.16)', 'accentText': '#cbc1ff',
    'success': '#34d39a', 'warn': '#f6b545', 'danger': '#ff6b81',
    'bannerBg': 'rgba(143,125,255,0.09)', 'bannerBorder': 'rgba(143,125,255,0.20)', 'bannerText': '#d3ccff',
    'logBg': '#0a0c12', 'logText': '#c9cddb', 'logBorder': 'rgba(255,255,255,0.07)',
    'scroll': 'rgba(255,255,255,0.14)', 'scrollHover': 'rgba(255,255,255,0.28)',
    'canvas': '#0b0d14', 'canvas2': '#171b26', 'canvasText': '#8c91a6',
    'media': '#0a0c13', 'mediaText': '#8a90a4',
    'tabTrack': 'rgba(255,255,255,0.045)', 'tabActive': '#2d344b', 'tableAlt': 'rgba(255,255,255,0.025)',
    'card': 'rgba(20,22,33,0.86)', 'glass': 'rgba(20,22,32,0.72)', 'glassBorder': 'rgba(255,255,255,0.08)',
    'navText': '#a4a9bc',
    'mod_model': '#7d8cff', 'mod_model_soft': 'rgba(125,140,255,0.15)', 'mod_model_g1': '#4f7cff', 'mod_model_g2': '#8b5cf6',
    'mod_audio': '#c084fc', 'mod_audio_soft': 'rgba(192,132,252,0.15)', 'mod_audio_g1': '#a855f7', 'mod_audio_g2': '#ec4899',
    'mod_image': '#fb923c', 'mod_image_soft': 'rgba(251,146,60,0.15)', 'mod_image_g1': '#fb7185', 'mod_image_g2': '#f97316',
    'mod_sky': '#2dd4e6', 'mod_sky_soft': 'rgba(45,212,230,0.14)', 'mod_sky_g1': '#06b6d4', 'mod_sky_g2': '#3b82f6',
}

THEMES = {'light': LIGHT, 'dark': DARK}



def palette_for(name):
    t = THEMES.get(name, LIGHT)
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(t['bg']))
    pal.setColor(QPalette.WindowText, QColor(t['text']))
    pal.setColor(QPalette.Base, QColor(t['input']))
    pal.setColor(QPalette.AlternateBase, QColor(t['tableAlt']))
    pal.setColor(QPalette.Text, QColor(t['text']))
    pal.setColor(QPalette.Button, QColor(t['surface2']))
    pal.setColor(QPalette.ButtonText, QColor(t['text']))
    pal.setColor(QPalette.Highlight, QColor(t['accent']))
    pal.setColor(QPalette.HighlightedText, QColor('#ffffff'))
    pal.setColor(QPalette.PlaceholderText, QColor(t['text3']))
    pal.setColor(QPalette.ToolTipBase, QColor(t['surface']))
    pal.setColor(QPalette.ToolTipText, QColor(t['text']))
    pal.setColor(QPalette.Mid, QColor(t['border']))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(t['text3']))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(t['text3']))
    return pal


_GLYPH_CACHE = {}


def _glyph_path(kind, color):
    """Generate a small PNG glyph for QSS subcontrols: check / up / down."""
    key = '%s_%s' % (kind, color.lstrip('#'))
    if key in _GLYPH_CACHE and Path(_GLYPH_CACHE[key]).exists():
        return _GLYPH_CACHE[key].replace('\\', '/')
    try:
        folder = Path(tempfile.gettempdir()) / 'assetfixer_ui'
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / ('%s.png' % key)
        img = QImage(36, 36, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(QColor(color), 4.0)
        pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        if kind == 'check':
            pts = [QPointF(8.0, 18.5), QPointF(15.0, 25.5), QPointF(28.0, 10.5)]
        elif kind == 'up':
            pts = [QPointF(10.0, 22.0), QPointF(18.0, 13.0), QPointF(26.0, 22.0)]
        else:
            pts = [QPointF(10.0, 14.0), QPointF(18.0, 23.0), QPointF(26.0, 14.0)]
        p.drawPolyline(QPolygonF(pts))
        p.end()
        img.save(str(path), 'PNG')
        _GLYPH_CACHE[key] = str(path)
        return str(path).replace('\\', '/')
    except Exception:
        return ''


def build_qss(theme='light'):
    base = THEMES.get(theme, LIGHT)
    t = dict(base)
    t['checkPath'] = _glyph_path('check', '#ffffff')
    t['arrowUp'] = _glyph_path('up', base['text2'])
    t['arrowDown'] = _glyph_path('down', base['text2'])
    q = """
/* ============ base ============ */
QMainWindow, QDialog { background: %(bg)s; }
QWidget { color: %(text)s; font-family: "Microsoft YaHei UI", "Segoe UI", "PingFang SC", sans-serif; font-size: 13px; background: transparent; }
QWidget#AppRoot { background: transparent; }
QWidget#PageBody, QWidget#ScrollBody, QWidget#TopBar, QWidget#HeaderBox { background: transparent; }
QLabel { background: transparent; color: %(text)s; }
QToolTip { background: %(surface)s; color: %(text)s; border: 1px solid %(border)s; border-radius: 8px; padding: 6px 10px; font-size: 12px; }

/* ============ top bar / brand / module nav ============ */
QLabel#BrandMark { border-radius: 21px; background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #7c5cff, stop:1 #3b82f6); }
QLabel#Brand { font-size: 16px; font-weight: 700; color: %(text)s; letter-spacing: 0.2px; }
QLabel#BrandSub { font-size: 10px; font-weight: 600; color: %(text3)s; letter-spacing: 1.2px; }
QFrame#NavTrack { background: %(glass)s; border: 1px solid %(glassBorder)s; border-radius: 21px; }
QPushButton#NavBtn { background: transparent; border: none; border-radius: 17px; color: %(navText)s; padding: 8px 17px; font-size: 13px; font-weight: 600; }
QPushButton#NavBtn:hover { color: %(text)s; background: %(hover)s; }
QPushButton#NavBtn:checked { color: #ffffff; }
QPushButton#NavBtn[mtab="model"]:checked { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %(mod_model_g1)s, stop:1 %(mod_model_g2)s); }
QPushButton#NavBtn[mtab="audio"]:checked { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %(mod_audio_g1)s, stop:1 %(mod_audio_g2)s); }
QPushButton#NavBtn[mtab="image"]:checked { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %(mod_image_g1)s, stop:1 %(mod_image_g2)s); }
QPushButton#NavBtn[mtab="sky"]:checked { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %(mod_sky_g1)s, stop:1 %(mod_sky_g2)s); }
QPushButton#IconBtn { background: %(glass)s; border: 1px solid %(glassBorder)s; border-radius: 19px; padding: 0px; }
QPushButton#IconBtn:hover { background: %(hover)s; border-color: %(borderStrong)s; }
QPushButton#IconBtnSm { background: transparent; border: none; border-radius: 14px; padding: 0px; }
QPushButton#IconBtnSm:hover { background: %(hover)s; }
QPushButton#NavBtn:pressed { background: %(hover)s; }
QPushButton#IconBtn:pressed { background: %(surface3)s; border-color: %(accent)s; }
QPushButton#WinBtn, QPushButton#WinClose { background: transparent; border: none; border-radius: 17px; color: %(text2)s; font-size: 15px; font-weight: 600; padding: 0px; }
QPushButton#WinBtn:hover { background: %(hover)s; color: %(text)s; }
QPushButton#WinBtn:pressed { background: %(surface3)s; color: %(text)s; }
QPushButton#WinClose:hover { background: %(danger)s; color: #ffffff; }
QPushButton#WinClose:pressed { background: #c93a3f; color: #ffffff; }

/* ============ page header ============ */
QLabel#Eyebrow { font-size: 10px; font-weight: 700; letter-spacing: 1.6px; padding: 5px 12px; border-radius: 11px; }
QLabel#Eyebrow[mtab="model"] { color: %(mod_model)s; background: %(mod_model_soft)s; }
QLabel#Eyebrow[mtab="audio"] { color: %(mod_audio)s; background: %(mod_audio_soft)s; }
QLabel#Eyebrow[mtab="image"] { color: %(mod_image)s; background: %(mod_image_soft)s; }
QLabel#Eyebrow[mtab="sky"] { color: %(mod_sky)s; background: %(mod_sky_soft)s; }
QLabel#HeaderTitle { font-family: "Segoe UI Variable Display", "Segoe UI", "Microsoft YaHei UI", sans-serif; font-size: 30px; font-weight: 800; color: %(text)s; letter-spacing: 0.2px; }
QLabel#HeaderSub { font-size: 13px; color: %(text2)s; }

/* ============ cards ============ */
QGroupBox { background: %(card)s; border: 1px solid %(borderSoft)s; border-radius: 20px; margin-top: 0px; padding: 36px 18px 14px 18px; font-weight: 600; color: %(text)s; }
QGroupBox::title { subcontrol-origin: padding; subcontrol-position: top left; left: 18px; top: 12px; padding: 0; color: %(text)s; font-size: 14px; font-weight: 700; background: transparent; }
QFrame#Card, QFrame#ActionBar { background: %(card)s; border: 1px solid %(borderSoft)s; border-radius: 20px; }
QLabel[role="hint"] { color: %(text2)s; font-size: 12px; }
QLabel[role="section"] { color: %(text2)s; font-size: 12px; font-weight: 600; letter-spacing: 0.3px; }
QLabel[role="result"] { color: %(success)s; font-weight: 600; }
QLabel[role="result"][state="error"] { color: %(danger)s; }
QLabel[role="result"][state="idle"] { color: %(text3)s; font-weight: 500; }
QLabel#InfoBanner { background: %(bannerBg)s; border: 1px solid %(bannerBorder)s; border-radius: 16px; padding: 12px 16px; color: %(bannerText)s; font-size: 13px; }
QLabel#NoteCard { background: %(surface2)s; border: 1px solid %(borderSoft)s; border-radius: 14px; padding: 14px 16px; color: %(text2)s; font-size: 12px; }
QLabel#PreviewTitle { color: %(text)s; font-size: 15px; font-weight: 700; }
QLabel#MediaWell { background: %(media)s; color: %(mediaText)s; border: 1px solid %(borderSoft)s; border-radius: 18px; }
QLabel#MediaThumb { background: %(media)s; color: %(mediaText)s; border: 1px solid %(borderSoft)s; border-radius: 10px; font-size: 11px; }
QLabel#HintBubble { background: %(surface2)s; color: %(text2)s; border-radius: 10px; padding: 5px 10px; font-size: 12px; }

/* ============ buttons ============ */
QPushButton { background: %(surface2)s; border: 1px solid %(borderSoft)s; border-radius: 11px; padding: 7px 15px; color: %(text)s; font-weight: 500; }
QPushButton:hover { background: %(hover)s; border-color: %(borderStrong)s; }
QPushButton:pressed { background: %(surface3)s; }
QPushButton:checked { background: %(accentSoft)s; border-color: %(accent)s; color: %(accentText)s; font-weight: 600; }
QPushButton:disabled { color: %(text3)s; background: transparent; border-color: %(borderSoft)s; }
QPushButton#PrimaryModel, QPushButton#PrimaryAudio, QPushButton#PrimaryImage, QPushButton#PrimarySky { color: #ffffff; border: none; border-radius: 15px; padding: 12px 26px; font-size: 14px; font-weight: 700; min-height: 22px; }
QPushButton#PrimaryModel { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %(mod_model_g1)s, stop:1 %(mod_model_g2)s); }
QPushButton#PrimaryModel:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6b8cff, stop:1 #9b74ff); }
QPushButton#PrimaryAudio { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %(mod_audio_g1)s, stop:1 %(mod_audio_g2)s); }
QPushButton#PrimaryAudio:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #b96bff, stop:1 #f46ab0); }
QPushButton#PrimaryImage { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %(mod_image_g1)s, stop:1 %(mod_image_g2)s); }
QPushButton#PrimaryImage:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #ff8a9c, stop:1 #ff8a2e); }
QPushButton#PrimarySky { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %(mod_sky_g1)s, stop:1 %(mod_sky_g2)s); }
QPushButton#PrimarySky:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #22d3ee, stop:1 #5b9bff); }
QPushButton#PrimaryModel:disabled, QPushButton#PrimaryAudio:disabled, QPushButton#PrimaryImage:disabled, QPushButton#PrimarySky:disabled { background: %(surface2)s; color: %(text3)s; border: 1px solid %(borderSoft)s; }
QPushButton#Primary { color: #ffffff; border: none; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7c5cff, stop:1 #3b82f6); border-radius: 15px; padding: 12px 26px; font-size: 14px; font-weight: 700; }
QPushButton#Primary:pressed, QPushButton#PrimaryModel:pressed, QPushButton#PrimaryAudio:pressed, QPushButton#PrimaryImage:pressed, QPushButton#PrimarySky:pressed { padding-top: 13px; padding-bottom: 11px; }
QPushButton#Ghost { background: transparent; border: none; color: %(text2)s; padding: 6px 10px; border-radius: 9px; }
QPushButton#Ghost:hover { background: %(hover)s; color: %(text)s; }
QPushButton#ToolBtn { padding: 6px 9px; border-radius: 10px; }

/* ============ inputs ============ */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: %(input)s; border: 1px solid %(borderSoft)s; border-radius: 11px; padding: 7px 11px; color: %(text)s;
    selection-background-color: %(accent)s; selection-color: #ffffff; min-height: 20px;
}
QSpinBox, QDoubleSpinBox, QComboBox { padding-right: 26px; }
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover { border-color: %(borderStrong)s; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus { border: 1px solid %(accent)s; }
QLineEdit[readOnly="true"] { color: %(text2)s; }
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled { color: %(text3)s; background: %(surface2)s; border-color: %(borderSoft)s; }
QSpinBox::up-button, QDoubleSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; width: 22px; border: none; border-top-right-radius: 11px; background: transparent; margin: 2px 2px 0px 0px; }
QSpinBox::down-button, QDoubleSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right; width: 22px; border: none; border-bottom-right-radius: 11px; background: transparent; margin: 0px 2px 2px 0px; }
QSpinBox::up-button:hover, QSpinBox::down-button:hover, QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover { background: %(hover)s; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url(%(arrowUp)s); width: 10px; height: 10px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url(%(arrowDown)s); width: 10px; height: 10px; }
QSpinBox::up-arrow:disabled, QSpinBox::up-arrow:off, QDoubleSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:off { image: none; }
QSpinBox::down-arrow:disabled, QSpinBox::down-arrow:off, QDoubleSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:off { image: none; }
QComboBox::drop-down { subcontrol-origin: border; subcontrol-position: top right; width: 26px; border: none; background: transparent; }
QComboBox::down-arrow { image: url(%(arrowDown)s); width: 11px; height: 11px; }
QComboBox QAbstractItemView { background: %(surface)s; color: %(text)s; border: 1px solid %(border)s; border-radius: 12px; selection-background-color: %(accentSoft)s; selection-color: %(accentText)s; outline: 0; padding: 4px; }
QCheckBox { color: %(text)s; spacing: 8px; background: transparent; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1.5px solid %(borderStrong)s; border-radius: 5px; background: %(input)s; }
QCheckBox::indicator:hover { border-color: %(accent)s; }
QCheckBox::indicator:checked { background: %(accent)s; border-color: %(accent)s; image: url(%(checkPath)s); }
QCheckBox::indicator:disabled { background: %(surface2)s; border-color: %(borderSoft)s; }

QListWidget, QTableWidget { background: %(surface2)s; alternate-background-color: %(tableAlt)s; border: 1px solid %(borderSoft)s; border-radius: 14px; padding: 3px; selection-background-color: %(accentSoft)s; selection-color: %(text)s; outline: 0; }
QTableWidget { gridline-color: transparent; }
QTableWidget::item { padding: 7px 8px; border: none; }
QTableWidget::item:selected { background: %(accentSoft)s; color: %(text)s; }
QListWidget::item { padding: 6px 8px; border-radius: 8px; }
QHeaderView { background: transparent; }
QHeaderView::section { background: transparent; color: %(text3)s; padding: 8px 8px; border: none; border-bottom: 1px solid %(borderSoft)s; font-weight: 700; font-size: 11px; letter-spacing: 0.4px; }
QTableCornerButton::section { background: transparent; border: none; }

/* ============ tabs ============ */
QTabWidget::pane { border: none; background: transparent; top: 0px; }
QTabWidget::tab-bar { alignment: left; }
QTabBar { background: %(tabTrack)s; border-radius: 14px; padding: 4px; }
QTabBar::tab { background: transparent; color: %(text2)s; padding: 7px 18px; border-radius: 11px; margin: 0px 2px; font-weight: 600; min-width: 64px; }
QTabBar::tab:hover { color: %(text)s; }
QTabBar::tab:selected { background: %(tabActive)s; color: %(text)s; font-weight: 700; }

/* ============ scroll / splitter ============ */
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollArea#ConfigScroll { background: transparent; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 2px; }
QScrollBar::handle:vertical { background: %(scroll)s; border-radius: 3px; min-height: 32px; margin: 0px 2px; }
QScrollBar::handle:vertical:hover { background: %(scrollHover)s; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; background: transparent; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 9px; margin: 2px; }
QScrollBar::handle:horizontal { background: %(scroll)s; border-radius: 3px; min-width: 32px; margin: 2px 0px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; background: transparent; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
QSplitter::handle { background: transparent; }
QSplitter::handle:horizontal { width: 16px; }
QSplitter::handle:hover { background: %(accentSoft)s; border-radius: 5px; }

/* ============ log panel / status ============ */
QFrame#LogPanel { background: %(card)s; border: 1px solid %(borderSoft)s; border-radius: 18px; }
QLabel#LogTitle { font-size: 13px; font-weight: 700; color: %(text)s; }
QLabel#LogPath { color: %(text3)s; font-size: 11px; }
QLabel#LogDot { color: %(success)s; font-size: 11px; }
QPlainTextEdit#LogBox { background: %(logBg)s; color: %(logText)s; border: 1px solid %(logBorder)s; border-radius: 14px; font-family: Consolas, "Cascadia Mono", "Microsoft YaHei UI", monospace; font-size: 12px; padding: 12px 14px; selection-background-color: %(accent)s; }
QLabel#StatusDot { color: %(success)s; font-size: 10px; }
QLabel#StatusText { color: %(text3)s; font-size: 11px; }
QProgressBar { background: %(surface2)s; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }
QProgressBar::chunk { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7c5cff, stop:1 #3b82f6); border-radius: 3px; }

/* ============ message boxes / dialogs / menus ============ */
QMessageBox { background: %(surface)s; }
QMessageBox QLabel { color: %(text)s; }
QMessageBox QPushButton { min-width: 84px; }
QMenu { background: %(surface)s; border: 1px solid %(border)s; border-radius: 12px; padding: 6px; }
QMenu::item { padding: 7px 18px; border-radius: 8px; }
QMenu::item:selected { background: %(accentSoft)s; color: %(accentText)s; }
QFileDialog QLabel { color: %(text)s; }
""" % t
    return q


# --------------------------------------------------------------------------- icons
def _pixmap(name, color, size=20, stroke=1.7):
    dpr = 2
    px = QPixmap(int(size * dpr), int(size * dpr))
    px.fill(Qt.transparent)
    px.setDevicePixelRatio(dpr)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(size / 24.0, size / 24.0)
    col = QColor(color)
    pen = QPen(col, stroke * 24.0 / size * 1.0)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    def line(x1, y1, x2, y2):
        p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    def poly(points, close=False):
        path = QPainterPath()
        path.moveTo(*points[0])
        for pt in points[1:]:
            path.lineTo(*pt)
        if close:
            path.closeSubpath()
        p.drawPath(path)

    if name == 'cube':
        poly([(12, 2.6), (20.4, 7.3), (20.4, 16.7), (12, 21.4), (3.6, 16.7), (3.6, 7.3)], True)
        poly([(3.6, 7.3), (12, 12.0), (20.4, 7.3)])
        line(12, 12.0, 12, 21.4)
    elif name == 'wave':
        for x, h in ((4.5, 6), (8.2, 13), (12, 19), (15.8, 10), (19.5, 15)):
            line(x, 12 - h / 2.0, x, 12 + h / 2.0)
    elif name == 'image':
        p.drawRoundedRect(QRectF(3.4, 5.0, 17.2, 14.0), 2.6, 2.6)
        p.setBrush(col); p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(8.2, 9.6), 1.5, 1.5)
        p.setBrush(Qt.NoBrush); p.setPen(pen)
        poly([(4.6, 17.2), (9.6, 12.4), (12.8, 15.2), (15.8, 12.0), (19.6, 15.4)])
    elif name == 'globe':
        p.drawEllipse(QPointF(12, 12), 8.6, 8.6)
        p.drawEllipse(QPointF(12, 12), 3.9, 8.6)
        line(4.0, 9.0, 20.0, 9.0)
        line(4.0, 15.0, 20.0, 15.0)
    elif name == 'sun':
        p.drawEllipse(QPointF(12, 12), 3.9, 3.9)
        import math
        for i in range(8):
            a = i * math.pi / 4
            line(12 + 6.7 * math.cos(a), 12 + 6.7 * math.sin(a), 12 + 9.0 * math.cos(a), 12 + 9.0 * math.sin(a))
    elif name == 'moon':
        path = QPainterPath(); path.addEllipse(QRectF(3.0, 3.0, 18.0, 18.0))
        cut = QPainterPath(); cut.addEllipse(QRectF(8.6, 1.0, 17.0, 17.0))
        path = path.subtracted(cut)
        p.setPen(Qt.NoPen); p.setBrush(col); p.drawPath(path)
    elif name == 'export':
        line(12, 15.0, 12, 3.8)
        poly([(7.6, 8.2), (12, 3.8), (16.4, 8.2)])
        poly([(5.2, 14.0), (5.2, 18.4), (7.2, 20.2), (16.8, 20.2), (18.8, 18.4), (18.8, 14.0)])
    elif name == 'folder':
        poly([(3.4, 18.6), (3.4, 6.2), (8.6, 6.2), (10.8, 8.6), (20.6, 8.6), (20.6, 18.6)], True)
        line(3.4, 11.0, 20.6, 11.0)
    elif name == 'file':
        poly([(6.2, 3.2), (13.6, 3.2), (18.0, 7.6), (18.0, 20.8), (6.2, 20.8)], True)
        poly([(13.4, 3.2), (13.4, 7.8), (18.0, 7.8)])
    elif name == 'check':
        poly([(4.8, 12.6), (9.8, 17.4), (19.2, 6.8)])
    elif name == 'refresh':
        path = QPainterPath()
        path.arcMoveTo(QRectF(4.0, 4.0, 16.0, 16.0), 55)
        path.arcTo(QRectF(4.0, 4.0, 16.0, 16.0), 55, 285)
        p.drawPath(path)
        poly([(13.2, 4.4), (17.4, 6.5), (15.4, 10.6)])
    elif name == 'trash':
        line(4.2, 6.8, 19.8, 6.8)
        poly([(9.2, 6.8), (9.2, 4.2), (14.8, 4.2), (14.8, 6.8)])
        poly([(6.4, 6.8), (7.3, 20.2), (16.7, 20.2), (17.6, 6.8)])
        line(10.2, 10.6, 10.2, 16.6); line(13.8, 10.6, 13.8, 16.6)
    elif name in ('undo', 'redo'):
        if name == 'redo':
            p.save(); p.translate(24, 0); p.scale(-1, 1)
        poly([(7.6, 4.8), (3.8, 9.2), (7.6, 13.6)])
        path = QPainterPath(); path.moveTo(3.8, 9.2); path.lineTo(14.6, 9.2)
        path.cubicTo(21.0, 9.2, 21.0, 19.4, 14.6, 19.4); path.lineTo(10.6, 19.4)
        p.drawPath(path)
        if name == 'redo':
            p.restore()
    elif name == 'plus':
        line(12, 5, 12, 19); line(5, 12, 19, 12)
    elif name == 'sliders':
        for y, kx in ((6.6, 9.2), (12.0, 15.2), (17.4, 8.0)):
            line(4, y, 20, y)
            p.save(); p.setBrush(col); p.setPen(Qt.NoPen); p.drawEllipse(QPointF(kx, y), 2.2, 2.2); p.restore()
    elif name == 'palette':
        p.drawEllipse(QPointF(12, 12), 8.6, 8.6)
        p.setPen(Qt.NoPen); p.setBrush(col)
        for x, y in ((8.4, 9.2), (12.0, 7.4), (15.6, 9.4)):
            p.drawEllipse(QPointF(x, y), 1.6, 1.6)
    elif name == 'text':
        line(5.2, 6.2, 18.8, 6.2); line(12, 6.2, 12, 18.8); line(8.8, 18.8, 15.2, 18.8)
    elif name == 'eraser':
        poly([(8.8, 5.6), (19.2, 15.2), (13.8, 20.6), (3.6, 11.0)], True)
        line(8.8, 5.6, 13.6, 10.8)
        line(6.8, 19.4, 19.0, 19.4)
    elif name == 'brush':
        line(19.4, 4.4, 11.4, 12.6)
        path = QPainterPath(); path.moveTo(10.6, 11.2); path.lineTo(13.2, 13.8); path.lineTo(8.6, 19.2)
        path.cubicTo(5.4, 19.8, 4.2, 19.2, 4.6, 16.0); path.closeSubpath()
        p.setBrush(col); p.setPen(Qt.NoPen); p.drawPath(path)
    elif name == 'layers':
        poly([(12, 3.8), (20.4, 8.4), (12, 13.0), (3.6, 8.4)], True)
        poly([(3.6, 12.4), (12, 17.0), (20.4, 12.4)])
        poly([(3.6, 16.2), (12, 20.8), (20.4, 16.2)])
    elif name == 'info':
        p.drawEllipse(QPointF(12, 12), 8.6, 8.6)
        line(12, 11.0, 12, 16.8)
        p.setBrush(col); p.setPen(Qt.NoPen); p.drawEllipse(QPointF(12, 7.6), 1.2, 1.2)
    elif name == 'eye':
        path = QPainterPath(); path.moveTo(2.6, 12.0)
        path.cubicTo(6.2, 6.2, 17.8, 6.2, 21.4, 12.0)
        path.cubicTo(17.8, 17.8, 6.2, 17.8, 2.6, 12.0)
        p.drawPath(path)
        p.drawEllipse(QPointF(12, 12), 2.9, 2.9)
    elif name == 'play':
        path = QPainterPath(); path.moveTo(8.0, 5.0); path.lineTo(19.2, 12.0); path.lineTo(8.0, 19.0); path.closeSubpath()
        p.setPen(Qt.NoPen); p.setBrush(col); p.drawPath(path)
    elif name == 'shield':
        path = QPainterPath(); path.moveTo(12, 3.2); path.lineTo(19.2, 6.0); path.lineTo(19.2, 11.6)
        path.cubicTo(19.2, 16.0, 15.8, 19.2, 12, 21.0)
        path.cubicTo(8.2, 19.2, 4.8, 16.0, 4.8, 11.6); path.lineTo(4.8, 6.0); path.closeSubpath()
        p.drawPath(path)
        poly([(8.6, 12.0), (11.2, 14.6), (15.6, 9.8)])
    elif name == 'sliders-h':
        line(4.5, 7.5, 8.0, 7.5); line(11.5, 7.5, 19.5, 7.5); p.setBrush(col); p.setPen(Qt.NoPen); p.drawEllipse(QPointF(9.75, 7.5), 1.8, 1.8)
        p.setBrush(Qt.NoBrush); p.setPen(pen)
        line(4.5, 16.5, 13.0, 16.5); line(16.5, 16.5, 19.5, 16.5); p.setBrush(col); p.setPen(Qt.NoPen); p.drawEllipse(QPointF(14.75, 16.5), 1.8, 1.8)
    elif name == 'chevron-left':
        poly([(14.8, 5.6), (8.4, 12.0), (14.8, 18.4)])
    elif name == 'chevron-right':
        poly([(9.2, 5.6), (15.6, 12.0), (9.2, 18.4)])
    elif name == 'chevron-down':
        poly([(5.6, 9.2), (12.0, 15.6), (18.4, 9.2)])
    elif name == 'chevron-up':
        poly([(5.6, 14.8), (12.0, 8.4), (18.4, 14.8)])
    elif name == 'sparkles':
        path = QPainterPath(); path.moveTo(11, 3.0); path.lineTo(13.0, 9.2); path.lineTo(19.2, 11.2); path.lineTo(13.0, 13.2)
        path.lineTo(11, 19.4); path.lineTo(9.0, 13.2); path.lineTo(2.8, 11.2); path.lineTo(9.0, 9.2); path.closeSubpath()
        p.setPen(Qt.NoPen); p.setBrush(col); p.drawPath(path)
        p.setBrush(Qt.NoBrush); p.setPen(pen); line(18.2, 15.6, 18.2, 19.8); line(16.1, 17.7, 20.3, 17.7)
    elif name == 'expand':
        poly([(4.2, 9.0), (4.2, 4.2), (9.0, 4.2)])
        poly([(15.0, 4.2), (19.8, 4.2), (19.8, 9.0)])
        poly([(19.8, 15.0), (19.8, 19.8), (15.0, 19.8)])
        poly([(9.0, 19.8), (4.2, 19.8), (4.2, 15.0)])
    elif name == 'terminal':
        p.drawRoundedRect(QRectF(3.4, 4.6, 17.2, 14.8), 2.6, 2.6)
        poly([(7.4, 9.0), (10.6, 12.0), (7.4, 15.0)])
        line(12.4, 15.2, 16.6, 15.2)
    elif name == 'palette-dot':
        p.setBrush(col); p.setPen(Qt.NoPen); p.drawEllipse(QPointF(12, 12), 4.5, 4.5)
    p.end()
    return px


def make_icon(name, color, size=20):
    return QIcon(_pixmap(name, color, size))


# icon bindings: (widget, icon_name, role, size)
_ICON_BINDINGS = []


def bind_icon(widget, name, role='secondary', size=18):
    """Attach a theme-aware icon to a button. role: secondary|primary|ghost|accent|danger."""
    if widget is None:
        return
    widget.setIconSize(QSize(size, size))
    _ICON_BINDINGS.append((widget, name, role, size))
    refresh_icons(_CURRENT_THEME)


def icon_color(role, t):
    if role == 'primary':
        return '#ffffff'
    if role == 'ghost':
        return t['text2']
    if role == 'accent':
        return t['accent']
    if role == 'danger':
        return t['danger']
    if role == 'model':
        return t['mod_model']
    if role == 'audio':
        return t['mod_audio']
    if role == 'image':
        return t['mod_image']
    if role == 'sky':
        return t['mod_sky']
    return t['text']


_CURRENT_THEME = 'light'


def refresh_icons(theme='light'):
    global _CURRENT_THEME
    _CURRENT_THEME = theme
    t = THEMES.get(theme, LIGHT)
    alive = []
    for item in _ICON_BINDINGS:
        try:
            w, name, role, size = item
            if not w:
                continue
            w.setIcon(make_icon(name, icon_color(role, t), size))
            w._theme_name = theme
            alive.append(item)
        except RuntimeError:
            continue
    _ICON_BINDINGS[:] = alive


def set_icon(widget, name, role='secondary', size=18):
    """Replace an existing binding's icon name/role (for toggles)."""
    for i, (w, n, r, s) in enumerate(_ICON_BINDINGS):
        if w is widget:
            _ICON_BINDINGS[i] = (widget, name, role, size)
            t = THEMES.get(_CURRENT_THEME, LIGHT)
            widget.setIcon(make_icon(name, icon_color(role, t), size))
            widget.setIconSize(QSize(size, size))
            return
    bind_icon(widget, name, role, size)


def repolish(widget):
    """Re-apply stylesheet after dynamic property changes."""
    if widget is None:
        return
    st = widget.style()
    st.unpolish(widget)
    st.polish(widget)
    widget.update()