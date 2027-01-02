# -*- coding: utf-8 -*-
"""
"""
# ⚠️ 必须是**第一条 import**：startup_probe 在导入时就记录"进程创建 → 第一条
#    Python 语句"的年龄（GetProcessTimes），这是唯一能量到 PyInstaller onefile
#    解包成本的位置。晚一行，量到的数字就少一段（且再也补不回来）。
#    它零依赖（只 os/sys/time），不会反过来拖慢启动。
import startup_probe as SP

import html
import importlib
import faulthandler
import json
import os
import platform
import queue
import re
import subprocess
import sys
import time
import threading
import traceback
import weakref
import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning)

from PySide6.QtCore import (
    Qt, QThread, Signal, QTimer, QPointF, QRect, QFileInfo, QEvent,
    QPropertyAnimation, QVariantAnimation, QEasingCurve, QObject, Property,
    QSize, QPoint,
)
from PySide6.QtGui import (QPainter, QColor, QPen, QFont, QIcon, QPixmap, QPolygonF,
                           QBrush, QRegion, QPainterPath, QAction, QRadialGradient,
                           QLinearGradient, QShortcut, QKeySequence, QFontMetrics)
from urllib.parse import quote
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton, QVBoxLayout,
    QHBoxLayout, QGridLayout, QTableWidget, QTableWidgetItem, QHeaderView,
    QLineEdit, QComboBox, QCheckBox, QProgressBar, QScrollArea, QTabWidget,
    QAbstractItemView, QMessageBox, QButtonGroup, QSystemTrayIcon,
    QMenu, QStackedWidget, QFileDialog, QGraphicsDropShadowEffect, QSizePolicy,
    QSlider, QSpinBox, QDialog, QDialogButtonBox, QListWidget, QListWidgetItem,
    QGraphicsOpacityEffect, QInputDialog,
)

SP.mark("qt_imported")          # 埋点：PySide6 全部解析完（本进程最贵的一笔）

import ecoqos
import i18n
import server as S
import theme as T
from ui_widgets import (NumberTween, BarTween, Sparkline, HueBar, page_active,
                        restyle, _cls, _set, _rich_text_lines, _rich_text_height,
                        fit_label, SplashWindow, FramelessWindow, RingGauge,
                        CardScroll, RadarChart, AtmosphereArea)
# 界面基础件（进度 / 格式化 / 淡入）已拆到 ui_kit.py —— 调用方零改动
from ui_kit import (ProgressSpin, running, fade_in, fmt_bytes, fmt_uptime,
                    fmt_temp, fmt_ghz, short_cpu_name, short_hw_name, gpu_short,
                    is_dgpu, fmt_mbps, fmt_rate, fmt_linkspeed, fmt_pct, gpu_model_short,
                    card, pill, notice, page_skeleton,
                    SortItem, fill_table, picked_key, picked_keys,
                    select_all_button, _sort_num, btn,
                    make_table, style_menu, COL_MIN_W, COL_PAD, set_row_menu_hook,
                    mono_digits,
                    # 下面三个是 regress 直接调用的（列宽自适应专项断言）
                    _autofit_column, _autofit_all, _fit_window)
from ui_base import (APP_NAME, APP_VER, AUTHOR, GITHUB_URL, IS_ADMIN, SETTINGS_FILE, LEGACY_SETTINGS_FILE, settings_load, settings_save, Task, Tasks, ScanCtl, batch_run, Page, probe_system_info, _msg_pair, warn, info, confirm, confirm_ex, _center_dialog, SafetyConfirmDialog, safety_confirm, attach_reveal, attach_row_menu, _row_menu, _table_tsv, copy_text, reveal_in_explorer, _shell_select, _explorer_select, file_icon, open_with_default, exe_from_cmd, _shell_exec, open_folder_of, plain_name, fit_kv_text, elide_keep_words, fit_labels, _KV_KEEP_WORDS, _KV_FONT_STEPS, _GPU_TAG_RE, _ICON_CACHE, HELP_CPU, DETAIL_ROWS, notice_html, CAT_ICON, CAT_NAME, _profile_reg_count, native_file_menu, open_power_control, set_startup, show_file_properties)

from pages.dialogs import BsodDialog, BootDialog, EventLogDialog, ResidualDialog, ServiceDialog
# ⚠️ `pages.dialogs` 必须**急切** import：审计 / 回归直接走 `A.BsodDialog`、
#    `A.BootDialog`、`A.ResidualDialog`（regress_all.py 会把 ResidualDialog 打桩），
#    它也是所有模态框的公共件。这 12.8ms 留着，比"对话框永远弹不出来"便宜。

# 首屏就是概览页 → 它必须急切 import（`app_imported` 埋点量的就是到这里为止）。
# 它同时让 `app.OverviewPage` 这个老入口继续可用（别的页面类走下面的模块级
# __getattr__ 懒解析）。
from pages.overview import OverviewPage        # noqa: F401
# 工具中心 7 格的纯数据（零 import）：建搜索索引要用，但它不是 pages.hub。
from pages.hub_tools import TOOLS as HUB_TOOLS

# ---- 其余 25 个页面模块：**懒 import**（1.6 / R06）-----------------------------
# 老写法是 25 条 `from pages.x import XxxPage`，实测 133ms，全花在"解析模块 +
# 执行模块体"上；而用户启动后第一眼只看概览页，其余 25 页绝大多数一次都不进。
#
# 现在 `MainWindow.NAV` 的第三项存的是 "模块:类名" 字符串，
# `MainWindow._resolve_page_cls(key)` 在**第一次真正要进这一页**时才解析。
#
# ⚠️ `pages/*.py` 顶层除 docstring 外没有任何副作用（已用 AST 逐文件核对：
#    只有 import / def / class / 字面量赋值），所以"晚点 import"与"早点 import"
#    在功能上完全等价 —— 只是把成本挪到真正要用它的那一刻。
#
# ⚠️⚠️ 打包（PyInstaller）约束，改这里之前必读：
#    `importlib.import_module(变量)` 属于**静态分析看不见**的动态导入。如果这些
#    模块在源码里再也没有任何静态 import，PyInstaller 就不会把它们收进 PYZ，
#    打包版一切页就会 ImportError（源码态完全正常，最难查的一类）。所以文件末尾
#    有 `_pi_static_imports()`：一份**永不执行**的字面量 import 清单，只为让
#    PyInstaller 的字节码扫描（它会递归进嵌套函数体）能把 26 个页面都打进包。
#    删掉那段 = 打包版所有页面全废（一点侧栏就 ImportError）。WinToolbox.spec 的
#    hiddenimports 是空的，这是唯一的静态线索。

import ui_icons as _UI
from search import SearchBox, build_index, SEARCH_EXTRA

SP.mark("app_imported")         # 埋点：app 侧模块全部就位（惰性化后 ≈ 只到概览页）


def _pi_static_imports():
    """PyInstaller 静态分析专用的**死代码**：本函数永不被调用。

    为什么存在：页面模块改成 `importlib.import_module("pages.x")` 之后，
    PyInstaller 的字节码扫描看不到"变量形式的导入"，这些模块就不会被打进 PYZ，
    打包版一点侧栏就 ImportError。PyInstaller 会递归扫描嵌套函数的字节码
    （`modulegraph.util.iterate_instructions` 会遍历 `co_consts` 里的 code 对象），
    所以写在函数体里、永不执行的 import 依然能被它发现。

    ⚠️ 所以：**不要因为"看起来是死代码"就删掉这个函数**；新增页面时也别忘了
    在这里补一行（`WinToolbox.spec` 的 hiddenimports 是空的，这是唯一线索）。
    名字以 `_pi_` 开头，一眼能看出是给打包工具看的。
    """
    import pages.optimize          # noqa: F401
    import pages.cputune           # noqa: F401
    import pages.power             # noqa: F401
    import pages.gpu               # noqa: F401
    import pages.software          # noqa: F401
    import pages.startup           # noqa: F401
    import pages.performance       # noqa: F401
    import pages.network           # noqa: F401
    import pages.netinfo           # noqa: F401
    import pages.dns               # noqa: F401
    import pages.ports             # noqa: F401
    import pages.cleanup           # noqa: F401
    import pages.tools             # noqa: F401
    import pages.hub               # noqa: F401
    import pages.probe             # noqa: F401
    import pages.regtool           # noqa: F401
    import pages.systool           # noqa: F401
    import pages.policies          # noqa: F401
    import pages.unlock            # noqa: F401
    import pages.healthcheck       # noqa: F401
    import pages.contextmenu       # noqa: F401
    import pages.deepclean         # noqa: F401
    import pages.driveruninstall   # noqa: F401
    import pages.oem               # noqa: F401
    import pages.inspect           # noqa: F401
    import pages.undocenter        # noqa: F401
    import pages.clipboard         # noqa: F401
    import pages.snapshot          # noqa: F401  1.7 系统快照
    import pages.sysrepair         # noqa: F401  1.7 系统修复
    import pages.anticheat         # noqa: F401  1.7 反作弊
    import pages.floatpage         # noqa: F401  1.7 桌面悬浮窗设置页
    import pages.syshub            # noqa: F401  1.7 系统调试大类入口
    import pages.piles             # noqa: F401  1.7 其余 4 个大类入口（硬/网/安/软）
    import pages.settings          # noqa: F401
    import pages.autocards         # noqa: F401  1.8 设置页两张新卡（规则库更新 / 定时自动化）
    import pages.trenddlg         # noqa: F401  1.8 历史趋势窗口
    import floatwin                # noqa: F401  1.7 悬浮窗（app 里是函数内 import）






# 设置持久化（退出自动保存 / 启动自动恢复 / 手动导入导出）
# 1.4 及更早版本把设置放在程序根目录；`migrate_legacy_layout()` 会搬过来，
# 万一搬失败（只读介质等）这里仍能读到旧文件 —— 绝不能因为搬家丢了配置。






# 启动模式
# 已移除「管理员/普通模式」选择对话框：现在启动即提权并以管理员模式运行。
# 若需要只读模式排障，可用命令行参数 --normal-mode（内部用）。


# 提权后由子进程带上这个哨兵：万一「runas 报告成功但子进程仍非管理员」（极端
# 环境），没有它就会无限重启自己、疯狂弹 UAC。哨兵保证最多只提权一次。
# 行右键菜单实现留在 ui_kit / ui_base，这里启动时注入（解耦）
set_row_menu_hook(_row_menu)


_ELEVATED_FLAG = "--wtb-elevated"


def choose_mode(argv):
    """恒返回 'admin'：已取消普通/管理员模式选择，启动即提权。
    """
    if "--normal-mode" in argv:
        return "normal"
    return "admin"


def relaunch_as_admin():
    """以管理员身份重启自己（UAC 由系统弹出）。
    调用方应**继续以当前权限运行**并降级为普通模式 —— 绝不能静默退出，
    否则用户看到的现象是"双击了但软件打不开"。

    """
    import ctypes
    if getattr(sys, "frozen", False):
        exe, extra = sys.executable, []            # 打包版：exe 自己就是入口
    else:
        exe, extra = sys.executable, [os.path.abspath(sys.argv[0])]  # python app.py
    args = [a for a in sys.argv[1:]
            if a not in ("--admin-mode", "--normal-mode", _ELEVATED_FLAG)]
    # 参数逐项加引号，避免路径含空格被拆断；末尾补哨兵（子进程见它不再二次提权）
    parts = " ".join('"%s"' % a if " " in a else a
                     for a in (extra + args + [_ELEVATED_FLAG]))
    try:
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, parts, None, 1)
    except Exception as e:
        QMessageBox.critical(None, "提权失败", "无法请求管理员权限：\n%s" % e)
        return False
    # ShellExecuteW 返回值 <=32 表示失败（5 = 用户取消 / 拒绝提权）
    return int(rc) > 32


# ---------------- 程序图标（按 exe 路径取系统图标，全局缓存） ----------------






# btn 已搬到 ui_kit.py（见文件顶部 import）




