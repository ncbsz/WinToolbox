# WinToolbox 增量功能系统设计 —— 新功能 7 项（v1.7 增量）

> 设计依据：`docs/PRD-增量-新功能7项.md` + 现有代码实读（`app.py` / `pages/*` / `services/*` / `server.py` / `ui_base.py` / `ui_kit.py` / `ui_widgets.py` / `theme.py`）。
> 本文只写 **7 个功能的增量**，不重复 v1.6 已有架构。工程师按任务块 T01→T07 顺序实施（各块相互独立，可并行）。

---

## 0. 全局结论（先读）

1. **管理员提权已存在**：B1/D5 沿用 `win.admin_mode` 判断 + `win._warn_readonly()` 提示的既有约定，**不做新提权流程**。
2. **反作弊红线**：D4（剪贴板）、A4（泄漏监控）严格「工具打开期间、用户显式启动」工作，不注入、不 hook、不驱动、不常驻后台。
3. **零第三方依赖**：全部用 stdlib（`ctypes`/`winreg`/`subprocess`/`os`/`json`/`csv`/`re`）+ 现有 `_win.ps()`/`_win.run()`/`_win._k32` 封装 + 现有 UI 件。**无新增依赖包。**
4. **本增量为纯增量**：无新增配置文件、无新打包依赖、无新入口文件（唯一入口改动是 D4 的 NAV 追加）。因此任务列表**不设独立「项目基础设施」任务块**，首个任务块直接是复用最深的 B1。

---

## 1. 实现方案 + 关键技术选型

### 1.B1 Windows 更新 / 组件清理（增强 `pages/deepclean.py`，P0）

复用现有 `S.deepclean_scan` / `S.deepclean_run` / `S.dism_winsxs_analyze`，**不新建页**。

- **真实进度的取舍**（已拍板）：不做「轮询 DISM 日志求精确百分比」。改为「**阶段性进度 + 逐项日志兜底**」——`deepclean_run` 新增 `on_progress(stage_name, done, total)` 回调，每组开始前/结束后 emit；页面 `lb_hint` 显示「正在清理 X…（i/N）」，`lb_log` 继续逐项追加（现有 `on_each` 已兜底）。
- **更新缓存拆行**：把现有 `dism_do` 组（交付优化 + 系统日志混合）拆成两个独立组 `delivery_opt`（交付优化缓存）与 `dism_logs`（DISM/CBS 日志），使「一键更新清理」能精确只勾 `wu_cache`（SoftwareDistribution\Download）+ `delivery_opt` 两个纯低风险项。
- **风险列**：`deepclean_scan` 给每个 group 加 `risk` 字段（`低`/`中`/`不可逆`），页面表格新增「风险」列。映射：`wu_cache`/`delivery_opt`/`dism_logs`=低、`drivers`=中（删除前备份）、`winsxs`=不可逆。
- **扫描顶部合计**：`lb_hint` 改为「共 N 组，可释放约 X（其中不可逆项 Y）」，Y = `winsxs` 的 `reclaimable`。
- **净释放回读**：清理完成后回读 `dism_winsxs_analyze()`，对比清理前 `winsxs` size，显示「清理前 X → 清理后 Y，净释放 Z」（在 `deepclean_run` 返回里携带 `before`/`after`，页面 `_done` 呈现）。

### 1.B2 磁盘空间树图（`pages/tools.py` 新增页签，P0）

- **算法放哪**：squarified treemap 是纯几何算法，放 `services/disk.py` 新增 `squarify_layout()`（纯函数、无 IO、可单测）；**自绘件**放 `ui_widgets.py` 新增 `TreemapView(QWidget)`（复用 theme 调色板 + 自绘件范式，与 Sparkline/HueBar 同款）。
- **数据源**：新增 `services/disk.py::dir_tree_usage(roots, should_stop, on_tick)`，用 `os.scandir` 迭代（与现有 `disk_usage_scan` 同算法、同「沿祖先链累加」思路），返回**完整 `{norm_path: (bytes, files)}` 映射**。首屏默认扫「用户目录（桌面/下载/文档，走 `known_folder()`）+ Program Files」这些大户，可选整盘。**下钻不重扫**——直接查这份缓存切层（当前目录的子目录即「path 前缀命中 + 深度 +1」的项）。
- **只读**：tree map 只读展示，右键「打开资源管理器 / 复制路径」（复用 `reveal_in_explorer` / `copy_text`），**不做树图内删除**。
- **聚合「其他」块**（P1）：面积低于阈值（如 < 0.5% 画布）的子项合并为一个「其他」块，避免碎片。
- **颜色**：按 `value` 占当前层最大值的比例，对 `ACCENT_DISK` 做明度/alpha 渐变（越大越深）。

