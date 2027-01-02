# -*- coding: utf-8 -*-
"""WinToolbox 的界面基础件：格式化函数 + 进度反馈。
"""
import re
import time

from PySide6.QtCore import QTimer, QPropertyAnimation, QEasingCurve, Qt, QObject, QEvent
from PySide6.QtWidgets import (QGraphicsOpacityEffect, QFrame, QLabel,
                               QApplication, QWidget,
                               QVBoxLayout, QHBoxLayout, QSizePolicy,
                               QTableWidgetItem, QPushButton, QTableWidget,
                               QHeaderView, QAbstractItemView, QMenu,
                               QFileDialog)

import theme as T


# 进度反馈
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


# 入场动画
def fade_in(widget, delay_ms=0, dur=200):
    """入场淡入。错峰调用即得到一次编排好的入场序列。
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


# 格式化（纯函数，无副作用）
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
    """
    s = re.sub(r"\((?:R|TM|C)\)", "", n or "")
    s = re.sub(r"^\s*\d+(?:th|st|nd|rd)\s+Gen\s+", "", s, flags=re.I)
    s = re.sub(r"^(?:Intel|AMD)\s+", "", s, flags=re.I)
    s = re.sub(r"^Core\s+", "", s, flags=re.I)
    s = re.sub(r"\s+CPU\s*@.*$", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) <= 30:
        return s
    cut = s.rfind(" ", 0, 30)
    return (s[:cut] if cut > 0 else s[:29]).rstrip() + "…"


def short_hw_name(n, limit=24):
    """硬件名通用简称：去 (R)/(TM)、压空格，过长按**整词**截断（显卡 / 网卡共用）。

    ⚠️ 截断点回退到空格处（找不到空格才硬切）：直接 s[:limit] 会把
    「RTX 3050 Laptop GPU」切成「RTX 3050 Lap…」这种半个词，用户看不懂。
    """
    s = re.sub(r"\((?:R|TM|C)\)", "", n or "")
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) <= limit:
        return s
    cut = s.rfind(" ", 0, limit)        # 优先在词边界切，别切出半个版本号
    if cut <= 0:
        cut = limit - 1
    return s[:cut].rstrip(" ,/·-") + "…"


def gpu_model_short(n):
    """右栏 / 指标条用的「显卡名」：只去掉厂商前缀，**型号词一个都不删**。
    ⚠️ 历史坑（用户明确要求「显示完整名字」）：上一版为了塞进只有 ~87px 宽的值列，
    把 `Laptop` 缩成 `L` 后缀（RTX 3050L）、还删了 `GPU`/`Graphics` —— 用户看不懂，
    而且和驱动里显示的名字不一致。现在宽度问题交给 UI 解决：
      1) 右栏值列不再被 addStretch 分走一半宽度（见概览页右栏构造处）；
      2) 仍放不下先逐级缩字号（13 → 12 → 11 → 10px，见 MainWindow 同文件的
         fit_kv_text）；
      3) 最后才按整词省略，且省略时绝不拆掉 Laptop / Super / Ti 这类版本词。
    全名始终保留在 tooltip 里。

    """
    return gpu_short(n, limit=40)


def gpu_short(n, limit=24):
    """显卡简称：去掉 NVIDIA GeForce / AMD Radeon 这类厂商前缀。
    """
    s = (n or "").strip()
    for pre in ("NVIDIA GeForce ", "NVIDIA ", "AMD Radeon ", "AMD ", "Intel(R) ",
                "Intel "):
        if s.startswith(pre):
            s = s[len(pre):].strip()
            break
    return short_hw_name(s, limit=limit)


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


# 卡片 / 药丸 / 提示条（纯 Qt 构造，不依赖 app 内部符号）
def card(title=None, right=None):
    f = QFrame()
    f.setObjectName("Card")
    v = QVBoxLayout(f)
    # v1.6 阶段 A 密度收紧：16/14 → 14/12，卡内间距 10 → 9
    v.setContentsMargins(14, 12, 14, 12)
    v.setSpacing(9)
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


