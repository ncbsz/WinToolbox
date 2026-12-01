# -*- coding: utf-8 -*-
"""跨页面共享控件：多选下拉 / 卸载残留面板 / 预装应用 / 安装监视 / Ping 工作线程。
"""
import os
from urllib.parse import quote

from PySide6.QtCore import Qt, QTimer, QThread, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                               QPushButton, QCheckBox, QLineEdit, QTableWidget,
                               QTableWidgetItem, QMenu)

import theme as T
import server as S
from ui_base import (Page, Tasks, batch_run, warn, info, confirm,
                     safety_confirm, copy_text, reveal_in_explorer,
                     attach_reveal, attach_row_menu)
from ui_kit import (btn, card, notice, pill, make_table, SortItem,
                    select_all_button, fmt_bytes, style_menu)

class MultiPick:
    """「多选下拉」按钮 —— 用一个按钮 + 弹出菜单代替 `QComboBox`。
    """

    def __init__(self, dark=False, on_change=None):
        self.dark = dark
        self.on_change = on_change
        self._items = []                # [(key, 文本, 副文本), ...]
        self._sel = set()
        self.btn = QPushButton("全部")
        self.btn.setObjectName("Primary")
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.setToolTip("点开可以选择多个分类（留空 = 显示全部）")
        self.btn.clicked.connect(self._popup)
        self._paint()

    # ---------- 对外 ----------
    def set_items(self, items):
        """重建选项。`items` = [(key, 文本, 副文本或"")...]，key 为 None 表示「全部」。
        """
        self._items = list(items)
        self._sel = set(k for k in self._sel
                        if any(k == it[0] for it in self._items) and k is not None)
        self._paint()

    def picked(self):
        return set(self._sel)

    def picked_text(self):
        n = len(self._sel)
        if n == 0:
            return "全部"
        if n == len([it for it in self._items if it[0] is not None]):
            return "全部（%d）" % n
        return "%d 类已选" % n

    def clear(self):
        self._sel = set()
        self._paint()

    def is_all(self):
        """当前是否等价于「不过滤」。"""
        return len(self._sel) == 0

    # ---------- 内部 ----------
    def _paint(self):
        self.btn.setText(self.picked_text())
        keys = [it[0] for it in self._items if it[0] is not None]
        self.btn.setEnabled(True)
        self.btn.setToolTip("当前：%s\n点开可多选；不勾任何一项 = 显示全部"
                            % self.picked_text()
                            if keys else "还没有扫描结果")

    def _fire(self):
        self._paint()
        if self.on_change:
            self.on_change()

    def _popup(self):
        if not self._items:
            return
        m = QMenu(self.btn)
        style_menu(m, self.dark)
        acts = {}
        for key, text, sub in self._items:
            a = m.addAction(text)
            a.setCheckable(True)
            # 空集合 = 全部，所以「全部」这一项在「没选任何具体项」时打勾
            a.setChecked(True if key is None else key in self._sel)
            if sub:
                a.setToolTip(sub)
            acts[key] = a
        m.addSeparator()
        a_all = m.addAction("全选")
        a_none = m.addAction("清空选择")
        a_inv = m.addAction("反选")
        keys = [it[0] for it in self._items if it[0] is not None]
        a_inv.setEnabled(len(keys) >= 2)

        act = m.exec(self.btn.mapToGlobal(self.btn.rect().bottomLeft()))
        if act is None:
            return
        if act is a_all:
            self._sel = set(keys)
        elif act is a_none:
            self._sel = set()
        elif act is a_inv:
            self._sel = keys - self._sel
        else:
            hit = next((k for k, a in acts.items() if a is act), "?")
            if hit is None:
                # 「全部」这一项被勾选 = 不筛任何具体分类
                self._sel = set()
            elif hit != "?":
                # ⚠️ 不能写成「遍历 + break」：那会把 `else` 吃掉，
                # 导致「全部」那项点了没反应（而且不报错）。
                if act.isChecked():
                    self._sel.add(hit)
                else:
                    self._sel.discard(hit)
        self._fire()