### 1.A4 内存泄漏监控（`pages/performance.py` 新增卡片，P0）

- **GetProcessHandleCount 加哪**：新增到 `services/_win.py`（已封 ctypes 原语、含 `_k32`），函数 `get_process_handle_count(pid)`（psapi `GetProcessHandleCount`，纯只读，不注入）。
- **单进程采样**：新增 `server.py::sample_process(pid)`——`_k32.OpenProcess(_PROC_QUERY_LIMITED)` + `_PROCESS_MEMORY_COUNTERS.WorkingSetSize`（内存）+ `GetProcessHandleCount`（句柄）+ `_PROCESSENTRY32W.cntThreads`（线程，单进程快照）。**不复用 `procs_fast(60)` 全量枚举**，单进程采样更轻。返回 `handles=None` 表示句柄读不到（系统进程/无权限）。
- **采样循环用 QTimer 还是后台线程**：复用现有性能页「1 秒 QTimer + `Tasks.run` 短线程」范式——页面级 `QTimer(interval)` 触发，每次 `Tasks.run(self, lambda: S.sample_process(pid), got)` 读一次 ctypes（<10ms），采样点计数；到时长或进程退出即停。**不用常驻后台线程**（红线），页面不可见（`page_active`）即跳过。
- **告警判定**：新增 `services/_pure.py::leak_verdict(samples)` 纯函数（线性回归斜率 + 首末对比）。内存「+30% **或** +100MB」、句柄「+20% **或** +200」任一触发即告警，一句话结论（「疑似泄漏：内存 340MB → 1.2GB，+253%」）。
- **趋势图**：新增 `ui_widgets.py::TrendChart(QWidget)` 自绘三条折线（内存/句柄/线程，分三块 + 图例 + 告警阈值线），句柄读不到时该块留空并标注。
- **CSV 导出**：`csv` 模块写文件（时间戳 + 三项指标），复用 `QFileDialog.getSaveFileName`。

### 1.D2 定时关机 / 重启 / 睡眠（`pages/power.py` 新增卡片，P0）

- **倒计时用 QTimer 还是后台线程**：**QTimer**。倒计时需与 UI 逐秒同步且要精确，用「**目标时刻戳 + QTimer 每秒核对**」而非「每 tick 减 1」——记录 `target = time.monotonic() + seconds`，tick 里算 `remaining = target - now`，模态框阻塞后不累积误差；到 0 触发动作。
- **动作三选**（已拍板）：关机 `shutdown /s /t 0`、重启 `shutdown /r /t 0`、睡眠 `rundll32 powrprof.dll,SetSuspendState`。新增 `services/power.py::power_action(action)` 与 `power_cancel()`。
- **取消语义**（已拍板）：`/t 0` 是到点才发命令，所以「取消」= 停止 QTimer、**程序内拦截不触发**；对关机/重启额外调一次 `shutdown /a` 作兜底（清理系统里可能残留的其它延迟关机，幂等无害）；睡眠无系统级取消，**纯程序内拦截**，并把该语义写进 notice。
- **60 秒前弹提示**：tick 里 `remaining <= 60` 且未弹过时弹一次「即将关机/重启/睡眠，可取消」。
- **P1 任务完成后关机**：绑定进程 PID，tick 里用 `sample_process(pid).alive`（或轻量 OpenProcess）检测退出即触发，复用现有进程快照。

### 1.D3 文件批量重命名（`pages/tools.py` 新增页签，P0）

- **规则引擎**：新增 `services/rename.py`（纯 stdlib）。纯函数 `apply_rules(entries, rules)` 顺序叠加规则（序号/查找替换/正则替换/前后缀/日期），`plan_conflicts()` 标红（重名/非法字符 `<>:"/\|?*`/超长路径），`execute_rename()` 用 `os.rename` 执行。
- **撤销映射表**：`write_map()` 写 JSON 到 `WinToolbox_Data\state\rename_map.json`（复用 `services/_win.py` 的 `DATA` 目录常量）；`undo_rename()` 按映射逆序改回，**失败逐条列出、不强行改**。
- **常用正则下拉**：内置几条（「去掉括号内容」「序号补零」等），界面提供下拉（P2 可选保存模板）。
- **P0 只做文件**（目录重命名 P1），递归目录时只重命名文件、不改目录名。