def page_skeleton(dark=False, title="", rows=2):
    """首次进入某页时的占位骨架（"内容正在来"而不是"一整块白"）。

    背景：页面是懒建的，首次 `goto` 到某页时那格 `QScrollArea` 里还是空的，
    用户会看到**一片空白**然后控件"啪"地出现（重页 100~240ms 尤其明显）。
    骨架屏把这段空窗变成"有内容正在加载"。

    纪律：
    - 只摆静态占位块，**不建定时器 / 不起线程 / 不做动画**（骨架本身不能成为负担）；
    - 颜色全部走 `theme.get_color` 的既有令牌（`CARD2` / `LINE`），不新造颜色名；
    - 页面建好后由 `QScrollArea.setWidget()` 转移所有权并销毁本骨架，无需手动清理。

    Args:
        dark: 当前是否深色主题（决定取哪一套颜色令牌）。
        title: 页标题（与侧栏同名的中文标题）。
        rows: 占位卡数量（默认 2）。
    Returns:
        QWidget：可直接喂给 `QScrollArea.setWidget()`。
    """
    w = QWidget()
    w.setObjectName("PageSkeleton")
    v = QVBoxLayout(w)
    v.setContentsMargins(16, 12, 16, 12)
    v.setSpacing(10)
    if title:
        lb = QLabel(title)
        lb.setObjectName("PageTitle")
        v.addWidget(lb)
    _base = T.get_color("CARD2", dark)
    _line = T.get_color("LINE", dark)
    _card_qss = (
        "QFrame#SkelCard { background: %s; border: 1px solid %s;"
        " border-radius: %dpx; }" % (_base, _line, T.R_CARD))
    for _ in range(max(1, int(rows or 1))):
        f = QFrame()
        f.setObjectName("SkelCard")
        f.setFixedHeight(88)
        f.setStyleSheet(_card_qss)
        v.addWidget(f)
    hint = QLabel("正在加载…")
    hint.setObjectName("Muted3")
    v.addWidget(hint)
    v.addStretch(1)
    return w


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
    # 不参与最小宽度：Notice 是成段说明文字，wordWrap 已经能换行，但它的
    # minimumSizeHint 仍会参与布局 —— 长句子会把所在页面整体顶宽
    # （800×600 下注册表清理页因此溢出 36px）。Ignored 后变窄只会多折几行，不裁字。
    # 留 180 的下限，防止被压成每行两三个字的细条。
    lb.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    lb.setMinimumWidth(180)
    return lb


# 表格基础件（从 app.py 拆出）
class SortItem(QTableWidgetItem):
    """支持数值排序的单元格：填充时把可解析的数字存进 UserRole+1。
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
              **必须**读 UserRole，不能用 currentRow() 当下标。

    """
    was_sorted = table.isSortingEnabled()
    if was_sorted:
        table.setSortingEnabled(False)     # 填充期间必须关掉，否则行会乱跳
    # ⚠️ 逐行 insertRow + 逐格 setItem 会让 368 行的软件列表卡 5 秒：
    # 每次 insertRow 都要重排一次，每格 setItem 都触发一次重绘。
    # 一次分配行数 + 填充期间关掉重绘，同一份数据能压到 0.3 秒内。
    table.setUpdatesEnabled(False)
    try:
        table.setRowCount(len(rows))
        for r_i, r in enumerate(rows):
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
                table.setItem(r_i, c, it)
                tallest = max(tallest, it.sizeHint().height())
            # v1.6 阶段 A：行高 30 → 27（配合 QSS 行距收紧，同屏多显约一行）
            table.setRowHeight(r_i, max(27, min(tallest + 9, 120)))
        if tooltips:
            for i, tips in enumerate(tooltips):
                for c, tip in enumerate(tips):
                    it = table.item(i, c)
                    if it is not None:
                        it.setToolTip(str(tip))
    finally:
        table.setUpdatesEnabled(True)
    if was_sorted:
        table.setSortingEnabled(True)


