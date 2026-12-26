# PhotoRecycle 产品路线图与 AI 演进规划

本文档记录 **PhotoRecycle** 已完成的核心能力，以及后续面向跨平台（Windows / Linux / macOS）和自定义语义废片识别的 **Phase 3 开源本地 AI 引擎** 架构设计，方便在不同开发环境中无缝接续开发。

---

## 一、已完成阶段总览

### Phase 1：海量图库基础设施与安全选片闭环（已完成）
- **全格式与 RAW 内嵌预览加速**：支持常见光栅格式、HEIC/AVIF 及主流相机 RAW，优先提取内嵌预览图进行分析；按 `Space` 检焦时才按需全分辨率解码。
- **SMB 网络盘与大批量性能优化**：本地 SSD 存储 SQLite（WAL）+ 分片 WebP 缩略图缓存；并发限流、`os.scandir` 单次目录缓存、多线程并发安全删除/隔离与实时进度面板。
- **基础画质与连拍去重**：8×8 分块 Top-15% 抗大光圈背景虚化误判锐度、直方图过曝/欠曝/黑屏/纯色检测、Multi-Index Hashing 查重与时间窗口连拍优选。
- **历史工作流复用与保护**：XMP/EXIF 星级读取同步、一键标保留（星级/DNG）、正向选片「清理所有非保留」、同卷隔离区恢复与彻底清空、`RAW+XMP+JPG` 联动清理。

### Phase 2：Apple Vision 原生 AI + 高感抗噪与安全快门修正（已完成）
- **传统 CV 精准度补丁（跨平台通用）**：
  - **高 ISO 抗噪锐度修正**：`ISO ≥ 3200`（阈值可调）先进行轻量去噪再测 Top-K 锐度，防止高感噪点被误判为高锐度。
  - **安全快门手抖风险标记**：结合 EXIF 焦距与快门时间（低于 `1 / max(15, focal_length_mm)`），在锐度临界区加严判定手抖模糊。
- **macOS Apple Vision 神经引擎集成**：
  - `VNCalculateImageAestheticsScoresRequest`：美学构图分（`-1.0 ~ +1.0`）与 `isUtility`（误拍地板/口袋/截图/无意义图判定）。
  - `VNDetectFaceCaptureQualityRequest` + `VNDetectFaceLandmarksRequest` + ROI 锐度：人脸质量分、人脸区域局部锐度（识别背景清晰但人脸脱焦）、旋转不变眼部纵横比 EAR（识别闭眼/眨眼）。
  - `VNGenerateImageFeaturePrintRequest`：768 维 L2 归一化 `float16` 语义特征向量落库，支持轻微平移/变焦连拍的语义归组与人像优先优选。

### v0.3.0：智能识别率全面升级（已完成）
- **US-23（多候选锐度加权排序与眼部 Top-K 穿透）**：YOLO 检测结果引入主体局部锐度加权排序，抑制虚化大前景抢焦；眼部精检支持按 Top-K 候选框逐个穿透回退，提升多主体/遮挡场景眼部锁定成功率。
- **US-24（小主体局部二次检测 Fallback）**：全图 YOLO 未检出目标时，基于焦点提示自动裁剪局部 ROI 并降阈值二次检测，再映射回全图归一化坐标，显着改善远景打鸟与远景小目标召回率。
- **US-25（显著性与对焦平面精修加固）**：优化非 AI 场景显著性主体定位与框内对焦平面锐度精修，强化大虚化背景下的主体中心锁定稳定性。
- **US-26（Inspector/独立检视窗全分辨率二次焦点精修）**：复用 `_FullResTask` 已解码原图（限幅 `2048px`）对非眼部粗焦点（Tier < 3）进行二次 `detect_smart_focus` 精修，仅在语义层级严格提升时更新并写回 SQLite/便携索引；已有眼部焦点直接复用缓存零额外开销。

---

## 二、Phase 3：跨平台开源本地 AI 引擎（待续开发）

当切换到 **Windows（CUDA / DirectML）/ Linux（CUDA / ROCm）** 或需要**用自然语言自定义废片规则**时，按以下模块接续实现。

### 1. 统一 `AIBackend` 抽象层（与现有数据库 Schema 零改造对接）

目前 `photos` 表已经预留并使用了通用字段：
`aesthetic_score`、`is_utility`、`face_count`、`face_quality`、`face_sharpness`、`min_eye_openness`、`feature_vec (BLOB)`。

Phase 3 只需新增统一推理接口，替换/补充 `vision_ai.py` 的后端调度即可：

```text
src/photo_recycle/core/ai/
├── __init__.py
├── base.py              # AIBackend Protocol: analyze(rgb, iso, thresholds) -> VisionMetrics
├── apple_vision.py      # 迁移现有 vision_ai.py 实现（macOS ANE 优先）
├── openclip_backend.py  # MobileCLIP / SigLIP + Aesthetic Head + Zero-shot 废片提示词
├── iqa_funnel.py        # pyiqa (TOPIQ-NR / MUSIQ) 第二级精筛管线
└── onnx_face.py         # YuNet 人脸检测 + MediaPipe FaceMesh / 2D 关键点闭眼检测
```