# 无边框圆角窗口（问题6）
class MainWindow(FramelessWindow):
    # ⚠️ 三个不能变的语义（1.6 惰性加载的前提，改动前先读）：
    #   1. **仍是 3 元组** `(key, 标题, 第三项)`，长度不变。测试按
    #      `[k for k, _, _ in win.NAV]` 解包（audit_features.py 有多处）。
    #   2. **stack 下标 ↔ NAV 下标一一对应**：`goto()` 用 `enumerate(NAV)` 找
    #      index，然后 `stack.setCurrentIndex(i)`；少一项/错一位整列侧栏就串页。
    #   3. **第三项只是"值的类型"变了**：从"类对象"变成 "模块:类名" 字符串
    #      （`pages.optimize:OptimizePage`）。`self._page_cls[key]` 这个**属性名
    #      保留**，存的东西换成 spec 字符串；解析结果另存 `self._page_cache`。
    #      这样 `goto()` 里 `is_first = page is None and key in self._page_cls`
    #      一个字都不用改。
    # ⚠️ NAV 的顺序 = 侧栏分组在页面上的先后顺序（分组必须连续，见下方 NAV_GROUPS）。
    # 2026-12-31 方案 B（用户要求「剩下的依次排版」）：侧栏收拢为 **6 个「一摞」大类** ——
    #   概览 → 硬件与性能 / 系统调试 / 清理与诊断 / 网络 / 系统与安全 / 软件与启动 → 设置
    # 大类页进 NAV 且不进 HIDDEN_NAV（侧栏可见）；它的子页仍留在 NAV、但加进 HIDDEN_NAV
    # （侧栏跳过、stack 下标不错位），由 HUB_OF 挂回所属大类。
    # 每页 key / 标题 / spec 一个字没改，只调了排列与可见性。
    NAV = [("overview", "概览", "pages.overview:OverviewPage"),
           # ---- 硬件与性能（hardhub + 7 个子页）----
           ("hardhub", "硬件与性能", "pages.piles:HardHubPage"),
           ("cputune", "CPU 调试", "pages.cputune:CpuTunePage"),
           ("power", "电源管理", "pages.power:PowerPage"),
           ("gpu", "显卡伪装", "pages.gpu:GpuPage"),
           ("performance", "内存与性能", "pages.performance:PerfPage"),
           ("inspect", "验机", "pages.inspect:InspectPage"),
           ("oem", "OEM 信息", "pages.oem:OemPage"),
           ("float", "桌面悬浮窗", "pages.floatpage:FloatPage"),
           # ---- 系统调试（syshub + 5 个子页）----
           ("syshub", "系统调试", "pages.syshub:SysHubPage"),
           ("optimize", "系统优化", "pages.optimize:OptimizePage"),
           ("healthcheck", "体检", "pages.healthcheck:HealthCheckPage"),
           # ---- 清理与诊断（hub + 10 个子页）----
           ("hub", "清理与诊断", "pages.hub:ToolHubPage"),
           ("cleanup", "垃圾清理", "pages.cleanup:CleanupPage"),
           ("regtool", "注册表清理", "pages.regtool:RegistryToolsPage"),
           ("systool", "系统组件", "pages.systool:SysToolsPage"),
           ("policies", "策略诊断", "pages.policies:PoliciesPage"),
           ("unlock", "文件解锁", "pages.unlock:UnlockPage"),
           ("deepclean", "深度清理", "pages.deepclean:DeepCleanPage"),
           ("snapshot", "系统快照", "pages.snapshot:SnapshotPage"),
           ("undocenter", "撤销中心", "pages.undocenter:UndoCenterPage"),
           ("sysrepair", "系统修复", "pages.sysrepair:SysRepairPage"),
           ("contextmenu", "右键菜单", "pages.contextmenu:ContextMenuPage"),
           ("driveruninstall", "驱动卸载", "pages.driveruninstall:DriverUninstallPage"),
           # ---- 网络（nethub + 4 个子页）----
           ("nethub", "网络", "pages.piles:NetHubPage"),
           ("network", "网络修复", "pages.network:NetworkPage"),
           ("netinfo", "网络信息", "pages.netinfo:NetInfoPage"),
           ("dns", "DNS 检测", "pages.dns:DNSPage"),
           ("ports", "端口与连接", "pages.ports:PortsPage"),
           # ---- 系统与安全（safehub + 4 个子页）----
           ("safehub", "系统与安全", "pages.piles:SafeHubPage"),
           ("anticheat", "反作弊", "pages.anticheat:AntiCheatPage"),
           ("clipboard", "剪贴板历史", "pages.clipboard:ClipboardPage"),
           ("tools", "磁盘工具", "pages.tools:DiskToolsPage"),
           ("probe", "功能自检", "pages.probe:FeatureProbePage"),
           # ---- 软件与启动（apphub + 2 个子页）----
           ("apphub", "软件与启动", "pages.piles:AppHubPage"),
           ("software", "软件管理", "pages.software:SoftwarePage"),
           ("startup", "启动与服务", "pages.startup:StartupPage"),
           ("settings", "设置", "pages.settings:SettingsPage")]


    # 这些页**不单独占侧栏一项**（侧栏只露它所属的大类页）。
    # ⚠️ 但它们**必须留在 NAV 里**：stack 的下标与 NAV 下标一一对应
    # （侧栏按钮 id → stack 页），`goto(key)` 也是按 NAV 找目标页的。
    # 所以做法是「保留在 NAV、建侧栏按钮时跳过」，而不是从 NAV 删掉。
    # 侧栏分组标题：只在「该组第一项」前插一个小标题（不占按钮位、不进 QButtonGroup）。
    # 注意：**同一组的 key 必须在 NAV 里连续**，否则同一个标题会重复出现。
    NAV_GROUPS = {
        "overview": "",            # 概览单独置顶，不加标题
        "hardhub": "硬件与性能",
        "cputune": "硬件与性能", "power": "硬件与性能", "gpu": "硬件与性能",
        "performance": "硬件与性能", "inspect": "硬件与性能", "oem": "硬件与性能",
        "float": "硬件与性能",
        "syshub": "系统调试",
        "optimize": "维护与修复", "healthcheck": "维护与修复", "hub": "维护与修复",
        "deepclean": "维护与修复", "snapshot": "维护与修复", "undocenter": "维护与修复",
        "sysrepair": "维护与修复", "contextmenu": "维护与修复",
        "driveruninstall": "维护与修复",
        "nethub": "网络",
        "network": "网络", "netinfo": "网络", "dns": "网络", "ports": "网络",
        "safehub": "系统与安全",
        "anticheat": "系统与安全", "clipboard": "系统与安全",
        "tools": "系统与安全", "probe": "系统与安全",
        "apphub": "软件与启动",
        "software": "软件与启动", "startup": "软件与启动",
        "settings": "",            # 设置单独置底
    }

    # 侧栏方案 B（2026-12-31）：6 个「一摞」大类全进常用区（概览 + 6 摞 + 设置 = 8 行）：
    #   · 隐藏子页不再占侧栏；某个大类被取消置顶时才会落回分组（默认展开）；
    #   · 只有 settings 里**没有** nav_pinned / nav_collapsed 两个键时才用这里的默认；
    #     用户改过一次（哪怕改成空列表）就按 settings 走，老配置不会被覆盖。
    NAV_PINNED = ("hardhub", "syshub", "hub", "nethub", "safehub", "apphub")
    NAV_PIN_MAX = 8
    NAV_COLLAPSED = ()

    # 不进侧栏的页：6 个大类下共 30 个子页（全部仍留在 NAV 里保证 stack 下标对齐）
    HIDDEN_NAV = ("cleanup", "regtool", "systool", "policies", "unlock",
                  "optimize", "healthcheck", "snapshot", "undocenter", "sysrepair",
                  "cputune", "power", "gpu", "performance", "inspect", "oem",
                  "float",
                  "deepclean", "contextmenu", "driveruninstall",
                  "network", "netinfo", "dns", "ports",
                  "anticheat", "clipboard", "tools", "probe",
                  "software", "startup")
    HUB_KEY = "hub"
    # 从隐藏页进去时侧栏高亮停在哪（否则会出现「没有任何一项高亮」的空状态）
    HUB_OF = {"cleanup": "hub", "regtool": "hub",
              "systool": "hub", "policies": "hub", "unlock": "hub",
              "deepclean": "hub", "contextmenu": "hub", "driveruninstall": "hub",
              "optimize": "syshub", "healthcheck": "syshub",
              "snapshot": "syshub", "undocenter": "syshub",
              "sysrepair": "syshub",
              "cputune": "hardhub", "power": "hardhub", "gpu": "hardhub",
              "performance": "hardhub", "inspect": "hardhub", "oem": "hardhub",
              "float": "hardhub",
              "network": "nethub", "netinfo": "nethub", "dns": "nethub",
              "ports": "nethub",
              "anticheat": "safehub", "clipboard": "safehub",
              "tools": "safehub", "probe": "safehub",
              "software": "apphub", "startup": "apphub"}
    # 老配置迁移（2026-12-31）：置顶列表里可能还存着已收进大类的 key →
    # 自动折叠到所属大类，免得升级后常用区凭空少几项。
    PIN_ALIAS = {"optimize": "syshub", "healthcheck": "syshub",
                 "snapshot": "syshub", "undocenter": "syshub",
                 "sysrepair": "syshub",
                 "cleanup": "hub", "regtool": "hub", "systool": "hub",
                 "policies": "hub", "unlock": "hub",
                 "deepclean": "hub", "contextmenu": "hub",
                 "driveruninstall": "hub",
                 "cputune": "hardhub", "power": "hardhub", "gpu": "hardhub",
                 "performance": "hardhub", "inspect": "hardhub",
                 "oem": "hardhub", "float": "hardhub",
                 "network": "nethub", "netinfo": "nethub", "dns": "nethub",
                 "ports": "nethub",
                 "anticheat": "safehub", "clipboard": "safehub",
                 "tools": "safehub", "probe": "safehub",
                 "software": "apphub", "startup": "apphub"}

    # 窄屏侧栏（<900px）用的 2 字缩写：64px 宽只放得下两个字，全名进 tooltip
    NAV_SHORT = {
        "overview": "概览", "optimize": "优化", "cputune": "CPU",
        "power": "电源", "gpu": "显卡", "software": "软件",
        "startup": "启动", "performance": "内存", "network": "网络",
        "netinfo": "信息", "dns": "DNS", "ports": "端口", "tools": "磁盘", "hub": "诊断",
        "regtool": "注册", "systool": "组件", "policies": "策略",
        "unlock": "解锁", "probe": "自检", "settings": "设置",
        "healthcheck": "体检", "contextmenu": "右键", "deepclean": "深清",
        "driveruninstall": "驱动", "oem": "OEM", "inspect": "验机", "undocenter": "撤销",
        "clipboard": "剪贴",
        "snapshot": "快照",
        "sysrepair": "修复",
        "anticheat": "AC",
        "float": "悬浮",
        "syshub": "调试",
        "hardhub": "硬件", "nethub": "网络", "safehub": "安全", "apphub": "软件",
    }

    # 侧栏域色（v1.6 阶段 B）：每项**选中时**左侧竖条与淡底用本域专属色。
    # 颜色名全是 theme.py 调色板里真有的令牌（审计守着存在性），空串 = 默认主题色。
    # 只影响外观，不新增/删除侧栏项，NAV 下标对齐不受影响。
    NAV_DOMAINS = {
        "overview": "",            # 概览用默认主题蓝
        "optimize": "OK",
        "cputune": "ACCENT_CPU", "power": "WARN", "gpu": "ACCENT_GPU",
        "software": "ACCENT_MEM", "startup": "ACCENT_MEM",
        "performance": "ACCENT_MEM",
        "network": "ACCENT_NET", "netinfo": "ACCENT_NET", "dns": "ACCENT_NET",
        "healthcheck": "OK", "contextmenu": "ACCENT_MEM",
        "deepclean": "ACCENT_DISK", "driveruninstall": "ACCENT_GPU", "oem": "ACCENT_GPU",
        "inspect": "OK", "undocenter": "WARN",
        "clipboard": "OK",
        "snapshot": "OK",
        "sysrepair": "OK",
        "anticheat": "ERR",
        "float": "OK",
        "tools": "ACCENT_DISK", "hub": "OK", "probe": "OK",
        "syshub": "OK",
        "hardhub": "ACCENT_CPU", "nethub": "ACCENT_NET",
        "safehub": "ERR", "apphub": "ACCENT_MEM",
        "settings": "",
    }

    # 侧栏图标映射：NAV key → ui_icons 里的图标名（没有条目/名字不存在 → 退回域色圆点）
    # NAV key 和图标名不总一致：optimize 用齿轮、netinfo 用网卡列表（browser）、
    # dns 用放大镜、settings 用滑块 —— 记住这几个别硬套同名。
    _NAV_ICON = {
        "overview": "overview", "optimize": "gear", "cputune": "chip",
        "power": "power", "gpu": "gpu", "software": "software",
        "startup": "startup", "performance": "performance",
        "network": "network", "netinfo": "browser", "dns": "search", "ports": "ports",
        "cleanup": "cleanup", "tools": "tools", "hub": "hub",
        "regtool": "regtool", "systool": "systool", "policies": "policies",
        "unlock": "unlock", "probe": "probe", "settings": "settings",
        "healthcheck": "goal", "contextmenu": "regtool",
        "deepclean": "cleanup", "driveruninstall": "gpu", "oem": "system",
        "inspect": "goal",          # 目标/体检语义
        "undocenter": "update",     # 环形箭头：正好的"还原"语义，不新画图标
        "clipboard": "clipboard",
        "snapshot": "goal",         # 目标/存档语义
        "sysrepair": "update",      # 环形箭头：修复/更新语义
        "anticheat": "policies",    # 盾牌：反作弊服务
        "float": "performance",     # 悬浮窗 = 实时性能监测
        "syshub": "gear",           # 齿轮：系统调试大类
        "hardhub": "tools",         # 硬件与性能大类
        "nethub": "network",        # 网络大类
        "safehub": "policies",      # 系统与安全大类（盾牌）
        "apphub": "software",       # 软件与启动大类
    }

    def __init__(self, settings=None, admin_mode=False, dark=False, sysinfo=None):
        super().__init__()
        self.admin_mode = admin_mode
        _st = settings if settings is not None else {}
        # 主题模式：system（跟随系统）/ light / dark。
        # 旧版只有一个 dark 布尔键，这里做向后兼容 —— 没写 theme 就按它推。
        self.theme_mode = _st.get("theme") or ("dark" if dark else "light")
        self.dark = T.resolve_dark(self.theme_mode, fallback=bool(dark))
        # 主题色："" = 跟随系统强调色。必须在 _apply_qss 之前写入全局状态。
        self.accent = _st.get("accent") or ""
        T.set_accent(self.accent)
        self.sysinfo = sysinfo or probe_system_info()
        # 字号固定跟随系统缩放，不再随窗口面积变化（避免缩放后文字显示不全）
        self.scale = 1.0
        self.font_base = self.sysinfo["font_base"]
        self.setWindowTitle("%s v%s" % (APP_NAME, APP_VER))
        # 固定窗口尺寸：自动适配屏幕可用区域（逻辑像素，Qt 按系统缩放渲染）
        sg = QApplication.primaryScreen().availableGeometry()
        self._base_w = min(self._base_w_for(sg.width()), int(sg.width() * 0.86))
        self._base_h = min(self._base_h_for(sg.height()), int(sg.height() * 0.88))
        # 再夹一道「可用区 - 16px」：比例算出来的值在高 DPI（逻辑可用区变小）下可能
        # 顶满整屏，加上窗口边框/阴影就会越界 —— 越界时右侧内容整块在屏幕外，
        # 用户只看到半个界面（截图里右侧被裁的卡片与一串 "#" 就是这个）。
        self._base_w = max(640, min(self._base_w, sg.width() - 16))
        self._base_h = max(480, min(self._base_h, sg.height() - 16))
        # 优先用上次退出时的尺寸与位置（`_quit_now` 里存的）。⚠️ 位置必须落在**某个**
        # 屏幕内 —— 换外接屏 / 改分辨率之后，旧坐标可能整块在画面外，恢复过去就找不着窗口。
        _win = _st.get("window") or {}
        try:
            _w = int(_win.get("w") or 0)
            _h = int(_win.get("h") or 0)
            _x = int(_win.get("x") or 0)
            _y = int(_win.get("y") or 0)
        except (TypeError, ValueError):
            _w = _h = _x = _y = 0
        _restored = False
        if _w >= 760 and _h >= 540:
            # 上次的**尺寸**也要夹回当前屏幕可用区：换屏 / 改分辨率 / 改缩放之后，
            # 旧尺寸可能比现在的可用区还大（例如 1920×1080@100% 上存的 1280×780，
            # 换到 1920×1080@150%（逻辑 1280×688）就装不下了），照搬会让窗口
            # 比屏幕大 → 右侧和底部内容在屏幕外。
            _scr = next(
                (s.availableGeometry() for s in QApplication.screens()
                 if s.availableGeometry().contains(QRect(_x, _y, 1, 1))), sg)
            _w = max(760, min(_w, _scr.width() - 16))
            _h = max(540, min(_h, _scr.height() - 16))
            self._base_w, self._base_h = _w, _h
            self.resize(_w, _h)
            # 位置夹回可用区（拔掉外接屏的经典情况：旧坐标整块在画面外）
            _x = min(max(_x, _scr.x()), _scr.x() + max(0, _scr.width() - _w))
            _y = min(max(_y, _scr.y()), _scr.y() + max(0, _scr.height() - _h))
            self.move(_x, _y)
            _restored = True
        if not _restored:
            self.resize(self._base_w, self._base_h)
        self.setMinimumSize(min(760, self._base_w), min(540, self._base_h))
        self.setWindowIcon(self._make_icon())
        self.settings = _st
        self._closing = False
        self._mon_paused = None   # None=未判定；窗口不可见时 True（后台监测已停）
        self._is_max = False
        self._float = None        # 悬浮状态窗（首次打开或托盘勾选时惰性创建）
        self._act_float = None
        self._init_tray()
        # 悬浮窗延迟 1.8s 再建：不拖慢启动；上次开着就自动打开
        QTimer.singleShot(1800, self._maybe_show_float)
        # 上次异常退出（crash.log 有新内容）→ 4.5s 后提示导出诊断包（只提示一次）
        QTimer.singleShot(4500, self._maybe_prompt_crash)
        # 非管理员启动（源码 / 提权被拒 / 哨兵进程）→ 窗口出来后弹一次「是否以管理员身份重启」
        QTimer.singleShot(900, self._maybe_prompt_admin)
        # 快捷键：F5 = 真重读当前页（on_refresh → reload，不回放缓存）；
        # Ctrl+F = 聚焦本页第一个可见搜索框；Esc = 二级页返回大类（其它页不抢 Esc，
        # 免得和对话框 / 编辑框的 Esc 语义打架）
        QShortcut(QKeySequence("F5"), self, activated=self.on_refresh)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_search)
        QShortcut(QKeySequence("Esc"), self, activated=self._esc_back)
        # 电源计划快捷键（C10）：Ctrl+Alt+1/2/3 切第 1/2/3 个计划（按计划列表顺序）
        for _i in range(3):
            QShortcut(QKeySequence("Ctrl+Alt+%d" % (_i + 1)), self,
                      activated=lambda _i=_i: self._switch_plan_idx(_i))

        # 外壳（圆角卡片）
        shell = QFrame()
        shell.setObjectName("Shell")
        self.setCentralWidget(shell)
        outer = QVBoxLayout(shell)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- 自绘标题栏 ----
        # 标题栏与按钮尺寸用**逻辑像素**，不再乘系统 DPI 缩放。
        # ⚠️ 曾经 `_bs = sysinfo["scale"]`：QSS 里的 px 是逻辑像素，Qt 已按 dpr 把
        #    44px 画成 66 物理像素，再乘 1.5 就是双重放大 —— 150% 屏上标题栏 66 逻辑
        #    px（=99 物理）、侧栏 342 逻辑 px（占 1/3 屏宽），右侧内容被挤出窗口。
        #    这也是用户截图「UI 缩放不对、右侧溢出/文字被遮」的直接原因之一。
        _bs = 1.0
        _btn_w = max(34, int(42 * _bs))
        _btn_h = max(24, int(30 * _bs))
        tb = QWidget()
        tb.setObjectName("TitleBar")
        tb.setFixedHeight(max(32, int(44 * _bs)))
        tbl = QHBoxLayout(tb)
        tbl.setContentsMargins(16, 0, 8, 0)
        tbl.setSpacing(8)
        ticon = QLabel()
        ticon.setPixmap(self.windowIcon().pixmap(20, 20))
        self._title_icon = ticon          # 换主题色后要重画，见 _refresh_skin
        tbl.addWidget(ticon)
        ttext = QLabel("%s v%s" % (APP_NAME, APP_VER))
        ttext.setObjectName("TitleText")
        tbl.addWidget(ttext)
        tbl.addStretch(1)
        # 全局搜索（标题栏）：静态索引启动构建一次，输入直达对应页面
        # TOOLS 来自 pages/hub_tools.py（纯数据、零 import）—— 老代码这里写的是
        # `ToolHubPage.TOOLS`，那会为了 7 行字面量把 pages.hub + pages.dialogs
        # 整条链在启动期拉进来。`ToolHubPage.TOOLS` 这个类属性仍然存在（hub.py 里
        # `from pages.hub_tools import TOOLS`），三条审计断言照旧。
        self.search = SearchBox(self, build_index(self.NAV, HUB_TOOLS,
                                                  SEARCH_EXTRA))
        self.search.setToolTip("搜索功能：输入关键词直达对应页面（电源 / DNS / 蓝屏…）")
        tbl.addWidget(self.search)
        self.btn_theme = QPushButton("🌙" if not self.dark else "☀")
        self.btn_theme.setObjectName("TitleBtn")
        self.btn_theme.setToolTip("切换浅色 / 深色主题")
        self.btn_theme.setFixedSize(_btn_w, _btn_h)
        self.btn_theme.clicked.connect(self.toggle_theme)
        tbl.addWidget(self.btn_theme)
        b_min = QPushButton("—")
        b_min.setObjectName("TitleBtn")
        b_min.clicked.connect(lambda: self.showMinimized())
        self.btn_full = QPushButton("□")
        self.btn_full.setObjectName("TitleBtn")
        self.btn_full.setToolTip("最大化 / 还原（保留任务栏）")
        self.btn_full.clicked.connect(self.toggle_maximized)
        b_cls = QPushButton("✕")
        b_cls.setObjectName("TitleBtnClose")
        b_cls.clicked.connect(self.close)
        for b in (b_min, self.btn_full, b_cls):
            b.setFixedSize(_btn_w, _btn_h)
            tbl.addWidget(b)
        outer.addWidget(tb)

        # ---- 主体 ----
        body = QWidget()
        h = QHBoxLayout(body); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(0)
        outer.addWidget(body, 1)

        nav = QFrame(); nav.setObjectName("Nav")
        self._nav_w_wide = max(190, int(252 * _bs))
        self._nav_w_narrow = max(58, int(64 * _bs))
        self._nav_w_rail = max(52, int(60 * _bs))   # 手动折叠为图标栏的宽度
        nav.setFixedWidth(self._nav_w_wide)
        self._nav = nav
        self._nav_btns = []        # [(key, 按钮, 原名)] —— 窄屏时换成 2 字缩写
        self._nav_group_lbs = []   # 分组小标题（窄屏隐藏）
        self._nav_compact = False
        self._nav_auto_compact = False
        self._nav_rail = bool((self.settings or {}).get("nav_rail"))   # 手动折叠（存 settings）
        self._nav_mode = None      # "wide" | "compact" | "rail"
        self._nav_groups = {}      # R16：组名 -> {"btn": 组标题, "keys": [key,...]}
        self._nav_items = []       # R16：侧栏项顺序 [("g", 组名) | ("b", key)]
        self._nav_btn_by_key = {}
        self._nav_pin_lb = None    # R16：「常用」置顶区标题（有置顶才显示）
        # ⚠️ 侧栏内容放进滚动区：15 个导航项 + 6 个分组标题 + 权限行，按 QSS 的
        #    padding(9+9)+14px 字，最小高度要 ~820px；而 150% 缩放的 1080p 屏上
        #    最大化窗口只有 ~615px 可用。不滚的话 QVBoxLayout 会把按钮压到 24px，
        #    文字区不足 8px → 导航项文字被裁成半截、看着像「重叠」（用户反馈的
        #    「底部文字被遮挡/重叠」）。滚动条比截字好，且窗口够高时它不出现。
        _nav_scroll = QScrollArea()
        _nav_scroll.setObjectName("NavScroll")
        _nav_scroll.setWidgetResizable(True)
        _nav_scroll.setFrameShape(QFrame.NoFrame)
        _nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        _nav_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        _nav_scroll.viewport().setObjectName("NavViewport")
        _nav_scroll.viewport().setAttribute(Qt.WA_StyledBackground, True)
        _nav_body = QWidget(); _nav_body.setObjectName("NavBody")
        _nav_body.setAttribute(Qt.WA_StyledBackground, True)
        _nav_scroll.setWidget(_nav_body)
        _nav_lay = QVBoxLayout(nav)
        _nav_lay.setContentsMargins(0, 0, 0, 0); _nav_lay.setSpacing(0)
        _nav_lay.addWidget(_nav_scroll)
        self._nav_scroll = _nav_scroll
        nv = QVBoxLayout(_nav_body)
        nv.setContentsMargins(10, 12, 10, 12); nv.setSpacing(2)
        brand = QHBoxLayout(); brand.setSpacing(10)
        logo = QLabel("W"); logo.setObjectName("Logo")
        bt = QVBoxLayout(); bt.setSpacing(0)
        t1 = QLabel(APP_NAME); t1.setObjectName("Brand")
        t2 = QLabel("v" + APP_VER); t2.setObjectName("BrandSub")
        bt.addWidget(t1); bt.addWidget(t2)
        brand.addWidget(logo); brand.addLayout(bt); brand.addStretch(1)
        bw = QWidget(); bw.setLayout(brand)
        self._brand_w = bw
        self._brand_texts = (t1, t2)
        # 顶部行：≡ 折叠/展开（任务管理器风格：按钮在这一栏的头上，而不是标题栏）
        self._nav_top_row = QHBoxLayout()
        self._nav_top_row.setContentsMargins(0, 0, 0, 0)
        self._nav_top_row.setSpacing(0)
        self._nav_top_row.addStretch(0)                     # 0：窄栏时变 1 → ≡ 居中
        self.btn_nav_toggle = QPushButton()
        self.btn_nav_toggle.setObjectName("NavToggleBtn")
        self.btn_nav_toggle.setFixedSize(30, 30)
        self.btn_nav_toggle.setIconSize(QSize(16, 16))
        self.btn_nav_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_nav_toggle.setToolTip("折叠为图标栏（只留图标）")
        self.btn_nav_toggle.clicked.connect(self._nav_toggle_rail)
        self.btn_nav_toggle.setIcon(self._nav_toggle_icon())
        self._nav_top_row.addWidget(self.btn_nav_toggle)    # 1
        self._nav_top_row.addStretch(1)                     # 2
        self._nav_top_w = QWidget()
        self._nav_top_w.setObjectName("NavTop")
        self._nav_top_w.setLayout(self._nav_top_row)
        nv.addWidget(self._nav_top_w)                       # 0（≡ 折叠按钮；参考 A 收起隐藏）
        self._nav_top_w.setVisible(False)
        nv.addWidget(bw)                                    # 1（品牌块；参考 A 移到侧栏底部用户块 → 顶部隐藏）
        nv.addSpacing(6)                                    # 2
        # R16：「常用」置顶区标题（有置顶项时才入布局显示）
        self._nav_pin_lb = QLabel("常用")
        self._nav_pin_lb.setObjectName("NavGroup")
        self._nav_pin_lb.setVisible(False)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.stack = QStackedWidget()
        self.pages = {}
        self.scrolls = {}
        # key -> "模块:类名" 的 spec 字符串（惰性加载）。**属性名不改**：
        # goto() 里 `key in self._page_cls` 这行原样保留。
        self._page_cls = {}
        # key -> 真正解析出来的类对象（`_resolve_page_cls` 的缓存，见该函数）
        self._page_cache = {}
        _prev_g = None
        for i, (key, name, spec) in enumerate(self.NAV):
            if key not in self.HIDDEN_NAV:
                # 分组标题只在组内首项前插一次；空标题的组（概览 / 设置）不插
                # R16：组标题改为可点击按钮 → 折叠 / 展开该组（状态存 settings）
                _g = self.NAV_GROUPS.get(key) or ""
                if _g and _g != _prev_g:
                    _gl = QPushButton("▾ " + _g)
                    _gl.setObjectName("NavGroupBtn")
                    _gl.setCursor(Qt.PointingHandCursor)
                    _gl.setToolTip("点击折叠 / 展开「%s」组" % _g)
                    _gl.clicked.connect(
                        lambda _c=False, _gn=_g: self._nav_toggle_group(_gn))
                    nv.addWidget(_gl)
                    self._nav_group_lbs.append(_gl)
                    self._nav_groups[_g] = {"btn": _gl, "keys": []}
                    self._nav_items.append(("g", _g))
                _prev_g = _g
                b = QPushButton(name)
                b.setObjectName("NavItem")
                b.setCheckable(True)
                # 域色：QSS 按 [domain="…"] 选择器给选中态换竖条/淡底颜色
                _dom = self.NAV_DOMAINS.get(key)
                if _dom:
                    b.setProperty("domain", _dom)
                    # 参考 A（2027-01-02）：侧栏纯文字，不再给导航按钮画图标
                    # （_nav_icon 方法保留，设置页/其它地方仍可能引用）
                b.setCursor(Qt.PointingHandCursor)
                # 按钮 id = NAV 下标（跳过隐藏项后 id 不连续，QButtonGroup 允许）
                self.group.addButton(b, i)
                nv.addWidget(b)
                self._nav_btns.append((key, b, name))
                # R16：记录分组归属 + 右键「固定到顶部 / 取消固定」
                self._nav_btn_by_key[key] = b
                self._nav_items.append(("b", key))
                if _g and _g in self._nav_groups:
                    self._nav_groups[_g]["keys"].append(key)
                b.setContextMenuPolicy(Qt.CustomContextMenu)
                b.customContextMenuRequested.connect(
                    lambda pos, _k=key, _b=b: self._nav_ctx_menu(_k, _b, pos))
            # ⚠️ **懒建 + 懒 import**：老代码在这里直接 `cls(self)` 把 26 页控件全
            # 建出来（1.35s，启动 3s 的元凶）。1.5 已经改成"只记类名"；1.6 进一步
            # 把"记的类名"换成 spec 字符串，连页面模块的 import 都推迟到第一次进页。
            # `pages` 因此只含"进过的页"：`notify_changed` / `_quit_now` / 其它遍历
            # 天然只作用于已加载页 —— 正是想要的语义（没打开过的页没有状态要刷/要存）。
            self._page_cls[key] = spec
            # 每个页面套滚动区：窗口变小时内容保持自然尺寸，超出部分滚动，
            # 避免布局把标签压到 0 高度导致文字消失（窗口缩放适配的关键）
            sa = QScrollArea()
            sa.setObjectName("PageScroll")
            sa.setWidgetResizable(True)
            sa.setFrameShape(QFrame.NoFrame)
            sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            # 关键：viewport 也要吃 QSS 背景，否则露出 Qt 默认浅灰
            sa.viewport().setObjectName("PageViewport")
            sa.viewport().setAttribute(Qt.WA_StyledBackground, True)
            # 骨架屏：首次进页时那格滚动区里还什么都没建（重页要 100~240ms），
            # 空着就是"一整块白"。先摆两块占位卡，控件建好后
            # `QScrollArea.setWidget()` 会转移所有权并销毁旧骨架（Qt 文档明确）。
            sa.setWidget(page_skeleton(self.dark, name))
            self.scrolls[key] = sa
            self.stack.addWidget(sa)
        nv.addStretch(1)
        self.admin_lb = QLabel("权限检测中…"); self.admin_lb.setObjectName("Muted3")
        self.admin_lb.setWordWrap(True)
        nv.addWidget(self.admin_lb)
        # 参考 A：底部用户块（蓝色 W 圆 + WinToolbox / v1.8），点它弹出「任务栏右键同款」菜单
        self.admin_lb.setVisible(False)
        self._nav_user = QPushButton(); self._nav_user.setObjectName("NavUser")
        self._nav_user.setFlat(True)
        self._nav_user.setCursor(Qt.PointingHandCursor)
        self._nav_user.setToolTip("设置 / 显示悬浮窗 / 电源计划 / 退出")
        self._nav_user.clicked.connect(self._popup_user_menu)
        _uh = QHBoxLayout(self._nav_user)
        _uh.setContentsMargins(8, 8, 8, 8); _uh.setSpacing(10)
        _av = QLabel("W"); _av.setObjectName("NavAvatar")
        _av.setFixedSize(28, 28); _av.setAlignment(Qt.AlignCenter)
        _uv = QVBoxLayout(); _uv.setSpacing(0)
        _un = QLabel("WinToolbox"); _un.setObjectName("NavUserName")
        _uver = QLabel("v" + APP_VER); _uver.setObjectName("NavUserVer")
        _uv.addWidget(_un); _uv.addWidget(_uver)
        _uh.addWidget(_av); _uh.addLayout(_uv); _uh.addStretch(1)
        for _w in (_av, _un, _uver):
            _w.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._nav_user.setFixedHeight(46)   # QPushButton 的 sizeHint 不看内部 layout，得手动给高
        nv.addWidget(self._nav_user)
        self._nav_vbox = nv                 # R16：重排/折叠要用
        self._nav_dyn_at = 3                # 动态区起点：0=顶行(≡隐藏) 1=品牌(隐藏) 2=间距（概览在最上）
        self._nav_apply_mode()
        h.addWidget(nav)

        right = AtmosphereArea(self)      # 内容区底：Mica 氛围层（所有页面共用）
        right.setAttribute(Qt.WA_StyledBackground, True)
        rv = QVBoxLayout(right); rv.setContentsMargins(0, 0, 0, 0); rv.setSpacing(0)
        top = QFrame(); top.setObjectName("TopBar"); top.setFixedHeight(58)
        self._topbar = top
        tv = QHBoxLayout(top); tv.setContentsMargins(20, 0, 20, 0); tv.setSpacing(10)
        # 二级页（从大类进去的）在这里给一个「← 返回 …」。
        # 放在顶部栏而不是各页自己加：一处实现，所有二级页（含以后新增的）都有，
        # 样式也统一；各页自己加迟早会漏一两个。
        self.btn_back_page = btn("← 返回", on_click=self.go_back)
        self.btn_back_page.setVisible(False)
        self.btn_back_page.setToolTip("回到上一个层级")
        tv.addWidget(self.btn_back_page)
        self.title_lb = QLabel("概览"); self.title_lb.setObjectName("PageTitle")
        # v1.6 阶段 B：页名下面一行小字面包屑（「硬件 › 电源管理」），
        # 让用户随时知道当前页属于哪个分类。goto() 里更新。
        self.crumb_lb = QLabel(""); self.crumb_lb.setObjectName("Muted3")
        _tw = QWidget(); _tv = QVBoxLayout(_tw)
        _tv.setContentsMargins(0, 0, 0, 0); _tv.setSpacing(0)
        _tv.addWidget(self.title_lb); _tv.addWidget(self.crumb_lb)
        tv.addWidget(_tw); tv.addStretch(1)
        # 全局操作进度条：卸载器 / 长扫描这类**给不出百分比**的外部过程，用不定模式
        # （range 0,0，色块来回滚动）表示"真的在跑"；配合 spinner 里的秒数一起看。
        # 只有静态文字时，用户会以为卡死 —— 这是本次反馈的核心。
        self.pb_busy = QProgressBar()
        self.pb_busy.setRange(0, 0)
        self.pb_busy.setTextVisible(False)
        self.pb_busy.setFixedSize(96, 6)
        self.pb_busy.setVisible(False)
        tv.addWidget(self.pb_busy)
        self.spinner = QLabel(""); self.spinner.setObjectName("Muted")
        tv.addWidget(self.spinner)
        self.pill_admin = pill("—", "")
        tv.addWidget(self.pill_admin)
        tv.addWidget(btn("刷新", on_click=self.on_refresh))
        rv.addWidget(top)
        rv.addWidget(self.stack, 1)
        h.addWidget(right, 1)

        # v1.6 阶段 B：底部状态条 —— 左侧动态信息（就绪/上次刷新），右侧常驻快捷键提示。
        # QSS 的 QStatusBar 样式早已预留（含底部圆角），这里第一次真正启用它。
        _sb = self.statusBar()
        _sb.setSizeGripEnabled(False)
        self.foot_lb = QLabel("就绪"); self.foot_lb.setObjectName("Muted3")
        _sb.addWidget(self.foot_lb)
        self._foot_tip = QLabel("F5 刷新 · Ctrl+F 搜索")
        self._foot_tip.setObjectName("Muted3")
        self._foot_tip_txt = self._foot_tip.text()   # 原文：窄窗口时从这里重新省略
        self._foot_raw = self.foot_lb.text()
        _sb.addPermanentWidget(self._foot_tip)
        # 状态条高度按**条内标签的实际字体**给足：QStatusBar 默认高度是按主窗口字体
        # 算的，而条内标签走 QSS 的 12px；高 DPI 下行高变大，文字底边会被状态条
        # 下沿切掉（用户截图里「状态栏文字被遮住」）。所以显式给一个下限。
        _sb.setMinimumHeight(max(26, self.foot_lb.fontMetrics().height() + 12))

        # 侧栏角标：**启动时实时扫描**，不再读 settings 里的旧结果。
        # 那个值语义上是「上次扫描/清理时的量」，不是「现在有多少待清理」——
        # 用户看到的就是「数字永远停在某天」。
        # 实际触发点在 main()（而不是这里）：回归测试会反复建窗口，
        # 若在 __init__ 里起预扫，每建一个窗口都拉起一轮磁盘扫描，干扰测试。
        self._junk_boot = None
        self._junk_boot_token = 0
        # 「本次运行」统计到的待清理量 —— 概览页指标卡、卡片悬停提示、体检报告
        # 的唯一数据源。形如 {"total": 字节数, "n": 目标项数, "cats": 分类数,
        # "ts": "HH:MM"}；None = 还没统计完（概览页要显示占位符，不能显示 0）。
        # ⚠️ 刻意与 settings["last_clean"] 分开：后者是「上一次扫描/清理」留下的
        # 历史记录（持久化在磁盘上），拿它当实时值就会「重启后数字还停在某天」。
        self._junk_live = None

        self.group.idClicked.connect(self.goto_index)

        self._admin_label()
        self._apply_qss()
        # 每次打开都从概览页开始（不恢复上次的页面）。
        # ⚠️ 但别在 __init__ 里同步 goto：概览页的雷达图/仪表/sparkline 是重控件，
        # 构建要 ~1.5s，全压在构造里 = 窗口 3 秒后才出现（实测 3.07s）。
        # 放到事件循环第一拍 —— 窗口先出来，内容随后填上。
        QTimer.singleShot(0, lambda: self.goto("overview"))
        # 预热：首帧出来 1.2s 后开始，每 80ms 只 import 一个还没进过的页面模块。
        # 目的是把"首次切页要解 PYZ + 执行模块体"的成本提前到用户还在看概览页时。
        # ⚠️ 只 import 不建控件（理由见 _prewarm_tick 的注释，那是硬约束）。
        #        用户可在设置页关掉（settings["prewarm"]=False，老机器怕抢 IO）。
        self._prewarm_done = False
        self._prewarm_timer = None
        if self.settings.get("prewarm", True):
            _pre = QTimer(self)
            _pre.setSingleShot(True)          # 单次 + 自己重排 → 不会堆积多个定时器
            _pre.timeout.connect(self._prewarm_tick)
            self._prewarm_timer = _pre
            _pre.start(1200)
        # 预热系统信息（首次要起一次 PowerShell，约 1.8s）：进概览页时立刻有内容
        Tasks.run(self, S.sys_basic, lambda *_: None,
                  on_fail=lambda *_: None)  # 刻意静默：预热，结果本就丢弃
        # 启动检查更新：延后 3.5s（让首屏那批请求先跑完），有新版才提示
        QTimer.singleShot(3500, self._startup_update_check)
        # 只读快照当前电源计划：**同步读一次注册表**（微秒级，不起进程），
        # 不是异步任务 —— 免得为了它多一个静默失败点。
        # 用途：运行期间若计划被换掉、又不是在本软件里点的切换，电源页会如实提示。
        try:
            self.plan_at_start = S.power_active_snapshot()
        except Exception:
            self.plan_at_start = None
        # 「跟随系统」时监听系统深浅色变化（事件驱动，无常驻轮询）
        self._watch_system_theme()
        self._sync_theme_controls()

    # ---------- 惰性加载：spec 字符串 → 页面类（唯一入口） ----------
    def _resolve_page_cls(self, key):
        """把 `NAV` 第三项的 "模块:类名" spec 解析成页面类（带缓存）。

        这是**懒 import 的唯一入口**，`goto()` 与预热都走它。三个不能省的点：

        1. **缓存**：同一页反复 `goto` 不该反复 `import_module` + `getattr`
           （`import_module` 虽然不是每次都执行模块体，但 `sys.modules` 查找 +
           字符串切分仍是纯浪费）。结果存 `self._page_cache`。
        2. **解析失败必须抛出去**：不能静默返回 None —— 否则 `_build()` 里
           `is_first` 判真、页面永远建不出来，用户看到一片空白还不知道为什么。
           抛出去由 `_build()` 的 try 兜住（本次留空、下次进页重试），
           预热那边自己吃掉（预热失败不该影响任何东西）。
        3. **只允许 `pages.` 前缀**：spec 是我们自己写的字面量，但仍然校验 ——
           防止以后谁把 spec 写错（或写进 `os`/`server`）把任意模块 import 进来。

        Args:
            key: NAV 的 key（如 "optimize"）。
        Returns:
            页面类（`ui_base.Page` 的子类）。
        Raises:
            KeyError: key 不在 NAV 里。
            ValueError: spec 格式不合法 / 不在 pages/ 下。
            ImportError / AttributeError: 模块或类名不存在（真错就真报）。
        """
        cls = self._page_cache.get(key)
        if cls is not None:
            return cls
        spec = self._page_cls[key]
        if ":" not in spec:
            raise ValueError("NAV spec 格式应为 '模块:类名'，实际 %r" % (spec,))
        mod, _sep, attr = spec.partition(":")
        if not mod.startswith("pages."):
            raise ValueError("页面模块必须在 pages/ 下，实际 %r" % (mod,))
        cls = getattr(importlib.import_module(mod), attr)
        self._page_cache[key] = cls
        return cls

    # ---------- 页面预热（只 import 模块，绝不创建控件） ----------
    def apply_prewarm_setting(self):
        """按 `settings["prewarm"]` 立即生效（设置页切换开关后调用）。

        - 打开：还没预热完就重启定时器继续（已经预热过的不重来）；
        - 关闭：立刻停表 + 允许下次再开时重新开始。

        ⚠️ 只做"起停定时器"，绝不在这里顺手建控件（理由见 `_prewarm_tick`）。
        """
        try:
            on = bool(self.settings.get("prewarm", True))
            timer = getattr(self, "_prewarm_timer", None)
            if not on:
                self._prewarm_stopped = True
                if timer is not None:
                    timer.stop()
                return
            if getattr(self, "_prewarm_done", False):
                return                      # 已经全热过了，不必再跑
            self._prewarm_stopped = False
            if timer is None:
                timer = QTimer(self)
                timer.setSingleShot(True)
                timer.timeout.connect(self._prewarm_tick)
                self._prewarm_timer = timer
            timer.start(200)
        except (AttributeError, RuntimeError):
            return          # 刻意静默：窗口正在销毁时切换设置不该报错

    def _prewarm_tick(self):
        """后台预热：每 80ms 只做一次 `_resolve_page_cls`（纯 import + getattr）。

        ⚠️⚠️ **硬性禁止：这里绝不许 `cls(self)`、绝不许 `first_show()`。**
        已用 AST 核对：`pages/*.py` 顶层除 docstring 外无任何副作用（不读注册表、
        不起线程、不建 QTimer），所以"提前 import 模块"是安全的；但页面控件的
        `__init__` 里有 1 秒级轮询定时器（`overview._net_timer`、`performance`
        的进程轮询…）——"预热控件"等于给用户开 26 个常驻后台轮询，
        直接违反"不新增常驻后台"的底线。**只 import，永不建控件。**

        预热失败一律静默：预热只是省时间，失败了该页照样能进（那时才真报错）。
        """
        try:
            # 用户中途在设置页关掉了预热 → 立刻收手（已经在跑的这一拍不重排）
            if not bool(self.settings.get("prewarm", True)):
                timer = getattr(self, "_prewarm_timer", None)
                if timer is not None:
                    timer.stop()
                return
            keys = getattr(self, "_prewarm_keys", None)
            if keys is None:
                # 已建好的页（概览）不用预热 —— 它的模块早就 import 过了
                keys = [k for k, _n, _s in self.NAV if k not in self.pages]
                self._prewarm_keys = keys
                self._prewarm_i = 0
            idx = getattr(self, "_prewarm_i", 0)
            if idx >= len(keys):
                self._prewarm_done = True
                timer = getattr(self, "_prewarm_timer", None)
                if timer is not None:
                    timer.stop()          # 全部热身完 → 定时器停掉，绝不常驻
                SP.mark("prewarm_done")
                return
            key = keys[idx]
            self._prewarm_i = idx + 1
            try:
                self._resolve_page_cls(key)
            except Exception:
                pass        # 刻意静默：预热失败不影响功能，真进页时才报错
            timer = getattr(self, "_prewarm_timer", None)
            if timer is not None:
                timer.start(80)          # 单个一次性定时器，节流到每 80ms 一页
        except (AttributeError, RuntimeError):
            return          # 刻意静默：窗口已销毁（退出瞬间）

    # ---------- 初始窗口尺寸（逻辑像素恒定，物理占比由 dpr 统一缩放） ----------
    def _base_w_for(self, avail_w):
        """逻辑像素下的目标宽度：基准不乘系统缩放 —— QSS 逻辑 px 会被 dpr 自动
        放大成物理尺寸，再乘 scale 会让窗口物理占屏暴涨（2K+150% 时 86%→近全屏）。"""
        sc = self.sysinfo.get("scale", 1.0)
        ratio = 0.92 if sc <= 1.0 else (0.86 if sc <= 1.5 else 0.80)
        return min(1180, int(avail_w * ratio))

    def _base_h_for(self, avail_h):
        sc = self.sysinfo.get("scale", 1.0)
        ratio = 0.92 if sc <= 1.0 else (0.86 if sc <= 1.5 else 0.82)
        return min(780, int(avail_h * ratio))

    # ---------- helpers ----------
    def _make_icon(self):
        pm = QPixmap(64, 64); pm.fill(Qt.transparent)
        p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen); p.setBrush(QColor(T.get_color("BLUE", self.dark)))
        p.drawRoundedRect(2, 2, 60, 60, 14, 14)
        f = QFont("Segoe UI Variable Display", 34); f.setBold(True)
        p.setFont(f); p.setPen(QColor("white"))
        p.drawText(pm.rect(), Qt.AlignCenter, "W")
        p.end()
        return QIcon(pm)

    def _init_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(self)
        self.tray.setIcon(self.windowIcon())
        self.tray.setToolTip("%s v%s" % (APP_NAME, APP_VER))
        menu = QMenu()
        menu.addAction("设置", self._open_settings)
        self._act_float = menu.addAction("显示悬浮窗")
        self._act_float.setCheckable(True)
        self._act_float.setChecked(bool((self.settings or {}).get("float_on")))
        self._act_float.toggled.connect(self._toggle_float)
        # 电源计划子菜单：弹出时刷新列表，点选直接切换（C10）
        self._tray_plans = menu.addMenu("电源计划")
        self._tray_plans.aboutToShow.connect(self._fill_tray_plans)
        menu.addSeparator()
        menu.addAction("退出", self._real_close)
        # 菜单文字/背景跟随主题（否则深色主题下白字白底看不见）
        style_menu(menu, self.dark)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    # ---------- 电源计划：托盘菜单 + 快捷键（C10） ----------
    def _popup_user_menu(self):
        """侧栏底部用户块点击 → 快捷菜单（设置 / 悬浮窗 / 电源计划）。

        2027-01-02 用户反馈：点头像不该蹦「退出」——这里不是登录账号，没有登出语义；
        退出仍在托盘右键菜单里。"""
        m = QMenu(self)
        style_menu(m, self.dark)
        m.addAction("设置", self._open_settings)
        act = m.addAction("显示悬浮窗")
        act.setCheckable(True)
        act.setChecked(bool((self.settings or {}).get("float_on")))
        act.toggled.connect(self._toggle_float)
        sub = m.addMenu("电源计划")
        sub.aboutToShow.connect(lambda _m=sub: self._fill_tray_plans(_m))
        try:
            pos = self._nav_user.mapToGlobal(QPoint(0, -m.sizeHint().height()))
            m.exec(pos)
        except Exception:
            m.exec()

    def _fill_tray_plans(self, menu=None):
        """托盘 / 用户块「电源计划」子菜单：列出所有计划（当前生效打 ✓），点选切换。"""
        m = menu if menu is not None else getattr(self, "_tray_plans", None)
        if m is None:
            return
        m.clear()
        try:
            plans = S.cpu_plans() or []
        except Exception:
            plans = []
        if not plans:
            a = m.addAction("（无可用计划）")
            a.setEnabled(False)
            return
        for i, p in enumerate(plans[:9]):
            guid = p.get("guid")
            name = p.get("name") or guid or "?"
            act = m.addAction("✓ %s" % name if p.get("active")
                              else "%d. %s" % (i + 1, name))
            act.setCheckable(True)
            act.setChecked(bool(p.get("active")))
            act.triggered.connect(lambda _c=False, g=guid: self._switch_power_plan(g))
        m.addSeparator()
        m.addAction("打开电源管理页", self._open_power_page)

    def _open_power_page(self):
        self.showNormal()
        self._is_max = False
        self._sync_max_flag()
        self.raise_()
        self.activateWindow()
        self.goto("power")

    def _switch_power_plan(self, guid):
        """切换电源计划（powercfg /setactive），失败时 toast 提示。"""
        if not guid:
            return

        def _done(r):
            ok = bool(r and r.get("ok"))
            if not ok:
                warn(self, "切换电源计划失败",
                     ((r or {}).get("err") or "命令返回非 0").strip())

        Tasks.run(self, lambda: S.cpu_set_plan(guid), _done,
                  on_fail=lambda m: warn(self, "切换电源计划失败", m))

    def _switch_plan_idx(self, idx):
        """Ctrl+Alt+1/2/3 → 切第 idx 个计划（按 S.cpu_plans() 顺序）。"""
        try:
            plans = S.cpu_plans() or []
        except Exception:
            return
        if 0 <= idx < len(plans):
            self._switch_power_plan(plans[idx].get("guid"))

    # ---------- 悬浮状态窗（桌面小窗：CPU / 内存 / 网络 / 温度）----------
    def _maybe_show_float(self):
        """启动时按上次状态恢复（默认不弹）。"""
        try:
            if (self.settings or {}).get("float_on"):
                self._toggle_float(True)
        except Exception:
            pass

    def _maybe_prompt_crash(self):
        """上次异常退出（crash.log 有新内容）→ 提示导出诊断包。

        只读检查 crash.log 大小；同一份崩溃内容只提示一次（crash_seen_size）。"""
        try:
            crash = os.path.join(S.LOG_DIR, "crash.log")
            if not os.path.isfile(crash):
                return
            size = os.path.getsize(crash)
            seen = int((self.settings or {}).get("crash_seen_size", 0) or 0)
            if size <= seen:
                return
            self.settings["crash_seen_size"] = size
            settings_save(self.settings)
            if confirm(self, "上次运行异常退出",
                       "检测到上次运行有未捕获的崩溃记录（crash.log 新增 %d 字节）。\n"
                       "是否导出诊断包（日志 + 配置摘要 + 系统信息）给作者排查？"
                       % (size - seen)):
                r = S.export_diag_pack() or {}
                if r.get("ok"):
                    info(self, r.get("msg") or "已导出诊断包")
                else:
                    warn(self, "导出诊断包失败", r.get("msg") or "未知错误")
        except Exception:
            pass        # 刻意静默：启动提示失败不该影响使用

    def _maybe_anticheat_resume(self):
        """启动后检查是否有上次「彻底卸载」未完成的残余（1072 待删除 / 文件被占用）。

        管理员时后台自动续清；完成后在状态栏轻提示（不弹窗、不打断用户）。
        非管理员时静默跳过，状态文件保留到下次管理员启动。
        """
        try:
            if not getattr(self, "admin_mode", False):
                return
            if S.anticheat_resume_check() is None:
                return
            def _done(r):
                try:
                    r = r or {}
                    if r.get("done"):
                        self.statusBar().showMessage(
                            "已自动清理 %d 项上次未完成的卸载残余%s"
                            % (r["done"],
                               ("，%d 项仍待处理" % r["skipped"])
                               if r.get("skipped") else ""), 8000)
                except Exception:
                    pass
            Tasks.run(self, S.anticheat_resume_run, _done, on_fail=lambda _m: None)
        except Exception:
            pass        # 刻意静默：启动钩子失败不影响使用

    def _maybe_prompt_admin(self):
        """非管理员启动时的首次提示：是否以管理员身份重新启动（UAC 由系统弹出）。

        普通权限下只能做只读功能；写入系统（服务/注册表/系统修复）都会被禁用。
        下次仍然提权失败时若勾了「以后不再提示」则不弹；已成功提权的进程不会走到这里。
        """
        if getattr(self, "admin_mode", False) or getattr(self, "_admin_prompted", False):
            return
        if (self.settings or {}).get("admin_prompt_skip"):
            return
        if getattr(self, "_closing", False):
            return
        # 离屏/无界面环境（自动化审计等）不弹模态框，避免无人值守时卡住
        try:
            _qa = QApplication.instance()
            if _qa is not None and _qa.platformName() == "offscreen":
                return
        except Exception:
            pass
        self._admin_prompted = True
        yes = False
        skip = False
        try:
            box = QMessageBox(self)
            box.setWindowTitle("以管理员身份运行？")
            box.setIcon(QMessageBox.Question)
            box.setText("当前没有以管理员身份运行，写入系统类的功能（服务、注册表、系统修复等）不可用。\n\n"
                        "是否以管理员身份重新启动？（系统会弹出 UAC 授权框）")
            box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            box.button(QMessageBox.Yes).setText("以管理员身份重启")
            box.button(QMessageBox.No).setText("继续普通权限")
            cb = QCheckBox("以后不再提示")
            box.setCheckBox(cb)
            _center_dialog(box)
            yes = box.exec() == QMessageBox.Yes
            skip = bool(cb.isChecked()) if cb is not None else False
            box.deleteLater()
        except Exception:
            return          # 刻意静默：弹窗失败不该拦住启动
        if skip:
            try:
                self.settings["admin_prompt_skip"] = True
                settings_save(self.settings)
            except Exception:
                pass
        if yes:
            if relaunch_as_admin():
                self._closing = True
                QApplication.quit()
            else:
                warn(self, "未能获取管理员权限",
                     "已取消 UAC 授权或系统拒绝提权。\n"
                     "可以继续使用只读功能；需要写入系统时请关闭后重新打开，并在 UAC 询问里点「是」。")

    def _toggle_float(self, checked):
        """托盘菜单勾选走这里：True 显示、False 隐藏。"""
        if getattr(self, "_closing", False):
            return
        if self._float is None:
            from floatwin import FloatMonitor      # 惰性 import：不拖慢启动
            self._float = FloatMonitor(self)
        if checked:
            self._float.show_monitor()
        else:
            self._float.hide_monitor()

    def _sync_float_act(self):
        """悬浮窗里右键隐藏后，把托盘勾选状态同步回来。"""
        act = getattr(self, "_act_float", None)
        if act is None:
            return
        on = bool((self.settings or {}).get("float_on"))
        if act.isChecked() != on:
            act.setChecked(on)

    def _open_settings(self):
        self.showNormal()
        self._is_max = False
        self._sync_max_flag()
        self.raise_()
        self.goto("settings")

    def _tray_activated(self, reason):
        if reason == QSystemTrayIcon.DoubleClick:
            self.showNormal()
            self._is_max = False
            self._sync_max_flag()
            self.raise_()

    def _real_close(self):
        self._closing = True
        self.close()

    def _boot_junk_scan(self):
        """启动后在后台量一遍垃圾量 → 更新侧栏角标，并把结果留给垃圾清理页直接用。
        """
        self._junk_boot_token = getattr(self, "_junk_boot_token", 0) + 1
        token = self._junk_boot_token
        scale = S.junk_age_scale(self.settings.get("junk_age_mode"))
        ids = [t["id"] for t in S.junk_targets(scale)] + ["recyclebin"]

        def work():
            # 并行扫各垃圾项：旧实现串行，被 wu_cache 单个大目录拖到 40 秒；
            # 并行后总耗时 ≈ 最慢一项（再叠加 junk_item_size 的体积缓存）
            try:
                from concurrent.futures import ThreadPoolExecutor
                with ThreadPoolExecutor(max_workers=6) as ex:
                    rows = list(ex.map(
                        lambda tid: _one(tid), ids))
            except Exception:
                rows = [_one(tid) for tid in ids]
            out = []
            ok = 0
            err = 0
            for r in rows:
                if r is None:
                    err += 1          # 单个目标失败不影响其它（预扫不该影响启动）
                    continue
                out.append(r)
                ok += 1
            # 「全都失败」≠「没有垃圾」：返回 None 让上层报「统计失败」，
            # **绝不**返回空列表 —— 那会让 total=0，界面显示「0 B · 0 项」，
            # 用户以为已经干净了，实际是根本没读到（与「假健康 100%」同类问题：
            # 用默认值冒充测得的数据）。
            return None if (ok == 0 and err) else out

        def _one(tid):
            try:
                return S.junk_item_size(tid, scale)
            except Exception:
                return None

        def done(rows):
            if token != self._junk_boot_token:
                return                # 已经重扫过，这次结果作废
            if rows is None:
                # 三态里的「失败」：数值一律不填（既不填 0，也不沿用上一次的旧数字）。
                self._junk_boot = []
                self._junk_live = {"failed": True, "ts": time.strftime("%H:%M")}
                # ⚠️ 失败时**不动**侧栏角标：清空角标等于告诉用户「没垃圾」。
                # 角标保持上一次的值（哪怕是空），比清空诚实。
                return
            self._junk_boot = rows
            # 「仅报告」项（level=info：eSupport / WPS 云盘 / .workbuddy 等）不是垃圾，
            # 不进可清理合计 —— 否则侧栏角标会把 20 多 GB 用户文档算成「可清理」。
            _cl = [x for x in self._junk_boot if x.get("level") != "info"]
            tot = sum(int(x.get("size") or 0) for x in _cl)
            # 本次运行的实时统计（`_junk_live`）。cats 按 group（常规清理 / 浏览器缓存 /
            # 系统缓存）去重，与清理页分列显示的分类是同一口径。
            self._junk_live = {
                "total": tot,
                "n": len(_cl),
                "cats": len({x.get("group") for x in _cl
                             if x.get("group")}),
                "ts": time.strftime("%H:%M"),
            }
            if tot > 0:
                self.set_nav_badge("cleanup", fmt_bytes(tot).replace(" GB", "G")
                                   .replace(" MB", "M").replace(" KB", "K"))
            else:
                self.set_nav_badge("cleanup", "")

        Tasks.run(self, work, done)

    def _net_quality_tick(self):
        """后台采一次网络质量并存进历史（静默：失败不打扰用户）。

        间隔 10 分钟：单次测量只能证明「此刻通不通」，间歇性掉包/抖动必须
        靠连续记录才看得见（用户要的就是抓「偶尔卡一下」）。
        """
        Tasks.run(self, lambda: S.net_quality_sample(), lambda _r: None,
                  on_fail=lambda _m: None)

    def _admin_label(self):
        if self.admin_mode:
            self.admin_lb.setText("权限：管理员 ✓")
            self.pill_admin.setText("管理员权限")
            self.pill_admin.setObjectName("PillOk")
        else:
            # 2026-10-28 起权限统一为管理员，"普通模式"不再是可选状态 ——
            # 走到这里只可能是 UAC 被拒。文案要说清是「没提上去」，不是「你选了普通」。
            self.admin_lb.setText("权限：未提权（写入类操作不可用，重启并允许 UAC 即可）")
            self.pill_admin.setText("未提权")
            self.pill_admin.setObjectName("PillWarn")
        self.pill_admin.style().unpolish(self.pill_admin)
        self.pill_admin.style().polish(self.pill_admin)

    # ---------- 主题模式：跟随系统 / 浅色 / 深色 ----------
    def set_theme_mode(self, mode):
        """设置主题模式：system / light / dark（未知值按 system 处理）。"""
        self.theme_mode = mode if mode in ("system", "light", "dark") else "system"
        self.settings["theme"] = self.theme_mode
        self._apply_theme_mode()

    def toggle_theme(self):
        """标题栏的快捷按钮：在浅 / 深之间直接切（会退出「跟随系统」）。"""
        self.set_theme_mode("light" if self.dark else "dark")

    def _apply_theme_mode(self):
        """按当前模式解析深浅并应用；系统换色时也走这里。"""
        d = T.resolve_dark(self.theme_mode, fallback=self.dark)
        self.settings["dark"] = d          # 兼容旧键
        if d != self.dark:
            self.dark = d
            self._apply_qss()              # QSS + 勾选图标重画
            self._refresh_skin()           # 窗口图标 / 托盘
            self._reskin_tree()            # 自绘控件按新主题重取颜色
        self._sync_theme_controls()

    def _reskin_tree(self):
        """把「代码画的」控件切到当前主题。
        """
        for page in getattr(self, "pages", {}).values():
            for w in page.findChildren(QWidget):
                fn = getattr(w, "set_dark", None)
                if callable(fn):
                    try:
                        fn(self.dark)
                    except Exception:
                        pass
        # 参考 A：侧栏纯文字（不再画图标）；保留 _nav_icon 方法兼容其它入口
        _bt = getattr(self, "btn_nav_toggle", None)
        if _bt is not None:
            _bt.setIcon(self._nav_toggle_icon())    # 折叠按钮图标也随主题重画
        # 悬浮窗是独立顶层窗口，不在 pages 里，单独重取颜色
        _fw = getattr(self, "_float", None)
        if _fw is not None:
            try:
                _fw.apply_theme()
            except Exception:
                pass

    def retranslate_ui(self):
        """语言切换后：现有控件已由 i18n 重翻，这里补布局宽度、托盘菜单与悬浮窗。"""
        for _key, _p in list(getattr(self, "pages", {}).items()):
            try:
                fit_labels(_p)
            except Exception:
                pass
        try:
            self._fit_foot()
        except Exception:
            pass
        try:
            i18n.refresh_widget(self.btn_theme)
        except Exception:
            pass
        try:
            self._sync_theme_controls()
        except Exception:
            pass
        try:
            _tr = getattr(self, "tray", None)
            if _tr is not None:
                i18n.refresh_menu(_tr.contextMenu())
                if hasattr(_tr, "setToolTip"):
                    _tr.setToolTip("%s v%s" % (APP_NAME, APP_VER))
        except Exception:
            pass
        _fw = getattr(self, "_float", None)
        if _fw is not None:
            try:
                _fw._render(_fw._last)
            except Exception:
                try:
                    _fw._fit_width()
                except Exception:
                    pass

    def _sync_theme_controls(self):
        """标题栏按钮与设置页下拉同步到当前模式。"""
        bt = getattr(self, "btn_theme", None)
        if bt is not None:
            cur = "深色" if self.dark else "浅色"
            bt.setText("☀" if self.dark else "🌙")
            bt.setToolTip({"system": "跟随系统（当前 %s）—— 点击切到浅色" % cur
                           if self.dark else
                           "跟随系统（当前 %s）—— 点击切到深色" % cur,
                           "light": "浅色主题 —— 点击切到深色",
                           "dark": "深色主题 —— 点击切到浅色"}.get(self.theme_mode, ""))
        sp = getattr(self, "pages", {}).get("settings")
        combo = getattr(sp, "combo_theme", None)
        if combo is not None:
            ix = combo.findData(self.theme_mode)
            if ix >= 0 and ix != combo.currentIndex():
                combo.blockSignals(True)
                combo.setCurrentIndex(ix)
                combo.blockSignals(False)

    def _watch_system_theme(self):
        """跟随系统时监听深浅色变化 —— 事件驱动，不轮询、不占资源。"""
        try:
            QApplication.instance().styleHints().colorSchemeChanged.connect(
                self._on_system_scheme_changed)
        except Exception:
            pass

    def _on_system_scheme_changed(self, *_a):
        if self.theme_mode == "system":
            self._apply_theme_mode()

    def set_accent(self, value):
        """设置界面主题色。value 为 '' / None 时表示跟随系统强调色。"""
        v = T.set_accent(value)
        self.accent = v or ""
        self.settings["accent"] = self.accent
        # _apply_qss 会重画勾选图标（文件名带主题色指纹）并重新 polish 全部控件
        self._apply_qss()
        self._refresh_skin()
        sp = getattr(self, "pages", {}).get("settings")
        if sp is not None:
            # 只重画色块选中态。**不要**整页 refresh —— 那会顺带
            # `load_backups()`（每次都起一个后台任务），连续切主题色时纯属堆积。
            if hasattr(sp, "_paint_swatches"):
                sp._paint_swatches()
            elif hasattr(sp, "refresh"):
                sp.refresh()

    def _refresh_skin(self):
        """浅/深色 或 主题色变更后，刷新所有「用代码画的」皮肤元素。"""
        self.setWindowIcon(self._make_icon())
        ti = getattr(self, "_title_icon", None)
        if ti is not None:
            ti.setPixmap(self.windowIcon().pixmap(20, 20))
        if getattr(self, "tray", None):
            self.tray.setIcon(self.windowIcon())

    def _apply_qss(self):
        # ⚠️ 拆成两条：faulthandler 只能报到行，合成一行时分不清崩在
        _qss = T.build_qss(self.dark, self.scale, self.font_base)
        self.setStyleSheet(_qss)
        # QSS 的 font-size 不会刷新布局缓存，样式重建后要重新校正标签度量；
        # 布局需要两轮才稳定（首轮 width 可能为 0），所以分两轮做。
        #
        # ⚠️ 必须**防抖**：早先是每次直接排两个 `QTimer.singleShot`。
        #    连续调用时（比如逐个试 10 个主题色）会堆 20 个回调，
        #    而 `_refit_fonts` 会改控件树（setMinimumHeight /
        #    updateGeometry），与 `setStyleSheet` 正在进行的样式重画交错 →
        #    **实测崩在 setStyleSheet 里（0xC0000005 访问冲突）**。
        #    改成「停止再启动」的单次定时器，把突发调用合并成一组。
        #    现在**两轮都走单次定时器**：第二轮以前用 `QTimer.singleShot` 排，
        #    连续换肤时仍会叠出多次全树 `fit_labels`（3545 控件 / 943 标签）。
        self._arm_refit()

    def _arm_refit(self):
        """排两轮字体校正（首轮控件 width 可能还是 0）。两轮都防抖。"""
        pair = getattr(self, "_refit_pair", None)
        if pair is None:
            pair = []
            for delay in (70,):
                t = QTimer(self)
                t.setSingleShot(True)
                t.timeout.connect(self._refit_fonts)
                pair.append((t, delay))
            self._refit_pair = pair
        for t, delay in pair:
            t.stop()
            t.start(delay)

    def _refit_fonts(self):
        """样式重建后按真实字体度量修正所有标签，避免文字被裁。"""
        try:
            fit_labels(self)
            for page in getattr(self, "pages", {}).values():
                fit_labels(page)
        except Exception:
            pass

    # ---------- 窗口缩放：字号跟随系统缩放，不随窗口面积变化 ----------
    def _set_nav_compact(self, compact):
        """窄窗口（<900px，含 800×600 屏）侧栏切「图标 + 2 字缩写」模式。
        用户手动「折叠为图标栏」(_nav_rail) 优先于自动窄栏。"""
        self._nav_auto_compact = bool(compact)
        self._nav_apply_mode()

    def _nav_toggle_rail(self):
        """标题栏 ≡：把侧栏折叠为「图标栏」/ 展开（类似任务管理器）。
        状态存 settings["nav_rail"]，重启保持。"""
        self._nav_rail = not bool(getattr(self, "_nav_rail", False))
        self.settings["nav_rail"] = bool(self._nav_rail)
        settings_save(self.settings)
        self._nav_apply_mode()

    def _nav_apply_mode(self):
        """应用侧栏模式：wide（全名）/ compact（<900 自动窄栏，2 字缩写）/
        rail（用户手动折叠，只留图标）。状态或宽度变化才重绘。"""
        nav = getattr(self, "_nav", None)
        if nav is None:
            return
        rail = bool(getattr(self, "_nav_rail", False))
        auto = bool(getattr(self, "_nav_auto_compact", False)) and not rail
        mode = "rail" if rail else ("compact" if auto else "wide")
        if mode == getattr(self, "_nav_mode", None):
            return
        self._nav_mode = mode
        self._nav_compact = (mode == "compact")
        nav.setFixedWidth(self._nav_w_rail if rail else
                          (self._nav_w_narrow if auto else self._nav_w_wide))
        for lb in getattr(self, "_nav_group_lbs", []):
            lb.setVisible(mode == "wide")
        for key, b, name in getattr(self, "_nav_btns", []):
            if mode == "rail":
                b.setText("")
                b.setToolTip(name)
            elif mode == "compact":
                # 2 字缩写：优先用专门映射（CPU / DNS / 盘 这类），否则取前两字
                b.setText(self.NAV_SHORT.get(key) or name[:2])
                b.setToolTip(name)
            else:
                b.setText(name)
                b.setToolTip("")
            # 窄侧栏要收起 padding 才放得下两个字/图标（详见 theme.py 的
            # [compact="true"] / [rail="true"] 规则）；属性变了必须 repolish。
            b.setProperty("compact", "true" if mode == "compact" else "false")
            b.setProperty("rail", "true" if mode == "rail" else "false")
            _sc = float(getattr(self, "scale", 1.0) or 1.0)
            # 图标按 16 逻辑像素生成（见 _nav_icon）→ 按钮也按 16 逻辑显示，
            # 与生成尺寸 1:1 不重采样（原来 iconSize=14 从 16 缩 → 发虚）。
            b.setIconSize(QSize(int(16 * _sc), int(16 * _sc)))
            b.style().unpolish(b)
            b.style().polish(b)
        _bw = getattr(self, "_brand_w", None)
        if _bw is not None:
            _bw.setVisible(False)                # 参考 A：品牌移到侧栏底部用户块，顶部不再显示
        _tr = getattr(self, "_nav_top_row", None)
        if _tr is not None:
            _tr.setStretch(0, 0 if mode == "wide" else 1)   # 窄栏 ≡ 居中
            _tr.setStretch(2, 1)
        _al = getattr(self, "admin_lb", None)
        if _al is not None:
            # 窄侧栏放不下「权限：管理员 ✓」整句：缩成图标，全句进 tooltip
            _perm = ("权限：管理员 ✓" if self.admin_mode
                     else "权限：普通（写入类操作已禁用）")
            _al.setText(_perm if mode == "wide"
                        else ("✓" if self.admin_mode else "!"))
            _al.setToolTip("" if mode == "wide" else _perm)
        _bt = getattr(self, "btn_nav_toggle", None)
        if _bt is not None:
            _bt.setToolTip("折叠为图标栏（只留图标）" if mode != "rail"
                           else "展开侧栏")
        self._apply_nav_state()      # R16：模式切换后重排（置顶/折叠只在全宽生效）

    # ---------- R16：侧栏分组折叠 + 常用置顶 ----------
    # 方案 A（2026-12-30）：默认常用 6 项 + 四组默认折叠（见 NAV_PINNED / NAV_COLLAPSED）。
    def _nav_pinned_keys(self):
        """当前「常用」置顶 key 列表：settings 没写过 nav_pinned 时用方案 A 默认 6 项。
        （写过就按 settings —— 哪怕写成空列表，也尊重用户「一个都不要」的选择。）"""
        s = self.settings
        raw = s["nav_pinned"] if isinstance(s.get("nav_pinned"), list) \
            else list(self.NAV_PINNED)
        # 老配置里的隐藏页 key（已收进大类）→ 折到所属大类；去重后限长
        out = []
        for k in raw:
            k = self.PIN_ALIAS.get(k, k)
            if k in self._nav_btn_by_key and k not in out:
                out.append(k)
        return out[:self.NAV_PIN_MAX]

    def _nav_collapsed_groups(self):
        """当前折叠的组名列表：settings 没写过 nav_collapsed 时用方案 A 默认（全折叠）。"""
        s = self.settings
        raw = s["nav_collapsed"] if isinstance(s.get("nav_collapsed"), list) \
            else list(self.NAV_COLLAPSED)
        return [g for g in raw if g in self._nav_groups]

    def _apply_nav_state(self):
        """按 settings 应用侧栏状态：常用置顶在最上；折叠组隐藏组内按钮；
        组标题带「（可见项数）」；组内项全在常用区时整条组标题不占行。"""
        nv = getattr(self, "_nav_vbox", None)
        if nv is None:
            return
        pinned = self._nav_pinned_keys()
        col_set = set(self._nav_collapsed_groups())
        # rail（图标栏）/ compact（自动窄栏）都不显示置顶区、忽略折叠
        compact = (bool(getattr(self, "_nav_compact", False))
                   or bool(getattr(self, "_nav_rail", False)))
        wide = (getattr(self, "_nav_mode", None) == "wide")

        dyn = list(getattr(self, "_nav_group_lbs", []))
        dyn += [b for _k, b, _n in self._nav_btns]
        if self._nav_pin_lb is not None:
            dyn.append(self._nav_pin_lb)
        for w in dyn:
            nv.removeWidget(w)

        order = []
        _pin_block = []
        if pinned and not compact:
            _pin_block = [self._nav_pin_lb] + [self._nav_btn_by_key[k] for k in pinned]
        _pin_at = None
        # _nav_items 已经按流水顺序列出每个组标题(g)与每个按钮(b)；
        # 遇到 g 只放组标题（**别**再遍历 g["keys"] —— 否则按钮会被加两次，
        # order 长度翻倍 → insert 位置错位，分页控件混进布局中间）。
        for kind, val in self._nav_items:
            if kind == "g":
                g = self._nav_groups[val]
                # 该组实际可见的项：全宽模式下置顶项已挪到「常用」区 → 从组里减掉
                vis_n = sum(1 for k in g["keys"] if compact or k not in pinned)
                if vis_n <= 0:
                    # 组里所有页都在常用区（如默认的「软件与启动」）→ 标题不占行
                    g["btn"].setVisible(False)
                    continue
                g["btn"].setVisible(wide)
                _arrow = "▸" if (val in col_set and not compact) else "▾"
                g["btn"].setText("%s %s (%d)" % (_arrow, val, vis_n))
                order.append(g["btn"])
            else:
                if val in pinned and not compact:
                    continue
                order.append(self._nav_btn_by_key[val])
                # 「概览」固定在最顶，「常用」区紧跟它（不抢在概览前面）
                if _pin_block and _pin_at is None and val == "overview":
                    _pin_at = len(order)
        if _pin_block:
            if _pin_at is None:
                order = _pin_block + order
            else:
                order[_pin_at:_pin_at] = _pin_block
        at = getattr(self, "_nav_dyn_at", 3)  # 0=顶行(≡) 1=品牌 2=间距
        for w in order:
            nv.insertWidget(at, w)
            at += 1

        for _k, b, _n in self._nav_btns:
            b.setVisible(True)
        # 参考 A：设置改为顶部「‹ 设置」，列表里不再出现「设置」项
        _sb = self._nav_btn_by_key.get("settings")
        if _sb is not None:
            _sb.setVisible(False)
        if not compact:
            for gn in col_set:
                g = self._nav_groups.get(gn)
                if g:
                    for k in g["keys"]:
                        if k not in pinned:
                            self._nav_btn_by_key[k].setVisible(False)
        self._nav_pin_lb.setVisible(False)     # 参考 A：不再显示「常用」分组标题

    def _nav_toggle_group(self, gname):
        """点组标题：折叠 / 展开该组（状态存 settings，重启保持）。"""
        col = list(self._nav_collapsed_groups())
        if gname in col:
            col.remove(gname)
        else:
            col.append(gname)
        self.settings["nav_collapsed"] = col
        settings_save(self.settings)
        self._apply_nav_state()

    def _nav_ctx_menu(self, key, btn, pos):
        """侧栏项右键：固定到顶部 / 取消固定（最多 NAV_PIN_MAX 项，存 settings）。"""
        m = QMenu(self)
        style_menu(m, self.dark)
        pinned = list(self._nav_pinned_keys())
        if key in pinned:
            a = m.addAction("取消固定到顶部")
        else:
            a = m.addAction("固定到顶部（常用区）")
            a.setEnabled(len(pinned) < self.NAV_PIN_MAX)
        act = m.exec(btn.mapToGlobal(pos))
        if act is None or act is not a:
            return
        if key in pinned:
            pinned.remove(key)
        else:
            pinned.append(key)
        self.settings["nav_pinned"] = pinned[:self.NAV_PIN_MAX]
        settings_save(self.settings)
        self._apply_nav_state()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._update_scale()
        # 窄屏侧栏降级（800×600 一类：760 宽窗口给内容区腾出 ~130px）
        self._set_nav_compact(self.width() < 900)
        # 标题栏搜索框（窄窗口 <1100px 隐藏）/ 底部状态条宽度自适应
        _search = getattr(self, "search", None)
        if _search is not None:
            _search.fit_width(self.width())
        self._fit_foot()

    def _set_foot(self, text):
        """底部状态条左段文案：存原文，再交给 _fit_foot 按宽度省略。"""
        self._foot_raw = text or ""
        self._fit_foot()

    def _fit_foot(self):
        """状态条两段文字按可用宽度省略，别让 Qt 直接裁掉半个字。
        """
        lb = getattr(self, "foot_lb", None)
        if lb is None:
            return
        sb = self.statusBar()
        if sb is None:
            return
        fm = lb.fontMetrics()
        total = max(160, sb.width() - 24)          # 两侧各留 12px
        raw = getattr(self, "_foot_raw", "") or ""
        tip = getattr(self, "_foot_tip", None)
        tip_txt = getattr(self, "_foot_tip_txt", "") or ""
        if tip is None:
            lb.setText(fm.elidedText(raw, Qt.ElideRight, total))
            return
        need_l = fm.horizontalAdvance(raw)
        need_r = fm.horizontalAdvance(tip_txt)
        avail_r = total - need_l - 16
        if avail_r >= need_r:                      # 都放得下：原样
            lb.setText(raw)
            tip.setText(tip_txt); tip.setVisible(True)
        elif avail_r >= fm.horizontalAdvance("F5 刷新…"):
            lb.setText(raw)                        # 左段完整，右段省略
            tip.setText(fm.elidedText(tip_txt, Qt.ElideRight, avail_r))
            tip.setVisible(True)
        else:
            tip.setVisible(False)                  # 太窄：只留左段（信息优先）
            lb.setText(fm.elidedText(raw, Qt.ElideRight, total))

    def _update_scale(self):
        """UI 尺寸倍数**恒为 1.0**（窗口化与最大化都一样）。

        ⚠️ 这里原来是 `最大化时 scale = min(1.25, 1.0 + 0.1*(系统缩放-1))`，
        属于**双重放大**：QSS 里的 px 是逻辑像素，Qt 已经按系统 DPR 把 12px 画成
        18 物理像素（150% 屏），再乘 1.05~1.25 等于把字号 / 内边距 / 图标 / 圆角
        整体又放大一档 —— 卡片被挤到窗口外、状态栏文字被底边切掉，都是它引起的。
        缩放只跟系统 DPI 走（由 Qt 的 dpr 统一处理），代码里不再人为放大。
        保留本方法是因为 resizeEvent / 换肤流程仍要同步最大化按钮与外壳圆角。
        """
        new_scale = 1.0
        # ⚠️ 分支说明（别误读成死代码）：new_scale 恒 1.0、self.scale 也在构造里初始化为
        #    1.0，所以这里的 `_apply_qss()` 目前**不会**触发（不会白白重新抛光整棵树）。
        #    保留它是为了以后「高 DPI 下要按屏微调字号」这类扩展 —— 到时候只改
        #    new_scale 的计算即可，重新应用 QSS 的链路是现成的。
        if abs(new_scale - self.scale) > 0.01:
            self.scale = new_scale
            self._apply_qss()
        # 同步最大化/还原按钮图标与外壳圆角
        self._sync_max_flag()

    def _warn_readonly(self):
        warn(self, "当前没有管理员权限（UAC 提权被拒绝），写入系统设置的选项不可用。\n\n"
                  "关闭软件后重新打开，在 UAC 询问里点「是」即可。")

    # ---------- 检查更新（功能已按用户要求整体停用：UI 入口与启动检查都关） ----------
    def _startup_update_check(self):
        """已停用：设置页的开关与「检查更新」按钮已删，启动也不联网查询。
        check_update 键不再读写。"""
        return

    def _show_update_dialog(self, r):
        """新版提示：去下载（打开 GitHub Release）/ 以后再说。"""
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        dlg = QMessageBox(self)
        dlg.setWindowTitle("发现新版本")
        dlg.setIcon(QMessageBox.Information)
        dlg.setText("%s v%s 已发布（当前 v%s）。"
                    % (APP_NAME, r.get("latest") or "?", APP_VER))
        notes = (r.get("notes") or "").strip()
        dlg.setInformativeText(notes[:600] if notes else "可到 GitHub 下载新版本。")
        b_go = dlg.addButton("去下载", QMessageBox.AcceptRole)
        dlg.addButton("以后再说", QMessageBox.RejectRole)
        _center_dialog(dlg)
        dlg.exec()
        _go = dlg.clickedButton() is b_go      # 先取值，再释放对话框
        dlg.deleteLater()
        if _go:
            QDesktopServices.openUrl(QUrl(r.get("url") or GITHUB_URL))

    def check_update_now(self, manual=True):
        """手动检查（设置页按钮）：不受每日一次限制，结果如实反馈。
        """
        self.busy("正在检查更新…")

        def done(r):
            self.idle()
            r = r or {}
            if not r.get("ok"):
                tried = r.get("tried") or []
                detail = "\n".join("· " + t for t in tried[-5:]) or "· （没有可用通道）"
                info(self, "检查更新失败",
                     "所有通道都没能连上 GitHub。\n\n已尝试：\n%s\n\n"
                     "如果你能用浏览器打开 GitHub，说明本机有代理，但本程序没走到 ——\n"
                     "请把代理软件的「系统代理」打开，或把它的 HTTP 端口告诉我。\n\n"
                     "详细过程：%s"
                     % (detail, os.path.join("data", "update_check.log")))
            elif r.get("has_new"):
                self._show_update_dialog(r)
            else:
                info(self, "已是最新版本",
                     "当前 v%s 已是最新版本。\n\n（本条通过「%s」获取）"
                     % (APP_VER, r.get("via") or "GitHub"))

        Tasks.run(self, lambda: S.check_update(APP_VER), done,
                  on_fail=lambda m: (self.idle(),
                                     info(self, "检查更新失败", _friendly_net_err(m)))[1])

    def _search_focus_tab(self, key, title):
        """搜索点进页面后：切到该功能所在的页签。优先调页面的 focus_feature；
        没实现的页退化为按页签文字匹配。延后一拍，等懒建页面完成。"""
        def _apply():
            try:
                p = self.pages.get(key)
                if p is None:
                    return
                fn = getattr(p, "focus_feature", None)
                if callable(fn):
                    fn(title or "")
                    return
                t = (title or "").strip()
                if not t:
                    return
                for tw in p.findChildren(QTabWidget):
                    for i in range(tw.count()):
                        tt = tw.tabText(i)
                        if tt and (tt in t or t in tt):
                            tw.setCurrentIndex(i)
                            return
            except Exception:
                pass                         # 附加定位失败不影响正常切页

        QTimer.singleShot(30, _apply)

    def goto_index(self, i):
        self.goto(self.NAV[i][0])

    def goto(self, key):
        # 懒建改为「延后一拍」：先把切页动作（侧栏高亮 / 标题 / stack 下标）同步做完，
        # 让用户立刻看到反馈，再在下一拍实例化页面。页面实例化是纯 CPU 的控件构建
        # （实测 10~120ms，电源 / 磁盘工具 / 网络信息等较重的页尤其明显），若塞在点击
        # 回调里会阻塞主线程，表现为「点一下、整窗卡一下才切」。首次进入该页跳过动画。
        page = self.pages.get(key)
        is_first = page is None and key in self._page_cls
        for i, (k, _, _) in enumerate(self.NAV):
            if k == key:
                # 隐藏页从大类进去：侧栏高亮停在它所属的大类上，
                # 否则会出现「整列没有一项高亮」的空状态（用户会以为跑丢了）
                hl = self.HUB_OF.get(k, k)
                for j, (k2, _, _) in enumerate(self.NAV):
                    if k2 == hl:
                        b = self.group.button(j)
                        if b is not None:      # 隐藏页没有按钮
                            b.setChecked(True)
                        break
                self.stack.setCurrentIndex(i)
                self.title_lb.setText(self.NAV[i][1])
                if not is_first:
                    self._fade_page(self.scrolls[k])   # 已建页才播翻页动画
                # 面包屑：大类 › 页名。从大类进去的隐藏页统一用**所属大类**作前缀
                # （「系统调试 › 系统优化」「清理与诊断 › 垃圾清理」）—— 2026-12-31
                # 起不再读隐藏页自己的 NAV_GROUPS（那样会串成「维护与修复 › 系统优化」）。
                _g = self.NAV_GROUPS.get(k)
                if k in self.HUB_OF:
                    _g = self.NAV_GROUPS.get(self.HUB_OF[k]) or ""
                _g = _g or ""
                _pn_me = self.NAV[i][1]
                # 大类入口页自身（组名 == 页名，如「系统调试」）不重复成「X › X」
                _cr = ("%s › %s" % (_g, _pn_me)) if (_g and _g != _pn_me) else _pn_me
                # 顶层页（概览 / 6 个大类 / 设置）：大标题已经是页名，下面不再重复一行小字
                if k not in self.HUB_OF and (_cr == _pn_me
                                             or k in self.HUB_OF.values()):
                    _cr = ""
                self.crumb_lb.setText(_cr)
                # 参考 A（2027-01-02）：概览页用自己的「系统 › 概览 + 系统概览」大标题，
                # 顶部 TopBar 在这页隐藏（其它页照旧）；离开时恢复。
                try:
                    self._topbar.setVisible(key != "overview")
                except Exception:
                    pass
                self._set_foot_src(k)      # 底部状态条按页换数据来源
                # 二级页：显示「← 返回 <大类名>」
                _par = self.HUB_OF.get(k)
                if _par:
                    _pn = dict((_x[0], _x[1]) for _x in self.NAV).get(_par, "上一级")
                    self.btn_back_page.setText("← 返回%s" % _pn)
                    self.btn_back_page.setVisible(True)
                else:
                    self.btn_back_page.setVisible(False)
                break
        if is_first:
            # 延后懒建：下一拍再实例化，避免阻塞切页这一拍（详见函数头注释）。
            def _build():
                if key in self.pages:      # 快速连点 / 重入兜底：可能已被建好
                    return
                try:
                    # 1.6：先按需 import 页面模块（缓存命中时是一次 dict 查找），
                    # 再实例化控件。失败（spec 写错 / 模块缺失）时**抛在这里**、
                    # 由下面兜住：本页留骨架，下次进页重试 —— 不静默吞成空白页。
                    p = self._resolve_page_cls(key)(self)
                except Exception:
                    return                 # 懒建失败不致命：本页留空（骨架），下次再进重试
                # 页级域色（P1）：domain 属性让 QSS 给本页所有一级卡加域色顶线
                _d = self.NAV_DOMAINS.get(key) or ""
                if _d:
                    p.setProperty("domain", _d)
                self.pages[key] = p
                # setWidget 会转移所有权并**销毁旧骨架**（Qt 文档明确），无需手动清理
                self.scrolls[key].setWidget(p)
                try:
                    p.first_show()
                    fit_labels(p)
                except Exception:
                    pass
                # 埋点：每页首次构建耗时（骨架屏/预热的效果就看这一列分布）
                SP.mark("page_first:" + key)
                if key == "overview":
                    # 概览页可用 = 用户真正能开始操作的时刻 → 落一次启动日志
                    SP.mark("overview_ready")
                    SP.dump()
            QTimer.singleShot(0, _build)
        elif page:
            def _show():
                page.first_show()
                fit_labels(page)
            QTimer.singleShot(0, _show)

    # 底部状态条「数据来源」：按页给一句说明（效果图的 .foot 左段）
    NAV_SRC = {
        "power": "powercfg",
        "cleanup": "本机扫描",
        "hub": "本机扫描",
        "regtool": "注册表扫描",
        "network": "netsh / ping",
        "netinfo": "系统网络表",
        "dns": "DoH 探测",
        "startup": "注册表 / 系统服务",
        "anticheat": "系统服务 / 注册表",
        "float": "本机实时采样",
    }

    def set_nav_badge(self, key, txt):
        """侧栏计数角标（效果图的 .cnt）：跟在名称后面的浅色小字，如「清理与诊断  2.1G」。
        注意：goto 的标题/面包屑都读 NAV 表，不读按钮文本，改这里不影响导航。"""
        _bk = self.HUB_OF.get(key, key)
        for i, (k, name, _cls) in enumerate(self.NAV):
            if k == _bk:
                b = self.group.button(i)
                if b is not None:
                    b.setText(("%s   %s" % (name, txt)) if txt else name)
                break

    def _dot_icon(self, domain):
        """侧栏域色圆点图标（效果图的 .ic）。颜色取当前主题调色板。
        按真实 DPR 生成（原来固定 16×16，高 DPI 放大后发虚）。"""
        dpr = _UI.screen_dpr()
        px = max(1, int(round(16 * dpr)))
        pm = QPixmap(px, px)
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(T.palette(self.dark).get(domain, "#888888")))
        p.drawEllipse(2, 2, 12, 12)          # 逻辑坐标 16×16（setDevicePixelRatio 后）
        p.end()
        return QIcon(pm)

    def _nav_toggle_icon(self):
        """侧栏折叠按钮图标（三横线，当前主题色）；主题切换时要重画。"""
        return _UI.icon("menu", T.get_color("TEXT2", self.dark), 16)

    def _nav_icon(self, key, domain):
        """侧栏图标：ui_icons 里配了对应 key 就画线性图（域色），否则退回圆点。

        NAV key 和图标名不总是一回事（optimize→gear、netinfo→browser…），
        映射表在 _NAV_ICON 里，两处（构造 + 主题切换重画）共用这一个入口。
        """
        name = self._NAV_ICON.get(key)
        if name:
            pal = T.palette(self.dark)
            col = (pal.get(domain) if domain else None) or pal.get("ACCENT_MEM") \
                or pal.get("TEXT2") or "#888888"
            try:
                return _UI.icon(name, col, 16, 2.0)
            except Exception:
                pass
        return self._dot_icon(domain)

    def _set_foot_src(self, key):
        """底部状态条：数据来源（效果图的 .foot 左段）；刷新时间由 on_refresh 追加。"""
        self._foot_key = key
        try:
            # 走 _set_foot：文案按状态条宽度省略，窄窗口不会出现半截字
            self._set_foot("数据来源：%s" % self.NAV_SRC.get(key, "本机实时探测"))
        except (AttributeError, RuntimeError):
            pass

    def _fade_page(self, w):
        """页切换动画：**轻量单页微滑**（120ms、12px、纯位移）。
        旧实现是「旧页 show+raise_ 叠在新页上 + 新页右滑」的双向推：两个 QScrollArea
        同时 move，内容多的页（概览/清理）每帧整页重绘，实测卡顿；且快速切换时被打断
        的动画会让 scroll 停在非 (0,0) 的残留位置（ports 曾卡在 (56,0)）。
        这里只让**新页**从 12px 微滑入，旧页交给 QStackedWidget 直接 hide（不叠加、
        不 move），逐帧重绘量减半以上；结束与被打断都强制归位 (0,0)，杜绝残留。
        播完即停，无常驻定时器 / 特效层 / 后台空转。
        ⚠️ 崩溃点同前：新动画先停旧的，回调捕 RuntimeError（控件销毁时兜底）。
        """
        from PySide6.QtCore import QPoint
        # 停旧动画（快速切换时上一个新页滑入还没跑完）
        for _n in ("_fade_pos",):
            old = getattr(self, _n, None)
            if old is not None:
                try:
                    old.stop()
                    _t = old.targetObject()      # 被打断的目标控件：立即归位，杜绝隐藏页残留
                    if _t is not None:
                        _t.move(0, 0)
                    old.deleteLater()
                except RuntimeError:
                    pass              # 刻意静默：上一个动画所属控件已销毁
        # 强制归位：上一次被打断时可能停在半路（非 0），先归零再滑，杜绝残留偏移
        try:
            w.move(0, 0)
        except RuntimeError:
            pass
        # 新页从右侧 12px 微滑入 → 0（PPT 推入感，但只动新页一个 scroll）
        try:
            w.move(6, 0)
        except RuntimeError:
            pass
        ap = QPropertyAnimation(w, b"pos", w)
        ap.setDuration(80)
        ap.setStartValue(QPoint(6, 0)); ap.setEndValue(QPoint(0, 0))
        ap.setEasingCurve(QEasingCurve.OutCubic)

        def _done():
            try:
                w.move(0, 0)   # 保险：新页 pos 归位
            except RuntimeError:
                pass
            try:
                ap.deleteLater()
            except RuntimeError:
                pass

        ap.finished.connect(_done)
        self._fade_pos = ap
        ap.start()

    def go_back(self):
        """回到当前页所属的大类（二级页专用）。"""
        key = self.NAV[self.stack.currentIndex()][0]
        self.goto(self.HUB_OF.get(key, "overview"))

    def on_refresh(self):
        page = self.pages.get(self.NAV[self.stack.currentIndex()][0])
        if page:
            page.reload()          # 手动刷新 = 丢掉会话缓存，真的重读一遍
            # 底部状态条同步「数据来源 + 上次刷新」（v1.6 对齐效果图）
            try:
                self._set_foot("数据来源：%s · 上次刷新 %s" % (
                    self.NAV_SRC.get(getattr(self, "_foot_key", ""), "本机实时探测"),
                    time.strftime("%H:%M:%S")))
            except (AttributeError, RuntimeError):
                pass

    def _focus_search(self):
        """Ctrl+F：聚焦当前页第一个可见的搜索框（没有就什么都不做）。"""
        page = self.pages.get(self.NAV[self.stack.currentIndex()][0])
        if page is None:
            return
        for le in page.findChildren(QLineEdit):
            if le.isVisible() and le.isEnabled():
                le.setFocus()
                le.selectAll()
                return
        # 本页没有搜索框 → 回退到标题栏的全局搜索（跨页找功能，比页内搜索更有用）
        sb = getattr(self, "search", None)
        if sb is not None:
            try:
                sb.ed.setFocus()
                sb.ed.selectAll()
            except Exception:
                pass

    def _esc_back(self):
        """Esc：从二级页返回所属大类。其它页不处理。"""
        key = self.NAV[self.stack.currentIndex()][0]
        if key in self.HUB_OF:
            self.go_back()

    def notify_changed(self, *keys):
        """某页做了写操作后，让受影响的大类丢缓存重读系统状态。
        """
        for k in keys:
            p = self.pages.get(k)
            if p is not None and getattr(p, "loaded", False):
                try:
                    p.reload()
                except Exception:
                    pass

    def notify_all_changed(self):
        """恢复设置这类全局操作：所有已加载页全部重读。"""
        self.notify_changed(*self.pages.keys())

    def busy(self, msg="处理中…"):
        self.spinner.setText("⏳ " + msg)
        try:
            self.pb_busy.setVisible(True)
        except (AttributeError, RuntimeError):
            pass            # 构造途中就被调用时控件还没建好

    def idle(self):
        self.spinner.setText("")
        try:
            self.pb_busy.setVisible(False)
        except (AttributeError, RuntimeError):
            pass

    # ---------- 退出时自动保存 / 最小化到托盘 ----------
    def changeEvent(self, e):
        if e.type() == QEvent.WindowStateChange:
            self._sync_monitor_pause()
        elif e.type() == QEvent.ThemeChange and self.theme_mode == "system":
            # Qt 在系统换深浅色时也会发 ThemeChange（比 colorSchemeChanged 更早），
            # 两条都接上：哪条先到都行，重复触发也只是「值没变 → 什么都不做」。
            self._apply_theme_mode()
        super().changeEvent(e)

    def showEvent(self, e):
        super().showEvent(e)
        # 首次显示时确保样式（字号/DPI）已按本窗口的 scale/font_base 应用。
        # ⚠️ 这个类里以前 showEvent 定义了两次（构造函数后面还有一份），
        # Python 只保留最后一个 → 那段 _qss_ready 逻辑一直是死代码，已合并到这里。
        if not getattr(self, "_qss_ready", False):
            self._qss_ready = True
            self._apply_qss()
        self._sync_monitor_pause()
        # 首次显示后再夹一次屏幕：show 之前拿到的 availableGeometry 在部分高 DPI
        # 环境里是**物理像素**，而窗口尺寸是逻辑像素 —— 按它算比例会把窗口放大到
        # 出屏（150% 屏上 780 逻辑 = 1170 物理 > 1080，底部/右侧整块在屏外）。
        # 所以不依赖 DPI 语义，直接比较「实际窗口 frame」与「可用区」，越界就缩回来。
        if not getattr(self, "_clamped_once", False):
            self._clamped_once = True
            QTimer.singleShot(0, self._clamp_to_screen)

    def _clamp_to_screen(self):
        """窗口比屏幕大就等比缩到可用区 92% 并居中（高 DPI / 换屏后的自愈）。"""
        try:
            scr = self.screen().availableGeometry()
        except (AttributeError, RuntimeError):
            return
        fg = self.frameGeometry()
        # 位置越界（右下角跑到屏外）也要拉回来
        out = (fg.right() > scr.right() or fg.bottom() > scr.bottom()
               or fg.left() < scr.left() or fg.top() < scr.top())
        if fg.width() <= scr.width() and fg.height() <= scr.height() and not out:
            return
        nw = min(fg.width(), int(scr.width() * 0.92))
        nh = min(fg.height(), int(scr.height() * 0.92))
        nw = max(760, min(nw, scr.width() - 8))
        nh = max(540, min(nh, scr.height() - 8))
        self._base_w, self._base_h = nw, nh
        self.resize(nw, nh)
        self.move(scr.x() + max(0, (scr.width() - nw) // 2),
                  scr.y() + max(0, (scr.height() - nh) // 2))

    def hideEvent(self, e):
        super().hideEvent(e)
        self._sync_monitor_pause()

    # ---------- 关闭行为 / 窗口可见性 → 后台监测开关 ----------
    def _close_action(self):
        """关闭窗口时怎么做：ask（每次询问）/ tray / exit。
        """
        act = self.settings.get("close_action")
        if act in ("ask", "tray", "exit"):
            return act
        return "tray" if self.settings.get("minimize_to_tray") else "ask"

    @staticmethod
    def _close_pick(clicked, b_tray, b_exit, b_cancel=None):
        """把「点了哪个按钮」翻译成动作：tray / exit / ask（ask = 不关闭）。
        """
        if clicked is b_tray:
            return "tray"
        if clicked is b_exit:
            return "exit"
        return "ask"
    
    def _ask_close_action(self):
        """问一次：最小化到托盘，还是直接退出。返回 ask 表示用户取消了关闭。"""
        m = QMessageBox(self)
        m.setIcon(QMessageBox.Question)
        m.setWindowTitle("关闭 %s" % APP_NAME)
        m.setText("要最小化到系统托盘，还是直接退出程序？")
        m.setInformativeText(
            "最小化到托盘 —— 窗口收进托盘，<b>性能监测暂停</b>"
            "（核心调度等已经写入系统的设置不受影响），双击托盘图标即可恢复。\n"
            "直接退出 —— 完全关闭本程序。\n"
            "（点右上角 ×、按 Esc 或点「取消」都只是关掉本对话框，不会关闭软件。）")
        b_tray = m.addButton("最小化到托盘", QMessageBox.AcceptRole)
        b_exit = m.addButton("退出程序", QMessageBox.DestructiveRole)
        # 「取消」既是显式选项，也是 Esc 与右上角 × 的落点 —— 三者都表示「不关闭」。
        # （Qt 只有在没有 RejectRole 按钮时，点 × 才会给出 clickedButton()=None；
        #   一旦有，它就把 × 映射到那个按钮上，所以不能用 None 来判「取消」。）
        b_cancel = m.addButton("取消", QMessageBox.RejectRole)
        m.setEscapeButton(b_cancel)
        m.setDefaultButton(b_tray)
        cb = QCheckBox("记住我的选择，下次不再询问")
        m.setCheckBox(cb)
        _center_dialog(m)
        m.exec()
        act = self._close_pick(m.clickedButton(), b_tray, b_exit, b_cancel)
        remember = cb.isChecked()      # 先取值：下面 deleteLater 之后不再碰控件
        m.deleteLater()                # 不把隐藏的模态框留在控件树里
        if act == "ask":      # 取消（含 Esc / 右上角 ×）：不记住、不关闭
            return "ask"
        if remember:
            self.settings["close_action"] = act
            self.settings["minimize_to_tray"] = (act == "tray")
            try:
                settings_save(self.settings)
            except Exception:
                pass
        return act

    def _sync_monitor_pause(self):
        """窗口被最小化 / 收进托盘 → 暂停后台监测；重新显示 → 恢复。
        """
        try:
            paused = bool(self.isMinimized() or self.isHidden())
        except Exception:
            return
        # 悬浮窗还在显示 → 不能停采样，否则窗里的数字冻住
        _fw = getattr(self, "_float", None)
        if _fw is not None and _fw.isVisible():
            paused = False
        prev = getattr(self, "_mon_paused", None)
        if paused == prev:
            return
        self._mon_paused = paused
        try:
            S.set_monitor_paused(paused)
        except Exception:
            pass
        if not paused and prev is True:
            self._kick_visible_page()

    def _kick_visible_page(self):
        """恢复窗口时立刻把当前页的实时数据补一次，别让用户盯着暂停前的旧数字。"""
        try:
            page = self.pages.get(self.NAV[self.stack.currentIndex()][0])
        except Exception:
            return
        if page is None:
            return
        for name in ("tick", "tick_perf", "tick_net"):
            fn = getattr(page, name, None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    pass

    def closeEvent(self, e):
        if self._closing:
            self._quit_now(e)
            return
        act = self._close_action()
        if act == "ask":
            act = self._ask_close_action()
            if act == "ask":              # 用户取消了关闭
                e.ignore()
                return
        if act == "tray":
            e.ignore()
            self.hide()
            self._sync_monitor_pause()    # 收进托盘 → 停掉后台监测
            tray = getattr(self, "tray", None)
            if tray is not None:
                tray.showMessage(
                    APP_NAME,
                    "已最小化到系统托盘，性能监测已暂停；双击图标即可恢复。",
                    QSystemTrayIcon.Information, 1800)
            return
        self._quit_now(e)

    def _quit_now(self, e):
        """真正退出：保存状态、通知各页、收起托盘图标。"""
        try:
            # 置退出标志：Tasks.run 会据此拒绝再起新任务；各页 1 秒轮询也靠
            # page_active() 判可见性，隐藏后立刻停止。
            self._closing = True
            self.hide()
            for page in self.pages.values():
                if hasattr(page, "on_exit"):
                    page.on_exit()
            self.settings.pop("last_page", None)   # 打开固定显示概览页
            # 最大化时 width/height 是整块屏幕尺寸，存下去下次会"看着像最大化"；
            # 所以只在普通状态记录。x/y 也要存，否则每次都回到原位。
            if not self.isMaximized():
                self.settings["window"] = {
                    "w": self.width(), "h": self.height(),
                    "x": self.x(), "y": self.y()}
            settings_save(self.settings)
            if getattr(self, "tray", None):
                self.tray.hide()
        except Exception:
            pass
        # 后台任务先收尾再让窗口销毁（防止退出瞬间访问已释放控件）
        try:
            Tasks.shutdown(800)
        except Exception:
            pass
        super().closeEvent(e)


# ---------------- 向后兼容：`app.<页面类>` 仍可访问（PEP 562 模块级 __getattr__） ----------------
# 惰性化之后 app.py 不再 import 那 25 个页面类，但**外部（测试 / 脚本 / 以后的插件）
# 一直用 `A.DNSPage` / `A.RegistryToolsPage` 这种写法**：audit_features.py 里至少
# 十来处（`A.SoftwarePage(_w70)`、`issubclass(getattr(A, n), Page)` …），
# regress_all.py 也会 `A.ResidualDialog = ...` 打桩。
# 与其去改一堆别人的断言，不如让 `app.<类名>` 继续可用：PEP 562 的模块级
# `__getattr__` 只在"属性找不到"时被调用，正好用来按需 import 对应的页面模块。
# 好处：既不破坏任何老调用点，也不把 import 拉回启动路径。
_LAZY_ATTR_INDEX = None


def __getattr__(name):
    """模块级惰性属性：`app.OverviewPage` / `app.DNSPage` / … 按需解析。

    只解析 NAV 里登记过的页面类（名字 → "模块:类名" 的 spec 是唯一事实来源），
    其它名字照常抛 AttributeError（`hasattr(A, "xx")` 语义不变）。

    ⚠️ 不要在这里 `import` 除页面模块以外的东西，也不要做任何"顺手初始化" ——
    它可能在任何时刻被任何一次属性访问触发。
    """
    global _LAZY_ATTR_INDEX
    if name.startswith("__"):
        raise AttributeError("module %r has no attribute %r" % (__name__, name))
    if _LAZY_ATTR_INDEX is None:
        _idx = {}
        for _k, _n, _spec in MainWindow.NAV:
            _mod, _sep, _attr = _spec.partition(":")
            if _mod and _attr:
                _idx[_attr] = (_mod, _attr)
        _LAZY_ATTR_INDEX = _idx
    _hit = _LAZY_ATTR_INDEX.get(name)
    if _hit is None:
        raise AttributeError("module %r has no attribute %r" % (__name__, name))
    return getattr(importlib.import_module(_hit[0]), _hit[1])


CLI_HELP = """win系统工具箱 命令行模式（不打开界面）

  WinToolbox.exe --report [路径]      导出 HTML 系统报告
  WinToolbox.exe --report-md [路径]   导出 Markdown 报告
  WinToolbox.exe --startup-log [n]    打印最近 n 次启动的耗时摘要（默认 5）
  WinToolbox.exe --help               显示这段帮助

不写路径时默认存到数据目录的 reports\\ 下，文件名带时间戳。
两个 --report* 可以同时给，各写一份。
报告全部为只读探测：不写注册表、不停服务、不删文件。
--startup-log 读的是 WinToolbox_Data\\log\\startup.log（每次启动自动记一行）。
"""


def _arg_value(argv, flag):
    """取 `--flag value` 里的 value；没有或不以非 -- 开头则返回 None。"""
    try:
        i = argv.index(flag)
    except ValueError:
        return None
    if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
        return argv[i + 1]
    return None


def cli_main(argv):
    """命令行入口。返回 None = 不是 CLI 调用（继续走 GUI），否则返回退出码。

    ⚠️ 必须在 `QApplication` 创建**之前**调用 —— 否则导个报告会先闪一个窗口、
      甚至为了它去走提权流程。
    """
    # ⚠️ 内部开关（提权哨兵 / 模式偏好）必须**先剔掉**再判"是不是 CLI 调用"：
    #    提权重启时子进程的命令行里带着 `--wtb-elevated`（见 relaunch_as_admin），
    #    老代码把它当成"用户给了未知参数" → 打印用法 + `sys.exit(2)` 直接退出。
    #    结果：UAC 点「是」之后**什么都没发生**（父进程已 sys.exit(0)，子进程自己
    #    退出 2）—— 源码态下"提权重启"整条路是死的。属于启动路径的既有缺陷，
    #    1.6 T01 顺手修掉。
    flags = [a for a in (argv or []) if a.startswith("--")
             and a not in (_ELEVATED_FLAG, "--admin-mode", "--normal-mode")]
    if not flags:
        return None
    if "--help" in flags or "-h" in flags:
        print(CLI_HELP)
        return 0
    # 隐藏内部模式（Defender 完整修复的 SYSTEM 步骤）：由临时 SYSTEM 计划任务拉起，
    # 只跑服务/注册表复位并写结果 JSON，不开窗口、不提权、不加载设置。
    if "--defender-repair-sys" in flags:
        _out = _arg_value(argv, "--defender-repair-sys")
        try:
            from services import defender_repair as _dr
            _dr.run_system_fix(_out)
            return 0
        except Exception as _e:            # noqa: BLE001
            if _out:
                try:
                    with open(_out, "w", encoding="utf-8") as _f:
                        json.dump({"ok": False, "error": repr(_e)}, _f)
                except OSError:
                    pass
            return 1
    # 启动耗时：只读 log/startup.log，不起 Qt、不碰系统。放最前面（先于 jobs），
    # 这样 `--startup-log` 单独用时不会顺手去导报告。
    if "--startup-log" in flags:
        try:
            n = int(_arg_value(argv, "--startup-log") or 5)
        except (TypeError, ValueError):
            n = 5
        print(SP.summary(n))
        return 0
    jobs = []
    if "--report" in flags:
        jobs.append(("--report", "html"))
    if "--report-md" in flags:
        jobs.append(("--report-md", "md"))
    if not jobs:
        print("未知参数：%s\n\n%s" % (" ".join(flags), CLI_HELP), file=sys.stderr)
        return 2

    try:
        from services import report as R
        data = R.report_data()
    except Exception as e:
        print("生成报告失败：%s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 1

    for flag, kind in jobs:
        try:
            text = R.report_md(data) if kind == "md" else R.report_html(data)
            ext = "." + kind
            out = _arg_value(argv, flag) or os.path.join(
                S.DATA_ROOT, "reports",
                "系统报告_%s%s" % (time.strftime("%Y%m%d_%H%M%S"), ext))
            d = os.path.dirname(os.path.abspath(out))
            if d:
                os.makedirs(d, exist_ok=True)
            with open(out, "w", encoding="utf-8") as f:
                f.write(text)
            print(out)
        except Exception as e:
            print("写文件失败：%s: %s" % (type(e).__name__, e), file=sys.stderr)
            return 1
    return 0


# ---- 崩溃追踪：闪退时把 traceback 落到 crash.log（否则只能靠用户复现盲查）----
# 这些状态必须活在整个进程生命周期里：faulthandler 要一直持有文件对象，
# excepthook 要持有「上一个 hook」以便兜底后继续走默认行为。
_crash_f = None
_crash_prev_excepthook = None
_crash_prev_thread_hook = None


def _enable_crash_tracking():
    """启用崩溃追踪：faulthandler + sys/threading.excepthook 统一写 crash.log。

    闪退时若留不下 traceback，只能靠用户复现盲查。这里在 ``main()`` 最早时机
    （QApplication 创建之前）接上两层兜底：

    1. ``faulthandler`` —— C 层崩溃（如 Qt 内部的 0xC0000005 访问冲突）由它把
       全线程的 Python 栈打印到文件；这是唯一能在 ``setStyleSheet`` 这类崩溃里
       留下「崩在哪一行」线索的机制。
    2. ``sys.excepthook`` / ``threading.excepthook`` —— 兜住未捕获的 Python 异常
       （Qt 事件循环里很多异常会被吞，后台线程的异常默认更是静默），追加写同一个
       文件，且**不阻断**默认行为（写完仍调原 hook）。

    ⚠️ 写日志必须异常安全：绝不能因为写 crash.log 又崩一次。faulthandler 是
    C 层钩子、不能依赖 Python 锁，因此这里直接 open 一个**二进制追加**文件对象，
    进程生命周期内保持打开，faulthandler 每次崩溃时直接往 fd 里追加；两个
    excepthook 也用同一 fd 以 UTF-8 字节写入，避免与 faulthandler 交错。
    """
    global _crash_f, _crash_prev_excepthook, _crash_prev_thread_hook
    try:
        os.makedirs(S.LOG_DIR, exist_ok=True)
        if _crash_f is None:
            _crash_f = open(os.path.join(S.LOG_DIR, "crash.log"), "ab")
        # faulthandler 输出 UTF-8 字节 → 必须给二进制文件，不能混用文本缓冲
        faulthandler.enable(file=_crash_f, all_threads=True)
    except Exception:
        _crash_f = None              # 目录只读/无权限：追踪失效也不拦启动

    def _write_crash(text):
        """把一段文本编码后追加进 crash.log；任何失败都静默。"""
        try:
            if _crash_f is not None:
                _crash_f.write(text.encode("utf-8", "replace"))
                _crash_f.flush()
        except Exception:
            pass

    if _crash_prev_excepthook is None:
        _crash_prev_excepthook = sys.excepthook

        def _excepthook(et, ev, tb):
            try:
                _write_crash(
                    "\n=== 未捕获异常 %s ===\n%s\n"
                    % (time.strftime("%Y-%m-%d %H:%M:%S"),
                       "".join(traceback.format_exception(et, ev, tb))))
            except Exception:
                pass
            # 不阻断默认行为：标准错误输出照旧
            return _crash_prev_excepthook(et, ev, tb)

        sys.excepthook = _excepthook

    if _crash_prev_thread_hook is None:
        _crash_prev_thread_hook = getattr(threading, "excepthook", None)

        def _thread_excepthook(args):
            try:
                _write_crash(
                    "\n=== 后台线程未捕获异常 %s ===\n%s\n"
                    % (time.strftime("%Y-%m-%d %H:%M:%S"),
                       "".join(traceback.format_exception(
                           args.exc_type, args.exc_value, args.exc_traceback))))
            except Exception:
                pass
            if _crash_prev_thread_hook is not None:
                return _crash_prev_thread_hook(args)

        threading.excepthook = _thread_excepthook


def main():
    # ---- 崩溃追踪：在 QApplication 之前、在 CLI 之前就接上 ----
    # 必须在任何可能闪退的代码之前启用，否则崩了还是留不下 traceback。
    _enable_crash_tracking()

    # ---- CLI 分支：必须在**任何 GUI 之前**处理 ----
    # 导个报告不该弹窗口，也不该为了它去提权 / 读界面设置。
    _rc = cli_main(sys.argv[1:])
    if _rc is not None:
        sys.exit(_rc)

    # high-DPI：PassThrough 让 dpr 保持真实值（如 150% → 1.5）。
    # 本应用的缩放模型是「手动缩放」：窗口尺寸与 QSS 字号都已按系统缩放（scale/font_base）
    # 预先放大，逻辑空间必须等于 物理/真实缩放 才能比例正确。
    # 旧版用 Round（150% → dpr=2）：字号物理偏大 33% + 逻辑空间少 25%，
    # 叠加后所有接近满宽的单行文本（指标条副标题等）尾部被裁 —— 已修复。
    try:
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    i18n.install()
    # 字体平滑：高 DPI 下关闭 hinting + 灰度抗锯齿（默认 hinting 会让缩放后的
    # 字形笔画粗细不匀，在 125%/150% 屏上看着像「锯齿」）。
    _app_font = QFont("Segoe UI Variable Text", 9)
    try:
        _app_font.setHintingPreference(QFont.PreferNoHinting)
        _app_font.setStyleStrategy(QFont.PreferAntialias)
    except Exception:
        pass
    app.setFont(_app_font)
    SP.mark("qapp_created")

    # ---- 阶段0：权限 —— **强制管理员**（2026-10-28 用户要求） ----
    # 打包版由 manifest（requireAdministrator）在进程创建前弹 UAC；
    # 源码 `python app.py` 走这里的兜底：非管理员 → 以管理员重启自己。
    #
    # ⚠️ 用户要求：权限统一为管理员，「普通 / 管理员」的选择**不再生效**。
    #    选择模式的整套代码（choose_mode / --admin-mode / --normal-mode /
    #    settings 里的 uac_admin）**全部保留**，只是这里不拿它做判断。
    #    下面仍调用一次 choose_mode，仅为把用户的历史偏好留在变量里便于诊断；
    #    将来要恢复"可选普通模式"，把 `if not S.is_admin() ...` 改回
    #    `if _mode_pref == "admin" and not S.is_admin() ...` 即可。
    _mode_pref = choose_mode(sys.argv)          # 保留调用，不参与判定
    if not S.is_admin() and _ELEVATED_FLAG not in sys.argv:
        if relaunch_as_admin():
            sys.exit(0)                  # 已发起提权 → 当前进程退出，交给新进程
        # 用户在 UAC 上点了「否」/ 系统拒绝 → 不退出，降级为普通模式继续运行
        # （绝不能因为提权失败就让用户打不开软件）
    # 一律以**实际权限**为准：提权失败时若还当成管理员，界面按钮全可点，
    # 但真实写入全部失败 —— 那才是最坑的状态。
    admin_mode = S.is_admin()

    settings = settings_load()
    # 界面语言（zh / en）：必须在任何窗口/悬浮窗创建前生效
    i18n.switch_language("en" if str(settings.get("lang", "zh")).lower() == "en" else "zh")
    dark = bool(settings.get("dark", False))

    # ---- 阶段1：把旧版散落在程序根目录的数据搬进 WinToolbox_Data ----
    # 直接摊在程序目录下。只搬不删、逐项容错、幂等；即便全部失败也照常启动
    # （settings_load 仍会兼容读取旧位置，绝不会因为搬家把用户配置弄丢）。
    try:
        _moved, _merrs = S.migrate_legacy_layout()
        if _moved:
            print("[data] 已迁移 %d 项旧数据 → %s" % (_moved, S.DATA_ROOT))
        for _e in _merrs[:3]:
            print("[data] 迁移跳过：%s" % _e)
    except Exception as _e:                   # 迁移永远不该拦住启动
        print("[data] 迁移异常（已忽略）：%r" % _e)

    # ---- 阶段2：读取系统信息（分辨率 / DPI 缩放 / 系统字号） ----
    sysinfo = probe_system_info(app)
    app.setStyleSheet(T.build_qss(dark, 1.0, sysinfo["font_base"]))
    SP.mark("qss_applied")          # 埋点：QSS 拼装 + 首次 setStyleSheet（命中缓存时 <2ms）


    # ---- 阶段3：先算出主窗口尺寸，用同尺寸启动窗口展示加载过程 ----
    # 窗口逻辑基准不乘系统缩放：QSS px 由 dpr 自动放大物理尺寸，再乘会双重放大
    # （2K+150% 下窗口占屏 86% 的"画面很大"即此造成）。_ratio 只约束小屏。
    sg = app.primaryScreen().availableGeometry()
    sc = sysinfo["scale"]
    _ratio = 0.92 if sc <= 1.0 else (0.86 if sc <= 1.5 else 0.80)
    win_w = min(1180, int(sg.width() * _ratio))
    _hratio = 0.92 if sc <= 1.0 else (0.86 if sc <= 1.5 else 0.82)
    win_h = min(780, int(sg.height() * _hratio))
    screen_size = (sysinfo["screen_w"], sysinfo["screen_h"])

    splash = SplashWindow(dark=dark, scale=1.0, font_base=sysinfo["font_base"],
                          size=(win_w, win_h), screen_size=screen_size)
    splash.show()

    def _splash_beat(step, text, data=None):
        """推进启动窗一步，并让事件循环跑一拍 —— 替代原来两句 `time.sleep(0.25)`。

        原来那两句 sleep **不推进任何工作**，纯粹为了让启动窗"看起来有过程"：
        主线程被白按住 500ms（占旧启动总时长的 1/3，比惰性加载的收益还大 4 倍）。
        改成 `processEvents()` 之后：启动窗的进度条/文字照常刷新（观感一点不
        倒退，因为每一步都是真实阶段），而主线程立刻继续干活，时间不再被扔掉。
        """
        splash.step(step, text, data)
        QApplication.processEvents()

    _splash_beat(15, "正在读取系统信息…", sysinfo)
    _splash_beat(45, "正在应用系统缩放 %d%%（DPI %d）…"
                 % (round(sysinfo["scale"] * 100), sysinfo["dpi"]))
    _splash_beat(70, "正在初始化界面…")

    w = MainWindow(settings=settings, admin_mode=admin_mode, dark=dark,
                   sysinfo=sysinfo)
    SP.mark("window_built")         # 埋点：MainWindow 构造完成（外壳 + 26 个骨架）
    splash.step(92, "正在加载功能页面…")

    # ---- 阶段4：先离屏完成一次完整布局与 QSS 渲染 ----
    # DPI/缩放适配、字号重建、首帧 reflow 全部在不可见阶段做完，
    # 正式 show 的第一帧就是最终样子 —— 不再出现"显示出来后又调整文字/框格"。
    w.setAttribute(Qt.WA_DontShowOnScreen, True)
    w.show()
    for _ in range(4):
        QApplication.processEvents()
    w.hide()
    w.setAttribute(Qt.WA_DontShowOnScreen, False)

    # ---- 阶段5：正式显示（首帧即最终布局）----
    w.show()
    SP.mark("first_paint")          # 埋点：主窗口首帧可见（离屏预热布局的 129ms 已花完）
    SP.dump()                       # 两个标记齐了才落盘（见 startup_probe._REQUIRED）
    splash.step(100, "启动完成")
    QApplication.processEvents()
    splash.close()
    QTimer.singleShot(120, lambda: (w.raise_(), w.activateWindow()))
    # 启动 1.5s 后在后台量一遍垃圾量：更新侧栏角标 + 留给垃圾清理页直接用
    # （用户要求「每次启动重新统计，不要用上次的数据」）。
    # 刻意放在 main() 而不是 MainWindow.__init__：回归测试会反复建窗口，
    # 若在构造函数里起预扫，每建一个都会拉起一轮磁盘扫描、拖慢/干扰用例。
    QTimer.singleShot(1500, w._boot_junk_scan)
    # 启动后自动续清反作弊「彻底卸载」留下的待删除残余（1072 待删除 / 文件被占用）
    QTimer.singleShot(5000, w._maybe_anticheat_resume)
    # 网络质量连续采样：启动 40s 后第一次，之后每 10 分钟一次（抓间歇性卡顿）。
    # 放 main() 而不是 __init__：回归测试会反复建窗口，不该每次都起网络探测。
    _nq_timer = QTimer(w)
    _nq_timer.timeout.connect(w._net_quality_tick)
    _nq_timer.start(600000)
    QTimer.singleShot(40000, w._net_quality_tick)
    # 历史趋势采样（H5）：启动 35 秒后第一拍，之后每 60 秒一条（写 state\trend.jsonl）。
    # 与自动化一样放 main()：回归测试反复建窗口时不该每次起一个采样器。
    try:
        from services import trend as _trend_mod
        _trend_timer = QTimer(w)
        _trend_timer.timeout.connect(_trend_mod.trend_sample)
        _trend_timer.start(60000)
        QTimer.singleShot(35000, _trend_mod.trend_sample)
    except Exception:
        pass
    # 定时自动化（H4）：每 60 秒查一次到点任务；后台线程跑，不卡界面。
    _auto_timer = QTimer(w)
    _auto_timer.timeout.connect(lambda: _auto_tick(w))
    _auto_timer.start(60000)
    QTimer.singleShot(20000, lambda: _auto_tick(w))

    sys.exit(app.exec())


def _auto_tick(win):
    """定时自动化的一次检查（后台线程）：只跑「到点且启用」的任务。"""
    if getattr(win, "_auto_busy", False):
        return
    win._auto_busy = True

    def _work():
        try:
            from services import automation as _am
            _am.automation_tick()
        except Exception:
            pass                    # 刻意静默：定时任务失败不能影响主程序
        finally:
            try:
                win._auto_busy = False
            except Exception:
                pass

    try:
        threading.Thread(target=_work, daemon=True).start()
    except Exception:
        win._auto_busy = False


if __name__ == "__main__":
    main()
