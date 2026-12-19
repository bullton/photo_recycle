# PhotoRecycle macOS 与 Windows 架构界限规范（Platform Boundary）

> **目的**：明确双端开发时「**哪些 100% 共用一套代码**」「**哪些走统一接口 + 分平台适配**」「**哪些完全分开两套**」，确保 **Mac 机** 与 **Windows 机** 并行开发时互不踩踏、不破坏对方原生体验、最小化 Git 合并冲突。

---

## 一、三层架构界限总表

```text
┌─────────────────────────────────────────────────────────────────┐
│  第一层：双端 100% 共用一套代码（Platform-Agnostic Core）         │
│  数据模型 · 画质/聚类/焦点编排 · SQLite & 便携索引 · UI 业务布局  │
├─────────────────────────────────────────────────────────────────┤
│  第二层：统一接口 + 分平台实现（Thin Platform Adapter Layer）     │
│  AI 后端 · ONNX GPU 路由 · FS/长路径/卷检测 · 窗口风格/原生集成   │
├─────────────────────────────────────────────────────────────────┤
│  第三层：完全独立两套（OS-Exclusive Layer，物理目录隔离）         │
│  PEP 508 依赖 · 运维脚本 · 打包配置与图标 · 平台专属测试          │
└─────────────────────────────────────────────────────────────────┘
```

### 第一层：双端 100% 共用一套代码（严禁散落 `if sys.platform` 判断）

| 模块 / 文件 | 共用职责 | 说明 / 注意事项 |
| :--- | :--- | :--- |
| `src/photo_recycle/models/types.py` | 唯一数据契约 | `DefectFlag`、`ReviewStatus`、`DeleteMode`、`PhotoRecord`、`VisionMetrics`、`VolumeInfo` 等双端完全一致 |
| `src/photo_recycle/core/quality.py` | 画质与锐度评估 | 分块 Top-K 锐度、高 ISO 去噪、安全快门风险、曝光/直方图、dHash/pHash |
| `src/photo_recycle/core/clustering.py` | 查重与连拍优选 | Multi-Index Hashing、时间窗口与语义余弦聚类 |
| `src/photo_recycle/core/scanner.py` | 扫描编排管线 | 增量对比、并发调度、调用统一 AI 接口与便携索引导出 |
| `src/photo_recycle/core/focus_detector.py` | 4 级智能焦点级联 | 统一编排人眼 → YOLO → 宠物/显著性 → 锐度峰值，不直接感知 OS |
| `src/photo_recycle/core/yolo_detector.py` | YOLO 前后处理 | `_letterbox`、`_decode_yolo_output`、类别权重与 NMS（底层 Session 交由 `ort_provider`） |
| `src/photo_recycle/core/decoder.py` | 解码与 EXIF 主逻辑 | EXIF/XMP 星级、内嵌预览提取、方向矫正（仅底层路径打开/RAW 句柄走适配层） |
| `src/photo_recycle/storage/database.py` | SQLite WAL 存储 | **表结构 Schema 必须双端 100% 一致**；仅路径规范化调用 `normalize_display_path` |
| `src/photo_recycle/storage/thumb_cache.py` | 本地 WebP 缩略图缓存 | 分片存储与 LRU 逻辑共用（底层替换/清理调用 `win_fs`） |
| `src/photo_recycle/storage/portable_index.py` | 跨机免重扫便携索引 | **核心铁律**：`index.json.gz` 仅存 POSIX 相对路径与纯分析元数据，确保 **Mac ↔ Windows 无缝互通** |
| `src/photo_recycle/ui/`（业务界面） | 界面布局与交互逻辑 | `main_window`、`filter_bar`、`folder_tree`、`photo_grid`、`photo_model`、`photo_delegate`、`inspector_panel`、`compare_dialog`、`burst_compare`、`delete_dialog`；Qt 的 `Ctrl` 序列会自动映射为 Mac `Cmd` |

> **典型共用修复示例**：`photo_delegate.py` 将 `setPointSize(11/10)` 改为 `setPixelSize(11/10)` 属于**双端共用修复**（macOS 下视觉几乎无变化，Windows 96 DPI 下彻底消除徽章文字溢出裁切）。

---

### 第二层：统一接口 + 分平台实现（同抽象、分文件，互不踩踏）

