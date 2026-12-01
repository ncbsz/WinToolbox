# WinToolbox 增量功能系统设计（B→A→D→C）

设计依据：`docs/PRD-增量-2026-10-25.md` + 现有代码实读。本文为工程实现蓝图，工程师按 T01→T05 顺序实施。

---

## 1. 实现方案 + 关键技术选型

### 1.B CI 一键交付脚本（P0，先做）

新文件 `tools/ci_deliver.py`，纯 stdlib。把"审计→回归→打包→分发→md5 核验→摘要"编成 STEP 列表顺序执行，任一步失败立即 `sys.exit(1)`。

- 复用 `build_exe.ensure_upx()` 与 `build_exe.app_version()`；用 venv 的 `pyinstaller.exe` + `portable.spec`。
- 打包必须 `--distpath/--workpath` 指向 `tempfile.mkdtemp(prefix="wtb_ci_")`（%TEMP% 下，绕过项目 build 目录被安全中心保护）。**不改 build_exe.py**。
- 覆盖目标 exe 前先 `os.remove`；删除失败→中文报错终止。
- 分发目标目录不存在 → preflight 直接失败（不静默 makedirs）。
- 打包后硬校验 exe ≤ 40MB。

脚本骨架（约 280 行）：
```
PY  = venv python.exe；PYI = venv pyinstaller.exe
ROOT = 项目根(tools/..)；BASE = ROOT 上一级（D:\桌面\电脑调试软件）
TARGETS = ("WinToolbox\\WinToolbox.exe", "WinToolbox\\dist\\WinToolbox.exe",
           "1.5\\WinToolbox.exe", "1.5\\安装\\WinToolbox.exe",
           "1.5\\github上传1.5\\WinToolbox.exe", "WinToolbox.exe")
steps = 环境预检 → 代码审计(≤900s) → 回归测试(≤1800s) → 打包(≤1800s)
        → 分发6处 → md5六处核验
```
- 逃生口 `--skip-tests`（跳过审计+回归，显著标注"未跑测试"）。
- 摘要中文，含版本/md5/大小/每步耗时/六处核验结果。

### 1.A 进程列表增量刷新（P0）

ui_kit 级通用 diff 更新 `diff_fill_table()`；PerfPage._got_procs 只负责格式化喂给它。

- 行身份：PID 作 key（列 1 的 UserRole+1 已存 PID 数值）。
- diff 六步：①读当前 sortIndicator(sec,order)（无则回退 0/升序）②用 SortItem 相同语义把新数据排成 final ③快照 {pid:row}、选中 PID、滚动值 ④ setUpdatesEnabled(False)+setSortingEnabled(False) 下：删消失行（从底向上 removeRow）→ 改仍存行（text/数值/tooltip 不一致才写）→ `sortItems(sec,order)` 归位 → 按 final 顺序插新行 ⑤恢复选中 PID + 滚动 ⑥恢复 flags，返回 (inserted, updated_cells, removed)。
- 配套：`_got_procs` 的 setColumnWidth×4 只在首帧设置。
- 选型理由：QTableWidget 生态最小改动；不做 QAbstractTableModel（PRD 边界排除）。

### 1.D 全局搜索（P1）

新文件 `search.py`（数据+控件同文件）。索引 = 静态 Python 元组列表，启动构建一次，无 IO。

- `Entry = (page_key, 功能名, 所在页名, 一句话说明)`。
- 三来源：`MainWindow.NAV`（每页一条，说明取自 search.py 的 `PAGE_HINT`）→ `ToolHubPage.TOOLS`（7 格）→ `SEARCH_EXTRA`（静态字典，人工梳理各页功能卡片/按钮文案，约 40 条）。
- 构建时机：MainWindow.__init__ 建标题栏时 `build_index(self.NAV, TOOLS, SEARCH_EXTRA)` 传进 SearchBox 构造器（search.py 不 import pages，零循环依赖）。
- 匹配：小写包含匹配，权重 功能名<所在页<说明，同权重按索引原序。
- 挂哪：app.py 标题栏 `tbl`，`ttext` 之后 / `addStretch(1)` 之后 / `btn_theme` 之前，setFixedWidth(200)。**必须把 "SearchBox" 加进 `_on_draggable_area` 的排除元组**（否则点搜索框变成拖窗口）。
- 防抖：`QTimer.singleShot(250)` + 代数计数器（`self._gen`），不创建持久 QTimer。
- 弹层：QListWidget 作为 MainWindow 子控件 + raise_()，不用 Qt.Popup；无匹配→"未找到相关功能"；Enter 激活 / ↑↓ / Esc 关闭 / 点击空白关闭（eventFilter）。
- 点击结果 → `win.goto(key)` → 清输入、关弹层、焦点回 stack。
- 窄窗口 <1100px 隐藏。

### 1.C 文件解锁器（P1，最后）

新增**隐藏导航页** `pages/unlock.py::UnlockPage`（与 cleanup/regtool/systool/policies 同款：进 NAV、藏侧栏、ToolHub 第 7 格进入、面包屑、侧栏高亮停 hub、btn_back_page 返回）。

