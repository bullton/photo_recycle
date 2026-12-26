# 更新日志（Changelog）

本项目遵循 [语义化版本 2.0.0（Semantic Versioning）](https://semver.org/lang/zh-CN/) 规范。

## [0.2.0] - 2026-12-26

### 新增
- **跨主流照片软件星级编辑（`US-21` / `US-22`）**
  - **RAW / 非 JPEG**：严格遵循 Adobe / Capture One / DxO 标准，原子创建或非破坏性增量更新 `<stem>.xmp` 旁车（写入 `xmp:Rating` 与 `MicrosoftPhoto:Rating`），100% 保留原有 Lightroom/ACR 调色参数与关键词，绝不改写原始 RAW 二进制文件。
  - **JPEG**：纯 Python 无损二进制更新 APP1 XMP 段（像素与 EXIF 零重压缩），兼容 Lightroom Classic、Bridge、Capture One、DxO PhotoLab、Photo Mechanic、Windows 资源管理器与 Apple 照片；`RAW + JPG` 配对自动联动同步。
  - **全界面点选与快捷键**：主窗口右侧检查器、双击独立检视窗、双图锁定对比窗（左右两侧）均支持鼠标直接点选 1–5 星（悬浮预览、再点当前星清零）；主窗口与独立检视窗支持 `0`–`5` 快捷键（主窗支持多选批量打星）及网格右键「设置星级」子菜单。
- **双击照片弹出独立多布局检视窗口（`US-20`）**
  - 双击照片弹出非模态独立大窗，独立展示超大 100% 焦点框、全图导览窗、质量与直方图及 EXIF/文件信息。
  - 支持 4 种布局一键无损切换（焦点优先 100% 最大化 / 导览与 100% 等大并排 / 上下全景 / 纯净核焦），所有相邻窗格支持 `QSplitter` 自由拖拽调整大小，按布局记忆自定义比例并提供「重置比例」。
- **双图锁定连拍选图（`US-19`）**
  - 支持左右任意一侧原地锁定（`L` 键），单调前进进度不回退、到达末尾不循环；已浏览照片仅通过鼠标点选胶片条或 `←` 回看；切锁时自动为未保留旧锁图打上待删标记；0 选/单选点击「连拍对比 (C)」按当前排序载入全部列表；加载时从数据库同步并高对比绿/红徽章展示既有标记；左右保留键统一为 `保留 [键1]` / `保留 [键2]`。
- **多引擎 Eye-AF 与 ONNX GPU 加速（`US-11`–`US-17`）**
  - ONNX Runtime 自动按 `CUDA → DirectML → CoreML → CPU` 路由加速，支持中文/超长路径安全加载与镜像回退一键下载。
  - 抽象统一 `AIBackend` 接口，补齐 Windows 跨平台 YuNet 人脸/人眼、CUB-200 鸟眼、RTMPose AP-10K 动物眼 ONNX 识别与通用主体合焦平面 100% 精定位。
  - 支持对指定文件夹强制重新分析（保留既有保留/待删审阅标记）。
- **Windows 原生体验与文件系统加固（`US-01`–`US-10`）**
  - 新增 `core/win_fs.py` 与 `ui/win_native.py`：支持 `\\?\` / `\\?\UNC\` 超长路径、`WinError 5/32/33` 退避重试、可移动存储（SD 卡/U 盘）识别禁用回收站、系统与 NAS 隐藏目录忽略、只读安装目录自动降级至用户缓存目录。
  - Windows 启用 DWM 暗色标题栏、Fusion 深色调色板、96 DPI 像素级防溢出卡片字体、右键定位资源管理器/访达、复制路径、拖放文件夹打开及清理前自动释放预览句柄。
- **版本控制与文档升级**
  - 统一 `photo_recycle.__version__`、`pyproject.toml`、主窗口标题及 CLI `--version` / `-V`；新增应用图标 `assets/icon.png` / `assets/icon.ico`、实机界面截图与全新 `README.md`。

### 修复
- 修复照片网格点击卡片缝隙时误触发橡皮筋框选的问题（`US-18`）。
- 修复 `StarRatingWidget` QSS 末尾多余 `}` 导致的 Qt 控制台解析警告。

## [0.1.0] - 2026-12-19

### 新增
- PhotoRecycle 初始版本：基于 Python 3.12 + PySide6 的数 TB 级海量照片垃圾挑选与安全清理工具，支持 18 种相机 RAW、macOS Apple Vision + YOLOv8n 焦点识别、懒加载文件夹树、同卷隔离区 `_PhotoRecycle_Trash` 及跨机便携索引 `_PhotoRecycle_Data/index.json.gz`。
