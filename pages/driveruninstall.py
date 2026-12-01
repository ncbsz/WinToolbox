# -*- coding: utf-8 -*-
"""驱动卸载页面。
"""

import os
import threading
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QGridLayout,
                               QLabel, QLineEdit, QFileDialog,
                               QComboBox, QCheckBox, QTableWidgetItem,
                               QFrame, QInputDialog, QTabWidget, QWidget,
                               QDialog, QDoubleSpinBox)
from ui_base import (Page, Tasks, warn, info, confirm,
                     attach_reveal, reveal_in_explorer,
                     health_weights_get, health_weights_save, _center_dialog)
from ui_kit import (btn, card, notice, pill, make_table, fmt_bytes, SortItem,
                    select_all_button)
import server as S
import theme as T

class DriverUninstallPage(Page):
    """驱动卸载页：通用驱动卸载（保守）+ NVIDIA 深度卸载（DDU 式）。

    安全约束：
      · 写操作全走 `server` 模块级函数；
      · 慢操作 `Tasks.run` 异步 + Signal 回调（后台线程只 emit，不碰 Qt 控件）；
      · 删除前必备份、删后回读复核；失败给 manual_cmd。
    """
    title = "驱动卸载"
    progress = Signal(str, int, int)
    log = Signal(str)

    def __init__(self, win):
        super().__init__(win)
        self._drivers = []
        self._nv = {}
        self._nv_groups = []
        self._stop_comp = threading.Event()

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        # 顶部安全闸卡
        f1, v1 = card("安全闸")
        v1.addWidget(notice(
            "驱动卸载属高危操作：卸载正在使用的显卡 / 存储驱动会导致黑屏甚至无法启动。"
            "所有删除前都会先备份（.reg / export-driver），删后回读复核；"
            "建议先创建系统还原点、断网，并以管理员身份运行。", "warn"))
        r1 = QHBoxLayout()
        r1.setSpacing(8)
        self.lb_hint = QLabel("点「刷新」开始只读检测")
        self.lb_hint.setObjectName("Muted")
        self.lb_hint.setWordWrap(True)
        r1.addWidget(self.lb_hint, 1)
        self.pill = pill("未检测", "blue", self.win)
        r1.addWidget(self.pill)
        r1.addWidget(btn("创建还原点", on_click=self.create_rp))
        r1.addWidget(btn("备份所选驱动", on_click=self.backup_selected))
        v1.addLayout(r1)
        v1.addWidget(notice(
            "安全模式引导（仅提示，不会自动进入安全模式）：若卸载正在使用的驱动失败，"
            "请重启后在「设置 → 系统 → 恢复 → 高级启动」进入安全模式，再回到本页执行。", "info"))
        root.addWidget(f1)

        # 页签
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # Tab1：通用驱动卸载
        tab1 = QWidget()
        tv1 = QVBoxLayout(tab1)
        tv1.setContentsMargins(0, 10, 0, 0)
        tv1.setSpacing(8)
        h1 = QHBoxLayout()
        h1.setSpacing(8)
        h1.addWidget(QLabel("搜索"))
        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("发布名称 / 原始名称 / 提供程序 / 类名")
        self.ed_search.textChanged.connect(lambda *_: self._fill_generic())
        h1.addWidget(self.ed_search, 1)
        h1.addWidget(QLabel("类别"))
        self.cb_class = QComboBox()
        self.cb_class.addItem("全部", "")
        self.cb_class.currentIndexChanged.connect(lambda *_: self._fill_generic())
        h1.addWidget(self.cb_class)
        h1.addWidget(btn("刷新", on_click=self.reload))
        tv1.addLayout(h1)
        self.tb_gen = make_table(["", "发布名称", "原始名称", "提供程序", "类名",
                                  "版本", "签名者", "类型"], multi=True)
        self.tb_gen.itemChanged.connect(self._sync_sel)
        for col, w in ((0, 34), (1, 120), (2, 140), (3, 130), (4, 120),
                       (5, 90), (6, 140), (7, 120)):
            self.tb_gen.setColumnWidth(col, w)
        tv1.addWidget(self.tb_gen, 1)
        h1b = QHBoxLayout()
        self.lb_sel = QLabel("未选择任何驱动")
        self.lb_sel.setObjectName("Muted")
        h1b.addWidget(self.lb_sel)
        h1b.addStretch(1)
        h1b.addWidget(select_all_button(self.tb_gen, on_changed=self._sync_sel))
        h1b.addWidget(btn("备份所选", on_click=self.backup_selected))
        h1b.addWidget(btn("卸载所选", "Danger", on_click=self.uninstall_selected))
        h1b.addWidget(btn("从备份还原…", on_click=self.restore_from))
        tv1.addLayout(h1b)
        tv1.addWidget(notice(
            "系统内置驱动（非 oem*.inf）只读禁勾选；卸载前自动建还原点 + 备份。"
            "删除不加 /force，驱动正在使用时删除会失败并给出手动命令。", "info"))
        self.tabs.addTab(tab1, "通用驱动卸载")

        # Tab2：厂商深度卸载（DDU 式）
        tab2 = QWidget()
        tv2 = QVBoxLayout(tab2)
        tv2.setContentsMargins(0, 10, 0, 0)
        tv2.setSpacing(8)
        self.nv_warn = notice("", "warn")
        self.nv_warn.hide()
        tv2.addWidget(self.nv_warn)
        h2 = QHBoxLayout()
        h2.setSpacing(8)
        h2.addWidget(QLabel("厂商"))
        self.cb_vendor = QComboBox()
        self.cb_vendor.blockSignals(True)
        for v in S.nv_vendors():
            self.cb_vendor.addItem(v.get("label") or v.get("id"), v.get("id"))
        idx = self.cb_vendor.findData("nvidia")
        if idx >= 0:
            self.cb_vendor.setCurrentIndex(idx)
        self.cb_vendor.blockSignals(False)
        self._nv_vendor = "nvidia"
        self.cb_vendor.currentIndexChanged.connect(self._on_vendor_changed)
        h2.addWidget(self.cb_vendor)
        h2.addWidget(btn("重新检测", "Primary", on_click=self._reload_nv))
        self.btn_nv_backup = btn("备份全部驱动包", on_click=self.nv_backup_all)
        h2.addWidget(self.btn_nv_backup)
        h2.addStretch(1)
        self.pill_nv = pill("未检测", "blue", self.win)
        h2.addWidget(self.pill_nv)
        tv2.addLayout(h2)
        self.lb_nv_hint = QLabel("点「重新检测」扫描残留（只读）")
        self.lb_nv_hint.setObjectName("Muted")
        self.lb_nv_hint.setWordWrap(True)
        tv2.addWidget(self.lb_nv_hint)

        self.tb_nv = make_table(["清理项", "数量", "说明"])
        self.tb_nv.setColumnWidth(0, 220)
        self.tb_nv.setColumnWidth(1, 56)
        self.tb_nv.setColumnWidth(2, 300)
        tv2.addWidget(self.tb_nv, 1)
        self.cb_cuda = QCheckBox("同时卸载 CUDA / 开发工具（默认不勾，避免误删深度学习环境）")
        self.cb_cuda.setChecked(False)
        tv2.addWidget(self.cb_cuda)
        self.cb_block = QCheckBox("阻止 Windows 自动重装驱动"
                                  "（写 SearchOrderConfig=0，可逆）")
        self.cb_block.setChecked(False)
        tv2.addWidget(self.cb_block)
        tv2.addWidget(notice(
            "断网提示：深度卸载前请断开网络，否则 Windows Update 可能在卸载后立刻重新安装驱动。"
            "清理项默认全选、可单独取消；开始前会强制建还原点 + 备份全部驱动包。", "warn"))
        h2c = QHBoxLayout()
        h2c.addWidget(btn("一键卸载全部", "Danger", on_click=self.nv_start))
        h2c.addWidget(btn("中止配套软件卸载", on_click=self._stop_companion))
        h2c.addStretch(1)
        tv2.addLayout(h2c)
        self.lb_nv_log = QLabel("")
        self.lb_nv_log.setObjectName("Mono")
        self.lb_nv_log.setWordWrap(True)
        tv2.addWidget(self.lb_nv_log)
        self.tabs.addTab(tab2, "显卡驱动卸载")

        self.progress.connect(self._on_progress)
        self.log.connect(self._append_nv_log)

    # ---------- 生命周期 ----------
    def refresh(self):
        self.win.busy("正在检测驱动…")
        vendor = self._nv_vendor

        def work():
            return {"drivers": S.driver_packages(),
                    "nv": S.nv_components(vendor=vendor)}

        Tasks.run(self, work, self._got,
                  on_fail=lambda m: (self.win.idle(),
                                     self.load_fail(self.lb_hint, "驱动", m))[1])

    def _on_vendor_changed(self, *_a):
        """厂商下拉切换：只重载深度卸载 Tab2，通用驱动 Tab1 不动。"""
        self._nv_vendor = self.cb_vendor.currentData() or "nvidia"
        self._nv = {}
        self._reload_nv()

    def _reload_nv(self):
        """只读重检当前厂商残留（不重读通用驱动列表）。"""
        self.win.busy("正在检测 %s…" % S._nv_label(self._nv_vendor))

        def work():
            return S.nv_components(vendor=self._nv_vendor)

        Tasks.run(self, work, self._got_nv,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _got_nv(self, r):
        self.win.idle()
        self._nv = r or {}
        self._fill_nv()

    def _got(self, r):
        self.win.idle()
        r = r or {}
        self._drivers = r.get("drivers") or []
        self._nv = r.get("nv") or {}
        # 重建类别下拉（只在检测完成时做一次，搜索输入不改下拉）
        seen = []
        for d in self._drivers:
            c = d.get("class_name") or "未知"
            if c not in seen:
                seen.append(c)
        self.cb_class.blockSignals(True)
        self.cb_class.clear()
        self.cb_class.addItem("全部", "")
        for c in sorted(seen):
            self.cb_class.addItem(c, c)
        self.cb_class.setCurrentIndex(0)
        self.cb_class.blockSignals(False)
        third = sum(1 for d in self._drivers if d.get("third_party"))
        self.lb_hint.setText("共 %d 个驱动（第三方 %d 个，可卸载）" % (len(self._drivers), third))
        self.pill.setText("%d 个" % len(self._drivers))
        self._fill_generic()
        self._fill_nv()

    # ---------- 通用驱动渲染 ----------
    def _visible_generic(self):
        kw = self.ed_search.text().strip().lower()
        cls = self.cb_class.currentData() or ""
        out = []
        for idx, d in enumerate(self._drivers):
            if cls and (d.get("class_name") or "未知") != cls:
                continue
            if kw:
                blob = ("%s %s %s %s" % (d.get("published") or "",
                                         d.get("original") or "",
                                         d.get("provider") or "",
                                         d.get("class_name") or "")).lower()
                if kw not in blob:
                    continue
            out.append((idx, d))
        return out

    def _fill_generic(self):
        rows = self._visible_generic()
        self.tb_gen.setSortingEnabled(False)
        self.tb_gen.setRowCount(0)
        for idx, d in rows:
            i = self.tb_gen.rowCount()
            self.tb_gen.insertRow(i)
            chk = QTableWidgetItem()
            if d.get("third_party"):
                chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                chk.setCheckState(Qt.Unchecked)
            else:
                chk.setFlags(Qt.NoItemFlags)      # 系统内置：只读禁勾选
            chk.setData(Qt.UserRole, idx)
            self.tb_gen.setItem(i, 0, chk)
            typ = "第三方" if d.get("third_party") else "系统内置"
            if d.get("vendor"):
                typ += " · %s" % d.get("vendor")
            vals = [d.get("published") or "", d.get("original") or "",
                    d.get("provider") or "", d.get("class_name") or "",
                    d.get("version") or "", d.get("signer") or "", typ]
            for c, v in enumerate(vals, start=1):
                it = SortItem("" if v is None else str(v))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip("" if v is None else str(v))
                self.tb_gen.setItem(i, c, it)
            self.tb_gen.setRowHeight(i, 28)
        self._sync_sel()

    def _sync_sel(self, *_a):
        n = len(self._sel())
        self.lb_sel.setText("已选 %d 个" % n if n else "未选择任何驱动")

    def _sel(self):
        out = []
        for r in range(self.tb_gen.rowCount()):
            it = self.tb_gen.item(r, 0)
            if it is not None and (it.flags() & Qt.ItemIsUserCheckable) \
                    and it.checkState() == Qt.Checked:
                try:
                    out.append(self._drivers[int(it.data(Qt.UserRole))])
                except (TypeError, IndexError, ValueError):
                    pass
        return out

    # ---------- 厂商深度卸载渲染 ----------
    def _fill_nv(self):
        comp = self._nv or {}
        label = comp.get("label") or S._nv_label(self._nv_vendor)
        groups = comp.get("groups") or []
        self._nv_groups = groups
        found = bool(comp.get("found"))
        # 厂商相关按钮 / 复选框文案
        self.btn_nv_backup.setText("备份全部 %s 驱动包" % label)
        self.cb_block.setText("阻止 Windows 自动重装 %s 驱动"
                              "（写 SearchOrderConfig=0，可逆）" % label)
        # 顶部警告（AMD/Intel 有专属风险提示）
        warning = comp.get("warning") or ""
        if warning:
            self.nv_warn.setText(warning)
            self.nv_warn.show()
        else:
            self.nv_warn.hide()
        self.pill_nv.setText(label)
        self.pill_nv.setObjectName("PillWarn" if found else "PillOk")
        hit = [g for g in groups if g.get("count")]
        self.lb_nv_hint.setText(
            "检测到 %s 残留（%d 组有内容）" % (label, len(hit)) if found
            else "未检测到 %s 残留" % label)
        self.tb_nv.setSortingEnabled(False)
        self.tb_nv.setRowCount(0)
        for g in groups:
            i = self.tb_nv.rowCount()
            self.tb_nv.insertRow(i)
            vals = [g.get("name") or "", str(g.get("count") or 0), g.get("detail") or ""]
            for c, v in enumerate(vals):
                it = SortItem("" if v is None else str(v))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip("" if v is None else str(v))
                self.tb_nv.setItem(i, c, it)
            self.tb_nv.setRowHeight(i, 28)
            # 配套软件组下追加子行：必卸项 + 可选（CUDA 等）标注「可选」
            if g.get("id") == "companion":
                for comp_it in (comp.get("detect") or {}).get("companion") or []:
                    name = comp_it.get("name") or ""
                    optional = bool(comp_it.get("optional"))
                    j = self.tb_nv.rowCount()
                    self.tb_nv.insertRow(j)
                    name_item = SortItem("　↳ " + name + ("（可选）" if optional else ""))
                    name_item.setFlags(name_item.flags() & ~Qt.ItemIsEditable)
                    name_item.setToolTip(name + ("（可选，默认不卸载）" if optional else ""))
                    self.tb_nv.setItem(j, 0, name_item)
                    opt_item = SortItem("可选" if optional else "必卸")
                    opt_item.setFlags(opt_item.flags() & ~Qt.ItemIsEditable)
                    self.tb_nv.setItem(j, 1, opt_item)
                    pub_item = SortItem(comp_it.get("publisher") or "")
                    pub_item.setFlags(pub_item.flags() & ~Qt.ItemIsEditable)
                    pub_item.setToolTip(comp_it.get("publisher") or "")
                    self.tb_nv.setItem(j, 2, pub_item)
                    self.tb_nv.setRowHeight(j, 28)

    # ---------- 信号回调 ----------
    def _on_progress(self, name, done, total):
        self.lb_hint.setText("正在处理 %s（%d/%d）…" % (name, done, total))

    def _append_nv_log(self, s):
        cur = self.lb_nv_log.text()
        self.lb_nv_log.setText((cur + "\n" if cur else "") + s)

    def _on_each_generic(self, i, total, name, r):
        self.progress.emit("驱动", i, total)

    def _on_each_nv(self, i, total, name, r):
        self.progress.emit(S._nv_label(self._nv_vendor), i, total)
        self.log.emit("备份 %s：%s" % (name, "成功" if r.get("ok") else "失败"))

    # ---------- 通用驱动动作 ----------
    def backup_selected(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        sel = self._sel()
        if not sel:
            return info(self, "请先勾选要备份的驱动。")
        names = [d["published"] for d in sel]
        self.win.busy("正在备份驱动…")

        def work():
            return S.driver_backup_selected(names, on_each=self._on_each_generic)

        Tasks.run(self, work, lambda r: (self.win.idle(), self._done_gen(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def uninstall_selected(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        sel = self._sel()
        if not sel:
            return info(self, "请先勾选要卸载的驱动。")
        names = [d["published"] for d in sel]
        if not confirm(self, "卸载所选驱动",
                       "将卸载 %d 个驱动：\n%s\n\n卸载前会自动建还原点 + 备份；"
                       "正在使用的驱动会卸载失败（不加 /force）。确认继续？"
                       % (len(names), "、".join(names[:8])), danger=True):
            return
        self.win.busy("正在卸载驱动…")

        def work():
            rp = S.create_restore_point("win系统工具箱 卸载驱动前还原点")
            r = S.driver_delete_selected(names, on_each=self._on_each_generic)
            r["rp"] = rp
            return r

        Tasks.run(self, work, lambda r: (self.win.idle(), self._done_gen(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def restore_from(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        d = QFileDialog.getExistingDirectory(self, "选择驱动备份目录", S.BK_DRIVERS)
        if not d:
            return
        if not confirm(self, "从备份还原驱动",
                       "将从该目录把所有 .inf 装回系统：\n%s\n\n"
                       "这会向系统安装驱动，建议先建还原点。确认继续？" % d, danger=True):
            return
        self.win.busy("正在还原驱动…")

        def work():
            return S.driver_restore_from(d, on_each=self._on_each_generic)

        Tasks.run(self, work, lambda r: (self.win.idle(), self._done_gen(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _done_gen(self, r):
        r = r or {}
        info(self, "完成" if r.get("ok") else "有失败项", r.get("msg") or "")
        self.reload()

    def create_rp(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "创建还原点", "将在驱动操作前创建一个系统还原点。确认创建？",
                       danger=False):
            return
        self.win.busy("正在创建还原点…")
        Tasks.run(self, lambda: S.create_restore_point("win系统工具箱 驱动卸载前还原点"),
                  lambda r: (self.win.idle(),
                             (info if (r or {}).get("ok") else warn)(
                                 self, (r or {}).get("msg") or ""))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- 厂商深度卸载动作 ----------
    def nv_backup_all(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        label = S._nv_label(self._nv_vendor)
        self.win.busy("正在备份 %s 驱动包…" % label)
        Tasks.run(self, lambda: S.nv_driver_backup(vendor=self._nv_vendor,
                                                   on_each=self._on_each_nv),
                  lambda r: (self.win.idle(), self._done_nv_backup(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _done_nv_backup(self, r):
        r = r or {}
        info(self, "备份完成" if r.get("ok") else "备份有失败项", r.get("msg") or "")

    def _stop_companion(self):
        self._stop_comp.set()
        info(self, "已请求中止", "正在进行的配套软件卸载会在下一个等待周期停止。")

    def nv_start(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        # 一键式：默认全选全部清理组 + 必卸配套（可选 CUDA 工具默认不勾选，
        # 除非用户勾了「同时卸载 CUDA」）。
        gids = [g.get("id") for g in self._nv_groups]
        want_cuda = self.cb_cuda.isChecked()
        cp_keys = [c.get("key") for c in (self._nv.get("detect") or {}).get("companion") or []
                   if want_cuda or not c.get("optional")]
        if not gids:
            return info(self, "没有可清理的项。")
        label = S._nv_label(self._nv_vendor)
        names = "\n".join("· %s（%d 项）" % (g.get("name"), g.get("count") or 0)
                          for g in self._nv_groups)
        # 一次性危险确认（最低安全底线）：说明范围 + 自动还原点/备份 + 断网提示。
        if not confirm(self, "%s 一键卸载" % label,
                       "将一键清理 %s 的全部 %d 组残留：\n%s\n\n"
                       "开始前会自动强制创建还原点 + 备份全部驱动包（不可跳过）。\n"
                       "卸载显卡驱动可能导致黑屏，请先断开网络并保存工作。确认执行？"
                       % (label, len(gids), names), danger=True):
            return
        self._stop_comp.clear()
        self.win.busy("正在预检（还原点 + 备份）…")
        self.lb_nv_log.setText("")

        def precheck():
            rp = S.create_restore_point("win系统工具箱 %s 深度卸载前还原点" % label)
            bk = S.nv_driver_backup(vendor=self._nv_vendor, on_each=self._on_each_nv)
            return {"rp": rp, "bk": bk}

        Tasks.run(self, precheck, self._precheck_done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _precheck_done(self, r):
        self.win.idle()
        r = r or {}
        rp = r.get("rp") or {}
        bk = r.get("bk") or {}
        if not rp.get("ok") or not bk.get("ok"):
            return warn(self, "预检未通过",
                        "还原点：%s\n驱动备份：%s\n\n未满足「已建还原点 + 已备份」，中止。"
                        % (rp.get("msg") or "失败", bk.get("msg") or "失败"))
        # 一键式：预检通过后直接执行，不再二次确认。
        self._run_deep()

    def _run_deep(self):
        gids = [g.get("id") for g in self._nv_groups]
        want_cuda = self.cb_cuda.isChecked()
        cp_keys = [c.get("key") for c in (self._nv.get("detect") or {}).get("companion") or []
                   if want_cuda or not c.get("optional")]
        label = S._nv_label(self._nv_vendor)
        block = self.cb_block.isChecked()
        self.win.busy("正在卸载 %s 驱动…" % label)
        self._stop_comp.clear()

        def work():
            def each(gid, ok, note, manual):
                self.log.emit("%s：%s%s%s"
                              % (gid, "成功" if ok else "失败",
                                 "，%s" % note if note else "",
                                 "；手动命令：%s" % manual if manual else ""))

            results = S.nv_deepclean_run(gids, on_each=each,
                                         vendor=self._nv_vendor,
                                         should_stop=self._stop_comp.is_set,
                                         companion_keys=cp_keys)
            if block:
                ar = S.nv_block_autoreinstall(True, vendor=self._nv_vendor)
                self.log.emit("阻止自动重装：%s" % ar.get("msg"))
            ok = all(x.get("ok") for x in results)
            return {"ok": ok, "msg": "深度卸载完成（共 %d 步）" % len(results),
                    "results": results}

        Tasks.run(self, work, lambda r: (self.win.idle(), self._done_nv(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _done_nv(self, r):
        r = r or {}
        info(self, "深度卸载完成" if r.get("ok") else "深度卸载有失败项",
             r.get("msg") or "详见逐项日志")
        self.reload()
