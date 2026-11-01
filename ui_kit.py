# -*- coding: utf-8 -*-
"""WinToolbox 的界面基础件：格式化函数 + 进度反馈。

从 `app.py` 拆出来的第一批（A1 拆分）。

**只放不依赖 app 内部符号的东西** —— 这里不能 import `app`（会循环导入），
所以 `batch_run` 之类依赖 `Tasks` 的留在 app.py。往后拆页面时，
`card` / `notice` / `make_table` 这批"表格与卡片基础件"也会搬到这里来。
"""
import re
import time

from PySide6.QtCore import QTimer, QPropertyAnimation, QEasingCurve, Qt
from PySide6.QtWidgets import (QGraphicsOpacityEffect, QFrame, QLabel,
                               QVBoxLayout, QHBoxLayout, QSizePolicy,
                               QTableWidgetItem, QPushButton, QTableWidget,
                               QHeaderView, QAbstractItemView, QMenu)

import theme as T


# ==========================================================================
# 进度反馈
# ==========================================================================
class ProgressSpin:
    """把**后台线程**写的进度文本打到主窗口 spinner 上。

    ⚠️ 不让 worker 直接碰 Qt —— 跨线程动控件是最隐蔽的一类崩溃。
    做法：worker 只往一个 dict 写字符串（GIL 下单值读写安全），
    主线程用 120ms 的 QTimer 读出来显示（`busy()` 只改一个 QLabel）。
    定时器随操作结束立刻 stop，不常驻。
    """

    def __init__(self, win, state, initial="处理中…"):
        self.win, self.state = win, state
        # ⚠️ 初始文案也要写进 state —— 否则 120ms 后的第一次 tick 会拿空 state
        #    把用户刚看到的「正在关闭 Defender…」覆盖成光秃秃的「处理中…」。
        state.setdefault("msg", initial)
        self._t = QTimer(win)
        self._t.setInterval(120)
        self._t.timeout.connect(self._tick)
        try:
            win.busy(initial)
        except RuntimeError:
            pass
        self._t.start()

    def _tick(self):
        try:
            self.win.busy(self.state.get("msg") or "处理中…")
        except RuntimeError:
            self.stop()          # 窗口已销毁

    def stop(self):
        try:
            self._t.stop()
            self.win.idle()
        except RuntimeError:
            pass


def running(page, label):
    """单个长任务的「（已 N 秒）」进度。返回 `stop`，**必须在完成/失败回调里调用**。

        stop = running(self, "正在扫描…")
        Tasks.run(self, work, lambda r: (stop(), self._got(r))[1],
                  on_fail=lambda m: (stop(), warn(self, m))[1])
    """
    state = {}
    spin = ProgressSpin(page.win, state, label)
    t0 = time.time()
    tick = QTimer(page)
    tick.setInterval(500)
    tick.timeout.connect(lambda: state.__setitem__(
        "msg", "%s…（已 %d 秒）" % (label, int(time.time() - t0))))
    tick.start()
    def stop():
        tick.stop()
        spin.stop()
    return stop


# ==========================================================================
# 入场动画
# ==========================================================================
def fade_in(widget, delay_ms=0, dur=320):
    """入场淡入。错峰调用即得到一次编排好的入场序列。

    动画结束会摘掉 opacity effect —— 常驻 effect 会让子控件走离屏合成，
    文字抗锯齿变糊，且每秒刷新的面板会白白多一层合成开销。
    """
    eff = QGraphicsOpacityEffect(widget)
    eff.setOpacity(0.0)
    widget.setGraphicsEffect(eff)
    a = QPropertyAnimation(eff, b"opacity", widget)
    a.setDuration(dur)
    a.setStartValue(0.0)
    a.setEndValue(1.0)
    a.setEasingCurve(QEasingCurve.OutCubic)
    a.finished.connect(lambda w=widget: w.setGraphicsEffect(None))
    if delay_ms:
        QTimer.singleShot(delay_ms, a.start)
    else:
        a.start()
    widget._fade_anim = a          # 保引用，否则动画被 GC 会中断
    return a


# ==========================================================================
# 格式化（纯函数，无副作用）
# ==========================================================================
def fmt_bytes(n):
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return ("%d %s" % (n, u)) if u == "B" else ("%.1f %s" % (n, u))
        n /= 1024.0


def fmt_uptime(sec):
    # 读不到（None）/ 负数一律显示「—」，不要让一个字段把整张卡片带崩
    try:
        sec = int(sec)
    except (TypeError, ValueError):
        return "—"
    if sec < 0:
        return "—"
    d, r = divmod(sec, 86400)
    h, r = divmod(r, 3600)
    m = r // 60
    return ("%d 天 " % d if d else "") + "%d 小时 %d 分" % (h, m)


