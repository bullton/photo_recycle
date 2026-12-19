# PhotoRecycle

基于 Python 3.12 + PySide6 的数 TB 级海量照片垃圾挑选与安全清理桌面应用，支持 **macOS 与 Windows**，专为本地硬盘与 SMB/NAS 网络共享图库优化。

## 核心特性

- **极速 RAW 与全格式支持**：支持 `.jpg/.jpeg/.png/.webp/.tif/.bmp`、`.heic/.heif/.avif` 以及主流相机 RAW（`.cr2/.cr3/.crw/.nef/.nrw/.arw/.sr2/.srf/.raf/.orf/.rw2/.dng/.rwl/.pef/.3fr/.iiq/.srw/.x3f`）。优先提取 RAW 内嵌高清预览；Windows 下自动兼容中文/Unicode 路径读取 RAW。
- **双预览 + A+B 四级智能焦点识别**：
  - 右侧上方为整图自适应预览（带青色焦点框，点击可任意定位），下方为 **100% 细节框**（支持 **`50%` / `100%` / `200%`** 一键切换及 **`回焦点`**）。
  - 融合 **macOS Apple Vision（人眼瞳孔 / 宠物 / 前景显著性）** 与 **跨平台 YOLOv8n ONNX（鸟、飞机、汽车、船、猫、狗等 COCO 80 类常见物体）** + 框内拉普拉斯锐度精定位，Windows 上无 Apple Vision 时自动无缝使用 YOLO + OpenCV 锐度识别。
- **左侧懒加载文件夹树 + 三态星标 + 多选批量分析**：
  - 选择根目录仅加载目录结构不全盘扫描；点击左侧文件夹默认只看当前层（勾选「包含子目录」才递归）。
  - 文件夹状态图标：**绿星**（全部完成）、**半绿半红星**（仍有未分析子目录）、**无星**（未分析）。
  - 支持 **`Shift` / `Cmd(Mac)·Ctrl(Win)` 多选文件夹** 后点击「批量分析选中」排队增量分析（含子目录自动去重）。
- **多选挑片 & 独立 PK 对比窗口**：
  - 照片网格支持 **`Shift + 单击/方向键`** 线性连续多选、**`Cmd/Ctrl + 单击`** 点选切换、**`Cmd/Ctrl + A`** 全选。
  - 选中 ≥2 张照片时按 **`C`**、右键或点击 **`PK 对比 (N张)`** 弹出独立对比窗口：左侧固定基线（支持双击/右键或按 `S` 设为新基线），右侧动态 PK 并实时显示质量分/锐度差值，支持同步缩放平移、对齐焦点 100%、待删并下一张及「仅保留基线，其余待删」。
- **跨电脑免重扫便携索引 + 程序目录存储**：
  - 运行数据（SQLite 索引、WebP 缩略图缓存、ONNX 模型）默认存放在程序目录下的 **`data/`**（不污染用户 AppData）。
  - 纯分析数据（**无缩略图、无绝对路径**，仅存相对路径及画质/焦点/星标/保留待删标记）自动同步至照片根目录的 **`_PhotoRecycle_Data/index.json.gz`**；换电脑（含 Mac ↔ Windows 或不同盘符）打开即刻恢复全部记录，缩略图按需后台懒生成。
- **SMB 友好与安全两阶段清理**：
  - 自动识别 macOS `smbfs/nfs/afpfs` 以及 Windows UNC（`\\server\share`）和映射网络盘（`DRIVE_REMOTE`），低并发限流不卡死。
  - 支持「清理已标记废片」与正向选片「清理所有非保留」（可选系统回收站 / 同卷隔离区 `_PhotoRecycle_Trash` / 永久删除）；删除 RAW 严格联动同名 `.xmp` 及可选 `RAW+JPG` 配对。

后续跨平台开源 AI 引擎（MobileCLIP / pyiqa / ONNX 人脸闭眼）规划见 [产品路线图](docs/PRODUCT_ROADMAP.md)。

## 安装与运行

### macOS

```bash
uv sync --python 3.12
uv run --python 3.12 python -m photo_recycle.core.yolo_detector   # 首次下载 yolov8n.onnx (~12MB) 到 data/models/
uv run --python 3.12 photo-recycle
```

### Windows (PowerShell)

```powershell
uv sync --python 3.12
uv run --python 3.12 python -m photo_recycle.core.yolo_detector   # 首次下载 yolov8n.onnx (~12MB) 到 data\models\
uv run --python 3.12 photo-recycle
```

*(若在 Windows 离线环境或无需物体识别，跳过模型下载即可正常运行，软件会自动退回 OpenCV 锐度焦点检测。)*

## 常用快捷键

- `← / → / ↑ / ↓`：切换照片（按住 `Shift` 连续多选）
- `Shift + 单击` / `Cmd(Mac)·Ctrl(Win) + 单击`：照片或文件夹多选
- `Cmd/Ctrl + A`：全选当前列表照片
- `X`：标为待删（多选时批量生效）
- `P`：标为保留（多选时批量生效）
- `U`：重置为未审阅
- `Space`：在右侧细节框切换 `100%` / `200%`
- `C`：打开多选 **PK 对比窗口**（单选连拍时打开连拍对比）
- `Cmd + Backspace`（macOS）/ `Ctrl + Backspace`（Windows）：打开二次确认清理窗口

## 测试

```bash
uv run --python 3.12 pytest -v
```
