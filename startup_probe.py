# -*- coding: utf-8 -*-
"""启动耗时埋点（零依赖）。

设计纪律（改动前先读这三条）：
1. **零依赖**：本模块只允许 `os / sys / time`（以及函数内的 `ctypes`）。
   不许 import Qt、server、ui_*、theme —— 它必须是 `app.py` 的第一条 import，
   否则"自己先把启动拖慢，再来量启动"就没有意义了。
2. **失败一律静默**：埋点绝不允许拦住启动。任何异常就地吞掉并返回安全值。
3. **只记不判**：这里不设阈值、不打印、不弹窗，只把数字落进
   `WinToolbox_Data\\log\\startup.log`，由 `--startup-log` 或设置页去读。

为什么需要它：PRD 要求的"冷启 2.5s → 1.2s"是目标，不是事实。没有埋点就只能
靠肉眼估；而**打包版的固定成本（onefile 自解压）在源码态的 profile 里完全看不到**，
只有 `process_age_ms()` 能量到它。
"""
import os
import sys
import time

# 进程内"代码起点"（第一条 Python 语句执行到的时刻）。
# T_START 之后的所有 mark 都是相对它的毫秒数。
T_START = time.perf_counter()

# 已记录的时间点：name -> 相对 T_START 的毫秒数（**同名只记第一次**）
_MARKED = {}
# 完整流水（含重复 mark 与附带键值），dump 时取用
_MARKS = []
# 进程创建 → 第一条 Python 语句 的毫秒数（含 PyInstaller onefile 解包）
_BOOT_MS = None
# dump 只写一次（防止 overview 首次构建被重入时写多行）
_DUMPED = False

# 必须两个都在，才算"用户真的能用了"：
#   first_paint    —— 主窗口首帧可见
#   overview_ready —— 概览页构建完（会话可用）
# 两者顺序**不固定**：`main()` 阶段 4 会先离屏 show + 4×processEvents，
# 概览页往往在那时就已经建完（`overview_ready` 早于 `first_paint`），
# 所以 dump 用"边到边等"的方式：谁后到就在谁那里落日志。
_REQUIRED = ("first_paint", "overview_ready")

# 日志保留行数（滚动裁剪，防止长期使用后日志无限增长）
_KEEP_LINES = 200

# 与 server.DATA_ROOT 同一口径：打包版数据目录在 exe 旁边，源码态在项目根目录。
# ⚠️ 不能 import server 来复用（server 260ms，埋点必须是零成本）。
if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_ROOT = os.path.join(APP_DIR, "WinToolbox_Data")
LOG_FILE = os.path.join(DATA_ROOT, "log", "startup.log")

# 启动阶段的规范顺序（summary / dump 按这个顺序输出，缺的跳过）
STAGES = ("py_boot", "qt_imported", "app_imported", "qapp_created",
          "qss_applied", "window_built", "first_paint", "overview_ready")


def process_age_ms():
    """进程创建 → 此刻 的毫秒数（含 onefile 解包 + 解释器启动）。

    用 kernel32.GetProcessTimes 读**自己的创建时间**：这是唯一能量到
    "第一条 Python 语句之前"那段黑盒的办法（源码态约 20~60ms，打包态
    600~1000ms 全是 PyInstaller 自解压 26MB 的成本，代码优化不到它）。

    GetProcessTimes 给出的 ftCreation 是 FILETIME（100ns 为单位，起点 1601 UTC），
    与"现在"的 FILETIME 相减再 /10000 就是毫秒。全程不碰系统时间格式、
    不受时区影响。非 Windows / 调用失败 → 返回 0（调用方把它当"未知"）。

    ⚠️ 名字与参数类型必须显式声明：不声明 argtypes 时 ctypes 会把 HANDLE
    当 C int 传，64 位下 pseudo-handle(-1) 有被截断的风险。
    """
    global _BOOT_MS
    if _BOOT_MS is not None:
        return _BOOT_MS
    age = 0
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            k32.GetCurrentProcess.argtypes = []
            k32.GetProcessTimes.restype = wintypes.BOOL
            k32.GetProcessTimes.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(wintypes.FILETIME),
                ctypes.POINTER(wintypes.FILETIME),
                ctypes.POINTER(wintypes.FILETIME),
                ctypes.POINTER(wintypes.FILETIME),
            ]
            k32.GetSystemTimeAsFileTime.argtypes = [ctypes.POINTER(wintypes.FILETIME)]
            k32.GetSystemTimeAsFileTime.restype = None

            ft_create = wintypes.FILETIME()
            ft_exit = wintypes.FILETIME()
            ft_kernel = wintypes.FILETIME()
            ft_user = wintypes.FILETIME()
            ok = k32.GetProcessTimes(k32.GetCurrentProcess(),
                                     ctypes.byref(ft_create),
                                     ctypes.byref(ft_exit),
                                     ctypes.byref(ft_kernel),
                                     ctypes.byref(ft_user))
            if ok:
                now_ft = wintypes.FILETIME()
                k32.GetSystemTimeAsFileTime(ctypes.byref(now_ft))
                created = (int(ft_create.dwHighDateTime) << 32) | int(ft_create.dwLowDateTime)
                now = (int(now_ft.dwHighDateTime) << 32) | int(now_ft.dwLowDateTime)
                age = int(round((now - created) / 10000.0))
        except Exception:
            age = 0                     # 刻意静默：量不到就是 0（未知），不能拦住启动
    # 明显不合理的值（时钟被改 / 读到垃圾）一律归零，避免日志里出现 4 亿毫秒
    if age < 0 or age > 600000:
        age = 0
    _BOOT_MS = age
    return _BOOT_MS