#### 硬件加速自动路由策略
| 运行环境 | 首选后端 | 备用后端 | 预期单图耗时 |
| :--- | :--- | :--- | :--- |
| macOS Apple Silicon | Apple Vision (ANE) + 可选 MobileCLIP (MPS) | 纯 CV | 15–30 ms |
| Windows NVIDIA / AMD | ONNX Runtime (`CUDAExecutionProvider` / `DmlExecutionProvider`) 或 PyTorch CUDA | CPU INT8 ONNX | 20–60 ms |
| Linux GPU | PyTorch CUDA / ONNX CUDA | OpenVINO / CPU | 20–60 ms |
| 无独立 GPU 机器 | ONNX Runtime CPU (`MobileCLIP-S0` + `YuNet` 量化版) | 仅一级 CV + 第二级抽样 | 80–200 ms |

---

### 2. 核心开源模型选型与职责

#### (A) MobileCLIP / SigLIP 零样本废片分类与语义向量
- **推荐模型**：Apple `MobileCLIP-S1` / `MobileCLIP-S2`（通过 `open_clip_torch` 或导出为 ONNX FP16）或 Google `SigLIP-base-patch16-384`。
- **一举三得的能力**：
  1. **自定义“垃圾照片”自然语言规则（Zero-shot Prompts）**：
     - 废片提示词组（可由用户在设置页自定义增删）：
       - `"accidental photo of floor, shoes, pocket, or blurry wall"`
       - `"dark unrecognizable underexposed mess"`
       - `"screenshot of text, receipt, or menu"`
       - `"back of heads in a crowd, obstructed view"`
     - 正向保留提示词组：
       - `"sharp well-composed photography, clear subject, scenic landscape or portrait"`
     - 计算图像特征向量与正/负文本向量的余弦相似度差值，直接映射为 `is_utility` 与 `aesthetic_score`。
  2. **LAION / Improved Aesthetic Predictor Head**：
     - 在提取出的 CLIP 图像向量上接一个仅几 MB 的线性/MLP 美学回归头，输出 `0–10`（归一化到 `-1.0 ~ +1.0` 写入 `aesthetic_score`），几乎零额外推理开销。
  3. **跨目录全库语义查重与连拍聚类**：
     - 将提取出的 512/768 维 `float16` 向量存入 `photos.feature_vec`；百万级图库可在聚类阶段引入 `faiss-cpu`（`IndexFlatIP` / `IndexIVFFlat`）或 `hnswlib` 做毫秒级全库近邻检索，找出跨文件夹、轻微裁剪/旋转/调色后的重复废片。

#### (B) `pyiqa` SOTA 无参考画质评估（两级漏斗精筛）
- **推荐模型**：`topiq_nr`（TOPIQ-NR）或 `musiq-koniq` / `clipiqa+`。
- **为什么用两级漏斗而不是全库直接跑**：
  - `pyiqa` 模型对真实镜头的轻微脱焦、压缩伪影、暗部涂抹判断极为精准，但单张推理耗时约 `80–300ms`，数 TB 十万级图库全跑耗时过长。
  - **漏斗设计**：
    - **第一级（全库极速初筛）**：现有分块 Top-K + 高感抗噪 + CLIP/Vision（`10–30ms/张`），快速过滤明显正常图与明显黑屏/严重过曝。
    - **第二级（局部复核）**：仅针对 **“模糊临界区（如 `sharpness_score` 在阈值 ±12 区间）”** 或 **“连拍组内部候选最佳 Top-3”** 触发 `pyiqa` 精评，并新增 UI 按钮「AI 精筛当前列表」，兼顾数 TB 吞吐与极致准确率。

#### (C) 跨平台人脸质量与闭眼检测（Windows / Linux 补齐）
- **人脸检测**：OpenCV Zoo `face_detection_yunet_2023mar.onnx`（模型仅 ~230 KB，CPU 即可 <5ms 运行）。
- **眼部关键点与闭眼 EAR**：`mediapipe` FaceLandmarker（468 点精准上下眼睑距离比）或轻量 ONNX 68/106 点模型，复用现有 `_eye_aspect_ratio()` 与 `compute_roi_sharpness()` 计算 `min_eye_openness` 和 `face_sharpness`。

---

### 3. 建议工程依赖分组（`pyproject.toml` 扩展方式）

后续继续开发时，可在 `pyproject.toml` 中增加可选依赖组（保持基础桌面端轻量）：

```toml
[project.optional-dependencies]
ai-clip = [
    "torch>=2.4.0",
    "open-clip-torch>=2.26.0",
    "faiss-cpu>=1.8.0",
]
ai-iqa = [
    "pyiqa>=0.1.12",
]
ai-face = [
    "onnxruntime>=1.19.0",
    "mediapipe>=0.10.14",
]
```

### 4. Phase 3 实施顺序建议
1. 抽象 `core/ai/base.py`，将 `core/vision_ai.py` 无损挂接为 `AppleVisionBackend`。
2. 接入 `MobileCLIP` + 自定义废片提示词配置面板（UI 增加“自定义废片语义关键词”输入框）。
3. 接入 `onnx_face.py`（YuNet + MediaPipe），补全 Windows/Linux 闭眼与人脸失焦检测。
4. 增加「AI 精筛当前列表」二级漏斗入口，按需调用 `pyiqa`（`topiq_nr`）复核临界模糊片与连拍组。
