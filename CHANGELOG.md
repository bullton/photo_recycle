# 更新日志（Changelog）

本项目遵循 [语义化版本 2.0.0（Semantic Versioning）](https://semver.org/lang/zh-CN/) 规范。

## [0.3.2] - 2026-12-27

### 新增
- **Windows 便携包打包与一键构建（`US-31` / `US-32`）**
  - 新增 PyInstaller 6.x `--onedir` 打包规范（`packaging/windows/photo_recycle.spec`）与一键构建脚本（`scripts/build_windows.ps1`），支持默认 CPU 便携包与 `-OrtBackend dml` DirectML GPU 便携包双构建模式；内置应用图标与 6KB 航空 CLIP 向量，零 `.onnx` 权重内置，自动执行产物自检、`--version` 冒烟与 ZIP 归档。
  - 新增 `config.get_resource_dir()` / `resolve_bundled_resource()` 与 `aircraft_focus.get_default_prompt_embeddings_path()`，完整适配 PyInstaller 6.x `_internal`（`sys._MEIPASS`）只读资源路径与可写 `data/` 只读降级。
  - 收尾 `scripts/setup_windows.ps1`，按 `-Gpu cpu|dml|cuda` 真实执行对应的 `uv sync` 与 GPU extra 安装。
- **独立检视窗口一键切换对比 PK 模式**
  - 双击照片弹出的 `PhotoInspectDialog` 顶栏新增「对比 PK (C)」按钮与 `C` 快捷键，一键保存当前布局比例并切换至双图锁定对比窗口，自动锁定当前检视照片并默认加载下一张照片（末图自动回退加载上一张）。

### 修复与优化
- **双图对比「对齐焦点 100%」拖动保持焦点相对对齐**：记录左右两图焦点相对偏移 `_sync_offset`，在拖动平移、滚轮缩放及切换下一张候选图时全程保持两张照片主体相对对齐；同时修复切换图片/原图异步加载完成时滚动条重置导致的偏移抖动。
- **修复 macOS CoreML 飞机部位推理报错（`US-30`）**：新增可选 `excluded_providers`，仅对 `YOLO-World` 飞机部位模型跳过 CoreML EP，避免控制台报错刷屏。

## [0.3.1] - 2026-12-26

### 新增
- **航空轮廓掩码与几何姿态部位焦点引擎（`US-27`）**
  - 新增 `core/aircraft_focus.py`（方案 A），针对 YOLO 检出的飞机（`class_id=4`）执行前景轮廓掩码提取与视角估计（侧面左/右、正视、后视），剔除背景锐利杂物后精准定位机头/座舱/机身文字/尾喷口/垂尾等关键部位。
  - `Inspector` / 独立检视窗的 2048px 原图二次精修识别航空部位标签为 Tier 3，支持由粗粒度「飞机」（Tier 2）自动升级。
- **零样本 `YOLO-World-s` 航空部位 ONNX 引擎与无缝回退（`US-28`）**
  - 新增方案 B 零样本部位检测：内置 6KB 固化 CLIP 文本向量（`aircraft_prompts_clip_vitb32.npz`），按需加载 `yolov8s-worldv2.onnx`（~49MB）精准检出座舱、机头舷窗、机身文字、尾喷口、垂尾等航空部位并结合局部锐度择优合焦；模型未下载或未检出时无缝回退至方案 A。
- **UI 飞机部位模型一键下载入口（`US-29`）**
  - 设置抽屉将 AI 模型管理区拆分为紧凑两行，新增 `下载飞机部位模型 (~49MB)` 按钮与进度/就绪状态反馈；支持下载完成后免重启即时生效及窗口关闭安全取消回收。

## [0.3.0] - 2026-12-26

### 新增
- **主体合焦锐度排序、Top-K 眼部顺延与远景小目标二次复检（`US-23`）**
  - `rank_detections` 引入主体区域 Tenengrad 锐度加权，浅景深下不再被虚化前景抢占主体，精准锁定真正合焦的鸟/人/物。
  - Tier 2 按排序前 Top-3 候选依次顺延探测眼部，避免第一候选背身或遮挡时漏掉清晰侧脸/鸟眼。
  - 全图漏检时自动执行中心 2× 裁切二次 YOLO 复检并映射回全图坐标，显著提升远景打鸟与小目标召回率。
- **接入 `U²-Net-P` 深度显著性前景分割与像素级掩码合焦（`US-24`）**
  - 新增极轻量通用主体分割模型 `u2netp.onnx`（约 4.4MB，按需一键下载、镜像自动回退），对花卉、昆虫、静物、美食等非 COCO 物体自动提取前景软掩码，并在真实主体轮廓像素内精准寻找合焦峰；未下载模型时无缝降级 OpenCV 显著性。
  - 设置抽屉将 AI 模型管理入口整理为独立 `model_row`，兼容 1366/1440px 窗口不挤压截断。
- **物体检测模型三档切换与自动回退（`US-25`）**
  - 支持 `YOLOv8n`（轻量 ~12MB）/ `YOLO11s`（高精 ~36MB）/ `YOLO11m`（旗舰 ~77MB）三档下拉切换与按需下载；若所选档位尚未下载，推理时自动优雅回退至本机已有最高档位模型，不中断扫描。
- **Inspector / 独立检视窗 2048px 原图二次焦点精修（`US-26`）**
  - 查看高像素原图时复用已解码内存图像（最长边限幅 2048px）对粗焦点进行二次精修，仅在焦点精度层级严格升级（如「鸟」→「鸟眼」、「主体」→「人眼」）时更新并静默写回数据库，已有眼部焦点零重复开销；右侧检查器与独立检视窗自动同步受益。

### 修复
- 静音 OpenCV 5.x 下 `cv2.FaceDetectorYN.create` 触发的 `setPreferableTarget` 控制台无害告警。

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
