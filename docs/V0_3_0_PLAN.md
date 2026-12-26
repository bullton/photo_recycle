# PhotoRecycle v0.3.0 开发规划：物体识别率与精准合焦全面升级

> **当前版本**：`v0.2.0`（`US-01`~`US-22` 全部 `Done`） → **目标版本**：`v0.3.0`（`US-23`~`US-26`）  
> **适用范围**：跨平台共享层（Layer 1，macOS 与 Windows 100% 共用，无 `sys.platform` 分支）  
> **约束底线**：零新增 Python 第三方依赖、零 SQLite Schema 变更、零破坏既有单测与 macOS 原生路径；所有新增 ONNX 权重均运行期按需下载，严禁提交进 Git。

---

## 一、v0.3.0 立项背景（现状 6 大识别率瓶颈）

基于对 `v0.2.0` 实际代码（`yolo_detector.py`、`focus_detector.py`、`animal_eye.py`、`scanner.py`、`inspector_panel.py`、`inspect_dialog.py`）的逐行审计，当前识别率受限于以下 6 点：

1. **主检测器上限低**：`yolov8n.onnx`（12MB，COCO mAP 37.3，640×640，`conf_thresh=0.28`）对远景小鸟、树丛遮挡、逆光/暗光小目标漏检明显。
2. **排序未考虑合焦锐度**：`select_primary_detection` 仅看置信度、面积与居中度，前景虚化大物体易抢走中景清晰主体的焦点；且只对 Top-1 尝试眼部模型，第 1 名背身时不会顺延尝试 Top-2/Top-3。
3. **漏检无局部放大二次搜索**：扫描阶段原图先缩至 `1024px`，YOLO 再缩至 `640px`，远景小鸟仅剩十几像素，缺少漏检时的局部高分裁剪二次检测。
4. **通用前景显著性较弱**：当前 `detect_salient_subject_box` 采用手写 `sigma=3px` Lab 高斯差 + Sobel，本质是局部高频边缘，杂乱树叶/草地易压过光滑主体（花卉、静物、羽色干净的鸟）。
5. **原图解码红利未复用**：右侧 `InspectorPanel` 与独立检视窗 `PhotoInspectDialog` 共用的 `_FullResTask` 已免费解码全分辨率原图，却直接复用 `1024px` 扫描缓存的粗焦点（如 `"鸟"` / `"主体"` / `"锐度焦点"`），未趁机对小目标做全分辨率二次眼部/合焦精修。
6. **模型设置行布局即将溢出**：`FilterBar` 抽屉的 `cfg_row` 已排入 9 个控件，继续横向追加模型控件会在 1366/1440px 笔记本屏幕上发生挤压裁切，需独立为「AI 模型管理行」。

---

## 二、已核验的 v0.3.0 新增 ONNX 模型清单（全部 HTTP 200 实测）

| 模型用途 | 本地文件名 | 实测大小 | 权重协议 | 已核验下载源（按优先级） | 输入 / 输出规格 |
| :--- | :--- | :---: | :---: | :--- | :--- |
| **通用前景分割**（`US-24`） | `u2netp.onnx` | **4.36 MB** | `Apache-2.0` | 1. `https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx`<br>2. `https://huggingface.co/nfa04/u2netp-onnx/resolve/main/u2netp.onnx`<br>3. `https://hf-mirror.com/nfa04/u2netp-onnx/resolve/main/u2netp.onnx`（支持 `PHOTO_RECYCLE_HF_ENDPOINT`） | RGB `320×320`，`/ max(im, 1e-6)`，ImageNet mean/std，NCHW `(1,3,320,320)` → 输出 `ort_outs[0][:,0,:,:]` min-max 归一到 `[0,1]` |
| **高精均衡物体检测**（`US-25`） | `yolo11s.onnx` | **36.17 MB** | Ultralytics / RDLicence | 1. `https://huggingface.co/deepghs/yolos/resolve/main/yolo11s/model.onnx`<br>2. `https://hf-mirror.com/deepghs/yolos/resolve/main/yolo11s/model.onnx`（支持 `PHOTO_RECYCLE_HF_ENDPOINT`） | 标准 Ultralytics COCO 80 类，letterbox `640×640` NCHW → `(1, 84, N)`，100% 兼容现有 `_decode_yolo_output` |
| **旗舰高精物体检测**（`US-25`） | `yolo11m.onnx` | **76.82 MB** | Ultralytics / RDLicence | 1. `https://huggingface.co/deepghs/yolos/resolve/main/yolo11m/model.onnx`<br>2. `https://hf-mirror.com/deepghs/yolos/resolve/main/yolo11m/model.onnx`（支持 `PHOTO_RECYCLE_HF_ENDPOINT`） | 同上，标准 COCO 80 类 `(1, 84, N)` |

