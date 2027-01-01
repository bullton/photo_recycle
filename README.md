<p align="center">
  <img src="assets/icon.png" alt="PhotoRecycle" width="96">
</p>
<h1 align="center">PhotoRecycle</h1>
<p align="center"><strong>AI 眼部对焦看细节，双图锁定挑连拍，联动安全清废片。</strong></p>
<p align="center"><strong>v0.4.0</strong>　·　<strong>macOS &amp; Windows</strong>　·　Python 3.12 + PySide6　·　本地硬盘 &amp; SMB / NAS 数 TB 图库</p>
<p align="center">
  <a href="http://120.77.77.148/"><strong>官网主页</strong></a>
  　·　<a href="#windows-便携包下载"><strong>Windows 便携包下载</strong></a>
  　·　<a href="#第一次使用"><strong>快速开始</strong></a>
  　·　<a href="#从一组连拍中挑出清晰的一张">连拍双图选片</a>
  　·　<a href="#多引擎-ai-对焦与画质识别">AI 对焦引擎</a>
  　·　<a href="#常见设置与进阶用法">常见问题与快捷键</a>
  　·　<a href="CHANGELOG.md">更新日志</a>
  　·　<a href="docs/PRODUCT_ROADMAP.md">产品路线图</a>
</p>

![PhotoRecycle 主界面：左侧懒加载目录树与三态星标、中间虚拟化评分网格、右侧 100% 鸟眼 AI 焦点细节框与直方图](docs/screenshots/main-window.png)

## v0.4.0 更新

- **划图零 AI 阻塞 + 按需「精修焦点」按钮**　切换照片不再自动触发重型 AI 焦点精修，浏览划图丝滑顺畅；检查器、独立检视窗与双图对比窗（左右两侧）均提供按需「精修焦点」按钮，点击后后台执行 2048px 智能精修并严格按精度层级升级回写。
- **跨窗口全分辨率 LRU 缓存与方向预读**　新增共享 `FullResImageCache`，在主窗口检查器、独立检视窗与双图对比窗之间复用已解码全分辨率 `QImage`，切窗与回看 0ms 直出并自动预读相邻照片。
- **照片网格 60FPS 双池异步滚动**　缩略图加载拆分为可见区高优池与预读低优池，消除大图库快速滚动时的掉帧与磁盘争抢。
- **双图对比窗增量胶片条与候选预读**　底部胶片条改为单次构建 + 原地增量更新 + 异步缩略图图标加载（滚动按需补载），彻底消除数百张照片切图时的卡顿；接入共享缓存并自动预读下一张未看候选，对齐焦点模式下精修升档自动重新居中。
- **macOS 原生 `.app` / `.dmg` 安装包支持**　新增 `packaging/macos/photo_recycle.spec`、`assets/icon.icns` 与一键打包脚本 `scripts/build_macos.sh`，产出免 Python 环境的 `dist/PhotoRecycle-v0.4.0-macos-arm64.dmg`（内含原生 Apple Vision PyObjC 绑定与 `Applications` 拖拽快捷方式，零内置 `.onnx` 模型权重）；冻结 `.app` 形态下运行期数据自动写入 `~/Library/Application Support/PhotoRecycle/data`，避免破坏签名且升级不丢数据。

## v0.3.2 更新

- **Windows 免安装便携包（`--onedir`）**　新增 PyInstaller 6.x 便携打包规范与一键构建脚本 `scripts/build_windows.ps1`（支持默认 CPU 版与 `-OrtBackend dml` DirectML GPU 版），产出免 Python 环境的 `dist\PhotoRecycle-v0.3.2-win64-portable.zip`；完整适配 `_internal` 只读资源解析与只读目录自动降级，零内置 `.onnx` 模型权重。
- **双图对比焦点对齐拖动保持**　在双图 PK 窗口点击「对齐焦点 100%」后，鼠标拖动平移、滚轮缩放以及切换下一张候选图均全程保持两张照片的焦点相对对齐，不再因同步覆盖把另一侧拉偏；取消同步手动微调后重新勾选也可保留自定义偏移。
- **独立检视窗一键切换对比 PK**　双击照片弹出的独立检视窗口顶栏新增「对比 PK (C)」按钮与 <kbd>C</kbd> 快捷键，一键锁定当前检视照片并默认加载下一张进入双图 PK 对比。
- **macOS CoreML 兼容修复**　飞机部位 `YOLO-World` 模型在 macOS 上自动跳过 CoreML EP 回退至稳定后端，消除控制台推理报错。