def diff_fill_table(table, rows, key_col=1, decorate=None, widths=None):
    """增量填充可排序 QTableWidget，避免每秒整表重建造成的闪烁 / 滚动 / 选中丢失。

    探针结论（tools/probe_sortitems2.py，shiboken 级核对）：
      QTableWidget.sortItems() **移动**既有 item 的 C++ 指针、不销毁重建；但
      PySide6 可能为同一 C++ 对象返回新的 Python 包装（`is` 不可靠）。所以本函数
      一律用 key_col 列的 UserRole+1（行标识）定位行，**不持 item 引用**。
    探针结论（tools/probe_sortitems3.py）：`setSortingEnabled(True)` 会按当前
      指示器重排 —— 即现有进程表的默认排序是「指示器 (0, 降序)」，不是服务端返回的
      mem 降序。因此这里读指示器原样 sortItems，即可与现状完全一致。

    rows：[[(txt, num), ...], ...]，每个单元格 (显示文本, 排序数值)；key_col 列的
          num 是行标识（性能页为 PID）。
    decorate(item0, new_index, key)：仅新行调用，用于补第 0 列图标 / 回指路径。
    widths：首帧列宽（仅「空表 → 非空」这一次设置，其余帧不再动列宽）。
    返回 (inserted_rows, updated_cells, removed_rows)。
    """
    hh = table.horizontalHeader()
    sec = hh.sortIndicatorSection()
    order = hh.sortIndicatorOrder()
    ncols = table.columnCount()
    if sec < 0 or sec >= ncols:
        sec = 0
        order = Qt.AscendingOrder

    def _key_of(row):
        if key_col < len(row):
            return row[key_col][1]
        return None

    # ---- 快照：行标识 → 行号 / 选中标识 / 滚动 ----
    cur = {}
    for r in range(table.rowCount()):
        it = table.item(r, key_col)
        k = it.data(Qt.UserRole + 1) if it is not None else None
        if k is not None:
            cur[k] = r
    sel = set()
    try:
        for ix in table.selectionModel().selectedRows():
            it = table.item(ix.row(), key_col)
            k = it.data(Qt.UserRole + 1) if it is not None else None
            if k is not None:
                sel.add(k)
    except RuntimeError:
        pass
    r0 = table.currentRow()
    if r0 >= 0:
        it = table.item(r0, key_col)
        k = it.data(Qt.UserRole + 1) if it is not None else None
        if k is not None:
            sel.add(k)
    scroll = table.verticalScrollBar().value()
    was_empty = table.rowCount() == 0

    new_keys = set()
    for row in rows:
        k = _key_of(row)
        if k is not None:
            new_keys.add(k)

    table.setSortingEnabled(False)
    table.setUpdatesEnabled(False)
    removed = updated = inserted = 0
    try:
        # 1) 删消失行（从底向上，避免下标漂移）
        for r in reversed(range(table.rowCount())):
            it = table.item(r, key_col)
            k = it.data(Qt.UserRole + 1) if it is not None else None
            if k is None or k not in new_keys:
                table.removeRow(r)
                removed += 1
        # 2) 删除后行号已变，重建「行标识 → 行号」
        cur = {}
        for r in range(table.rowCount()):
            it = table.item(r, key_col)
            k = it.data(Qt.UserRole + 1) if it is not None else None
            if k is not None:
                cur[k] = r
        # 3) 改仍存行（不一致才写）＋ 追加新行
        for i, row in enumerate(rows):
            k = _key_of(row)
            r = cur.get(k)
            if r is None:
                r = table.rowCount()
                table.insertRow(r)
                for c, (txt, num) in enumerate(row):
                    it = SortItem("" if txt is None else str(txt))
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    if num is not None:
                        it.setData(Qt.UserRole + 1, float(num))
                    it.setToolTip("" if txt is None else str(txt))
                    table.setItem(r, c, it)
                table.setRowHeight(r, 30)
                if decorate is not None:
                    decorate(table.item(r, 0), i, k)
                inserted += 1
            else:
                updated += _update_cells(table, r, row)
        # 4) 按当前指示器归位（sortItems 移动既有 item，不销毁重建）
        table.sortItems(sec, order)
    finally:
        table.setSortingEnabled(True)
        table.setUpdatesEnabled(True)

    # 5) 恢复选中（按行标识找回，排序后行号已变）
    if sel:
        for r in range(table.rowCount()):
            it = table.item(r, key_col)
            if it is not None and it.data(Qt.UserRole + 1) in sel:
                table.selectRow(r)
    # 6) 恢复滚动（夹回有效范围，差值 ≤1 行以内）
    sb = table.verticalScrollBar()
    sb.setValue(min(scroll, sb.maximum()))
    # 7) 首帧列宽：只在「空表 → 非空」这一次设置，之后不再动
    if widths and was_empty and table.rowCount() > 0:
        for c, w in enumerate(widths):
            if w:
                table.setColumnWidth(c, int(w))
    return inserted, updated, removed


def _update_cells(table, r, row):
    """把 row 写进 table 的第 r 行，仅在文本 / 数值 / tooltip 不一致时才写。
    返回实际改动的单元格数（供 diff_fill_table 计数）。"""
    n = 0
    for c, (txt, num) in enumerate(row):
        if c >= table.columnCount():
            break
        it = table.item(r, c)
        if it is None:
            it = SortItem()
            it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            table.setItem(r, c, it)
        new_txt = "" if txt is None else str(txt)
        changed = False
        if it.text() != new_txt:
            it.setText(new_txt)
            it.setToolTip(new_txt)
            changed = True
        old_num = it.data(Qt.UserRole + 1)
        if (num is None) != (old_num is None):
            changed = True
            if num is None:
                it.setData(Qt.UserRole + 1, None)
            else:
                it.setData(Qt.UserRole + 1, float(num))
        elif num is not None:
            try:
                if float(old_num) != float(num):
                    it.setData(Qt.UserRole + 1, float(num))
                    changed = True
            except (TypeError, ValueError):
                it.setData(Qt.UserRole + 1, float(num))
                changed = True
        if changed:
            n += 1
    return n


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


