# AssetFixer · 素材修复工坊

面向游戏 / 3D 素材交付前的 Windows 离线桌面工具：对 **3D 模型（含动画）、音频、图片、天空盒** 四类素材做格式转换、简单修复与标准化，输出可进入 Unity3D 等素材管线的资产。

- 界面：Python + PySide6（Qt 6）离线桌面应用，无边框窗口、深色 / 浅色双主题、渐变极光背景、响应式布局与转场动画
- 打包：PyInstaller 绿色免安装 Windows x64 目录（内置 Python 运行时、Qt、FFmpeg、assimp、ufbx）
- 作者：郭文俊

## 功能一览

| 模块 | 输入 | 输出 | 核心能力 |
|---|---|---|---|
| 3D 模型修复 | FBX / glTF / GLB / OBJ / STL | FBX 7.4 二进制 | 模型统计、材质查看与修改、缺失贴图检测/替换/重链接/内嵌、动画片段保留/删除/裁剪、Pivot 处理、坐标系转换、单位缩放、旋转、命名规范检查与修复、导出后 ufbx 回读校验 |
| 音频处理 | WAV / MP3 / FLAC / OGG | WAV（PCM 16/24bit） | 采样率 / 声道 / 位深标准化、多文件拼接、起止裁剪、淡入淡出、响度归一化（loudnorm）、回读校验 |
| 图片修复 | PNG / JPG / BMP / TGA / TIFF / WebP | PNG 或 JPG | 缩放、裁剪、±90° 旋转、翻转、矩形/椭圆透明擦除、画笔与文字叠加、撤销/重做、≤1,000,000 字节自动压缩（JPG 二分质量 / PNG 量化降尺寸） |
| 天空盒转换 | 1 张 2:1 全景图或 6 张六面图 | JPG 全景图（默认 4096×2048） | 六面图命名自动识别与逐面更换、六面体 ↔ 全景等距柱状互转、接缝羽化融合、Yaw 旋转、翻转、JPG 质量可调、小样预览、拆分六面图 |

每个任务独立生成日志目录：`operations.jsonl`（输入、输出、操作、异常、耗时）与 `report.json`（参数、摘要、结果），默认位于 `%LOCALAPPDATA%\AssetFixer\logs`。

## 项目结构

```
AssetFixer/
├─ app/
│  ├─ main.py                 程序入口（GUI + --selftest 无界面自检）
│  └─ assetfixer/
│     ├─ common.py            公共路径 / 日志 / 报告 / 工具函数
│     ├─ jobs.py              四类素材任务调度与日志落盘
│     ├─ model_ops.py         3D 模型解析、材质/贴图/动画/节点处理
│     ├─ fbx_writer.py        自研 FBX 7.4 二进制写出器
│     ├─ audio_ops.py         音频处理（FFmpeg 滤镜链）
│     ├─ image_ops.py         图片处理（Pillow + NumPy）
│     ├─ skybox_ops.py        全景图 ↔ 六面体投影与接缝融合
│     ├─ theme.py             深浅双主题调色板、QSS、SVG 图标
│     └─ gui.py               PySide6 主窗口与四个功能页面
├─ AssetFixer.spec            PyInstaller 打包配置
├─ samples/                   四类示例素材
├─ docs/                      使用说明、开发方案与澄清问题清单
├─ requirements.txt
└─ README.md
```

## 运行

环境：Windows 10/11 x64，Python 3.13。

```powershell
pip install -r requirements.txt
python app\main.py
```

界面操作：拖动顶部栏移动窗口，拖动四边 / 四角缩放，双击顶部栏或右上角按钮最大化 / 还原；`F11` 全屏，`Ctrl+Shift+D` 切换深色 / 浅色主题；底部运行日志默认收起，开始任务时自动展开。

## 打包为 Windows 绿色版

```powershell
pyinstaller --noconfirm --clean build\AssetFixer.spec
copy samples dist\AssetFixer\samples
copy docs\使用说明_AssetFixer.md dist\AssetFixer\README.md
```

产物在 `dist/AssetFixer/`，双击 `AssetFixer.exe` 即可运行，无需系统预装 Python、FFmpeg、Blender 或 Unity。

## 命令行自检

```powershell
dist\AssetFixer\AssetFixer.exe --selftest C:\temp\assetfixer_selftest
```

依次处理 `samples/` 下 6 个任务（OBJ+贴图、带动画 glTF、WAV、透明 PNG、全景 JPG、六面 JPG），全部成功返回 0，结果写入 `selftest_result.json`。源码运行可直接执行 `python app\main.py --selftest <输出目录>`（需将 `samples` 放到 `app/` 同级并在项目根目录运行，或使用打包产物自检）。

## 默认口径

- 3D：默认 Y-up、1 单位 = 1 米（FBX UnitScaleFactor=100）；贴图内嵌 PNG，最长边 > 2048 时 Lanczos 等比缩小；动画以片段为粒度裁剪，输出时间轴从 0 开始。
- 图片：源图含有效 Alpha 或做过透明擦除 → PNG，否则 JPG；体积上限按 1,000,000 字节计算。
- 音频：默认 48kHz / 16bit / 立体声；响度目标 -16 LUFS、真峰值 -1 dBTP。
- 天空盒：右手 Y-up；全景中心列（u=0.5）朝 +Z，u 增大朝 +X；+Z 为「前」、+X 为「右」。
- 命名：仅允许字母、数字、下划线与中文；非法字符替换为 `_`，数字开头加 `m_`，冲突追加 `_01` 并递增。

## 已知边界

- FBX 输出为网格 + Phong 材质（Built-in 兼容），不含骨骼蒙皮与 Morph 变形；动画仅支持节点级 TRS 曲线。
- 仅编辑动画片段范围，不提供逐关键帧 / 顶点 / 骨骼编辑与场景层级管理。
- 多材质按材质槽连接，法线 / 自发光贴图可内嵌，不同渲染管线的通道映射以目标引擎导入设置为准。

更详细的功能对照、默认口径与技术选型见 [docs/使用说明_AssetFixer.md](docs/使用说明_AssetFixer.md) 与 [docs/开发方案与澄清问题清单.docx](docs/开发方案与澄清问题清单.docx)。