## v0.3.1 更新

- **航空部位智能合焦引擎**　对 YOLO 检出的飞机自动执行前景轮廓掩码与视角估计（侧面左/右、正视、后视），剔除背景杂物后精准锁定机头、座舱、机身文字、尾喷口、垂尾等关键部位；检查器与独立检视窗在 2048px 原图二次精修时可由粗粒度「飞机」自动升级为具体部位标签。
- **零样本 YOLO-World 航空部位检测**　内置 6KB 固化 CLIP 文本向量，按需下载 `yolov8s-worldv2.onnx`（约 49MB）精准检出座舱、舷窗、机身文字、尾喷口、垂尾等部位并结合局部锐度择优合焦；模型未下载或未检出时无缝回退至轮廓掩码方案。
- **飞机部位模型一键下载**　设置抽屉新增「下载飞机部位模型 (~49MB)」入口及进度 / 就绪状态反馈，支持下载完成后免重启即时生效、窗口关闭时安全取消回收。
- **合焦精度修复**　拒绝整机级 YOLO-World 框参与部位判定，启用 U²-Net-P 与尾部提示并隔离前机身区域，避免部位焦点误落。

## v0.3.0 更新

- **远景小目标召回与合焦锐度排序**　主体排序引入 Tenengrad 合焦锐度加权（浅景深不再被虚化前景抢焦）、Tier 2 前 Top-3 候选顺延眼部检测，全图漏检自动触发中心 2× 局部二次复检，远景小鸟与生态主体识别率大幅跃升。
- **任意通用物体深度前景分割（`U²-Net-P`）**　支持一键下载 4.4MB `u2netp.onnx` 前景分割模型，对花卉、美食、手办、昆虫等非 COCO 物体在主体真实轮廓像素内精准合焦（未下载时无缝降级 OpenCV 显著性），并将模型入口整理为独立管理行。
- **YOLO 物体检测三档切换**　支持 `YOLOv8n`（12MB）/ `YOLO11s`（36MB）/ `YOLO11m`（77MB）按需切换与下载，未下载所选档位时自动优雅回退至本机已有模型。
- **原图 2048px 二次焦点精修**　右侧检查器与独立检视窗在加载全分辨率原图时自动对粗焦点执行二次精修，严格按精度层级升级（如「鸟」→「鸟眼」）并静默回写数据库。

## v0.2.0 更新

- **双击照片弹出独立检视窗口**　双击网格中的任意照片即可弹出独立非模态大窗，将 **100% 焦点放大框、全图导览窗、质量与直方图、EXIF 与文件信息** 分区宽敞展示。内置 **4 种布局**（默认「焦点优先 100% 最大化」、导览与 100% 等大并排、上下全景、纯净核焦），全部相邻窗格均可拖拽分割线自由调整大小并按布局记忆比例，切换布局零重解码、不丢失缩放倍率与焦点位置。
- **跨主流软件兼容的星级编辑（0–5 星）**　右侧检查器、独立检视窗与双图对比窗（左右两侧）均支持**鼠标直接点选星星**（再点当前星清零），主窗口与独立检视窗同时支持 <kbd>0</kbd>–<kbd>5</kbd> 快捷键与右键批量打星。RAW 与非 JPEG 文件严格写入标准 **Adobe XMP 旁车（`<stem>.xmp`）** 绝不改动原片并保留既有调色参数；JPEG 采用**无损二进制 APP1 XMP 段写入**（零重压缩、同时含 `xmp:Rating` 与 `MicrosoftPhoto:Rating`），可被 **Lightroom Classic、Adobe Bridge / ACR、Capture One、DxO PhotoLab、Photo Mechanic、Windows 资源管理器、Apple 照片** 直接识别。
- **双图锁定「打擂台」挑连拍**　不选或单选照片直接按 <kbd>C</kbd> 按当前排序载入全部列表；支持左右任意一侧原地锁定（<kbd>L</kbd>），「下一张」单调前进不回退、到末尾不循环，切锁时自动将未保留的旧锁定图标为待删，加载严格保持既有绿/红标记徽章，左右保留键统一为 <kbd>1</kbd> / <kbd>2</kbd>。
- **版本控制与 CLI 支持**　统一语义化版本号管理（`v0.2.0`），支持 `uv run --python 3.12 photo-recycle --version` 查看版本，详见 [CHANGELOG.md](CHANGELOG.md)。