- 卡片"指定文件"：路径输入 + 浏览文件/浏览文件夹 + 「查询占用」+ notice（纯只读）。
- 卡片"占用该文件的进程"：make_table 4 列（勾选/PID/进程名/进程路径），sortable=False。勾选默认全不选。
- 系统关键进程 `CRITICAL = {smss.exe, csrss.exe, wininit.exe, winlogon.exe, services.exe, lsass.exe, lsaiso.exe, lsm.exe, svchost.exe, dwm.exe}` + RM 的 ApplicationType==RmCritical(1000) 也按关键处理；关键行进程名列后缀"（系统关键进程，不建议结束）"、勾选框移除 ItemIsUserCheckable。
- 「结束所选进程」按钮 setEnabled(勾选>0)。
- 无结果→"未发现占用该文件的进程"。
- 查询走 Tasks.run + win.busy；结束后自动重查。

**Restart Manager ctypes 封装**（server.py，全部 argtypes/restype 显式；结构体不加 _pack_；实现时以 Win32 文档核对）：

```
CCH_RM_SESSION_KEY = 32
CCH_RM_MAX_APP_NAME = 255
CCH_RM_MAX_SVC_NAME = 63
ERROR_MORE_DATA = 234
# RM_APP_TYPE: RmUnknownApp=0 RmMainWindow=1 RmOtherWindow=2 RmService=3
#              RmExplorer=4 RmConsole=5 RmCritical=1000

_rm = ctypes.WinDLL("rstrtmgr")
_rm.RmStartSession.argtypes = [POINTER(DWORD), DWORD, LPWSTR]; restype = DWORD
_rm.RmRegisterResources.argtypes = [DWORD, UINT, POINTER(LPCWSTR),
                                     UINT, c_void_p, UINT, c_void_p]; restype = DWORD
_rm.RmGetList.argtypes = [DWORD, POINTER(UINT), POINTER(UINT),
                          c_void_p, POINTER(DWORD)]; restype = DWORD
_rm.RmEndSession.argtypes = [DWORD]; restype = DWORD

class RM_UNIQUE_PROCESS(Structure):
    _fields_ = [("dwProcessId", DWORD), ("ProcessStartTime", FILETIME)]
class RM_PROCESS_INFO(Structure):
    _fields_ = [("Process", RM_UNIQUE_PROCESS),
                ("strAppName", WCHAR * (CCH_RM_MAX_APP_NAME + 1)),
                ("strServiceShortName", WCHAR * (CCH_RM_MAX_SVC_NAME + 1)),
                ("ApplicationType", DWORD),
                ("AppStatus", ULONG),
                ("TSSessionId", DWORD),
                ("bRestartable", BOOL),
                ("strExecutablePath", WCHAR * MAX_PATH)]
```

会话生命周期：RmStartSession → try: exists 预检 → RmRegisterResources → RmGetList（ERROR_MORE_DATA 两段式）→ 返回 list[dict] → finally: RmEndSession。

**结束进程**：`_k32.OpenProcess(0x1|0x1000, False, pid)`（句柄 restype=c_void_p）→ `TerminateProcess(h, 1)` → `CloseHandle(h)`。逐 PID try/except 返回 ok/fail，不抛顶层异常。

二次确认：用 `ui_base.safety_confirm(...)`（先读实现再定参）或 `confirm(..., danger=True)` 二选一。

---

## 2. 文件列表

| 文件 | 动作 | 预计行数 |
|---|---|---|
| tools/ci_deliver.py | 新增 | ~280 |
| ui_kit.py | 修改 +diff_fill_table() | +~110 |
| pages/small.py | 修改 PerfPage 刷新 + TOOLS 第 7 格 | 净变 ±80 |
| search.py | 新增 | ~230 |
| app.py | 修改 NAV/标题栏/拖拽排除/QSS | +~60 |
| pages/unlock.py | 新增 UnlockPage | ~330 |
| server.py | 修改 +RM 封装/file_lockers/kill_processes | +~190 |
| theme.py | 不改 | 0 |
| tests/audit_features.py | 修改 | +~60 |
| tests/regress_all.py | 修改 | +~70 |
| tools/make_previews.py | 修改 | +~5 |
| README.md / docs/功能覆盖清单.md | 修改 | +~40 |

零新依赖，25MB 基线不动。

---

## 3. 数据结构和接口