def mark(name, **kv):
    """记录一个时间点（相对 T_START 的毫秒数）。

    同名只保留**第一次**的值（`goto` 可能因为快速连点被重入，第二次的时间
    不代表"首次可用"，混进去会把页面首开分布算歪）。
    附带键值（如 `path=...`）只进流水，不进汇总行。
    """
    try:
        t_ms = (time.perf_counter() - T_START) * 1000.0
        if name not in _MARKED:
            _MARKED[name] = t_ms
        _MARKS.append((name, t_ms, dict(kv) if kv else None))
        return t_ms
    except Exception:
        return 0.0                      # 刻意静默：埋点失败不影响启动


def stage_ms(name):
    """取某个时间点的毫秒数；没记过 → None。"""
    v = _MARKED.get(name)
    return None if v is None else int(round(v))


def _delta_ms(name):
    """本阶段相对**时间上紧邻的上一个已记录标记**的耗时（用于读"哪一步慢"）。

    ⚠️ 不能按 `STAGES` 的固定顺序取"上一个"：真实启动里 `overview_ready`
    **早于** `first_paint`（`main()` 阶段 4 的离屏 pump 就把概览页建好了），
    按固定顺序算会得到负数。这里直接比时间戳，永远非负。
    """
    if name not in _MARKED:
        return None
    cur = _MARKED[name]
    prev = 0.0
    for other, t in _MARKED.items():
        if other == name or other.startswith("page_first:"):
            continue
        if prev < t <= cur:
            prev = t
    return int(round(cur - prev))


def _page_first_rows():
    """各页首次构建的耗时（`page_first:<key>` 的 mark），按耗时倒序。"""
    rows = [(k.split(":", 1)[1], int(round(v)))
            for k, v in _MARKED.items() if k.startswith("page_first:")]
    rows.sort(key=lambda x: -x[1])
    return rows


def _log_dir():
    return os.path.dirname(LOG_FILE)