def btn(text, kind=None, on_click=None, tip=None):
    b = QPushButton(text)
    if kind:
        b.setObjectName(kind)
    if on_click:
        b.clicked.connect(on_click)
    if tip:
        b.setToolTip(tip)
    return b


def select_all_button(table, on_changed=None, text="全选"):
    """给「第 0 列是勾选框」的表格配一个全选/全不选切换按钮。
    """
    b = btn(text)

    def _scan():
        # 只数**可勾选**的行：仅报告 / 不可选的行不该算进「已选 k / n」，否则
        # 明明全勾了还一直显示「全选」且永远切不到「全不选」
        k = n = 0
        for r in range(table.rowCount()):
            it = table.item(r, 0)
            if it is not None and (it.flags() & Qt.ItemIsUserCheckable):
                n += 1
                if it.checkState() == Qt.Checked:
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
        for r in range(table.rowCount()):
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


# 表格（make_table / 列宽 / 表头菜单）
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


COL_MIN_W = 34          # setMinimumSectionSize 的全局下限（用户能拖到的最窄）。
                        # 勾选列只需 34（一个 checkbox），普通列的压缩下限另由
                        # _ColFit.MIN_W=56 保护（见下），二者故意分开。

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


def user_took_over(table):
    """用户是否亲手拖过这张表的列宽。

    拖过之后，**任何**程序化改宽度（自适应、按内容量宽、渲染里重设）都必须
    让路 —— 否则用户看到的就是「拖了立刻回弹」。这条保护散落在 5 个地方
    （`_fit_window` / `_autofit_column` / `fill_table` / 各页渲染），所以抽成
    一个判据统一用，别再各写一遍。
    """
    cf = getattr(table, "_colfit", None)
    return bool(cf is not None and getattr(cf, "_user", False))


def _fit_window(table, force=False):
    """先按内容量宽，再整体缩放，让列宽合计刚好填满可视区域。
    """
    if not force and user_took_over(table):
        return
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


def _reset_colfit(table):
    """清掉「用户接管」标记，让表格重新随窗口自适应（表头右键用）。
    """
    cf = getattr(table, "_colfit", None)
    if cf is not None:
        cf.reset_user()


# ---------------- 表格导出：CSV / Markdown ----------------
# （2026-12-13 R10）全软件 55 个表格此前只有 1 个能复制，这里统一提供导出。
# 挂在**表头右键**（表格级操作），所有 make_table 表格自动获得，无需各页改动。


def _cell_text(table, r, c):
    """取单元格文本：优先 item，其次嵌进去的控件（下拉 / 按钮 / 标签 / 勾选）。"""
    it = table.item(r, c)
    if it is not None:
        return (it.text() or "").replace("\n", " ").strip()
    w = table.cellWidget(r, c)
    if w is None:
        return ""
    if hasattr(w, "currentText"):
        return (w.currentText() or "").strip()
    if hasattr(w, "text"):
        return (w.text() or "").strip()
    if hasattr(w, "isChecked"):
        return "已勾选" if w.isChecked() else ""
    return ""


def table_to_rows(table):
    """表头 + 数据行（纯文本），CSV 与 Markdown 共用。"""
    headers = []
    for c in range(table.columnCount()):
        h = table.horizontalHeaderItem(c)
        headers.append(h.text() if h is not None else "列%d" % (c + 1))
    rows = []
    for r in range(table.rowCount()):
        rows.append([_cell_text(table, r, c) for c in range(table.columnCount())])
    return headers, rows


def table_to_markdown(table):
    headers, rows = table_to_rows(table)
    lines = ["| " + " | ".join(h.replace("|", "\\|") for h in headers) + " |",
             "| " + " | ".join("---" for _ in headers) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(c.replace("|", "\\|") for c in row) + " |")
    return "\n".join(lines)


def export_table_csv(table, path):
    import csv
    headers, rows = table_to_rows(table)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)
    return path