| 能力域 | 统一抽象 / 入口 | macOS 实现 | Windows 实现 |
| :--- | :--- | :--- | :--- |
| **AI 视觉后端** | `core/ai/base.py`（`AIBackend` Protocol → `VisionMetrics`） | `core/ai/apple_vision.py`（封装现有 `vision_ai.py`，走 Apple Neural Engine） | `core/ai/onnx_face.py`（YuNet 230KB 人脸/人眼焦点 + 关键点；后续可扩展 `openclip_backend.py`） |
| **ONNX 加速路由** | `core/ai/ort_provider.py`（`create_ort_session`） | `CoreMLExecutionProvider → CPU` | `CUDAExecutionProvider → DmlExecutionProvider → CPU` + 中文/长路径 bytes 加载 + DirectML 推理互斥锁 |
| **文件系统 / 卷检测 / 回收站** | `core/win_fs.py` + `core/formats.py` + `core/deleter.py` 适配函数 | POSIX 路径、`mount` 挂载表解析、`send2trash` 直接调用 | `\\?\` / `\\?\UNC\` 长路径、大小写不敏感键、`WinError 5/32/33` 退避重试、`GetDriveTypeW` / `GetVolumeInformationW`（识别 `DRIVE_REMOVABLE` 禁回收站）、`send2trash` 子线程 COM STA 初始化、`rawpy` 非 ASCII/长路径文件对象读取 |
| **原生窗口视觉与桌面集成** | `ui/win_native.py`（或后续重命名为 `ui/platform_native.py`）+ `ui/theme.py` | 保留 **macOS 原生 Qt 风格**（不强切 `Fusion`）、`"PingFang SC"` 字体、`Cmd` / `废纸篓` / `访达`、`open -R` | `if sys.platform != "darwin":` 启用 `PassThrough` HighDPI + **`Fusion` 风格 + 深色调色板**、`DwmSetWindowAttribute` 暗色标题栏、`AppUserModelID`、`"Microsoft YaHei UI"` 字体、`Ctrl` / `回收站` / `资源管理器`、`explorer /select,` |
| **运行期缓存只读降级** | `config.py`（共用 `<app_dir>/data` 优先 + 可写探测） | 不可写回退 `~/Library/Caches/PhotoRecycle/data` | 不可写回退 `%LOCALAPPDATA%\PhotoRecycle\data` |

> **关键防越界**：Windows 上为了解决 `windowsvista` 风格下下拉框/ToolTip 白底问题才切换 `Fusion`；**macOS 必须保持原生风格**，因此 `main.py` 中 `PassThrough` HighDPI 与 `app.setStyle("Fusion")` / `build_dark_palette()` 必须置于 `if sys.platform != "darwin":`（或 `if sys.platform == "win32":`）保护下。

---

### 第三层：完全独立两套（OS-Exclusive Layer，物理目录隔离）

| 类别 | macOS 专属 | Windows 专属 |
| :--- | :--- | :--- |
| **依赖声明**（`pyproject.toml`） | `pyobjc-framework-Vision>=11.0; sys_platform == 'darwin'` | `onnxruntime-directml` / `onnxruntime-gpu`（`sys_platform == 'win32'` optional extras） |
| **运维与启动脚本** | `scripts/*_macos.sh` | `scripts/setup_windows.ps1`、`scripts/run_windows.ps1`、`scripts/build_windows.ps1` |
| **打包分发与图标** | `packaging/macos/`（`.app` / `.dmg` / `.icns`） | `packaging/windows/`（PyInstaller `--onedir` spec / `.ico`） |
| **平台专属测试** | `tests/test_mac_*.py`（Apple Vision 冒烟等） | `tests/test_win_*.py`、`tests/test_windows_compat.py`（尽量用 `platform_override` 保证双端都能跑通） |

---

## 二、Mac / Windows 双机并发开发防冲突护栏

### 1. 高冲突共享文件警戒表

以下文件双端都会触碰，**同一时间尽量只让一台机器修改**：

- `src/photo_recycle/ui/main_window.py`
- `src/photo_recycle/storage/database.py`
- `src/photo_recycle/core/scanner.py`
- `pyproject.toml` / `uv.lock`
- `.scrum/sprint-board.md`

### 2. 推荐双机分工模式

- **Windows 机**：按 `.scrum/` Sprint 推进 Windows 适配层（`win_fs.py`、`win_native.py`、`ort_provider.py`、`onnx_face.py`、`scripts/*_windows.ps1`、`packaging/windows/`）。
- **Mac 机**：聚焦通用业务功能演进、Apple Vision / macOS 原生优化（`vision_ai.py`、`apple_vision.py`、`scripts/*_macos.sh`、`packaging/macos/`）。
- **同步节奏**：每次开新 Story 前先 `git pull --rebase`；每完成并验收 1 个 Story 立即独立 `git commit` + `git push`。

---

## 三、QA 审查必查的跨平台红线

1. **Windows 改动不得影响 macOS**：
   - 未将 `if sys.platform == "win32":` 外的 Win32 API（`ctypes.windll`、`dwmapi`、`ole32`）暴露在模块顶层；
   - 未强制 macOS 切换为 `Fusion` 风格，未破坏 Apple Vision 默认调用路径（`vision_ai.py` 向后兼容）；
   - 未修改 `index.json.gz` 便携索引的 POSIX 相对路径语义。
2. **Mac 改动不得破坏 Windows**：
   - 未在共享模块中硬编码 `/` 路径拼接（统一使用 `pathlib.Path` 或 `os.path.join`）或默认路径区分大小写；
   - 未引入未加 `sys_platform == 'darwin'` marker 的 macOS 依赖到 `pyproject.toml`；
   - 未直接假设 `/sbin/mount` 或 `Path("/Volumes/...")` 在 Windows 上可用（测试须传 `platform_override="darwin"`）。