def dump(extra=None):
    """把本次启动写进 `log/startup.log`（一行一次启动），返回该行文本。

    行格式（按段读，人眼可扫）：
        ts | boot=312 | total=845 | qt_imported=+233 app_imported=+120 ... |
        page_first=ports:242,dns:174 | extra...

    - `boot`  进程创建 → 第一条 Python 语句（打包版这里是大头）
    - `total` 第一条 Python 语句 → 本函数被调用（≈ 双击到会话可用）
    - 其余   各阶段**相对上一阶段**的耗时

    失败静默（写不了日志也不能影响用户启动）；保留最近 `_KEEP_LINES` 行。

    ⚠️ **不是每次调用都写**：`first_paint` 与 `overview_ready` 两个标记齐了才写
    （见 `_REQUIRED`）。调用点有两个（首帧之后 / 概览页建好之后），谁后到谁落盘，
    另一次调用直接返回空串 —— 这样无论两件事的实际顺序如何，日志里两个数都在。
    """
    global _DUMPED
    if _DUMPED:
        return ""
    if not all(m in _MARKED for m in _REQUIRED):
        return ""                       # 还没到"用户真的能用"那一刻，等下一次触发
    _DUMPED = True
    try:
        total = int(round((time.perf_counter() - T_START) * 1000.0))
        boot = process_age_ms()
        parts = [time.strftime("%Y-%m-%d %H:%M:%S"),
                 "boot=%d" % boot,
                 "total=%d" % total]
        for name in STAGES:
            d = _delta_ms(name)
            if d is not None:
                parts.append("%s=+%d" % (name, d))
        rows = _page_first_rows()
        if rows:
            parts.append("page_first="
                         + ",".join("%s:%d" % (k, v) for k, v in rows[:8]))
        if extra:
            try:
                parts.append(" ".join("%s=%s" % (k, v) for k, v in extra.items()))
            except Exception:
                pass
        line = " | ".join(parts)
        d = _log_dir()
        if d:
            os.makedirs(d, exist_ok=True)
        old = []
        try:
            with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
                old = f.read().splitlines()
        except OSError:
            old = []                    # 第一次启动：文件还不存在，正常
        old.append(line)
        if len(old) > _KEEP_LINES:
            old = old[-_KEEP_LINES:]
        with open(LOG_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(old) + "\n")
        return line
    except Exception:
        return ""                       # 刻意静默：埋点绝不能拦住启动


def summary(n=5):
    """最近 n 次启动的摘要文本（给 `--startup-log` 与设置页按钮用）。

    读不到日志时如实说明"还没有记录"，不是编一个 0 出来。
    """
    try:
        n = max(1, int(n))
    except (TypeError, ValueError):
        n = 5
    try:
        with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
            lines = [x for x in f.read().splitlines() if x.strip()]
    except OSError:
        return ("还没有启动耗时记录（%s 不存在）。\n"
                "跑一次带本程序的启动后就会有。" % LOG_FILE)
    if not lines:
        return "启动耗时记录为空：%s" % LOG_FILE
    tail = lines[-n:]
    out = ["最近 %d 次启动（新 → 旧）：" % len(tail), ""]
    for line in reversed(tail):
        out.append("  " + line)
    out.append("")
    out.append("读法：boot=进程创建到第一条 Python 语句（打包版主要是 onefile 解包）；"
               "total=双击到会话可用；其余=各阶段相对上一阶段的耗时。")
    out.append("日志：%s" % LOG_FILE)
    return "\n".join(out)


def _read_lines():
    try:
        with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
            return [x for x in f.read().splitlines() if x.strip()]
    except OSError:
        return []


def last_run():
    """最近一次启动解析成结构化字典（设置页「查看启动耗时」弹窗用）。

    返回（读不到时给空 dict，调用方据此显示"还没有记录"）：
        {"ts": "2026-11-03 23:08:17", "raw": "<原始行>",
         "boot": 171, "total": 913,
         "stages": [("qt_imported", 187), ("app_imported", 306), …],   # 按时间先后
         "page_first": [("overview", 869)]}

    `stages` 里的数字是**相对上一个阶段**的耗时（与日志行一致，便于对照）。
    行格式解析失败 → 只返回 `{"ts":…, "raw":…, "stages": []}`，绝不抛。
    """
    lines = _read_lines()
    if not lines:
        return {}
    raw = lines[-1]
    out = {"ts": "", "raw": raw, "boot": None, "total": None,
           "stages": [], "page_first": []}
    try:
        for part in [p.strip() for p in raw.split("|")]:
            if "=" not in part:
                # 第一段是时间戳（"2026-11-03 23:08:17"）
                if not out["ts"] and part[:4].isdigit():
                    out["ts"] = part
                continue
            key, _sep, val = part.partition("=")
            key = key.strip()
            val = val.strip()
            if key in ("boot", "total"):
                out[key] = int(val)
            elif key == "page_first":
                for seg in val.split(","):
                    nm, _s, ms = seg.partition(":")
                    try:
                        out["page_first"].append((nm, int(ms)))
                    except ValueError:
                        continue
            elif val.startswith("+"):
                try:
                    out["stages"].append((key, int(val[1:])))
                except ValueError:
                    continue
    except Exception:
        pass                            # 刻意静默：解析失败也要让界面显示原始行
    return out



# 模块导入即记录"代码起点"的进程年龄 —— 这是唯一能拿到解包成本的时机。
process_age_ms()
mark("py_boot")
