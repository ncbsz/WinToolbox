# -*- coding: utf-8 -*-
"""深度清理页面。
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

class DeepCleanPage(Page):
    title = "深度清理"
    progress = Signal(str, int, int)
    clean_progress = Signal(str, int, int)
    log = Signal(str)

    def __init__(self, win):
        super().__init__(win)
        self._groups = []
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        f1, v1 = card("深度清理")
        r1 = QHBoxLayout()
        r1.setSpacing(8)
        r1.addWidget(btn("重新扫描", "Primary", on_click=self.reload))
        r1.addWidget(btn("创建还原点", on_click=self.create_rp))
        r1.addStretch(1)
        self.pill = pill("未扫描", self.win)
        r1.addWidget(self.pill)
        v1.addLayout(r1)
        self.lb_hint = QLabel("点「重新扫描」开始只读扫描")
        self.lb_hint.setObjectName("Muted")
        self.lb_hint.setWordWrap(True)
        v1.addWidget(self.lb_hint)
        root.addWidget(f1)

        f2, v2 = card("清理项")
        # 说明列放在最后：_ColFit 放得下时会把余量补给**末列**，让长文本「说明」
        # 吃掉多余空间，而不是把「操作」按钮列撑成一整条空白；窄窗口下按钮列
        # 也被 min_widths 锁在 68px，不会被压缩到「定位」两字被裁。
        self.tb = make_table(["", "名称", "可释放大小", "是否可还原", "风险", "操作", "说明"],
                             multi=True,
                             min_widths={1: 120, 3: 110, 4: 56, 5: 68, 6: 140})
        self.tb.itemChanged.connect(self._sync_sel)
        self.tb.setColumnWidth(0, 34)
        self.tb.setColumnWidth(1, 190)
        self.tb.setColumnWidth(2, 96)
        self.tb.setColumnWidth(3, 118)
        self.tb.setColumnWidth(4, 56)
        self.tb.setColumnWidth(5, 68)
        self.tb.setColumnWidth(6, 250)
        attach_reveal(self.tb, self._reveal_getter)
        v2.addWidget(self.tb, 1)
        h2 = QHBoxLayout()
        self.lb_sel = QLabel("未选择清理项")
        self.lb_sel.setObjectName("Muted")
        h2.addWidget(self.lb_sel)
        h2.addStretch(1)
        h2.addWidget(select_all_button(self.tb, on_changed=self._sync_sel))
        h2.addWidget(btn("一键更新清理", on_click=self.clean_update_cache))
        h2.addWidget(btn("清理所选", "Danger", on_click=self.clean_selected))
        v2.addLayout(h2)
        self.lb_log = QLabel("")
        self.lb_log.setObjectName("Mono")
        self.lb_log.setWordWrap(True)
        v2.addWidget(self.lb_log)
        v2.addWidget(notice(
            "WinSxS 清理（DISM）不可逆，请先创建还原点；旧驱动删除前会先 "
            "<code>pnputil /export-driver</code> 备份。清理全程不阻塞界面。", "warn"))

        # 专家模式（折叠面板，默认收起）：仅 /ResetBase 不可逆清理入口
        self.btn_expert = btn("专家模式（危险）", on_click=self._toggle_expert)
        v2.addWidget(self.btn_expert)
        self.expert_panel = QFrame()
        self.expert_panel.setObjectName("Card")
        self.expert_panel.setVisible(False)
        ev = QVBoxLayout(self.expert_panel)
        ev.setContentsMargins(12, 10, 12, 10)
        ev.setSpacing(8)
        ev.addWidget(notice(
            "⚠ 专家模式：勾选下方选项后，清理 WinSxS 将追加 /ResetBase，"
            "删除所有被取代组件。此操作不可逆，无法装回旧更新、无法回滚，"
            "务必先创建系统还原点。", "err"))
        self.cb_resetbase = QCheckBox(
            "⚠ 不可逆：允许 /ResetBase（删除所有被取代组件，无法装回旧更新/回滚）")
        self.cb_resetbase.setChecked(False)
        ev.addWidget(self.cb_resetbase)
        v2.addWidget(self.expert_panel)
        root.addWidget(f2, 1)

        self.progress.connect(lambda n, d, t: self.lb_hint.setText(
            "正在扫描 %s（%d/%d）…" % (n, d, t)))
        self.clean_progress.connect(lambda n, d, t: self.lb_hint.setText(
            "正在清理 %s（%d/%d）…" % (n, d, t)))
        self.log.connect(self._append_log)

    # ---------- 生命周期 ----------
    def refresh(self):
        self.win.busy("正在扫描…")
        Tasks.run(self,
                  lambda: S.deepclean_scan(
                      on_progress=lambda n, d, t: self.progress.emit(n, d, t)),
                  self._got,
                  on_fail=lambda m: (self.win.idle(),
                                     self.load_fail(self.lb_hint, "深度清理", m))[1])

    def _got(self, r):
        self.win.idle()
        r = r or {}
        self._groups = r.get("groups") or []
        total = sum(int(g.get("size") or 0) for g in self._groups)
        irr = sum(int(g.get("reclaimable") or 0)
                  for g in self._groups if g.get("id") == "winsxs")
        self.lb_hint.setText("共 %d 组，可释放约 %s（其中不可逆项 %s）"
                             % (len(self._groups), fmt_bytes(total),
                                fmt_bytes(irr)))
        self.pill.setText("%d 组" % len(self._groups))
        self._fill()

    # ---------- 渲染 ----------
    def _fill(self):
        self.tb.setSortingEnabled(False)
        self.tb.setRowCount(0)
        for g in self._groups:
            i = self.tb.rowCount()
            self.tb.insertRow(i)
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            chk.setCheckState(Qt.Unchecked)
            chk.setData(Qt.UserRole, g.get("id"))
            self.tb.setItem(i, 0, chk)
            cells = ((1, g.get("name") or ""),
                     (2, fmt_bytes(int(g.get("size") or 0))),
                     (3, "是（删除前备份）" if g.get("reversible") else "否（不可逆）"),
                     (4, g.get("risk") or "低"),
                     (6, g.get("detail") or g.get("cmd") or ""))
            for c, v in cells:
                it = SortItem("" if v is None else str(v))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip("" if v is None else str(v))
                self.tb.setItem(i, c, it)
            # 行高必须给按钮留足：按钮 sizeHint 高约 25px，单元格上下 padding 各 4px，
            # 加 1px 边框余量 → 36px。原来 28px 时按钮被压到 ~18px，「定位」垂直残缺。
            self.tb.setRowHeight(i, 36)
            self.tb.setCellWidget(
                i, 5, btn("定位",
                          on_click=lambda checked=False, g=g: self._locate(g.get("path"))))
        self._sync_sel()

    def _sync_sel(self, *_a):
        n = len(self._sel())
        self.lb_sel.setText("已选 %d 项" % n if n else "未选择清理项")

    def _sel(self):
        out = []
        for r in range(self.tb.rowCount()):
            it = self.tb.item(r, 0)
            if it is not None and it.checkState() == Qt.Checked:
                gid = it.data(Qt.UserRole)
                g = next((x for x in self._groups if x.get("id") == gid), None)
                if g:
                    out.append(g)
        return out

    def _append_log(self, s):
        cur = self.lb_log.text()
        self.lb_log.setText((cur + "\n" if cur else "") + s)

    def _group_at_row(self, row):
        it = self.tb.item(row, 0)
        if it is None:
            return None
        gid = it.data(Qt.UserRole)
        return next((g for g in self._groups if g.get("id") == gid), None)

    def _reveal_getter(self, table, row):
        """右键「定位文件夹 / 复制路径」用的路径解析器（返回首个可定位目录）。"""
        g = self._group_at_row(row)
        if not g:
            return ""
        p = g.get("path")
        if isinstance(p, (list, tuple)):
            return (p[0] if p else "") or ""
        return p or ""

    def _locate(self, path):
        """「定位」按钮：path 为列表时弹选择，目录不存在时给明确提示。"""
        if isinstance(path, (list, tuple)):
            paths = [p for p in path if isinstance(p, str) and p.strip()]
        elif isinstance(path, str) and path.strip():
            paths = [path]
        else:
            paths = []
        if not paths:
            return info(self, "该清理组没有可定位的目录。")
        if len(paths) == 1:
            return self._reveal(paths[0])
        name, ok = QInputDialog.getItem(
            self, "定位文件夹", "该清理组对应多个目录，请选择要打开的目录：",
            paths, 0, False)
        if ok and name:
            self._reveal(name)

    def _reveal(self, p):
        p = os.path.normpath(os.path.expandvars((p or "").strip().strip('"')))
        if not p or not os.path.isdir(p):
            return info(self, "目录不存在或无权限访问：\n%s" % (p or "（空路径）"))
        if not reveal_in_explorer(p):
            warn(self, "无法定位目录：\n%s" % p)

    # ---------- 动作 ----------
    def _toggle_expert(self):
        show = not self.expert_panel.isVisible()
        self.expert_panel.setVisible(show)
        self.btn_expert.setText("收起专家模式" if show else "专家模式（危险）")
        if not show:
            self.cb_resetbase.setChecked(False)

    def create_rp(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "创建还原点",
                       "将在深度清理前创建一个系统还原点。确认创建？", danger=False):
            return
        self.win.busy("正在创建还原点…")
        Tasks.run(self, lambda: S.create_restore_point("win系统工具箱 深度清理前还原点"),
                  lambda r: (self.win.idle(),
                             (info if (r or {}).get("ok") else warn)(
                                 self, (r or {}).get("msg") or ""))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def clean_selected(self):
        sel = self._sel()
        if not sel:
            return info(self, "请先勾选要清理的项。")
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        ids = [g["id"] for g in sel]
        expert = ("winsxs" in ids and self.expert_panel.isVisible()
                  and self.cb_resetbase.isChecked())
        names = "\n".join("· %s（%s，风险：%s）" % (
            g["name"], fmt_bytes(int(g.get("size") or 0)),
            g.get("risk") or "低") for g in sel)
        if expert:
            # 第三重确认：不可逆 ResetBase 专属（前两重：展开面板 + 勾选 ⚠ 项）
            if not confirm(self, "专家模式：不可逆清理",
                           "你已启用专家模式的 /ResetBase，将对 WinSxS 执行不可逆清理：\n\n"
                           "将删除所有被取代组件，之后无法装回旧更新、无法回滚。\n\n"
                           "本次将清理 %d 项：\n%s\n\n"
                           "这是最后确认，是否继续？" % (len(sel), names), danger=True):
                return
        elif not confirm(self, "深度清理所选",
                         "将清理 %d 项：\n%s\n\n不可逆项清理后无法恢复，"
                         "请确认已创建还原点。继续？" % (len(sel), names), danger=True):
            return
        self._run_clean(ids, expert=expert)

    def clean_update_cache(self):
        """一键更新清理：只勾选 wu_cache + delivery_opt 两个低风险项并执行。"""
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not self._groups:
            return info(self, "请先点「重新扫描」再一键清理。")
        targets = [g for g in self._groups
                   if g.get("id") in ("wu_cache", "delivery_opt")]
        if not targets:
            return info(self, "没有可清理的更新缓存项。")
        # 只勾选这两个低风险项，其余取消（同步 _sync_sel）
        for r in range(self.tb.rowCount()):
            it = self.tb.item(r, 0)
            if it is None:
                continue
            gid = it.data(Qt.UserRole)
            it.setCheckState(Qt.Checked
                             if gid in ("wu_cache", "delivery_opt")
                             else Qt.Unchecked)
        self._sync_sel()
        names = "\n".join("· %s（%s，风险：%s）" % (
            g["name"], fmt_bytes(int(g.get("size") or 0)),
            g.get("risk") or "低") for g in targets)
        if not confirm(self, "一键更新清理",
                       "将只清理 %d 个低风险更新缓存项：\n%s\n\n"
                       "这些项删除后系统会在下次更新时重新下载，风险低。继续？"
                       % (len(targets), names), danger=False):
            return
        self._run_clean([g["id"] for g in targets])

    def _run_clean(self, ids, expert=False):
        """执行清理的公共收口：busy + 清日志 + 阶段性进度 + 逐项日志 + 净释放回显。"""
        self.win.busy("正在深度清理…")
        self.lb_log.setText("")

        def work():
            def each(gid, ok, freed, note, manual):
                self.log.emit("%s：%s（释放 %s）%s%s"
                              % (gid, "成功" if ok else "失败",
                                 fmt_bytes(int(freed or 0)),
                                 "，%s" % note if note else "",
                                 "；手动命令：%s" % manual if manual else ""))

            def progress(n, d, t):
                self.clean_progress.emit(n, d, t)

            r = S.deepclean_run(ids, on_each=each, expert=expert,
                                on_progress=progress)
            results = (r or {}).get("results") if isinstance(r, dict) else (r or [])
            ok = all(x.get("ok") for x in results)
            total_freed = sum(int(x.get("freed") or 0) for x in results)
            msg = "共处理 %d 组，释放约 %s" % (len(results), fmt_bytes(total_freed))
            if isinstance(r, dict) and (r.get("before") or r.get("after") or r.get("net")):
                msg += "\n\nWinSxS 可回收量：清理前 %s → 清理后 %s，净释放 %s" % (
                    fmt_bytes(int(r.get("before") or 0)),
                    fmt_bytes(int(r.get("after") or 0)),
                    fmt_bytes(int(r.get("net") or 0)))
            return {"ok": ok, "msg": msg, "results": results}

        Tasks.run(self, work, lambda r: (self.win.idle(), self._done(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _done(self, r):
        r = r or {}
        info(self, "清理完成" if r.get("ok") else "清理有失败项",
             r.get("msg") or "已按日志逐项处理")
        self.reload()
