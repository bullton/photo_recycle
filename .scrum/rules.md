# PhotoRecycle 项目规范与角色边界（Rules）

> 本文档由 Scrum Master 在 Phase 0 基于仓库实际结构（`pyproject.toml`、`src/photo_recycle/`、`tests/`、`docs/`）自动提炼，作为 **Tech Lead / Developer / QA** 交接与审查的唯一规范真相源。

---

## 一、项目概况与技术栈

- **项目名称**：`photo-recycle`（数 TB 级海量照片垃圾挑选与安全清理桌面应用，支持 macOS & Windows，本地硬盘与 SMB/NAS 图库）
- **Python 版本**：`>=3.12,<3.14`
- **包管理与运行环境**：统一使用 `uv`（命令固定为 `uv run --python 3.12 ...`）
- **核心依赖**（来自 `pyproject.toml`）：
  - GUI 框架：`PySide6>=6.7.0`
  - 图像/RAW/EXIF：`Pillow>=10.4.0`、`pillow-heif>=0.18.0`、`rawpy>=0.23.0`、`opencv-python-headless>=4.10.0`、`numpy>=1.26.0`、`exifread>=3.0.0`
  - 安全删除：`send2trash>=1.8.3`
  - 本地 AI 推理：`onnxruntime>=1.19.0`、`pyobjc-framework-Vision>=11.0; sys_platform == 'darwin'`
- **开发与测试依赖**：`pytest>=8.0.0`、`pytest-qt>=4.4.0`（`testpaths = ["tests"]`、`pythonpath = ["src", "."]`）
- **构建后端**：`hatchling`（src-layout：`src/photo_recycle`）

---

## 二、目录与数据存储约定

```text
src/photo_recycle/
├── config.py          # 全局常量、格式扩展名、运行期目录与默认质量阈值
├── main.py            # 应用启动入口（QApplication、主题、AppUserModelID）
├── models/            # 纯数据类型与枚举（DefectFlag / ReviewStatus / DeleteMode / PhotoRecord 等）
├── core/              # 核心业务管线（formats / decoder / quality / clustering / focus_detector / yolo_detector / vision_ai / scanner / deleter / 后续 ai/）
├── storage/           # 数据持久化（database.py SQLite WAL / thumb_cache.py WebP 缓存 / portable_index.py 便携索引）
└── ui/                # PySide6 界面（main_window / filter_bar / folder_tree / photo_grid / photo_model / photo_delegate / inspector_panel / compare_dialog / burst_compare / delete_dialog / theme）

tests/                 # conftest.py + test_*.py 单元测试与 Qt 集成测试
docs/                  # PRODUCT_ROADMAP.md / WINDOWS_ADAPTATION_PLAN.md
scripts/               #（按需新增）Windows 环境初始化、启动与构建脚本
packaging/windows/     #（按需新增）PyInstaller 打包配置
assets/                #（按需新增）应用图标等静态资源
```

### 存储与便携索引铁律
- **协同文档追踪**：`.scrum/` 目录已由 PO 拍板**纳入 Git 版本控制**，用于 macOS / Windows 多机协同开发与交接同步。
- **运行期数据目录**：默认存放在程序目录 `<app_dir>/data/`（SQLite `photo_recycle.db`、分片 WebP 缩略图、ONNX 模型）；支持环境变量 `PHOTO_RECYCLE_CACHE_DIR` 与 `PHOTO_RECYCLE_MODEL_DIR` 覆盖。若程序目录只读（如 Windows `Program Files`），须优雅降级到系统用户缓存目录。
- **跨电脑便携索引**：保存在照片根目录 `<photo_root>/_PhotoRecycle_Data/index.json.gz`，**严禁写入缩略图、绝对路径或重型 `feature_vec`**，仅存 POSIX 相对路径与纯分析元数据。
- **同卷隔离区**：`<photo_root>/_PhotoRecycle_Trash/`，扫描与目录树发现逻辑必须忽略 `_PhotoRecycle_Trash` 和 `_PhotoRecycle_Data`。

---

## 三、代码风格与跨平台规范

1. **类型与导入**：所有 `.py` 文件顶部必须声明 `from __future__ import annotations`，公共函数与方法提供完整类型注解（PEP 604 `X | None`）。数据载体优先使用 `@dataclass(slots=True)`、`StrEnum`、`IntFlag`。
2. **线程安全**：
   - `PhotoDatabase` 运行于 SQLite WAL 模式，所有读写连接操作必须持有 `self._lock`（`threading.RLock()`）。
   - UI 后台任务使用 `QThread` / `QThreadPool` + `Signal` 回传结果 + `threading.Event` 取消控制，窗口关闭或销毁时必须提供并调用 `shutdown()` / 线程回收等待。
3. **跨平台隔离**（三层界限权威清单见 [platform-boundary.md](platform-boundary.md)）：
   - Windows 专用 API（`ctypes.windll`、`dwmapi`、`ole32` COM、`winreg` 等）必须置于 `if sys.platform == "win32":` 保护块内，禁止在模块顶层无条件导入或调用。
   - macOS 专用 API（`Vision`、`Foundation`、`objc` 等）必须置于 `if sys.platform == "darwin":` 保护块内。
   - 涉及平台分支的核心函数优先支持 `platform_override: str | None = None` 参数，确保 macOS 与 Windows 逻辑均可跨平台单元测试。
   - **保护双方原生观感与数据互通**：不得强制 macOS 切换 `Fusion` 风格；`index.json.gz` 与 SQLite Schema 必须双端 100% 兼容。
