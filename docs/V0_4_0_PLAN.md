# PhotoRecycle v0.4.0 划图与浏览性能大跃升规划

> **版本目标**：`v0.4.0`（跨平台 Layer 1 共享优化，macOS & Windows 同步生效）  
> **核心指标**：消除划图时的实时 AI 等待、实现相邻切图近 0ms 缓存直出、照片网格大目录 60FPS 顺滑滚动、双图对比大列表按键毫秒级响应。  
> **约束红线**：零新增第三方 Python 依赖、不改动 SQLite 数据库 Schema（无 Gate 2 高风险变更）、不破坏 macOS/Windows 便携索引 `index.json.gz` 互通与既有功能。

---

## 一、v0.3.2 性能瓶颈审计

| 场景 | 现状根因 | 体感症状 |
| :--- | :--- | :--- |
| **切图 / 划图（检查器 & 独立检视窗）** | `inspector_panel.py:_FullResTask` 对所有非 Tier 3（非眼部/飞机部位）照片，在发图给 UI 前同步运行 2048px `detect_smart_focus()`，且未升档时反复重算 | 划到风景/动物/飞机未命中眼部图时需等待 AI 推理完才显示原图 |
| **连续翻图 / 来回对比** | 检查器与独立检视窗无全分辨率内存缓存、无相邻图预读，且有 `120ms`/`60ms` 人为防抖；按 `P`/`X`/`U`/打星还调用 `show_photo()` 重解同一张图 | 按 `→`/`←` 每次都要现场解码，标保留/待删画面闪烁重加载 |
| **RAW 原图解码** | `decoder.py:decode_full_resolution` 对 RAW 每次都先调 `extract_exif_metadata()` 读 EXIF + 384KB XMP，再提取自带 EXIF 方向的内嵌 JPEG | 每次查看 RAW 多一次完整文件打开与头尾读盘（SMB 上尤为明显） |
| **滚动照片网格** | ① `photo_model.py` 主线程渲染期同步调用 `Path.is_file()`；② `photo_delegate.py` `paint()` 每帧主线程 `SmoothTransformation` 缩放；③ 无视口前后预取且 FIFO 队列被过期图塞爆；④ 本地 WebP 读取与原图懒建缩略图混在同一 4 线程池 | 大图库快速滚动掉帧、白屏「加载中…」等待久 |
| **双图对比窗划图** | `compare_dialog.py:_refresh_filmstrip()` 每次按键都 `filmstrip.clear()` 并主线程同步遍历整个列表重建 `QIcon`；且无下一张候选预读 | 几百张图库下按 `→`/`X`/`L` 明显卡顿 |

---

## 二、v0.4.0 四步架构升级（严格串行）

```text
US-33 (P0) 默认零实时 AI + 手动「精修焦点」按钮 + 标状态零重解 + RAW 解码减负
   │
   ▼
US-34 (P0) 跨窗口共享全分辨率有界 LRU 缓存 (FullResImageCache) + 方向感知预读
   │
   ▼
US-35 (P0) 照片网格 60FPS 滚动重构（主线程零 IO + 后台预缩放 + 快慢双池 + LIFO 视口预取）
   │
   ▼
US-36 (P1) 双图对比窗增量胶片条 + 共享缓存/预读 + 左右「精修焦点」按钮 + v0.4.0 发布收官
```

### 关键产品交互约定（PO 已拍板）
1. **默认划图零 AI 阻塞**：主窗口检查器、独立检视窗、双图对比窗切图时**默认 100% 直接使用扫描阶段已算好的 `focus_x / focus_y / focus_label`**，绝不在划图时自动运行实时 AI 焦点精修。
2. **按需手动「精修焦点」按钮（三端统一）**：
   - 主窗口检查器（`InspectorPanel`）：`回焦点` 旁新增 `精修焦点` 按钮；
   - 独立检视窗（`PhotoInspectDialog`）：`回焦点` 旁新增 `精修焦点` 按钮；
   - 双图对比窗（`PhotoCompareDialog`）：左/右卡片底栏左侧各新增 `精修焦点` 按钮；
   - 点击后后台运行 2048px `detect_smart_focus()`，遵循严格升档不降档原则（无焦点时采纳新焦点），升级后立即居中、落库并跨窗口同步。

---

## 三、内存预算与安全边界

- **共享全分辨率缓存 `FullResImageCache`**：默认上限 `384 MB`（且最多 `16` 张），按 `QImage.sizeInBytes()` 精确计费，LRU 淘汰；缓存键包含 `(path, mtime_ns, file_size)` 防陈旧；删除/隔离前自动 `cancel_prefetch()` + `invalidate()` 释放句柄。
- **照片网格缩略图缓存**：后台按卡片槽位（`202×168 × DPR`）预缩放后缓存，单张约 `135 KB`（1×）~ `540 KB`（2×），`max_pixmap_cache = 1500` 内存可控；Fast Pool（6–8 线程读本地 WebP）与 Slow Pool（2 线程原图懒建）物理隔离。