### 1.D4 剪贴板历史（**独立新页** `pages/clipboard.py`，P0）

- **`AddClipboardFormatListener` 怎么接进 Qt 事件循环**：这是 Win32 **标准窗口消息通知**（非 hook 非注入）。分两层：
  - `services/clipboard.py` 提供 ctypes 原语 `add_format_listener(hwnd)` / `remove_format_listener(hwnd)`（`user32.AddClipboardFormatListener`）。
  - `ClipboardPage` 用 `setAttribute(Qt.WA_NativeWindow, True)` 强制创建 native HWND，构造时 `add_format_listener(int(self.winId()))`；重写 `nativeEvent(eventType, message)`，在 `eventType == "windows_generic_MSG"` 时把 `message` 转成 `ctypes.wintypes.MSG` 读 `msg.message`，命中 `WM_CLIPBOARDUPDATE(0x031D)` 就读取剪贴板文本并入库。Qt 事件循环天然驱动窗口消息，无需自建线程。
- **只在工具打开期间记录**：监听器绑定本程序窗口 HWND，程序退出 HWND 销毁、系统自动停止通知（满足「不常驻」红线）。「工具打开期间」= ClipboardPage 构造后（页面常驻 stack，切走不注销，程序关闭才失效）。默认只记文本，图片/文件 P2。
- **存储**：`services/clipboard.py::ClipboardStore`（load/save/push/dedupe/limit/delete/clear/toggle_pin），JSON 明文落 `DATA\clipboard.json`，上限默认 100，连续相同去重。界面一句「历史仅存本机」隐私提示。
- **NAV 登记（下标约束）**：独立页**追加在 `undocenter` 之后、`settings` 之前**（末尾），前面 29 项下标一个不动（audit/regress 断言不漂移）。`NAV` / `NAV_GROUPS` / `NAV_SHORT` / `NAV_DOMAINS` / `_NAV_ICON` / `PAGE_HINT` / `SEARCH_EXTRA` 全部补登记。

### 1.D5 Windows 功能开关（`pages/systool.py` 新增页签，P0）

- **枚举用 PowerShell、切换用 DISM**（已拍板）：新增 `services/sysctl.py::optional_features()`，用 `_win.ps()` 跑 `Get-WindowsOptionalFeature -Online | ConvertTo-Json`（信息全、含中文描述，JSON 解析最稳）；切换 `set_optional_feature(name, enable)` 用 DISM `Enable-Feature`/`Disable-Feature`（`/All /NoRestart`）。
- **DISM 长任务怎么跑**：复用现有 `Tasks.run`（`Task(QThread)` 收尾模式）——`Tasks.run(self, lambda: S.set_optional_feature(...), done, on_fail)`，`subprocess.run(timeout=300)`，DISM 可能跑数分钟，界面 `win.busy()` 不阻塞。**不轮询**，一次性等返回。
- **风险项加重确认**：内置 `_FEATURE_RISK` 字典（SMB 1.0 等），禁用这些项用**红色按钮 + `QInputDialog` 输入功能名确认**。
- **回读复核**：切换后重读 `optional_features()` 该功能 state，一致才算成功；`restart_needed` 的标「重启后生效」+ 给「现在重启」入口。

---

## 2. 文件列表及相对路径