4. **UI 规范**：
   - 保留现有关键控件 `objectName`（如 `PrimaryBtn`、`DangerBtn`、`KeepBtn`、`PhotoGridView`、`FolderTreeWidget`），以免破坏样式与测试选择器。
   - 跨平台自绘字体（`QPainter`）注意 DPI 差异（Windows 96 DPI 与 macOS 差异），避免硬编码导致徽章文字截断。
   - 平台相关快捷键与术语文案（`Cmd`/`Ctrl`、`废纸篓`/`回收站`、`访达`/`资源管理器`）须随平台正确呈现。
5. **Windows PowerShell 5.1 命令规范**：
   - 禁止使用 `&&` 或 `||` 连接命令；使用 `;` 并检查 `$LASTEXITCODE`。
   - 所有 Python/pytest 命令统一使用 `uv run --python 3.12 ...`。

---

## 四、错误处理与安全底线

1. **单图故障隔离**：单张损坏、权限受限或无法解码的照片/RAW 不得中断整批扫描或崩溃 UI，须记录 `scan_status="error"` 与错误摘要并继续。
2. **AI 优雅降级**：ONNX 模型缺失或 GPU ExecutionProvider 初始化失败时，必须自动回退 CPU 或 OpenCV 锐度焦点检测，绝不阻塞应用启动。
3. **原子落盘**：写入便携索引、WebP 缩略图、模型下载文件时，必须先写临时文件再执行原子替换（`os.replace` / 安全重试封装），失败时清理临时文件。
4. **删除安全**：文件删除/隔离/回收站操作不得静默吞掉异常；失败条目必须计入 `errors` 且**不得**在 SQLite 中误标为 `deleted`。

---

## 五、各角色严禁越界清单（Role Boundaries）

### Scrum Master（总调度官）
- ✅ 负责流程拆解、任务分派、检查交接物、维护 `.scrum/` 看板与把控 Gate 0~4 停顿点。
- ✅ 在 PO 启用 `/teamwork` 自主团队模式时，按 [teamwork-playbook.md](teamwork-playbook.md) 采用「两头卡紧、中间全自动」策略：保留 Gate 1/2/3，Gate 4 可放宽为里程碑级汇总验收（每个 Story QA `PASS` 后本地 commit，不自动 `git push`）。
- ❌ **严禁**亲自编写大段业务代码或测试代码替代 Developer。
- ❌ **严禁**跳过 Gate 0~4 强制停顿点或未获 PO 确认就推进下一阶段。
- ❌ **严禁**仅靠对话历史口头传递设计决策（一切关键交接必须落盘 `.scrum/`）。

### Tech Lead（架构与规划）
- ✅ 负责将 PO 需求拆解为粒度适中（单次 Story 改动尽量 **≤5 个文件**）的 User Story，登记至 `sprint-board.md`，并按 `_template.md` 编写 `.scrum/specs/US-XX.md`。
- ❌ **严禁**直接修改 `src/` 或 `tests/` 下的业务/测试代码。
- ❌ **严禁**未经 PO 拍板（Gate 2）擅自变更 SQLite 表结构（Schema）、核心 API/数据契约、鉴权/安全策略或新增第三方依赖。
- ❌ **严禁**产出缺少精确接口契约或不可执行验收命令（AC）的模糊 Spec。

### Developer（编码与自测）
- ✅ 仅处理 PO 已确认且处于 `In Progress` 的 `US-XX`，严格按 `.scrum/specs/US-XX.md` 与本规范编写代码和单元测试。
- ❌ **严禁**修改 Spec「计划改动文件清单」之外的无关文件，或顺手重构无关代码。
- ❌ **严禁**触碰 Spec 中列出的 `Out of Scope` / 禁止触碰项。
- ❌ **严禁**破坏 macOS 兼容性或删除既有公共符号/向后兼容入口。
- ❌ **严禁**执行中擅自改动 Schema 或新增未审批第三方依赖（遇到必须立即上报 Scrum Master 触发 Gate 2）。
- ❌ **严禁**未实际运行并全部通过验收命令就将状态推进到 `Review`。

### QA（独立审查与验证）
- ✅ 仅基于 `.scrum/specs/US-XX.md` 的 AC、`.scrum/rules.md` 与本次实际 `git diff` 进行独立审查并运行验收测试，按 `_template.md` 生成 `.scrum/reviews/REV-XX.md`。
- ❌ **严禁**直接修改任何业务代码或测试文件（只记录缺陷与修复要求，绝不代改）。
- ❌ **严禁**跳过任何一条 AC 核对或规范越界检查。
- ❌ **严禁**未实测运行测试命令就给出 `PASS` 结论。
- ❌ **严禁**放行存在 `Blocker` / `Major` 缺陷或越界改动的代码。