---

## 三、v0.3.0 User Story 拆解与串行执行链（`US-23` ~ `US-26`）

```text
US-23 (排序锐度加权 + Top-3 眼部顺延 + 漏检 2× 局部复检)
  │
  ▼
US-24 (U²-Net-P 4.4MB 深度前景分割 + 像素掩码合焦 + 独立模型管理行)
  │
  ▼
US-25 (YOLO 档位切换: YOLOv8n / YOLO11s / YOLO11m + 缺失自动回退)
  │
  ▼
US-26 (全分辨率原图二次焦点精修 [检查器+独立检视窗共用] + v0.3.0 收官)
```

| Story | 标题 | 优先级 | 改动文件数 | Spec | 推荐执行模型 |
| :---: | :--- | :---: | :---: | :---: | :--- |
| **`US-23`** | 主体排序引入合焦锐度加权、Top-K 眼部顺延与漏检局部二次检测 | P0 | 3 文件 | [US-23.md](../.scrum/specs/US-23.md) | 轻量 / 标准模型 |
| **`US-24`** | 接入 `U²-Net-P` 深度显著性前景分割与像素级掩码合焦（整理模型管理行） | P0 | 6 小文件 | [US-24.md](../.scrum/specs/US-24.md) | 标准模型 |
| **`US-25`** | 支持物体检测模型三档切换（`YOLOv8n` / `YOLO11s` / `YOLO11m`）与自动回退 | P1 | 5 文件 | [US-25.md](../.scrum/specs/US-25.md) | 轻量 / 标准模型 |
| **`US-26`** | Inspector/独立检视窗全分辨率原图二次焦点精修与 `v0.3.0` 版本收官 | P1 | 5 文件 | [US-26.md](../.scrum/specs/US-26.md) | 轻量 / 标准模型 |

> **为什么必须严格串行**：`US-23`~`US-26` 共享 `focus_detector.py`、`yolo_detector.py`、`filter_bar.py`、`main_window.py` 与 `tests/test_focus_detector.py`，严格按 `US-23 → US-24 → US-25 → US-26` 串行执行可保证零合并冲突。

---

## 四、明确不纳入 v0.3.0 的延展项（Out of Scope）

以下项目经评估留待后续版本，不塞入 `v0.3.0`：
1. **MegaDetector v5a ONNX**：实测单文件 **535.69 MB**，对桌面端下载和内存开销过大；后续若开源社区发布轻量 MegaDetector v6（<60MB 标准 ONNX）再按需接入。
2. **相机 MakerNote 原生 AF 点解析**：需外置 `exiftool` 二进制，增加 Windows/macOS 打包复杂度；且先对焦后重构图时 AF 点可能偏离真实主体。
3. **M5 Windows PyInstaller 打包（`W5-1`~`W5-2`）**：在 `v0.3.0` 功能实测稳定后再启动。
4. **Mac 端 `REV-18` 记录的两项历史测试差异**：在 Windows 实测已全部通过（`2 passed`），属 macOS 端环境/Apple Vision 语义聚类差异，不阻塞 `v0.3.0` 主线，可在 Mac 端单独复现排查。

---

## 五、交接给其他窗口开发的标准流程

1. PO 在 Gate 1 确认本规划与 `US-23`~`US-26` 四份 Spec 后，将 `US-23` 状态置为 `In Progress` 并提交/推送 `.scrum/` 与 `docs/V0_3_0_PLAN.md`。
2. 在外部开发窗口按序执行 `US-23` → `US-24` → `US-25` → `US-26`：
   - 每个 Story 严格只改其 Spec「计划改动文件清单」中的文件；
   - 所有验证命令均使用 `uv run --no-sync --python 3.12 pytest ...`（严禁污染 `uv.lock`）；
   - 每个 Story 自测通过后本地提交一次 `git commit`（不 `git push`），看板标 `Review`。
3. 另起独立 QA 窗口，按 `.scrum/rules.md` 一次性或逐项审查 `US-23`~`US-26`，生成 `REV-23.md`~`REV-26.md` 并停在 Gate 4 由 PO 验收关闭发布 `v0.3.0`。