> 标注 `【新增】` / `【修改】`。路径相对项目根 `WinToolbox\`。

| 文件 | 动作 | 归属功能 | 内容 |
|---|---|---|---|
| `pages/deepclean.py` | 修改 | B1 | 风险列、一键更新清理按钮、阶段性进度 `lb_hint`、净释放回显 |
| `server.py` | 修改 | B1 | `deepclean_scan` 拆组+`risk` 字段；`deepclean_run` 加 `on_progress`、拆 `delivery_opt`/`dism_logs` 分支、返回净释放 |
| `services/disk.py` | 修改 | B2 | `squarify_layout()`、`dir_tree_usage()` |
| `ui_widgets.py` | 修改 | B2/A4 | `TreemapView`（B2）、`TrendChart`（A4） |
| `pages/tools.py` | 修改 | B2/D3 | 新增页签「空间树图」（B2）、「批量重命名」（D3） |
| `services/_win.py` | 修改 | A4 | `get_process_handle_count(pid)` |
| `services/_pure.py` | 修改 | A4 | `leak_verdict(samples)` |
| `server.py` | 修改 | A4 | `sample_process(pid)` |
| `pages/performance.py` | 修改 | A4 | 新增卡片「泄漏监控」 |
| `services/power.py` | 修改 | D2 | `power_action(action)`、`power_cancel()` |
| `pages/power.py` | 修改 | D2 | 新增卡片「定时关机」+ QTimer 逻辑 |
| `services/rename.py` | 【新增】 | D3 | 规则引擎 + 冲突检测 + 映射表读写 + 撤销 |
| `services/clipboard.py` | 【新增】 | D4 | `add/remove_format_listener` + `ClipboardStore` |
| `pages/clipboard.py` | 【新增】 | D4 | `ClipboardPage`（nativeEvent 监听 + 历史列表） |
| `app.py` | 修改 | D4 | `NAV`/`NAV_GROUPS`/`NAV_SHORT`/`NAV_DOMAINS`/`_NAV_ICON` 末尾追加 clipboard |
| `services/sysctl.py` | 修改 | D5 | `optional_features()`、`set_optional_feature()`、`_FEATURE_RISK` |
| `pages/systool.py` | 修改 | D5 | 新增页签「Windows 功能」 |
| `search.py` | 修改 | B2/A4/D2/D3/D4/D5 | `SEARCH_EXTRA` 各追加一条；`PAGE_HINT` 加 clipboard |

> 说明：`server.py` 是「服务门面」，B1/A4 的新服务函数放这里是因为它与现有 `deepclean_*`/`procs_fast`/`_k32`/`_PROCESS_MEMORY_COUNTERS` 强耦合，且页面统一 `import server as S` 调用；B2/D2/D5 的纯能力放进各自 `services/*` 模块（`disk`/`power`/`sysctl`），保持模块内聚。

---

## 3. 数据结构和接口

### 3.1 关键函数签名

```python
# ---------- services/disk.py（B2） ----------
def squarify_layout(items, x, y, w, h):
    """squarified treemap 布局（Bruls et al.）。纯几何、无 IO。
    items=[(key, value), ...]，value>0 且已按 value 降序。
    返回 [{key, value, x, y, w, h}]，坐标为像素（调用方传入画布矩形）。"""

def dir_tree_usage(roots=None, should_stop=None, on_tick=None):
    """多根目录树扫描（只读，os.scandir 迭代，沿祖先链累加）。
    roots=None → 默认大户（桌面/下载/文档 + Program Files，走 known_folder()）。
    返回 {sizes: {norm_path: (bytes, files)}, total: int, roots: [str]}。
    sizes 即下钻缓存，切层直接查，不重扫。"""

# ---------- services/_win.py（A4） ----------
def get_process_handle_count(pid):
    """psapi.GetProcessHandleCount（纯只读）。返回 int；失败返回 None。"""

# ---------- server.py（A4） ----------
def sample_process(pid):
    """单进程轻量采样（纯 ctypes，<10ms）。
    返回 {pid, mem:int, threads:int, handles:int|None, alive:bool}。
    handles=None 表示句柄读不到（GetProcessHandleCount 失败 / 系统进程）。"""

# ---------- services/_pure.py（A4） ----------
def leak_verdict(samples, mem_pct=0.30, mem_abs=100*1024*1024,
                 handle_pct=0.20, handle_abs=200):
    """samples=[{mem, handles, threads, ts}, ...]（时间升序）。
    内存 +mem_pct 或 +mem_abs、句柄 +handle_pct 或 +handle_abs（任一）→ 告警。
    返回 {mem_growth_pct, mem_growth_bytes, handle_growth_pct, handle_growth,
          mem_alert, handle_alert, verdict:'leak'|'normal'|'exited', text}。"""

# ---------- services/power.py（D2） ----------
def power_action(action):
    """action in {'shutdown','restart','sleep'}。
    shutdown: shutdown /s /t 0；restart: shutdown /r /t 0；
    sleep: rundll32 powrprof.dll,SetSuspendState。返回 {ok, msg}。"""

def power_cancel():
    """shutdown /a 中止关机/重启（幂等兜底）。返回 {ok, msg}。睡眠无法系统级取消。"""

# ---------- services/rename.py（D3） ----------
def apply_rules(entries, rules):
    """entries=[{path, name, stem, ext, mtime, ctime}, ...]；
    rules=[{type:'seq'|'replace'|'regex'|'affix'|'date', ...}, ...]（顺序叠加）。
    返回 [{old_path, old_name, new_name, new_path, ok, error}]（纯函数）。"""

def plan_conflicts(planned):
    """标记重名/非法字符/超长路径 → planned 每项加 conflict:bool, reason:str。"""

def execute_rename(planned):
    """只执行 ok 且无 conflict 的项（os.rename），写映射表。
    返回 {ok, done:int, failed:[{old,new,reason}]}。"""

def write_map(entries, stamp=None):
    """映射表 JSON → os.path.join(DATA, 'rename_map.json')。entries=[{old,new}]。"""

def load_map():
    """读最近一次映射表，返回 {stamp, entries} 或 None。"""

def undo_rename(entries):
    """按映射逆序改回。失败逐条列出、不强行改。
    返回 {ok, undone:int, failed:[{old,new,reason}]}。"""

# ---------- services/clipboard.py（D4） ----------
WM_CLIPBOARDUPDATE = 0x031D

def add_format_listener(hwnd):
    """user32.AddClipboardFormatListener(int(hwnd))。返回 bool。"""

def remove_format_listener(hwnd):
    """user32.RemoveClipboardFormatListener(int(hwnd))。返回 bool。"""

class ClipboardStore:
    def __init__(self, path=None, limit=100): ...
    def load(self): ...            # list[dict]
    def save(self): ...
    def push(self, text): ...      # 连续相同去重 + 上限裁剪（返回 bool 是否有新条目）
    def delete(self, index): ...
    def clear(self): ...
    def toggle_pin(self, index): ...

# ---------- services/sysctl.py（D5） ----------
def optional_features():
    """PowerShell Get-WindowsOptionalFeature -Online | ConvertTo-Json。
    返回 [{name, state, restart}]，state ∈ {Enabled, Disabled, DisabledWithPayloadRemoved}。"""

def set_optional_feature(name, enable):
    """DISM /Online /{Enable,Disable}-Feature /FeatureName:<name> /All /NoRestart。
    返回 {ok, msg, restart}。"""

_FEATURE_RISK = {  # 内置只读字典（P2 补中文描述）
    # "SMB1Protocol": {"risk": True, "desc": "SMB 1.0（老旧协议，存在安全风险）"},
    # ...
}

# ---------- server.py（B1，修改） ----------
def deepclean_scan(on_progress=None):
    """拆 dism_do → delivery_opt + dism_logs；每组加 risk 字段。
    返回 {groups:[{id, group, name, size, reclaimable, reversible, risk, detail, cmd, path}]}。"""

def deepclean_run(ids, on_each=None, expert=False, on_progress=None):
    """on_progress(stage_name, done, total) 阶段性进度；
    拆 delivery_opt/dism_logs 分支；winsxs 清理后回读 dism_winsxs_analyze。
    返回 results（每组含 freed/note），顶部附 before/after 净释放。"""
```

### 3.2 类图（新增模型与自绘件）

```mermaid
classDiagram
    class ClipboardStore {
        -path: str
        -limit: int
        -entries: list[dict]
        +load() list
        +save() None
        +push(text) bool
        +delete(index) None
        +clear() None
        +toggle_pin(index) None
    }

    class ClipboardPage {
        +title: str
        +__init__(win)
        +nativeEvent(eventType, message)
        +_on_clipboard_changed()
        +_fill() None
        +_fill_back(text) None
    }

    class TreemapView {
        +node_clicked: Signal(str)
        +__init__(parent, dark)
        +set_data(nodes) None
        +set_breadcrumb(parts) None
        +paintEvent(e)
        +mouseMoveEvent(e)
        +mousePressEvent(e)
        +contextMenuEvent(e)
    }

    class TrendChart {
        +__init__(parent, dark)
        +set_series(series) None
        +set_handles_missing(flag) None
        +paintEvent(e)
    }

    class RenameEngine {
        +apply_rules(entries, rules) list
        +plan_conflicts(planned) list
        +execute_rename(planned) dict
        +write_map(entries) None
        +load_map() dict
        +undo_rename(entries) dict
    }

    class PerfPage {
        +_leak_samples: list
        +_leak_timer: QTimer
        +_start_leak()
        +_leak_tick()
        +_leak_done()
    }

    class PowerPage {
        +_timer_target: float
        +_timer: QTimer
        +_schedule_start()
        +_schedule_tick()
        +_schedule_cancel()
    }

    ClipboardPage --> ClipboardStore : 读写历史
    ClipboardPage ..> add_format_listener : 注册监听
    PerfPage --> TrendChart : 渲染趋势
    PerfPage ..> sample_process : 采样
    PowerPage ..> power_action : 触发动作
    DiskToolsPage --> TreemapView : 渲染树图
    DiskToolsPage ..> dir_tree_usage : 扫描/切层
```

---

## 4. 程序调用流程

### 4.1 B1 一键更新清理（含阶段性进度 + 净释放回读）

```mermaid
sequenceDiagram
    participant U as 用户
    participant P as DeepCleanPage
    participant S as server.py
    participant D as DISM
    U->>P: 点「一键更新清理」
    P->>P: 勾选 wu_cache + delivery_opt（低风险）
    P->>P: 二次确认（列明细+风险）
    P->>S: deepclean_run(ids, on_each, on_progress)
    loop 每组清理
        S-->>P: on_progress(stage_name, done, total)
        P-->>P: lb_hint「正在清理 X…（i/N）」
        alt winsxs
            S->>D: Dism /StartComponentCleanup（subprocess, timeout 900）
            D-->>S: rc + 输出
            S->>S: dism_winsxs_analyze() 回读
        else delivery_opt
            S->>S: clean_junk(["delivery_opt"])
        end
        S-->>P: on_each(id, ok, freed, note, manual)
        P-->>P: lb_log 逐项追加
    end
    S-->>P: results（含 before/after 净释放）
    P-->>U: 「清理前 X → 清理后 Y，净释放 Z」
    P->>S: deepclean_scan() 刷新
```

### 4.2 B2 树图扫描 + 下钻（缓存切层，不重扫）

```mermaid
sequenceDiagram
    participant U as 用户
    participant P as DiskToolsPage(空间树图页签)
    participant S as services/disk.py
    participant W as TreemapView
    U->>P: 选盘 + 选范围(大户/整盘) + 扫描
    P->>S: dir_tree_usage(roots, should_stop, on_tick)
    S-->>P: {sizes:{path:(bytes,files)}, total}
    P->>W: set_data(当前层子项)
    W->>W: squarify_layout() → paintEvent 绘制
    U->>W: 悬停
    W-->>U: QToolTip(名称/大小/占比)
    U->>W: 单击某目录
    W-->>P: node_clicked(path)
    P->>P: 查 sizes 缓存取 path 的直接子目录（不重扫）
    P->>W: set_data(子层) + 面包屑更新
    U->>W: 右键
    W-->>P: 打开资源管理器 / 复制路径
```

### 4.3 A4 泄漏监控采样（QTimer + 短线程，不常驻）

```mermaid
sequenceDiagram
    participant U as 用户
    participant P as PerfPage(泄漏监控卡片)
    participant S as server.py
    participant C as TrendChart
    U->>P: 选进程 + 时长/间隔 + 开始
    P->>P: 起 QTimer(interval)，target=时长
    loop 每间隔（page_active 才采样）
        P->>S: Tasks.run(sample_process(pid))
        S-->>P: {mem, threads, handles|None, alive}
        alt 进程退出
            P->>P: 提前结束，提示「进程已退出」
        else 正常
            P->>P: 追加样本 + C.set_series 实时刷新
        end
    end
    P->>S: leak_verdict(samples)（services/_pure.py）
    S-->>P: {mem_alert, handle_alert, verdict, text}
    P->>C: 告警红线标注
    P-->>U: 结论「疑似泄漏：内存 340MB → 1.2GB，+253%」
    P-->>U: 导出 CSV
```

### 4.4 D4 剪贴板监听（AddClipboardFormatListener → nativeEvent）

```mermaid
sequenceDiagram
    participant Sys as Windows
    participant P as ClipboardPage
    participant S as ClipboardStore
    P->>P: setAttribute(WA_NativeWindow) + winId()
    P->>Sys: add_format_listener(hwnd)
    loop 页面存活期间
        Sys-->>P: WM_CLIPBOARDUPDATE(0x031D)
        P->>P: nativeEvent 拦截
        P->>Sys: QClipboard.text()
        P->>S: push(text)（去重+上限）
        S->>S: 写 DATA/clipboard.json
        P->>P: 刷新历史列表
    end
    U->>P: 搜索/固定/删除/点击回填
    P->>Sys: QClipboard.setText(text)（回填）
    P->>Sys: remove_format_listener(hwnd)（程序关闭时 HWND 销毁自动失效）
```

---

## 5. 任务列表（有序，含依赖，按实现顺序）

> 按主理人要求「每个功能一个任务块」。各块互不依赖（都只依赖 v1.6 基线），可并行；`search.py` 的 `SEARCH_EXTRA` 由各块只追加自己的那条（dict 追加无顺序冲突，工程师合并时注意别互相覆盖）。
> 优先级：全部为 P0 的入口先做（B1→B2→A4→D2→D3→D4→D5）；各功能内的 P1/P2 项在对应块内实现时按标注取舍。

### T01 — B1 Windows 更新/组件清理增强（P0，先做）
- **依赖**：无（复用 v1.6 深清）。
- **文件**：`pages/deepclean.py`、`server.py`、`docs/功能覆盖清单.md`（更新深度清理描述）。
- **要点**：拆 `delivery_opt`/`dism_logs` 组 + `risk` 字段；一键更新清理按钮；`on_progress` 阶段性进度；净释放回读。

### T02 — B2 磁盘空间树图（P0）
- **依赖**：无。
- **文件**：`services/disk.py`、`ui_widgets.py`、`pages/tools.py`、`search.py`。
- **要点**：`squarify_layout` + `dir_tree_usage` + `TreemapView` + 页签（扫描/下钻/面包屑/右键）。

### T03 — A4 内存泄漏监控（P0）
- **依赖**：无。
- **文件**：`services/_win.py`、`services/_pure.py`、`server.py`、`ui_widgets.py`、`pages/performance.py`、`search.py`。
- **要点**：`get_process_handle_count` + `sample_process` + `leak_verdict` + `TrendChart` + 卡片。

### T04 — D2 定时关机/重启/睡眠（P0）
- **依赖**：无。
- **文件**：`services/power.py`、`pages/power.py`、`search.py`。
- **要点**：`power_action`/`power_cancel` + QTimer 倒计时卡片 + 60s 提示 + 取消语义。

### T05 — D3 文件批量重命名（P0）
- **依赖**：无。
- **文件**：`services/rename.py`（新增）、`pages/tools.py`、`search.py`。
- **要点**：规则引擎 + 预览冲突标红 + 映射表撤销 + 常用正则下拉。

### T06 — D4 剪贴板历史（P0，独立新页）
- **依赖**：无（仅需在 `app.py` 末尾追加，不依赖其它块）。
- **文件**：`services/clipboard.py`（新增）、`pages/clipboard.py`（新增）、`app.py`、`search.py`。
- **要点**：`AddClipboardFormatListener` + `nativeEvent` + `ClipboardStore` + NAV 末尾追加登记。

### T07 — D5 Windows 功能开关（P0）
- **依赖**：无。
- **文件**：`services/sysctl.py`、`pages/systool.py`、`search.py`。
- **要点**：`optional_features`（PowerShell）+ `set_optional_feature`（DISM）+ 风险项红色确认 + 回读复核 + 重启标记。

---

## 6. 依赖包列表

**预期全部为 stdlib + 现有模块，零新增第三方包：**

```
- ctypes / ctypes.wintypes   : D4 消息、A4 句柄、D2 动作、B2 盘符
- subprocess                 : B1/D5 DISM、D2 shutdown、D5 PowerShell
- os / os.scandir / shutil   : B2 扫描、D3 os.rename
- json                       : D3 映射表、D4 历史、D5 解析
- re                         : D3 正则
- csv                        : A4 导出
- time                       : D2 倒计时、A4 时间戳
- PySide6.QtCore/QtGui/QtWidgets : 全部 UI（现有）
- services._win (ps/run/_k32/known_folder/DATA) : B1/B2/D4/D5 复用
- services._pure / server / ui_base / ui_kit / ui_widgets / theme : 现有
```

---

## 7. 共享知识（跨文件约定）

- **`server.py` 是服务门面**：页面统一 `import server as S` 调用；B1/A4 与现有 `deepclean_*`/`procs_fast`/`_k32` 强耦合，新函数放 server.py；B2/D2/D5 纯能力放各自 `services/{disk,power,sysctl}.py`。
- **D4 独立页 NAV 追加末尾**：`("clipboard", "剪贴板", "pages.clipboard:ClipboardPage")` 插在 `undocenter` 与 `settings` 之间，**绝不插中间**（audit/regress 断言下标漂移）。`NAV` 是 3 元组，`NAV_GROUPS/NAV_SHORT/NAV_DOMAINS/_NAV_ICON` 各补一条。
- **自绘件复用 theme 调色板**：`TreemapView`/`TrendChart` 用 `T.get_color("ACCENT_DISK"/"ACCENT_MEM", dark)` + `T.get_color("TEXT"/"TEXT3"/"TRACK", dark)`；深浅色用 `set_dark()` 更新；高 DPI 用 `self.win.scale`（页面级）换算字号/线宽。
- **长任务统一用现有 `Tasks.run`（Task(QThread)）收尾**：DISM/D5、目录扫描 B2、批量重命名 D3 全部 `Tasks.run(parent, fn, on_done, on_fail, ctl=ScanCtl)`；退出由 `Tasks.shutdown()` 统一收尾，**不要自己裸起 threading/QThread**。
- **轮询型采样用「页面 QTimer + `page_active` 闸门」**：A4 采样、D2 倒计时、性能页现有 1s 轮询同款；页面不可见（切走/最小化）即跳过，避免后台空转（反作弊红线）。
- **只读/写操作分界**：B2 只读 + 右键打开，绝不删；B1/D5 写操作前二次确认 + `win.admin_mode` 闸 + `_warn_readonly()`；D3 写文件前先预览 + 映射表可撤销。
- **ctypes 句柄签名**：所有传 HANDLE 的 ctypes 调用必须显式 `argtypes/restype`（`GetProcessHandleCount`、`AddClipboardFormatListener` 同），否则 64 位句柄被截断（项目血泪教训）。
- **数据落盘**：D3 映射表、D4 历史都进 `WinToolbox_Data\state\`（`services/_win.py` 的 `DATA` 常量），不散落根目录；启动时目录已建好。
- **搜索索引**：每个功能在 `SEARCH_EXTRA` 补一条；D4 额外补 `PAGE_HINT`。`search.py` 不 import pages（零循环依赖），只追加静态数据。

---

## 8. 待明确事项（尽量少，已定则不复述）

1. **D4 `nativeEvent` 的 PySide6 细节**：`eventType` 字节串（`windows_generic_MSG` vs `windows_dispatcher_MSG`）与 `message`（`sip.voidptr` → `ctypes.wintypes.MSG.from_address(int(message))`）在不同 PySide6 小版本有差异，工程师现场按当前 PySide6 版本核对并加 try/except 兜底；核心思路（WA_NativeWindow + winId + AddClipboardFormatListener + nativeEvent 拦截 WM_CLIPBOARDUPDATE）已定。
2. **D2 睡眠与「休眠」**：team-lead 已拍板默认「睡眠」`rundll32 powrprof.dll,SetSuspendState`；若现场发现目标机器禁用睡眠，退回 `shutdown /h` 休眠并如实提示（一句话兜底，不必改设计）。
3. **A4 句柄/线程阈值对 .NET/Java 进程的误报**：阈值已拍板（内存 +30% 或 +100MB、句柄 +20% 或 +200），GC 型进程内存天然锯齿，结论条只提示「疑似」不下定论，避免误报当实锤。
4. **B1 更新缓存默认勾选**：已拍板「一键更新清理」默认只勾 `wu_cache`（Download）+ `delivery_opt`；是否在删前「暂停 wuauserv」由现有 `deepclean_run` 的 `set_service("wuauserv","stop")` 逻辑沿用即可（无需新决策）。

---

## 9. 任务依赖图

```mermaid
graph TD
    BASE[v1.6 基线]
    T01[T01 B1 深清增强] --> BASE
    T02[T02 B2 空间树图] --> BASE
    T03[T03 A4 泄漏监控] --> BASE
    T04[T04 D2 定时关机] --> BASE
    T05[T05 D3 批量重命名] --> BASE
    T06[T06 D4 剪贴板历史] --> BASE
    T07[T07 D5 Windows 功能] --> BASE
```