def fmt_temp(v):
    return ("%.0f°C" % v) if v is not None else "不支持"


def fmt_ghz(mhz):
    """MHz → '3.10 GHz'（不足 1000 时按 MHz 显示，读不到时 '—'）。"""
    try:
        mhz = float(mhz)
    except (TypeError, ValueError):
        return "—"
    if mhz <= 0:
        return "—"
    return ("%.2f GHz" % (mhz / 1000.0)) if mhz >= 1000 else ("%.0f MHz" % mhz)


# ---------------- 硬件名简称（主指标条一行放得下的具体信息） ----------------
def short_cpu_name(n):
    """'12th Gen Intel(R) Core(TM) i5-12500H' → 'i5-12500H'。

    保留有辨识力的型号段，去掉代际/厂商/Core 等前缀与 'CPU @ 2.50GHz' 尾巴。
    """
    s = re.sub(r"\((?:R|TM|C)\)", "", n or "")
    s = re.sub(r"^\s*\d+(?:th|st|nd|rd)\s+Gen\s+", "", s, flags=re.I)
    s = re.sub(r"^(?:Intel|AMD)\s+", "", s, flags=re.I)
    s = re.sub(r"^Core\s+", "", s, flags=re.I)
    s = re.sub(r"\s+CPU\s*@.*$", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= 26 else s[:25] + "…"


def short_hw_name(n, limit=24):
    """硬件名通用简称：去 (R)/(TM)、压空格，过长截断（显卡 / 网卡共用）。"""
    s = re.sub(r"\((?:R|TM|C)\)", "", n or "")
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= limit else s[:limit - 1] + "…"


def gpu_short(n):
    """显卡简称：去掉 NVIDIA GeForce / AMD Radeon 这类厂商前缀。

    指标条那一行窄，「RTX 3050 Laptop」比「NVIDIA GeForce RTX 3050 Laptop」好读；
    全名在悬停提示里。
    """
    s = (n or "").strip()
    for pre in ("NVIDIA GeForce ", "NVIDIA ", "AMD Radeon ", "AMD ", "Intel(R) ",
                "Intel "):
        if s.startswith(pre):
            s = s[len(pre):].strip()
            break
    return short_hw_name(s)


def is_dgpu(n):
    """名称启发式判断独显：N 卡全是独显；Intel 只有 Arc 是独显；
    AMD 看 RX / 数字型号（APU 核显叫「Radeon 680M」/「Radeon(TM) Graphics」）。"""
    s = (n or "").lower()
    if "nvidia" in s or "geforce" in s or "quadro" in s:
        return True
    if "intel" in s:
        return "arc" in s
    if "radeon" in s or "amd" in s:
        return bool(re.search(r"\b(rx|vega|vii|fury)\b", s)
                    or re.search(r"\bhd\s*\d{4}\b", s)
                    or re.search(r"\br[5-9]\s*\d{3}", s))
    return False


def fmt_mbps(v):
    """读写 / 收发速率：MB/s。"""
    if v is None:
        return "—"
    if v < 0.01:
        return "0.0 MB/s"
    if v >= 1024:
        return "%.2f GB/s" % (v / 1024.0)
    return "%.1f MB/s" % v


def fmt_rate(v):
    """网络速率：Mbps（性能计数器原生的比特速率单位）。"""
    if v is None:
        return "—"
    v = float(v)
    if v < 0.01:
        return "0.00 Mbps"
    if v >= 1000:
        return "%.2f Gbps" % (v / 1000.0)
    if v >= 10:
        return "%.1f Mbps" % v
    return "%.2f Mbps" % v


def fmt_linkspeed(mbps):
    """网卡协商速率：1000 Mbps -> 1.0 Gbps。"""
    try:
        v = float(mbps)
    except Exception:
        return "未知"
    if v <= 0:
        return "未知"
    if v >= 1000:
        return "%.1f Gbps" % (v / 1000.0)
    return "%.0f Mbps" % v


def fmt_pct(v):
    return ("%.0f%%" % v) if v is not None else "—"


# ==========================================================================
# 卡片 / 药丸 / 提示条（纯 Qt 构造，不依赖 app 内部符号）
# ==========================================================================
def card(title=None, right=None):
    f = QFrame()
    f.setObjectName("Card")
    v = QVBoxLayout(f)
    v.setContentsMargins(16, 14, 16, 14)
    v.setSpacing(10)
    if title:
        h = QHBoxLayout()
        h.setSpacing(8)
        lb = QLabel(title)
        lb.setObjectName("CardTitle")
        lb.setWordWrap(True)
        # 标题占满剩余宽度（stretch=1）而不是"贴着 sizeHint 再顶一个弹簧"：
        # 自动换行的 QLabel 的 sizeHint 会按启发式给一个偏窄的宽度，于是
        # 「大小核调度（Intel 混合架构）」这类稍长的标题会莫名折成两行。
        h.addWidget(lb, 1)
        if right is not None:
            h.addWidget(right)
        v.addLayout(h)
    return f, v


def pill(text, kind="", parent=None):
    lb = QLabel(text, parent)
    lb.setObjectName({"ok": "PillOk", "warn": "PillWarn", "err": "PillErr",
                      "blue": "PillBlue", "cpu": "PillCpu", "mem": "PillMem",
                      "gpu": "PillGpu", "disk": "PillDisk",
                      "net": "PillNet"}.get(kind, "Pill"))
    # pill 内容会动态变化，禁止被压扁导致文字省略号
    lb.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
    return lb


def notice(text, kind="info"):
    lb = QLabel(text)
    lb.setWordWrap(True)
    lb.setObjectName({"info": "Notice", "warn": "NoticeWarn",
                      "err": "NoticeErr", "ok": "NoticeOk"}.get(kind, "Notice"))
    # ⚠️ QLabel 默认是 **垂直居中**。notice 有 12px 上下 padding，当布局给的
    #    高度略大于文字所需时，文字会被居中 → 上下各多一截留白；不同 notice
    #    行数不同、多出的量也不同，看起来就是「行距/留白不统一」。
    #    固定成「左上」后，文字一律从 padding 之后开始，行距就一致了。
    lb.setAlignment(Qt.AlignLeft | Qt.AlignTop)
    return lb


# ==========================================================================
# 表格基础件（从 app.py 拆出）
# ==========================================================================
class SortItem(QTableWidgetItem):
    """支持数值排序的单元格：填充时把可解析的数字存进 UserRole+1。

    "12.3 MB"、"30 ms"、"1,024 KB"、"97%"、"2025/6/1" 这类自带单位的值
    都能按数值大小排，而不是按字符串排。
    """

    def __lt__(self, other):
        a = self.data(Qt.UserRole + 1)
        b = other.data(Qt.UserRole + 1)
        if a is not None and b is not None:
            return a < b
        # 注意：不能调 super().__lt__()——PySide6 会递归回调本重载导致栈溢出
        return self.text() < other.text()


def _sort_num(v):
    """从单元格文本里提取可排序的数值；不是数值型内容返回 None。"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    if not s:
        return None
    # 纯数字 / 日期（2025/6/1、20260601）
    if re.match(r"^[\d./:\-]+$", s):
        digits = re.sub(r"\D", "", s)
        return float(digits) if digits else None
    # 数字 + 单位（12.3 MB / 30 ms / 97% / 1.5 GB）
    m = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*(KB|MB|GB|TB|MB/s|KB/s|ms|%|个)?$",
                 s, re.I)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "").upper()
    val *= {"KB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3, "TB": 1024 ** 4}.get(unit, 1)
    return val


def fill_table(table, rows, tooltips=None, icons=None, keys=None):
    """填充表格。

    `icons` — 可选，按行给第一列设置图标（元素为 QIcon 或 None）。
    `keys`  — 可选，按行把「该行的唯一标识」存进第一列单元格的 UserRole。
              表格一旦开启排序，行号就不再对应原始数据列表，取当前选中项
              **必须**读 UserRole，不能用 currentRow() 当下标。
    """
    was_sorted = table.isSortingEnabled()
    if was_sorted:
        table.setSortingEnabled(False)     # 填充期间必须关掉，否则行会乱跳
    table.setRowCount(0)
    for r_i, r in enumerate(rows):
        i = table.rowCount()
        table.insertRow(i)
        tallest = 20
        for c, v in enumerate(r):
            it = SortItem("" if v is None else str(v))
            it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            num = _sort_num(v)
            if num is not None:
                it.setData(Qt.UserRole + 1, num)
            it.setToolTip("" if v is None else str(v))   # 悬停可看全文
            if (c == 0 and icons is not None and r_i < len(icons)
                    and icons[r_i] is not None):
                it.setIcon(icons[r_i])
            if c == 0 and keys is not None and r_i < len(keys):
                it.setData(Qt.UserRole, keys[r_i])
            table.setItem(i, c, it)
            tallest = max(tallest, it.sizeHint().height())
        table.setRowHeight(i, max(30, min(tallest + 10, 120)))
    if tooltips:
        for i, tips in enumerate(tooltips):
            for c, tip in enumerate(tips):
                it = table.item(i, c)
                if it is not None:
                    it.setToolTip(str(tip))
    if was_sorted:
        table.setSortingEnabled(True)


def picked_key(table, col=0):
    """取当前选中行的标识（fill_table 的 keys 写进 UserRole 的那个值）。

    表格开启排序后行号会重排，必须用这个而不是 currentRow() 当下标。
    """
    r = table.currentRow()
    if r < 0:
        return None
    it = table.item(r, col)
    return it.data(Qt.UserRole) if it is not None else None


def picked_keys(table, col=0):
    """取**所有选中行**的标识（配合 `make_table(multi=True)`）。

    一个都没选中时退回当前行（点一下但没显示选中高亮的情况）。
    返回去重后的 list —— UserRole 里存的是排序前记下的 key，
    排序后行号会变，只能靠它定位。
    """
    rows = sorted({it.row() for it in table.selectedItems()})
    if not rows:
        r = table.currentRow()
        if r >= 0:
            rows = [r]
    out, seen = [], set()
    for r in rows:
        it = table.item(r, col)
        k = it.data(Qt.UserRole) if it is not None else None
        if k is None or k in seen:
            continue
        seen.add(k)
        out.append(k)
    return out


def btn(text, kind=None, on_click=None):
    b = QPushButton(text)
    if kind:
        b.setObjectName(kind)
    if on_click:
        b.clicked.connect(on_click)
    return b


def select_all_button(table, on_changed=None, text="全选"):
    """给「第 0 列是勾选框」的表格配一个全选/全不选切换按钮。

    行为：有未勾选的就全选，已全选则清空；按钮文案与 tooltip 跟着状态走。
    表格填完后调一次 `btn._refresh()` 让文案与计数对齐。
    """
    b = btn(text)

    def _scan():
        n = table.rowCount()
        k = 0
        for r in range(n):
            it = table.item(r, 0)
            if it is not None and (it.flags() & Qt.ItemIsUserCheckable) \
                    and it.checkState() == Qt.Checked:
                k += 1
        return k, n

    def _refresh():
        k, n = _scan()
        b.setEnabled(n > 0)
        b.setText("全不选" if (n and k == n) else "全选")
        b.setToolTip("已选 %d / %d 项" % (k, n))

    def _toggle():
        k, n = _scan()
        target = Qt.Unchecked if (n and k == n) else Qt.Checked
        was = table.blockSignals(True)
        for r in range(n):
            it = table.item(r, 0)
            if it is not None and (it.flags() & Qt.ItemIsUserCheckable):
                it.setCheckState(target)
        table.blockSignals(was)          # 避免 N 次 itemChanged 回调
        _refresh()
        if on_changed:
            on_changed()

    b.clicked.connect(_toggle)
    b._refresh = _refresh
    _refresh()
    return b


# ==========================================================================
# 表格（make_table / 列宽 / 表头菜单）
# ==========================================================================
# 内容区右键的「行操作」（定位文件夹 / 复制路径 / 页面自定义）由 app 注入 ——
# 那套依赖 reveal_in_explorer / warn / Tasks，属于"文件操作"范畴，不该让
# 表格基础件反向依赖它。没注入时右键静默，不弹空菜单。
_ROW_MENU_HOOK = {"fn": None}


def set_row_menu_hook(fn):
    """由 app 启动时注入行右键菜单实现。"""
    _ROW_MENU_HOOK["fn"] = fn


def _row_menu_dispatch(table, pos):
    fn = _ROW_MENU_HOOK["fn"]
    if fn is not None:
        fn(table, pos)


COL_MIN_W = 56          # 列宽下限（防止拖到 0 宽后找不回来）

COL_PAD = 18            # 按内容自适应时留的内边距


def style_menu(menu, dark=False):
    """统一菜单配色（否则深色主题下白字白底看不见）。"""
    bg = T.get_color("PANEL", dark)
    fg = T.get_color("TEXT", dark)
    ln = T.get_color("LINE", dark)
    menu.setStyleSheet(
        "QMenu { background: %s; color: %s; border: 1px solid %s; padding: 4px; }"
        "QMenu::item { color: %s; padding: 6px 22px 6px 14px; background: transparent; }"
        "QMenu::item:selected { background: %s; color: %s; }"
        "QMenu::item:disabled { color: %s; }"
        "QMenu::separator { height: 1px; background: %s; margin: 4px 8px; }"
        % (bg, fg, ln, fg, ln, fg, T.get_color("TEXT3", dark), ln))


# ---------------- 表格列宽：可拖动 + 右键自动适应 ----------------


def _autofit_column(table, col):
    """把某一列调到「刚好放下内容」的宽度（含表头文字），并限制上下限。"""
    if col < 0 or col >= table.columnCount():
        return
    table.resizeColumnToContents(col)
    table.setColumnWidth(col, max(COL_MIN_W, min(table.columnWidth(col) + COL_PAD, 760)))


def _autofit_all(table):
    """所有列按内容自适应。"""
    hh = table.horizontalHeader()
    keep = hh.stretchLastSection()
    hh.setStretchLastSection(False)     # 开启时会干扰按内容测量
    for c in range(table.columnCount()):
        _autofit_column(table, c)
    hh.setStretchLastSection(keep)


def _fit_window(table):
    """先按内容量宽，再整体缩放，让列宽合计刚好填满可视区域。"""
    n = table.columnCount()
    avail = table.viewport().width()
    if n == 0 or avail <= 0:
        return
    hh = table.horizontalHeader()
    keep = hh.stretchLastSection()
    hh.setStretchLastSection(False)
    sizes = []
    for c in range(n):
        table.resizeColumnToContents(c)
        sizes.append(max(COL_MIN_W, table.columnWidth(c) + COL_PAD))
    total = float(sum(sizes))
    if total <= 0:
        hh.setStretchLastSection(keep)
        return
    scale = avail / total
    for c, w in enumerate(sizes):
        table.setColumnWidth(c, max(COL_MIN_W, int(w * scale)))
    used = sum(table.columnWidth(c) for c in range(n))
    if used < avail:                    # 取整误差补给末列
        table.setColumnWidth(n - 1, table.columnWidth(n - 1) + (avail - used))
    hh.setStretchLastSection(keep)


def _column_menu(table, pos):
    """表头右键：只放列调整项。

    和资源管理器一致 —— 这套菜单**只在最上方的表头**上唤出，
    点内容区不会再弹出「自动调整列宽」这类东西。
    """
    hh = table.horizontalHeader()
    col = hh.logicalIndexAt(pos)
    spot = hh.mapToGlobal(pos)
    dark = bool(getattr(table.window(), "dark", False))
    m = QMenu(table)
    style_menu(m, dark)

    a_this = m.addAction("自动调整此列宽度")
    a_this.setEnabled(col >= 0)
    a_all = m.addAction("自动调整所有列")
    m.addSeparator()
    a_fit = m.addAction("适应窗口宽度")
    m.addSeparator()
    a_movable = m.addAction("允许拖动调整列顺序")
    a_movable.setCheckable(True)
    a_movable.setChecked(hh.sectionsMovable())
    a_stretch = m.addAction("末列自动填满剩余空间")
    a_stretch.setCheckable(True)
    a_stretch.setChecked(hh.stretchLastSection())

    act = m.exec(spot)
    if act is None:
        return
    if act is a_this:
        _autofit_column(table, col)
    elif act is a_all:
        _autofit_all(table)
    elif act is a_fit:
        _fit_window(table)
    elif act is a_movable:
        hh.setSectionsMovable(a_movable.isChecked())
    elif act is a_stretch:
        hh.setStretchLastSection(a_stretch.isChecked())


def make_table(headers, stretch_first=True, wrap=True, sortable=False, multi=False):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    # 多选：ExtendedSelection（Ctrl 点选 / Shift 连选）。**默认单选** —— 有些表格
    # 「点一行就加载详情 / 触发动作」，多选会让那套逻辑重复触发，那些页保持单选。
    t.setSelectionMode(QAbstractItemView.ExtendedSelection if multi
                       else QAbstractItemView.SingleSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setShowGrid(False)
    t.setWordWrap(wrap)                    # 问题2：单元格自动换行
    t.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    t.setMinimumHeight(160)
    hh = t.horizontalHeader()
    hh.setSectionResizeMode(QHeaderView.Interactive)   # 每一列都能拖动改宽
    hh.setMinimumSectionSize(COL_MIN_W)                # 防止拖到看不见
    hh.setStretchLastSection(True)                     # 末列吃掉剩余空间，其余列自由拖动
    hh.setContextMenuPolicy(Qt.CustomContextMenu)
    hh.customContextMenuRequested.connect(
        lambda pos, tb=t: _column_menu(tb, pos))
    # 内容区右键只给行操作（定位文件夹 / 复制路径 / 页面自定义）
    t.setContextMenuPolicy(Qt.CustomContextMenu)
    t.customContextMenuRequested.connect(
        lambda pos, tb=t: _row_menu_dispatch(tb, pos))
    hh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    t.setSortingEnabled(sortable)          # 点表头按列排序
    return t