## 核心特性

- **双图锁定与独立检视协同挑片**　单张双击弹出超大 100% 独立检视窗（4 种自由缩放布局），连拍按 <kbd>C</kbd> 进入双图任意侧锁定 PK 对比，全程与主界面实时双向同步标记与星级。
- **人眼 / 鸟眼 / 动物眼 / 飞机部位 AI 自动 100% 居中**　右侧双预览区与独立检视窗均带青色焦点框并自动居中 100% 焦点特写（支持 `50%` / `100%` / `200%` 与「回焦点」）。融合 macOS Apple Vision 与跨平台 ONNX（YuNet 人脸人眼、CUB-200 鸟眼、RTMPose AP-10K 动物眼、YOLOv8n 80 类主体、YOLO-World 航空部位）+ 拉普拉斯锐度精定位。
- **跨平台原生体验与 GPU 加速**　Windows 上启用 DWM 原生暗色标题栏、Fusion 深色调色板、96 DPI 像素级防溢出徽章、长路径（`\\?\`）与文件锁退避重试、右键在资源管理器/访达中显示及拖放文件夹打开；ONNX Runtime 自动按 `CUDA → DirectML → CoreML → CPU` 路由加速。
- **极速 RAW 解码、标准星级写入与跨电脑便携索引**　原生支持 18 种相机 RAW 及 HEIC / AVIF / JPG；星级实时落盘至标准 XMP 旁车或无损 JPEG XMP；纯分析元数据自动同步至照片根目录 `_PhotoRecycle_Data/index.json.gz`，Mac ↔ Windows 换机秒级恢复记录。
- **SMB / NAS 友好与安全两阶段清理**　自动识别网络共享卷与可移动存储（SD 卡/U 盘禁用系统回收站避免误删），提供同卷隔离区 `_PhotoRecycle_Trash`（瞬间原子移动、随时一键恢复或彻底清空）；删除 RAW 严格联动同名 `.xmp` 与可选 `RAW + JPG` 配对。

## 第一次使用

1. **选择运行方式**　Windows 用户可直接下载 **[免安装便携包](#windows-便携包下载)**（解压即用，无需配置 Python 环境）；macOS 用户或选择源码运行的用户，请确保本机已安装 [`uv`](https://docs.astral.sh/uv/)（会自动拉取 Python 3.12 环境）。
2. **启动 PhotoRecycle**　按下方对应平台命令同步依赖并启动；Windows 源码运行也可直接使用自带 PowerShell 脚本。
3. **打开照片目录开始挑片**　将文件夹直接拖进主窗口，或点击左上角「选择目录…」。左侧目录树默认**懒加载**（不触发全盘扫描），点击目录查看当前层，按需勾选「包含子目录」或按住 <kbd>Shift</kbd> / <kbd>⌘</kbd>(<kbd>Ctrl</kbd>) 多选多个目录点击「批量分析选中」。

### Windows 便携包下载

不想配置 Python 环境？直接下载预构建的免安装便携包，解压即用。官方主页：<http://120.77.77.148/>

| 版本 | 文件名 | 大小 | 官网下载 | 网盘备份 |
| :--- | :--- | :---: | :--- | :--- |
| v0.4.0（CPU 通用版） | `PhotoRecycle-v0.4.0-win64-portable.zip` | 约 139 MB | [进入官网 Download 区](http://120.77.77.148/#download) | [夸克网盘](https://pan.quark.cn/s/8471374b7299?pwd=nVxJ)（提取码：`nVxJ`，需登录） |

> [!IMPORTANT]
> **为什么不直接放 HTTP 直链？** GitHub 页面是 HTTPS，直接点击 `http://` 的安装包会被浏览器按「混合内容（mixed content）」拦截而无法下载。请点击「进入官网 Download 区」，在官网页面内点击站内「下载」按钮即可正常下载。
> 官方直链（可复制到浏览器新标签页地址栏打开）：`http://120.77.77.148/downloads/PhotoRecycle-v0.4.0-win64-portable.zip`
> 网盘备份（需登录）：[夸克网盘](https://pan.quark.cn/s/8471374b7299?pwd=nVxJ)，提取码 `nVxJ`。

**使用步骤**：

1. 点击「进入官网 Download 区」进入官网下载区，点击站内「下载」获取 `PhotoRecycle-v0.4.0-win64-portable.zip`（或登录夸克网盘从备份下载），解压到任意目录（例如 `D:\PhotoRecycle\`），解压后可见 `PhotoRecycle\PhotoRecycle.exe`。
2. 双击 `PhotoRecycle\PhotoRecycle.exe` 启动。若首次运行被 Windows SmartScreen 拦截，点击「更多信息 → 仍要运行」即可。
3. 便携包无需安装 Python 或 `uv`；所有 `.onnx` 模型均不随包内置，可在界面右上角「设置与阈值」按需一键下载。

> [!NOTE]
> 便携包为 **CPU 通用版**，适用于 64 位 Windows；如需 DirectML / CUDA GPU 加速，可按下方「Windows（PowerShell 5.1）」从源码运行，或使用 `scripts/build_windows.ps1 -OrtBackend dml` 自行构建 DirectML 便携包。运行时缓存默认保存在程序同级的 `data\` 目录，放在只读目录时会自动降级到 `%LOCALAPPDATA%\PhotoRecycle\data`。

### macOS

```bash
# 从源码运行（自动拉取 Python 3.12 环境）
uv sync --python 3.12
uv run --python 3.12 photo-recycle

# 或一键打包独立的 .app 与拖拽安装 .dmg 镜像
bash scripts/build_macos.sh
```

### Windows（PowerShell 5.1）

> 想免配置直接使用？请优先下载上方的 [Windows 便携包](#windows-便携包下载)；本节适用于从源码运行或需要 GPU 加速的场景。

```powershell
# 一键初始化环境并跑通基线自检
powershell -ExecutionPolicy Bypass -File scripts/setup_windows.ps1

# 启动应用
powershell -ExecutionPolicy Bypass -File scripts/run_windows.ps1
```

也可以直接通过 `uv` 启动：

```powershell
uv sync --python 3.12
uv run --python 3.12 photo-recycle
```

<details>
<summary><strong>可选：开启 Windows GPU 加速（DirectML / CUDA）与按需下载 AI 模型</strong></summary>

应用内置**离线零阻塞降级**：不下载任何模型也可立即运行（自动使用 OpenCV 锐度峰值定位焦点；macOS 上原生启用 Apple Vision）。如需在 Windows / macOS 上进一步启用物体、人眼、鸟眼或动物眼 AI 对焦，可在界面右上角「设置与阈值」内一键下载模型，或通过命令行提前下载至 `data/models/`（内置 HuggingFace / GitHub 镜像自动回退）：

```bash
# 下载 YOLOv8n 通用主体检测模型 (~12 MB)
uv run --python 3.12 python -m photo_recycle.core.yolo_detector
```

如需在 Windows 上使用 NVIDIA / AMD / Intel GPU 加速 ONNX 推理（注意 `onnxruntime`、`onnxruntime-directml`、`onnxruntime-gpu` 三者互斥，按硬件二选一）：

```powershell
# AMD / Intel / 任意 DX12 显卡（DirectML）
uv sync --python 3.12 --extra win-dml

# NVIDIA 显卡（CUDA）
uv sync --python 3.12 --extra win-cuda
```

可通过环境变量 `PHOTO_RECYCLE_ORT_PROVIDER=cpu`（或 `dml` / `cuda`）手动指定推理后端；在国内或代理环境下可通过 `PHOTO_RECYCLE_HF_ENDPOINT` 自定义 HuggingFace 下载镜像端点（如 `https://hf-mirror.com`）。

</details>

<details>
<summary><strong>Windows 便携包构建与运行说明（PyInstaller <code>--onedir</code>）</strong></summary>

使用仓库内置的一键构建脚本生成免 Python 环境的 Windows 便携目录与 ZIP 压缩包：

```powershell
# 默认 CPU 便携包
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1

# DirectML GPU 便携包（AMD / Intel / NVIDIA DX12 显卡，隔离 venv 构建）
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1 -OrtBackend dml
```

- **输出产物**：
  - 可执行目录：`dist\PhotoRecycle\PhotoRecycle.exe`（`--onedir` 模式，无黑框控制台，启动快、低误报）
  - CPU 便携包：`dist\PhotoRecycle-v0.4.0-win64-portable.zip`
  - DirectML 便携包：`dist\PhotoRecycle-v0.4.0-win64-dml-portable.zip`
- **便携数据目录与只读降级**：
  - 运行期缓存（SQLite 数据库、缩略图缓存、已下载模型）默认保存在 `PhotoRecycle.exe` 同级的 `data\` 目录。
  - 若将便携包放在只读目录（例如 `C:\Program Files\PhotoRecycle\` 且无管理员权限），程序会自动优雅降级到 `%LOCALAPPDATA%\PhotoRecycle\data`。
  - 可通过环境变量 `PHOTO_RECYCLE_CACHE_DIR` 与 `PHOTO_RECYCLE_MODEL_DIR` 显式覆盖缓存与模型目录。
- **零内置模型权重**：便携包仅内置 6KB 航空 CLIP 提示词向量与图标资源，**所有 `.onnx` 模型均不打入便携 ZIP**，需要时在界面「设置与阈值」中按需一键下载。
- **SMB / NAS 与可移动介质安全策略**：同时支持 UNC 路径（`\\NAS\Photos`）与映射网络盘（`Z:\`），扫描时自动限流；检测到 SMB 网络卷或可移动介质（SD 卡 / U 盘）时自动禁用系统回收站，推荐使用默认同卷隔离区 `_PhotoRecycle_Trash` 以防误删。

</details>

<details>
<summary><strong>macOS 安装包（<code>.app</code> / <code>.dmg</code>）构建与运行说明</strong></summary>

使用仓库内置的一键构建脚本生成免 Python 环境的 macOS `.app` 应用包与拖拽安装 `.dmg` 镜像：

```bash
# 构建 PhotoRecycle.app 并打包压缩 DMG（默认 ad-hoc 签名）
bash scripts/build_macos.sh

# 若已配置 Apple Developer ID 证书，可指定签名身份
bash scripts/build_macos.sh --sign-identity "Developer ID Application: Your Name (TEAMID)"
```

- **输出产物**：
  - 应用包：`dist/PhotoRecycle.app`（已包含原生 Apple Vision PyObjC 绑定与 `rawpy` / `pillow-heif` / `onnxruntime` / `cv2` 动态库）
  - 压缩镜像：`dist/PhotoRecycle-v0.4.0-macos-arm64.dmg`（内置 `Applications` 快捷方式，双击镜像拖拽至「应用程序」即可）
- **运行期数据目录**：
  - 以 `.app` 包运行时，SQLite 数据库、缩略图缓存与按需下载的 ONNX 模型自动保存在 `~/Library/Application Support/PhotoRecycle/data`（不会写入只读或已签名的 `.app` 内部，升级替换应用不会丢失历史数据与模型）；同样支持 `PHOTO_RECYCLE_CACHE_DIR` / `PHOTO_RECYCLE_MODEL_DIR` 环境变量覆盖。
- **零内置模型权重**：与 Windows 便携包一致，镜像内零 `.onnx` 模型权重，首次需要 AI 模型时可在右上角「设置与阈值」按需一键下载。
- **首次打开提示**：默认使用 ad-hoc 签名，跨机分发首次双击若触发 macOS Gatekeeper 提示，可右键应用选择「打开」，或在终端执行 `xattr -dr com.apple.quarantine /Applications/PhotoRecycle.app`。

</details>

## 从一组连拍中挑出清晰的一张

![双图锁定连拍对比：左侧金色锁定已保留锐利原片，右侧蓝色对比失焦图并实时显示质量与锐度差值](docs/screenshots/dual-compare.png)

在主界面中**不选照片**（从第 1 张开始）或**单选任意 1 张**（从该张开始），点击「连拍对比 (C)」或按 <kbd>C</kbd>，即可按当前排序标准载入双图锁定对比窗口；若需仅比对特定几张，先用 <kbd>Shift</kbd> / <kbd>⌘</kbd>(<kbd>Ctrl</kbd>) 多选 `≥ 2` 张再按 <kbd>C</kbd>。

| 界面区域 | 操作 | 提示 |
| :--- | :--- | :--- |
| **顶部工具栏** | 点「对齐焦点 100%」或按 <kbd>Space</kbd> 切换适应 / 100% | 默认勾选「同步缩放/平移」，对齐焦点后拖动、滚轮缩放与切下一张均保持焦点相对对齐 |
| **左侧 / 右侧锁定** | 点未锁定侧「锁定此图」或按 <kbd>L</kbd> 原地切换锁定 | 遇更清晰的图直接原地切锁不跳位；若旧锁图未标「保留」，自动标为「待删」 |
| **切换候选与回看** | 按 <kbd>→</kbd> 进下一张，或按 <kbd>X</kbd>「待删并下一张」 | 进度单调前进、到最后一张停止不循环；已浏览图仅通过 <kbd>←</kbd> 回退或鼠标点选底部胶片条查看 |
| **保留与批量清理** | 按 <kbd>1</kbd> 保留左图、<kbd>2</kbd> 保留右图；或点右上角「仅保留锁定图，其余待删」 | 顶部状态徽章与底部胶片条实时以绿/红着色，同步回写主窗口网格与数据库 |

> [!IMPORTANT]
> **标记不会立刻删文件，真正清理均需二次确认。**
> 点击主界面右上角「清理待删」或「更多清理 → 清理所有非保留」会先生成完整联动清单（含同名 `.xmp` 及可选配对 `RAW + JPG`）。对于 **SMB / NAS 网络卷** 或 **SD 卡 / U 盘**，系统回收站不可用，推荐使用默认的 **同卷隔离区（`_PhotoRecycle_Trash`）**——同卷原子移动瞬间完成，随时可在隔离区管理中一键恢复或彻底清空。

## 多引擎 AI 对焦与画质识别

PhotoRecycle 采用 4 级级联焦点识别与多维度画质评分（分块 Top-K 锐度、高 ISO 自适应去噪、安全快门风险、曝光直方图与 dHash/pHash 连拍聚类），在 macOS 与 Windows 上均能准确把 100% 细节框对准拍摄主体：

| 优先级 | 识别能力 | macOS 后端 | Windows 后端 | 说明 |
| :---: | :--- | :--- | :--- | :--- |
| **1** | **人像 / 人眼 / 闭眼** | Apple Vision（Neural Engine） | YuNet ONNX（~230 KB，支持一键下载） | 优先对准瞳孔；检测多人闭眼与面部失焦 |
| **2** | **鸟眼 / 常见动物眼** | CUB-200 鸟眼 / RTMPose AP-10K ONNX | CUB-200 鸟眼 / RTMPose AP-10K ONNX | 结合主体检测框精定位鸟类与猫狗等动物眼部 |
| **3** | **通用主体检测与航空部位** | YOLO 三档 ONNX（`YOLOv8n` / `YOLO11s` / `YOLO11m`） | YOLO 三档 ONNX（`YOLOv8n` / `YOLO11s` / `YOLO11m`） | COCO 80 类主体 + Tenengrad 合焦锐度加权排序；飞机支持方案 A（轮廓掩码与姿态几何）+ 方案 B（`YOLO-World-s` ~49 MB 按需下载 + 内置 6 KB CLIP 文本向量）锁定机头、座舱、舷窗、机身文字、尾喷口、垂尾等部位 |
| **3.5** | **通用物体深度前景分割** | `U²-Net-P` ONNX（~4.4 MB，支持一键下载） | `U²-Net-P` ONNX（~4.4 MB，支持一键下载） | 针对花卉、美食、手办、昆虫等非 COCO 物体在前景轮廓像素内精准合焦（未下载时降级 OpenCV 显著性） |
| **4** | **兜底合焦定位** | OpenCV 分块拉普拉斯锐度峰值 | OpenCV 分块拉普拉斯锐度峰值 | 离线或无模型时零依赖兜底，永不阻塞启动 |

> **说明**：所有 `.onnx` 模型权重均按需下载至本地模型目录（`data/models/` 或 `PHOTO_RECYCLE_MODEL_DIR`），**不内置于 Windows 便携 ZIP 或 macOS DMG 安装包中**；2048px 原图二次精修会在检查器与独立检视窗中自动升级粗粒度标签（如「鸟」→「鸟眼」、「飞机」→「座舱」）。

## 常见设置与进阶用法

<details>
<summary><strong>换一台电脑（例如 Mac 挑一半换到 Windows 继续）需要重新扫描吗？</strong></summary>

不需要。PhotoRecycle 的运行期缓存（SQLite `photo_recycle.db`、分片 WebP 缩略图、ONNX 模型）在源码模式及 Windows 便携版下默认存放在程序目录 `data/`（只读目录自动降级至用户缓存目录）；在 macOS `.app` 安装包形态下默认存放在 `~/Library/Application Support/PhotoRecycle/data`（升级替换应用不丢失数据），均支持环境变量 `PHOTO_RECYCLE_CACHE_DIR` / `PHOTO_RECYCLE_MODEL_DIR` 覆盖。

与此同时，纯分析元数据与审阅标记会自动以 POSIX 相对路径写入照片根目录下的 `_PhotoRecycle_Data/index.json.gz`（体积很小，不写入缩略图或本机绝对路径）。换电脑或更换盘符打开同一图库时，应用自动导入全部历史分析与保留/待删状态，缩略图按需在后台懒生成。

</details>

<details>
<summary><strong>如何强制重新分析已经扫描过的文件夹（例如刚下载完 AI 模型后）？</strong></summary>

在左侧文件夹树中右键目标文件夹（或先多选多个文件夹），选择「强制重新分析」即可忽略文件未变更缓存，使用最新阈值与 AI 引擎重新计算画质与焦点，同时**完整保留您已标记的「保留 / 待删」审阅状态**。

</details>

<details>
<summary><strong>支持哪些相机 RAW、图片与旁车格式？</strong></summary>

- **相机 RAW（18 种）**：`.cr2`、`.cr3`、`.crw`、`.nef`、`.nrw`、`.arw`、`.sr2`、`.srf`、`.raf`、`.orf`、`.rw2`、`.dng`、`.rwl`、`.pef`、`.3fr`、`.iiq`、`.srw`、`.x3f`（优先极速提取内嵌高清预览，100% 细节框与对比窗口按需解码全分辨率；Windows 下兼容中文与超长路径读取 RAW）。
- **常见位图与现代格式**：`.jpg`、`.jpeg`、`.png`、`.webp`、`.tif`、`.tiff`、`.bmp`、`.heic`、`.heif`、`.avif`。
- **旁车与星级**：自动读取 EXIF / XMP 原片星级；清理与隔离严格联动同名 `.xmp`，并可勾选联动同名 `RAW + JPG`。

</details>

<details>
<summary><strong>完整快捷键速查表</strong></summary>

#### 主窗口

| 快捷键 | 功能 |
| :--- | :--- |
| <kbd>←</kbd> <kbd>→</kbd> <kbd>↑</kbd> <kbd>↓</kbd> | 切换照片（按住 <kbd>Shift</kbd> 连续多选） |
| 双击照片卡片 | 弹出**独立多布局检视窗口**（支持 4 种布局与各窗格自由拖拽调大小） |
| <kbd>Shift</kbd> + 单击 / <kbd>⌘</kbd>(<kbd>Ctrl</kbd>) + 单击 | 照片网格或文件夹树多选 |
| <kbd>⌘</kbd>(<kbd>Ctrl</kbd>) + <kbd>A</kbd> | 全选当前列表照片 |
| <kbd>0</kbd>–<kbd>5</kbd> / 界面点选星星 | 设置 1–5 星或清除星级（支持批量；自动写入标准 XMP / 无损 JPEG XMP） |
| <kbd>P</kbd> / <kbd>X</kbd> / <kbd>U</kbd> | 标为保留 / 标为待删 / 重置为未审阅（支持批量） |
| <kbd>Space</kbd> | 右侧细节框切换 `100%` / `200%` |
| <kbd>C</kbd> | 打开双图锁定对比（0 选 / 单选载入当前排序列表；多选 `≥ 2` 张仅对比选中集） |
| <kbd>⌘</kbd> + <kbd>Backspace</kbd> / <kbd>Ctrl</kbd> + <kbd>Backspace</kbd> | 打开二次确认清理窗口 |

#### 独立检视窗口（双击照片弹出）

| 快捷键 | 功能 |
| :--- | :--- |
| <kbd>←</kbd> / <kbd>→</kbd> | 切换上一张 / 下一张照片（同步主窗口选中项） |
| <kbd>0</kbd>–<kbd>5</kbd> / 顶栏点选星星 | 设置或清除当前照片星级 |
| <kbd>P</kbd> / <kbd>X</kbd> / <kbd>U</kbd> | 标为保留 / 标为待删 / 重置为未审阅 |
| <kbd>C</kbd> / 顶栏「对比 PK (C)」 | 切换到双图对比 PK 模式（锁定当前照片并默认加载下一张） |
| <kbd>Space</kbd> | 切换 `100%` / `200%` 焦点细节倍率 |
| <kbd>Esc</kbd> | 关闭独立检视窗口（记住当前布局与自定义窗格比例） |

#### 双图锁定对比窗口

| 快捷键 | 功能 |
| :--- | :--- |
| <kbd>→</kbd> / <kbd>←</kbd> | 未锁定侧前进到下一张未看照片（不循环） / 向前回退查看已浏览图 |
| <kbd>L</kbd> | 原地切换锁定侧（旧锁图未标保留时自动标待删） |
| <kbd>1</kbd> / <kbd>2</kbd> | 标记左图保留 / 标记右图保留 |
| <kbd>P</kbd> | 标记当前未锁定侧为保留 |
| <kbd>X</kbd> | 将未锁定侧标为待删并前进到下一张 |
| <kbd>Space</kbd> | 切换适应窗口 / `100%` 同步缩放 |

</details>

## 开发、测试与文档

```bash
# 运行完整自动化测试套件
uv run --python 3.12 pytest -v
```

[官网主页](http://120.77.77.148/)　·　[更新日志](CHANGELOG.md)　·　[产品路线图](docs/PRODUCT_ROADMAP.md)　·　[Windows 适配规划](docs/WINDOWS_ADAPTATION_PLAN.md)　·　[macOS / Windows 架构界限](.scrum/platform-boundary.md)