```python
# ui_kit.py
def diff_fill_table(table, rows, key_col=1, decorate=None, widths=None):
    """增量填充可排序 QTableWidget。rows=[[(txt,num),...],...]，key_col 列的 num 为行标识(PID)。
    decorate(item,row_i,key) 可选（新行才调）。widths 首帧列宽（仅空表→非空时设一次）。
    返回 (inserted_rows, updated_cells, removed_rows)。"""

# server.py
def file_lockers(path) -> list[dict]:
    """只读 RM 查占用。返回 [{"pid","name","path","type","critical"}]；无占用[]；失败 raise RuntimeError(中文)。"""
def kill_processes(pids) -> dict:
    """写操作(仅二次确认后)：{"ok":[pid...],"fail":[(pid,中文原因)...]}，永不抛异常。"""

# search.py
Entry = namedtuple("Entry", "key title page desc")
SEARCH_EXTRA: dict[str, tuple[tuple[str, str], ...]]
PAGE_HINT: dict[str, str]
def build_index(nav, tools, extra=SEARCH_EXTRA) -> list[Entry]: ...
def match(index, query, limit=12) -> list[Entry]: ...

class SearchBox(QWidget):
    def __init__(self, win, index): ...  # win=MainWindow

# pages/unlock.py
class UnlockPage(Page):
    title = "文件解锁"
    CRITICAL = frozenset({...})
    # __init__ / refresh / browse_file / browse_dir / query / _got_lockers / _on_check / kill_selected
```

---

## 4. 调用流程（C 时序）

用户选文件→查询占用→UnlockPage.busy→Tasks.run(S.file_lockers)→server RmStartSession→RmRegisterResources→RmGetList(两段式)→finally RmEndSession→返回 list→填表(勾选默认全不选,critical 禁勾标注)→无占用空态。勾选→结束按钮可用→点击→safety_confirm(危险+列 PID/进程名)→取消则无事/确认则 Tasks.run(S.kill_processes)→逐 PID Terminate→返回 ok/fail→失败中文提示→自动重查。

---

## 5. 任务列表（有序）

| ID | 任务 | 依赖 |
|---|---|---|
| T01 | CI 一键交付脚本 | 无 |
| T02 | 进程表增量刷新 | T01 |
| T03 | 全局搜索 | T01 |
| T04 | 文件解锁器 | T01,T02,T03 |
| T05 | 集成交付验证（ci_deliver 真跑一轮 + 补文档/审计） | T01–T04 |

---

## 6. 依赖包

全部 stdlib + 现有 PySide6 + ctypes，零新增。

---

## 7. 共享知识（跨文件约定）

1. server 端命名：`file_lockers(path)` / `kill_processes(pids)`，与 list_processes 同风格。
2. pages/unlock.py 必须 `import server as S` + `S.file_lockers(...)`（不要 `from server import`）——打桩一处生效。
3. diff_fill_table 与 fill_table 并排 ui_kit，本轮只接性能页。
4. 搜索索引登记约定：新页面→NAV 自动进索引；新功能卡片→SEARCH_EXTRA[page_key] 加一条；新工具格子→TOOLS 自动进。
5. 危险操作确认用 ui_base 现有 safety_confirm/confirm；ctypes 全显式 argtypes/restype，句柄 restype=c_void_p。
6. 交付命令 `python tools/ci_deliver.py`，6 处分发路径是脚本内常量 TARGETS。

---

## 8. 审计/回归适配清单（必改）

**audit_features.py**：
- `len(win.NAV) == 19` → 20；4 个子页 → 5（加 "unlock"）。
- `len(TOOLS) == 6` → 7；顺序追加 "unlock"。
- 新增：TOOLS 第 7 格"文件解锁"；pages["unlock"] 存在且 title；unlock.py 含 CRITICAL + "不建议结束"；server.py 含 RmStartSession 且带 argtypes；app.py 含 SearchBox + "搜索功能"；ui_kit 含 diff_fill_table；PerfPage 刷新不再每秒 setColumnWidth。
- 源码切片断言被波及的以跑全绿为准逐条核对。

**regress_all.py**：
- PAGES 追加 "unlock"。
- 性能页段新增 diff 断言（一进程变/一消失/一新增→行数、选中保持、滚动差≤1、updated_cells 计数）。
- unlock 段：打桩 server.file_lockers（chrome + csrss）→ 2 行、勾选全不选、csrss 禁勾+标注、kill disabled→勾 chrome→enabled→取消→kill_processes 未被调；确认通过→自动重查触发。

**make_previews.py**：PAGES 加 unlock；WAIT 加"文件解锁": 1.0。

**README.md / docs/功能覆盖清单.md**：四功能各加一段；README 增搜索索引登记约定 + 交付命令。

---

## 9. 待明确事项

1. sortItems 是否移动既有 item（不销毁重建）——T02 前先写 10 行 probe 验证，异常则退化为"仅排序列值变化时才 sortItems"。
2. 无指示器默认排序：保持"读当前指示器、无则回退 (0, 升序)"与现状一致，probe 确认。
3. `1.5\安装\`、`1.5\github上传1.5\` 目录存在性 preflight 会检查报错。
4. PID 复用竞态忽略（下次刷新自纠）。
5. RM 长路径/UNC 未做 \\?\ 前缀，首版如实报错。
6. 200px 搜索框 <1100px 隐藏阈值为估值，预览图微调。
7. safety_confirm risky 参数语义：工程师接 C 前先读 ui_base.py 实现再定参。
8. audit 未枚举切片以跑全绿为准。
9. build_exe.py 的 distpath 仍指向项目 build/dist（历史遗留）——本轮不改，ci_deliver 全走 %TEMP%。