def _menu_export_csv(table):
    from ui_base import info, warn
    default = "表格.csv"
    path, _ = QFileDialog.getSaveFileName(table, "导出为 CSV", default,
                                          "CSV 文件 (*.csv)")
    if not path:
        return
    if not path.lower().endswith(".csv"):
        path += ".csv"
    try:
        export_table_csv(table, path)
        info(table.window(), "已导出到：\n%s" % path)
    except OSError as e:
        warn(table.window(), "导出失败", str(e))


def _menu_copy_markdown(table):
    from ui_base import copy_text, info
    copy_text(table_to_markdown(table))
    info(table.window(), "已复制 Markdown 表格到剪贴板")


def _column_menu(table, pos):
    """表头右键：只放列调整项。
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
    a_reset = m.addAction("重置为自动列宽")   # 清掉「用户接管」，恢复随窗口自适应
    m.addSeparator()
    a_movable = m.addAction("允许拖动调整列顺序")
    a_movable.setCheckable(True)
    a_movable.setChecked(hh.sectionsMovable())
    a_stretch = m.addAction("末列自动填满剩余空间")
    a_stretch.setCheckable(True)
    a_stretch.setChecked(hh.stretchLastSection())
    m.addSeparator()
    a_csv = m.addAction("导出为 CSV…")
    a_csv.setEnabled(table.rowCount() > 0)
    a_md = m.addAction("复制为 Markdown")
    a_md.setEnabled(table.rowCount() > 0)

    act = m.exec(spot)
    if act is None:
        return
    if act is a_this:
        _autofit_column(table, col)
    elif act is a_all:
        _autofit_all(table)
    elif act is a_fit:
        _fit_window(table, force=True)      # 用户主动点：绕过「用户接管」保护
    elif act is a_reset:
        _reset_colfit(table)
    elif act is a_movable:
        hh.setSectionsMovable(a_movable.isChecked())
    elif act is a_stretch:
        hh.setStretchLastSection(a_stretch.isChecked())
    elif act is a_csv:
        _menu_export_csv(table)
    elif act is a_md:
        _menu_copy_markdown(table)


class _ColFit(QObject):
    """表格列宽自适应：放得下时把余量补给末列，溢出时按比例压缩。
    ⚠️ 三条纪律，每条都是踩出来的（用户反馈「列宽拖不动」）：

       所以必须再加「鼠标是否按在表头上」这一层。

    """

    # 压缩计算的默认下限。故意**不复用** COL_MIN_W(=34)：勾选列只需 34，但普通列
    # 压到 34 会截字，保持 56。勾选列用 min_widths[0]=34 单独放行（make_table 自动
    # 给表头为空的首列加）。fit 的误差回收按 _min_of(i) 判断，且
    # setMinimumSectionSize(=34) 不大于任何列下限，所以不会有「算 34 渲染钳 56」的
    # 幽灵横向滚动条。
    MIN_W = 56

    def __init__(self, table, min_widths=None):
        super().__init__(table)
        self.t = table
        self._base = None
        self._user = False        # 用户手动调过 → 只在窗口变窄时压缩
        self._in_fit = False      # 本类正在改宽度（别当成用户行为）
        self._pressed = False     # 鼠标按在表头上 = 可能正在拖分栏线
        self._last_vw = 0
        self._save_timer = None
        # 每列可单独设最小宽度：按钮列 / 关键说明列不能被全局 MIN_W=56 压扁到
        # 文字被裁（用户反馈「定位」按钮被压成残缺乱码）。填的是**列宽**（含
        # QSS 单元格左右 padding），不是内容宽 —— 放按钮的列必须把 padding 算进去。
        self._mins = {}
        if isinstance(min_widths, dict):
            for _k, _v in min_widths.items():
                try:
                    self._mins[int(_k)] = max(COL_MIN_W, int(_v))
                except (TypeError, ValueError):
                    continue
        elif isinstance(min_widths, (list, tuple)):
            for _i, _v in enumerate(min_widths):
                if _v is None:
                    continue
                try:
                    self._mins[int(_i)] = max(COL_MIN_W, int(_v))
                except (TypeError, ValueError):
                    continue
        # 列宽记忆的 key：用表头文字拼（同一个表的列名稳定）。同名表头会互相
        # 串宽度 —— 后果只是观感，不值得为它在每个调用点传一个 key。
        try:
            self._key = "|".join(str(table.horizontalHeaderItem(i).text())
                                 for i in range(table.columnCount()))
        except Exception:
            self._key = ""
        table.viewport().installEventFilter(self)
        table.horizontalHeader().installEventFilter(self)
        table.horizontalHeader().sectionResized.connect(self._on_resized)
        # ⚠️ 不能在这里 `_restore()`：`make_table` 建表时它还没 setParent，
        #    `window()` 拿到的是表格自己（没有 settings）→ 永远恢复不了。
        #    等第一次 Resize（那时已在窗口里）再恢复。
        self._restored = False

    # ---------- 列宽记忆 ----------
    def _settings(self):
        """沿父链找窗口的 settings 字典。

        ⚠️ 不用 `self.t.window()`：表格刚创建、父窗口还没 show 时，`window()`
        会返回表格自己（拿不到 settings），恢复就永远不生效。
        ui_kit 也不 import settings 模块 —— 保持分层不倒置。
        """
        try:
            o = self.t
            for _ in range(10):
                o = o.parentWidget()
                if o is None:
                    break
                st = getattr(o, "settings", None)
                if isinstance(st, dict):
                    return st
        except RuntimeError:
            pass
        return None

    def _restore(self):
        """恢复保存的列宽。返回 True = 本次已给出结论（含「没记录过」）。

        ⚠️ 返回 False 专指「**还没拿到 settings**」：建表那一刻表格还没 setParent，
        父链上找不到窗口，此时绝不能置 `_restored=True` —— 否则这个表从此
        永不恢复（踩过）。
        """
        if not self._key:
            return True
        if self._user:
            return True          # 用户已经拖过了：绝不覆盖（这是「回弹」的另一条源）
        st = self._settings()
        if st is None:
            return False
        w = (st.get("colw") or {}).get(self._key)
        if not (isinstance(w, list) and len(w) == self.t.columnCount()):
            return True                       # 没记录过，不必再试
        self._in_fit = True
        try:
            for i, x in enumerate(w):
                if isinstance(x, int) and self.MIN_W <= x <= 4000:
                    self.t.setColumnWidth(i, x)
        finally:
            self._in_fit = False
        # 恢复出来的宽度视作「用户设过的」：别让 fit 当成默认值再压回去
        self._user = True
        return True

    def _save(self):
        if not self._key:
            return
        st = self._settings()
        if st is None:
            return
        try:
            st.setdefault("colw", {})[self._key] = [
                self.t.columnWidth(i) for i in range(self.t.columnCount())]
        except RuntimeError:
            pass               # 刻意静默：控件已销毁（退出时兜底保存失败无所谓）

    def _save_soon(self):
        """拖动分栏线时 sectionResized 连发几十次 —— 用单次定时器合并成一次写内存。"""
        if self._save_timer is None:
            self._save_timer = QTimer(self)
            self._save_timer.setSingleShot(True)
            self._save_timer.timeout.connect(self._save)
        self._save_timer.start(400)

    def _on_resized(self, idx, _old, _new):
        """区分「用户拖动列宽」和「程序在改列宽」。
        """
        if self._in_fit:
            return
        dragging = bool(QApplication.mouseButtons() & Qt.LeftButton)
        if dragging:
            self._user = True
            self._remember()
            self._save_soon()
            return
        if self._user:
            self._restore_user_widths()

    def _remember(self):
        """记住用户此刻设的列宽（后续任何程序化改动都会被它挡回去）。"""
        try:
            self._user_widths = [self.t.columnWidth(i)
                                 for i in range(self.t.columnCount())]
        except RuntimeError:
            self._user_widths = None

    def _restore_user_widths(self):
        """把列宽恢复成用户设的值（程序化改动后调用）。"""
        try:
            n = self.t.columnCount()
            uw = getattr(self, "_user_widths", None)
            if not uw or len(uw) != n:
                return
            if [self.t.columnWidth(i) for i in range(n)] == uw:
                return                    # 已经一致，不用动
            self._set_widths(list(uw))
        except RuntimeError:
            pass                          # 刻意静默：控件已销毁

    def _set_widths(self, widths):
        """改宽度的唯一出口：全程置 _in_fit，避免自己触发 _user。"""
        self._in_fit = True
        try:
            for i, w in enumerate(widths):
                if self.t.columnWidth(i) != w:
                    self.t.setColumnWidth(i, w)
        finally:
            self._in_fit = False

    def _min_of(self, i):
        """第 i 列压缩时的下限：未单独指定则退回全局 MIN_W。"""
        return self._mins.get(i, self.MIN_W)

    def reset_user(self):
        """恢复自动自适应（表头右键「重置为自动列宽」调）。"""
        self._user = False
        self._base = None
        self.fit()

    def eventFilter(self, obj, ev):
        # ⚠️ 表格被销毁（切页 / 关窗）后，viewport 或 header 还可能把事件送过来，
        # 此时 self.t 的 C++ 对象已经没了 —— 不接住 RuntimeError 的话，Qt 会把
        # 它当成 Python override 异常刷一屏噪音（实测退出时必现）。
        try:
            if obj is self.t.horizontalHeader():
                et = ev.type()
                if et == QEvent.MouseButtonPress:
                    self._pressed = True
                elif et == QEvent.MouseButtonRelease:
                    self._pressed = False
                return False                  # 表头自己的点击/排序逻辑照常
            if ev.type() == QEvent.Resize:
                self.fit()
                # 有些页 fill_table 之后会 resizeColumnsToContents（内容宽可能又超过视口），
                # 补一拍兜底；fit 只改列宽不动视口，不会自激。
                QTimer.singleShot(0, self.fit)
        except RuntimeError:
            return False                      # 刻意静默：控件已销毁，无事可做
        return False

    def fit(self):
        # 列宽恢复放在这里（而不是只靠一次 Resize）：`fit` 在 Resize +
        # singleShot 多拍里都会被调到，只要某一次父窗口已就位就能恢复成功。
        # 踩过：只在 eventFilter 的 Resize 里调，建表早期那次拿不到 settings，
        # 而后面未必再有 Resize → 永远恢复不了。
        if not self._restored and self._restore():
            self._restored = True
        # 空状态标签跟随视口尺寸（它叠在 viewport 上，不自动铺开）
        try:
            _lb = getattr(self.t, "_empty_lb", None)
            if _lb is not None and _lb.isVisible():
                _lb.resize(self.t.viewport().size())
        except RuntimeError:
            pass
        try:
            t = self.t
            n = t.columnCount()
        except RuntimeError:
            return                       # 刻意静默：QTimer 排队的调用可能晚于控件销毁
        if n <= 0:
            return
        vw = t.viewport().width()
        if vw < 60:
            return
        cur = [t.columnWidth(i) for i in range(n)]
        tot = sum(cur)
        prev_vw, self._last_vw = self._last_vw, vw
        if tot <= vw:
            # ⚠️ 基准只能记一次（或用户手动拖过之后）。原来每次都写：
            #    `self._base = cur` —— 而 cur 里末列已被塞过「余量」，
            #    下一轮再拿这个偏离的宽度当基准去按比例缩放，
            #    前几列一轮比一轮窄。用户反馈的「一直点刷新，框格越来越窄」
            #    （程序名只剩「雷...」）就是这个累积效应。
            if self._user or self._base is None:
                self._base = cur
            if not self._user:
                # 替代 stretchLastSection：余量补给末列，但每列仍可拖。
                # 先把低于 min_widths 的列抬到下限（初始 100px 会把「本机文件 / 计划」
                # 这类表头裁掉）；抬完若超出视口则交给溢出分支按比例压缩。
                adj = [max(cur[i], self._min_of(i)) for i in range(n)]
                extra = vw - sum(adj)
                if extra > 0:
                    self._set_widths(adj[:-1] + [adj[-1] + extra])
                elif adj != cur:
                    self._set_widths(adj)
            return
        # 溢出：若是用户拖出来的、且窗口没变窄 → 尊重用户，交给横向滚动条
        if self._user and prev_vw and vw >= prev_vw:
            return
        base = cur if self._user else (self._base or cur)
        if sum(base) <= 0:
            base = cur
        btot = float(sum(base)) or 1.0
        avail = max(40, vw - 4)          # 留 4px 余量：整数缩放 + 表头边框会差 1px
        scaled = [max(self._min_of(i), int(b * avail / btot)) for i, b in enumerate(base)]
        # 按整数比例缩放会留下几像素误差，从当前**最宽且还能压**的列上收回来。
        # ⚠️ 各列下限可能不同（按钮列 68、说明列 140），不能再简单取「第一个最宽」：
        # 第一个最宽的可能已到下限，压不动了得换下一列，否则会提前 break 留出横向滚动条。
        over = sum(scaled) - avail
        guard = 0
        while over > 0 and guard < 300:
            reducible = [i for i, w in enumerate(scaled) if w > self._min_of(i)]
            if not reducible:
                break                    # 所有列都到各自下限 → 剩下的交给横向滚动条
            i = max(reducible, key=lambda j: scaled[j])
            scaled[i] -= 1
            over -= 1
            guard += 1
        self._set_widths(scaled)


def mono_digits(label):
    """让数值标签用**等宽数字**（OpenType `tnum` 特性）。
    ⚠️ 两个坑：
      1. Qt 6.7+ 才有 `QFont.setFeature`；低版本静默跳过（退化为原字体，不影响功能）；
      2. 参数必须是 `QFont.Tag("tnum")`，直接传字符串会报
         "called with wrong argument values"（PySide6 的类型签名不接受 str）。
    返回 True 表示已应用。

    """
    try:
        from PySide6.QtGui import QFont
        f = label.font()
        f.setFeature(QFont.Tag("tnum"), 1)
        label.setFont(f)
        return True
    except Exception:
        return False


_EMPTY_HINT = "暂无数据 —— 点上方按钮扫描 / 刷新"


def make_table(headers, stretch_first=True, wrap=True, sortable=False, multi=False,
               fit_cols=True, min_widths=None):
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
    # ⚠️ 刻意**不开** setStretchLastSection：那个模式下末列宽度由 Qt 接管，
    # 用户永远拖不动它 —— 而「说明 / 路径」这类长文本列恰恰最想拖宽。
    # 末列填满观感改由 _ColFit 在「放得下且用户没动过」时补余量实现，效果一样但可拖。
    # （表头右键仍可手动开「末列自动填满剩余空间」）
    hh.setStretchLastSection(False)
    hh.setContextMenuPolicy(Qt.CustomContextMenu)
    hh.customContextMenuRequested.connect(
        lambda pos, tb=t: _column_menu(tb, pos))
    # 内容区右键只给行操作（定位文件夹 / 复制路径 / 页面自定义）
    t.setContextMenuPolicy(Qt.CustomContextMenu)
    t.customContextMenuRequested.connect(
        lambda pos, tb=t: _row_menu_dispatch(tb, pos))
    hh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    t.setSortingEnabled(sortable)          # 点表头按列排序
    if fit_cols:
        # ⚠️ 为什么需要：所有列都是 Interactive 固定宽，窄窗口下列宽和会超过视口，
        # 表格底部就常驻一条横向滚动条（右侧列被切掉，得左右拖才看得全）。
        # stretchLastSection 只在"放得下"时拉伸末列，放不下时会把末列压到最小仍溢出。
        # 勾选列（表头为空的首列）只需 34px —— 单独放行；其余列仍由 _ColFit.MIN_W=56 保护。
        _cf_mins = {}
        if isinstance(min_widths, dict):
            _cf_mins = dict(min_widths)
        elif isinstance(min_widths, (list, tuple)):
            _cf_mins = {i: v for i, v in enumerate(min_widths) if v is not None}
        if headers and str(headers[0]).strip() == "":
            _cf_mins.setdefault(0, 34)
        t._colfit = _ColFit(t, min_widths=_cf_mins)  # 挂属性防 GC（没有别的引用持有它）
        # 列宽恢复：等一拍再主动试一次。不能只靠 viewport 的 Resize 事件 ——
        # 实测建表早期那次 Resize 时表格还没 setParent（拿不到 settings），
        # 之后未必再有 Resize，于是永远恢复不了（踩过两次）。
        QTimer.singleShot(120, t._colfit.fit)

    # ---- 空状态：没数据时在表格中间说一句「下一步做什么」----
    # 为什么做在表格层：20 个页面各自写一遍空提示既不统一也容易漏。这里靠
    _empty = QLabel(t.viewport())
    _empty.setObjectName("Muted")
    _empty.setAlignment(Qt.AlignCenter)
    _empty.setWordWrap(True)
    # D14：默认空态带引导（46 张没专门写引导的表一键受益）——
    # 光写「暂无数据」容易被当成排版 bug / 数据坏了；页面可用
    # set_empty_text() 覆盖成更贴切的说明。
    _empty.setText(_EMPTY_HINT)
    _empty.hide()
    t._empty_lb = _empty

    def _sync_empty(*_a, tb=t, lb=_empty):
        try:
            empty = tb.rowCount() == 0
            if empty:
                lb.resize(tb.viewport().size())
            lb.setVisible(empty)
        except RuntimeError:
            pass             # 刻意静默：控件已销毁

    def _set_empty_text(txt, tb=t, lb=_empty):
        try:
            lb.setText(txt or _EMPTY_HINT)
            _sync_empty()
        except RuntimeError:
            pass

    t.set_empty_text = _set_empty_text
    t.model().rowsInserted.connect(_sync_empty)
    t.model().rowsRemoved.connect(_sync_empty)
    t.model().modelReset.connect(_sync_empty)
    _sync_empty()
    return t