class LeftoverPanel(QWidget):
    """卸载残留目录（全局巡检）：**只报告，不删除**。
    """

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.addWidget(notice(
            "扫「程序安装目录」和「应用数据目录」里<b>没有任何已装程序对应</b>的目录。<br>"
            "• <b>程序目录</b>（Program Files 等）下的孤儿 = 软件卸了没清干净，风险低<br>"
            "• <b>应用数据</b>（AppData 等）下的可能是你的<b>配置/存档</b>，删前先看清<br>"
            "本功能<b>只报告、不删除</b> —— 要清理由你在资源管理器里自己操作。",
            "info"))
        bar = QHBoxLayout()
        self.cb_empty = QCheckBox("包含空目录（0 字节）")
        self.cb_empty.setToolTip(
            "空目录删掉不省空间，只让目录树干净，默认不列。\n"
            "程序安装目录下的孤儿即使为空也会列出（那是「卸了没清干净」的直接证据）。")
        bar.addWidget(self.cb_empty)
        bar.addWidget(btn("扫描残留目录", "Primary", on_click=self.scan))
        bar.addStretch(1)
        self.lb = QLabel("")
        self.lb.setObjectName("Muted")
        bar.addWidget(self.lb)
        lay.addLayout(bar)

        self.t = make_table(["类型", "置信度", "目录名", "大小", "文件数", "所在位置"])
        self.t.set_empty_text("点上面「扫描残留目录」开始（约 1~2 秒）")
        self.t.setColumnWidth(0, 78)
        self.t.setColumnWidth(1, 66)
        self.t.setColumnWidth(2, 230)
        self.t.setColumnWidth(3, 92)
        self.t.setColumnWidth(4, 70)
        self.t.setColumnWidth(5, 160)
        attach_reveal(self.t, lambda tb, r: tb.item(r, 5).data(Qt.UserRole))
        lay.addWidget(self.t, 1)

    def scan(self):
        self.win.busy("正在扫描残留目录…")
        inc = self.cb_empty.isChecked()
        Tasks.run(self, lambda: S.leftover_scan(include_empty=inc),
                  lambda r: (self.win.idle(), self._got(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _got(self, r):
        r = r or {}
        items = r.get("items") or []
        t = self.t
        t.setSortingEnabled(False)
        t.setRowCount(0)
        for x in items:
            i = t.rowCount()
            t.insertRow(i)
            kind = "程序目录" if x.get("kind") == "install" else "应用数据"
            conf = {"high": "高", "mid": "中", "low": "低"}.get(x.get("confidence"), "?")
            vals = [kind, conf, x.get("name") or "", fmt_bytes(x.get("bytes") or 0),
                    str(x.get("files") or 0), x.get("root") or ""]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                if c == 5:
                    it.setToolTip(x.get("path") or "")     # 完整路径
                    it.setData(Qt.UserRole, x.get("path") or "")   # 右键「定位文件夹」用
                else:
                    it.setToolTip(str(v))
                t.setItem(i, c, it)
        if r.get("error"):
            self.lb.setText(r["error"])
        else:
            self.lb.setText("共 %d 项 · 程序目录 %d · 应用数据 %d · 合计 %s"
                            % (len(items), r.get("install") or 0, r.get("data") or 0,
                               fmt_bytes(r.get("total_bytes") or 0)))


class UwpPanel(Page):
    """预装应用（UWP / 商店应用）—— 「软件管理」页的第二个页签。
    **连勾都不给勾**，其余也必须手动点，卸载前列清单确认，卸载后回读复核。

    """
    title = "预装应用"

    def __init__(self, win):
        super().__init__(win)
        self.apps = []
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        root.addWidget(notice(
            "这里列出当前用户已安装的 UWP / 商店 / 系统预置应用。\n"
            "• 卸载只对**当前用户**生效，之后随时能从 Microsoft Store 重新安装（应用数据会清掉）。\n"
            "• 勾上「同时从系统预置中移除」后，之后新建的用户账户不会再自动装上这些应用（需管理员）。\n"
            "• 标【关键】/【框架】的是商店、开始菜单宿主、运行时组件等，删了会出问题，已禁止勾选。", "info"))

        b = QHBoxLayout()
        self.btn_uwp_del = btn("卸载所选", "Danger", on_click=self.remove_sel)
        self.btn_uwp_del.setEnabled(False)
        b.addWidget(self.btn_uwp_del)
        self.btn_uwp_re = btn("重装全部商店应用", on_click=self.reinstall_all)
        self.btn_uwp_re.setToolTip("重新安装已注册的应用：对所有商店/UWP "
                                   "应用重新注册（不重新下载）。用于修复应用打不开、\n"
                                   "开始菜单点不动、图标全丢这类损坏。需要几分钟。")
        b.addWidget(self.btn_uwp_re)
        b.addWidget(btn("全选可卸载", on_click=lambda: self.check_all(True)))
        b.addWidget(btn("全不选", on_click=lambda: self.check_all(False)))
        b.addWidget(btn("刷新", on_click=self.reload))
        b.addStretch(1)
        self.cb_prov = QCheckBox("同时从系统预置中移除")
        self.cb_prov.setToolTip("需要管理员权限。作用于系统镜像：之后新建的用户账户"
                                "不会再自动装上这些应用")
        b.addWidget(self.cb_prov)
        self.uwp_n = pill("读取中…", "")
        b.addWidget(self.uwp_n)
        root.addLayout(b)

        q = QHBoxLayout()
        self.uwp_q = QLineEdit()
        self.uwp_q.setPlaceholderText("按名称 / 包名过滤")
        self.uwp_q.setMaximumWidth(300)
        self.uwp_q.textChanged.connect(self.paint_apps)
        q.addWidget(self.uwp_q)
        q.addStretch(1)
        root.addLayout(q)

        self.tbl = make_table(["", "名称", "包名", "版本", "类型", "发布者", "安装位置"])
        self.tbl.itemChanged.connect(self._on_item_changed)
        attach_row_menu(self.tbl, self._app_menu, standalone=True)
        root.addWidget(self.tbl, 1)

    # ---------- 数据 ----------
    def refresh(self):
        Tasks.run_cached(self, "uwp", S.list_uwp_apps, self._got_apps,
                         on_fail=lambda *_: self.uwp_n.setText("读取失败"))

    def _got_apps(self, rows):
        self.apps = rows or []
        self.paint_apps()

    def paint_apps(self):
        kw = self.uwp_q.text().strip().lower()
        # 过滤会整表重建 —— 先把已勾选项记下来，否则改一下搜索词勾选就全丢了
        keep = {a["full"] for a in self.checked()}
        rows = [a for a in self.apps
                if not kw or kw in (a["title"] + " " + a["name"]).lower()]
        t = self.tbl
        t.blockSignals(True)
        t.setRowCount(0)
        for a in rows:
            i = t.rowCount()
            t.insertRow(i)
            locked = bool(a["protected"] or a["framework"])
            chk = QTableWidgetItem()
            if locked:
                chk.setFlags(Qt.ItemIsEnabled)          # 连勾都不给勾
                chk.setToolTip("关键组件，禁止卸载：删了会导致商店 / 开始菜单 /"
                               "搜索 / 运行时不可用")
            else:
                chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                chk.setCheckState(Qt.Checked if a["full"] in keep else Qt.Unchecked)
                chk.setToolTip("勾选后点上方「卸载所选」")
            chk.setData(Qt.UserRole, a["full"])
            t.setItem(i, 0, chk)
            kind = "框架" if a["framework"] else ("关键" if a["protected"] else "应用")
            cells = (a["title"], a["name"], a["version"], kind,
                     a["publisher"], a["location"] or "—")
            for c, v in enumerate(cells, start=1):
                it = SortItem(str(v))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip(str(v))
                if c == 1 and locked:
                    it.setForeground(QColor(T.get_color("WARN", self.win.dark)))
                t.setItem(i, c, it)
            t.setRowHeight(i, 30)
        t.blockSignals(False)
        # 列宽：前五列收窄，把剩余宽度让给「安装位置」（否则被截成 C:\Program …）
        for c, w in ((0, 28), (1, 175), (2, 225), (3, 80), (4, 46), (5, 110)):
            t.setColumnWidth(c, w)
        self._on_item_changed(None)

    def _on_item_changed(self, _it):
        n = len(self.checked())
        n_lock = sum(1 for a in self.apps if a["protected"] or a["framework"])
        if not self.apps:
            self.uwp_n.setText("未读到应用")
        else:
            self.uwp_n.setText("%d 可卸载 · 已选 %d" % (len(self.apps) - n_lock, n))
        self.btn_uwp_del.setEnabled(n > 0)

    def checked(self):
        """取勾选项（按包全名回查原始数据，不依赖行号）。"""
        out = []
        for r in range(self.tbl.rowCount()):
            it = self.tbl.item(r, 0)
            if it is None or it.checkState() != Qt.Checked:
                continue
            full = it.data(Qt.UserRole)
            a = next((x for x in self.apps if x["full"] == full), None)
            if a is not None:
                out.append(a)
        return out

    def check_all(self, on):
        state = Qt.Checked if on else Qt.Unchecked
        self.tbl.blockSignals(True)
        for r in range(self.tbl.rowCount()):
            it = self.tbl.item(r, 0)
            if it is not None and (it.flags() & Qt.ItemIsUserCheckable):
                it.setCheckState(state)
        self.tbl.blockSignals(False)
        self._on_item_changed(None)

    # ---------- 卸载 ----------
    def remove_sel(self):
        sel = self.checked()
        if not sel:
            return info(self, "还没有勾选任何应用。")
        prov = self.cb_prov.isChecked()
        if prov and not self.win.admin_mode:
            return self.win._warn_readonly()
        warn_text = ("同时会从**系统预置镜像**里移除它们 —— 之后新建的用户账户"
                     "不会再自动装上这些应用。" if prov else
                     "卸载后可以从 Microsoft Store 重新安装，但应用里已保存的数据会一并清掉。")
        if not safety_confirm(
                self, self.win.dark, "卸载预装应用",
                "即将卸载以下 %d 个应用（只对当前用户生效）：" % len(sel),
                ["%s　—　%s" % (a["title"], a["name"]) for a in sel],
                risky=0, warn_text=warn_text):
            return
        self._do_remove(sel, prov)

    def _do_remove(self, sel, prov):
        """逐个卸载（不再一次性丢给 PowerShell）—— 这样才能显示「正在卸载 2/5：xxx」。
        """
        if not sel:
            return
        batch_run(self, [
            (a["title"], (lambda a=a: self._rm_one(a, prov))) for a in sel
        ], "卸载", on_done=self._remove_many_done)

    @staticmethod
    def _rm_one(a, prov):
        """卸载一个应用；`remove_uwp_apps` 内部已做回读复核，这里只翻译结果。"""
        r = S.remove_uwp_apps([a], provisioned=prov) or {}
        if r.get("ok"):
            return True, ""
        bits = [(f.get("err") or "")[:80] for f in (r.get("failed") or [])[:1]]
        bits += ["预置移除失败：" + (f.get("err") or "")[:60]
                 for f in (r.get("prov_failed") or [])[:1]]
        if r.get("still"):
            bits.append("仍在系统里")
        return False, "；".join(b for b in bits if b) or (r.get("msg") or "未完成")

    def _remove_many_done(self, res):
        okn = sum(1 for _n, ok, _m in res if ok)
        fails = [(n, m) for n, ok, m in res if not ok]
        self.sess_invalidate("uwp")
        self.refresh()
        lines = ["已卸载 %d / %d 个" % (okn, len(res))]
        if fails:
            lines += ["", "失败 %d 个：" % len(fails)]
            lines += ["· %s —— %s" % (n, m) for n, m in fails[:8]]
            if len(fails) > 8:
                lines.append("… 另有 %d 个" % (len(fails) - 8))
        (warn(self, "部分卸载失败", "\n".join(lines)) if fails
         else info(self, "卸载完成", "\n".join(lines)))

    def reinstall_all(self):
        """重新安装已注册的应用：全部商店应用重新注册（修复用）。"""
        if not confirm(self, "重装全部商店应用",
                       "将对所有商店 / UWP 应用重新注册（不重新下载，只是重建注册）。\n\n"
                       "用于修复：应用打不开、开始菜单点不动、应用图标全丢这类损坏。\n"
                       "需要几分钟，期间本页面会显示进行中；框架包/受保护包失败属正常。"):
            return
        self.btn_uwp_re.setEnabled(False)
        self.uwp_n.setText("正在重装…（可能需要几分钟）")
        self.win.busy("正在重装商店应用…")
        Tasks.run(self, S.reinstall_store_apps, self._reinstalled,
                  on_fail=lambda m: (self.win.idle(), self.btn_uwp_re.setEnabled(True),
                                     warn(self, "重装失败", m))[1])

    def _reinstalled(self, r):
        r = r or {}
        self.win.idle()
        self.btn_uwp_re.setEnabled(True)
        self.sess_invalidate("uwp")
        self.refresh()
        info(self, r.get("msg") or "完成")

    # ---------- 右键 ----------
    def _app_menu(self, menu, table, row):
        it = table.item(row, 0)
        full = it.data(Qt.UserRole) if it is not None else None
        a = next((x for x in self.apps if x["full"] == full), None)
        if a is None:
            return
        locked = bool(a["protected"] or a["framework"])
        act = menu.addAction("卸载这个应用")
        act.setEnabled(not locked)
        if locked:
            act.setToolTip("关键组件 / 运行时框架，不能卸载")
        act.triggered.connect(lambda: self._remove_one(a))
        menu.addSeparator()
        a_loc = menu.addAction("打开安装位置")
        a_loc.setEnabled(bool(a["location"]) and os.path.isdir(a["location"]))
        a_loc.triggered.connect(lambda: self.open_location(a["location"]))
        a_cp = menu.addAction("复制包名")
        a_cp.triggered.connect(lambda: copy_text(a["name"]))
        a_cpf = menu.addAction("复制完整包名")
        a_cpf.triggered.connect(lambda: copy_text(a["full"]))
        a_web = menu.addAction("在线搜索")
        a_web.triggered.connect(lambda: S.open_url(
            "https://www.bing.com/search?q=" + quote(str(a["name"]))))

    def _remove_one(self, a):
        if a["protected"] or a["framework"]:
            return info(self, "这个是关键组件，不能卸载",
                        "「%s」属于系统关键包或运行时框架，删掉会导致商店 / 开始菜单 /"
                        "搜索等功能不可用。" % a["title"])
        if not safety_confirm(
                self, self.win.dark, "卸载预装应用",
                "即将卸载：%s（只对当前用户生效）" % a["title"],
                ["%s　—　%s" % (a["title"], a["name"])],
                warn_text="卸载后可以从 Microsoft Store 重新安装，"
                          "但应用里已保存的数据会一并清掉。"):
            return
        self._do_remove([a], False)

    def open_location(self, path):
        if not path or not os.path.isdir(path):
            return info(self, "找不到安装位置", path or "（该应用没有报告安装路径）")
        if not reveal_in_explorer(path):
            warn(self, "无法在资源管理器中定位：\n%s" % path)


class InstallMonitorPanel(Page):
    """安装监视 —— 「软件管理」页的第三个页签。
    """
    title = "安装监视"

    def __init__(self, win):
        super().__init__(win)
        self.res = None
        self._rows = []                  # 与表格行一一对应（行内存下标，防排序错位）
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        root.addWidget(notice(
            "「事前记录」：装软件<b>前</b>点「开始监视」，装完点「停止并查看」，"
            "它会列出这次安装<b>新增和改动了什么</b>（文件 + 注册表），新增的可以一键清掉。\n"
            "• 监视期间<b>别的程序也在写文件</b>（日志、输入法词库、显卡驱动等），"
            "这类标成灰色的「仅供参考」，默认不勾、也不建议删。\n"
            "• 默认只盯安装常碰的位置（Program Files / ProgramData / "
            "%LOCALAPPDATA%\\Programs / 桌面 / 开始菜单）；\n"
            "  装绿色软件或想把配置也一起记录，勾上「含用户数据目录」把整个 "
            "%LOCALAPPDATA% 与 %APPDATA% 纳入。", "info"))

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.btn_start = btn("开始监视", "Primary", on_click=self.start)
        bar.addWidget(self.btn_start)
        self.btn_stop = btn("停止并查看", "Danger", on_click=self.stop)
        bar.addWidget(self.btn_stop)
        self.btn_cancel = btn("放弃", on_click=self.cancel)
        bar.addWidget(self.btn_cancel)
        self.cb_ud = QCheckBox("含用户数据目录")
        self.cb_ud.setToolTip(
            "额外监视 %LOCALAPPDATA% 与 %APPDATA%（本机各 12 万 / 3.7 万个文件，"
            "多花约 7 / 3 秒）。\n装绿色软件、或想连配置一起记录时才需要。")
        bar.addWidget(self.cb_ud)
        bar.addStretch(1)
        self.pill_st = pill("未监视", "")
        bar.addWidget(self.pill_st)
        root.addLayout(bar)

        f, v = card("这次安装动了什么")
        self.head = QLabel("先点「开始监视」，再去安装软件。")
        self.head.setObjectName("Muted")
        self.head.setWordWrap(True)
        v.addWidget(self.head)

        self.table = make_table(["", "类型", "位置", "大小"])
        self.table.itemChanged.connect(lambda *_: self._sum())
        v.addWidget(self.table, 1)

        row = QHBoxLayout()
        self.btn_clean = btn("清理新增项", "Danger", on_click=self.clean)
        self.btn_clean.setEnabled(False)
        row.addWidget(self.btn_clean)
        self.btn_all = select_all_button(self.table, on_changed=self._sum)
        row.addWidget(self.btn_all)
        row.addStretch(1)
        self.sum_lb = QLabel("")
        self.sum_lb.setObjectName("Muted")
        row.addWidget(self.sum_lb)
        v.addLayout(row)
        root.addWidget(f, 1)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

    # ---------- Page 接口 ----------
    def refresh(self):
        st = S.install_monitor_status()
        self._paint(st)
        if st.get("active"):
            self._timer.start()
        else:
            self._timer.stop()

    def first_show(self):
        """首次点开页签才读状态（避免拖慢整个软件管理页）。"""
        if not getattr(self, "loaded", False):
            self.loaded = True
            self.refresh()

    def _paint(self, st):
        act = bool((st or {}).get("active"))
        if act:
            el = int(st.get("elapsed") or 0)
            self.pill_st.setText("监视中 %d:%02d · 基线 %s 个文件"
                                 % (el // 60, el % 60, st.get("files", 0)))
            self.pill_st.setObjectName("PillOk")
        else:
            self.pill_st.setText("未监视")
            self.pill_st.setObjectName("Pill")
        self.pill_st.style().unpolish(self.pill_st)
        self.pill_st.style().polish(self.pill_st)
        self.btn_start.setEnabled(not act)
        self.btn_stop.setEnabled(act)
        self.btn_cancel.setEnabled(act)
        self.cb_ud.setEnabled(not act)

    def _tick(self):
        st = S.install_monitor_status()
        if not st.get("active"):
            self._timer.stop()
        self._paint(st)

    # ---------- 操作 ----------
    def start(self):
        # 监视是只读的，普通模式也能用；只有「清理」需要管理员
        self.win.busy("正在记录当前状态（约 2 秒）…")
        ud = self.cb_ud.isChecked()
        Tasks.run(self, lambda: S.install_monitor_start(ud), self._started,
                  on_fail=lambda m: (self.win.idle(),
                                     warn(self, "开始监视失败", m))[1])

    def _started(self, r):
        self.win.idle()
        r = r or {}
        if not r.get("ok"):
            return warn(self, "开始监视失败", r.get("msg") or "未知原因")
        self.res = None
        self._rows = []
        self.table.setRowCount(0)
        self.sum_lb.setText("")
        self.btn_clean.setEnabled(False)
        self.head.setText("已记录基线：%s 个文件 / %s 个目录（用时 %s 秒）。\n"
                          "现在去装你的软件 —— 装完回来点「停止并查看」。"
                          % (r.get("files"), r.get("dirs"), r.get("secs")))
        self.refresh()

    def stop(self):
        self.win.busy("正在对比（约 3~5 秒）…")
        Tasks.run(self, S.install_monitor_stop, self._stopped,
                  on_fail=lambda m: (self.win.idle(),
                                     warn(self, "对比失败", m))[1])

    def _stopped(self, r):
        self.win.idle()
        r = r or {}
        if not r.get("ok"):
            return warn(self, "停止失败", r.get("msg") or "未知原因")
        self.res = r
        self._fill()
        self.refresh()

    def cancel(self):
        if not confirm(self, "放弃监视",
                       "放弃本次监视？已记录的基线会被丢掉，之后无法对比。",
                       danger=False):
            return
        S.install_monitor_cancel()
        self._timer.stop()
        self.head.setText("已放弃。想重新开始就再点「开始监视」。")
        self.refresh()

    def _fill(self):
        r = self.res or {}
        rows = []
        for f in (r.get("files") or []):
            rows.append({"kind": f.get("kind") or "file", "tag": f.get("tag") or "",
                         "path": f.get("path") or "", "hive": "", "sub": "",
                         "size": int(f.get("bytes") or 0),
                         "deletable": bool(f.get("deletable")), "why": ""})
        for k in (r.get("reg") or []):
            rows.append({"kind": "reg", "tag": k.get("tag") or "",
                         "path": "%s\\%s" % (k.get("hive"), k.get("path")),
                         "hive": k.get("hive"), "sub": k.get("path") or "",
                         "size": 0, "deletable": bool(k.get("deletable")),
                         "why": k.get("why") or ""})
        rows.sort(key=lambda x: 0 if x["deletable"] else 1)   # 可清理的排前面
        self._rows = rows

        dim = QColor(T.get_color("TEXT3", self.win.dark))
        t = self.table
        t.blockSignals(True)
        t.setRowCount(0)
        for i, row in enumerate(rows):
            t.insertRow(i)
            cb = QTableWidgetItem()
            if row["deletable"]:
                cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                cb.setCheckState(Qt.Checked)
                cb.setToolTip("这次安装**新增**的，可以清掉：\n"
                              "文件移入回收站（可还原），注册表先导出 .reg 备份。")
            else:
                # 只报告、不给勾：它覆盖了原有内容，删掉只会弄坏原来的程序
                cb.setFlags(Qt.NoItemFlags)
                cb.setToolTip(row["why"] or "仅供参考，不可清理")
            cb.setData(Qt.UserRole, i)          # 排序后行号会变，取数据认这个
            t.setItem(i, 0, cb)
            for col, val in ((1, row["tag"]), (2, row["path"]),
                             (3, fmt_bytes(row["size"]) if row["size"] else "")):
                it = QTableWidgetItem(str(val))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip(str(val))
                if not row["deletable"]:
                    it.setForeground(QBrush(dim))
                t.setItem(i, col, it)
            t.setRowHeight(i, 28)
        t.blockSignals(False)
        t.setColumnWidth(0, 34)
        t.setColumnWidth(1, 88)
        t.setColumnWidth(2, 620)
        t.setColumnWidth(3, 80)

        self.head.setText(
            "监视了 %d 秒（对比用时 %s 秒）。\n"
            "· 新增 %d 个文件 / %d 个目录，新建 %d 个注册表根 —— 这些可以清掉\n"
            "· 另有 %d 个原有文件被覆盖、%d 个注册表键被写入 —— 只报告，不能撤销\n"
            "· 期间被删掉 %d 个文件（无法还原，只记录）"
            % (r.get("secs", 0), r.get("scan_secs", 0),
               r.get("n_created", 0), r.get("n_new_dirs", 0), r.get("n_new_top", 0),
               r.get("n_modified", 0), r.get("n_reg_hit", 0), r.get("n_deleted", 0)))
        if r.get("truncated"):
            self.head.setText(self.head.text() +
                              "\n（列表太长，只显示前 %d 条）" % len(rows))
        if not rows:
            self.head.setText(self.head.text() + "\n\n没有检测到任何改动。")
        self._sum()

    def _sum(self):
        n = sum(1 for r in range(self.table.rowCount())
                if (self.table.item(r, 0) is not None
                    and self.table.item(r, 0).checkState() == Qt.Checked))
        self.btn_clean.setEnabled(bool(self.win.admin_mode) and n > 0)
        self.sum_lb.setText("已选 %d 项" % n if n else "")
        if getattr(self, "btn_all", None) is not None:
            self.btn_all._refresh()

    def clean(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        files, regs = [], []
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it is None or it.checkState() != Qt.Checked:
                continue
            row = self._rows[it.data(Qt.UserRole)]
            if not row.get("deletable"):
                continue                     # 只报告的项一律不动
            if row["kind"] == "reg":
                regs.append({"hive": row["hive"], "path": row["sub"]})
            else:
                files.append({"path": row["path"], "kind": row["kind"]})
        if not files and not regs:
            return info(self, "没有勾选任何可清理的项。")
        if not confirm(self, "清理新增项",
                       "将清理这次安装新增的 %d 个文件/目录、%d 个注册表键。\n\n"
                       "文件移入回收站（可还原），注册表删除前导出 .reg 备份到 "
                       "WinToolbox_Data\\backup\\registry。\n\n⚠️ 请确认这些确实是这次安装带来的 —— "
                       "勾错的项会连带影响原有程序。"
                       % (len(files), len(regs)), danger=True):
            return
        self.win.busy("正在清理…")

        def done(res):
            self.win.idle()
            res = res or {}
            self.win.notify_changed("overview", "startup")
            if res.get("ok"):
                info(self, "清理完成。")
            else:
                warn(self, "部分未清理成功",
                     "\n".join((res.get("msg") or [])[:8]) or "见备份目录")
        Tasks.run(self, lambda: S.residual_clean(files, regs), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "清理失败", m))[1])


class PingWorker(QThread):
    """Continuous / fixed-count ping loop (one `ping -n 1` per tick)."""
    tick = Signal(dict)
    done = Signal()

    def __init__(self, host, count):
        super().__init__()
        self.host = host
        self.count = count   # -1 = 一直 ping，直到 requestInterruption()

    def run(self):
        sent = 0
        try:
            while not self.isInterruptionRequested():
                r = S.ping_once(self.host)
                sent += 1
                self.tick.emit(r)
                if 0 < self.count <= sent:
                    break
        finally:
            self.done.emit()
