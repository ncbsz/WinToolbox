# -*- coding: utf-8 -*-
"""体检页面。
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

# 体检权重面板里 6 类的中文说明（仅用于展示，不参与计算）。
_HEALTH_WEIGHT_HINTS = {
    "disk": "系统盘空间占用",
    "startup": "第三方开机启动项数量",
    "junk": "可清理垃圾文件大小",
    "network": "网络连通性诊断",
    "dns": "DNS 解析速度与可用性",
    "security": "防火墙 / 更新 / Defender",
}


class HealthCheckPage(Page):
    title = "体检"
    progress = Signal(str, int, int)

    def __init__(self, win):
        super().__init__(win)
        self._result = None
        self._issues = []
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        # 分数卡
        f1, v1 = card("体检得分")
        row = QHBoxLayout()
        row.setSpacing(16)
        self.lb_score = QLabel("--")
        self.lb_score.setAlignment(Qt.AlignCenter)
        self.lb_score.setStyleSheet(
            "font-size: 46px; font-weight: 700; color: %s;"
            % T.get_color("TEXT", win.dark))
        self.lb_score.setMinimumWidth(130)
        row.addWidget(self.lb_score)
        box = QVBoxLayout()
        box.setSpacing(6)
        self.pill_grade = pill("未体检", "blue", self.win)
        box.addWidget(self.pill_grade, 0, Qt.AlignLeft)
        self.lb_summary = QLabel("点「重新体检」开始只读检查")
        self.lb_summary.setObjectName("Muted")
        self.lb_summary.setWordWrap(True)
        box.addWidget(self.lb_summary)
        row.addLayout(box, 1)
        v1.addLayout(row)
        r1 = QHBoxLayout()
        r1.addWidget(btn("重新体检", "Primary", on_click=self.reload))
        r1.addWidget(btn("一键修复并复检", on_click=self.loop_fix,
                         tip="先自动建系统快照 → 修复所有可自修项 → 再体检一次做前后对比"))
        r1.addWidget(btn("导出报告", on_click=self.export_report))
        r1.addWidget(btn("权重", on_click=self.open_weights))
        r1.addStretch(1)
        v1.addLayout(r1)
        root.addWidget(f1)

        # 问题表
        f2, v2 = card("问题清单")
        self.tb = make_table(["", "严重度", "描述", "分类", "状态", "扣分"], multi=True)
        self.tb.itemChanged.connect(self._sync_sel)
        self.tb.cellClicked.connect(self._row_clicked)
        self.tb.setColumnWidth(0, 34)
        self.tb.setColumnWidth(1, 64)
        self.tb.setColumnWidth(2, 260)
        self.tb.setColumnWidth(3, 90)
        self.tb.setColumnWidth(4, 90)
        self.tb.setColumnWidth(5, 54)
        v2.addWidget(self.tb, 1)
        h2 = QHBoxLayout()
        self.lb_sel = QLabel("未选择任何问题")
        self.lb_sel.setObjectName("Muted")
        h2.addWidget(self.lb_sel)
        h2.addStretch(1)
        h2.addWidget(select_all_button(self.tb, on_changed=self._sync_sel))
        h2.addWidget(btn("修复所选", "Danger", on_click=self.fix_selected))
        v2.addLayout(h2)
        v2.addWidget(notice(
            "体检只读；修复会写入系统，执行前二次确认。Defender 只提示、不自动开启。", "info"))
        root.addWidget(f2, 1)

        # 深度体检卡（热节流事件 / 内存压缩 / 页面合并，均只读）
        f3, v3 = card("深度体检（热节流 / 内存特性）")
        v3.addWidget(notice(
            "近 7 天热节流事件、内存压缩、页面合并状态，只读。", "info"))
        self.lb_deep = QLabel("读取中…")
        self.lb_deep.setObjectName("Muted")
        self.lb_deep.setWordWrap(True)
        v3.addWidget(self.lb_deep)
        root.addWidget(f3)

        # 修复闭环（H2）：一键修复前自动快照 → 修复 → 复检 → 可回滚 / 可导出报告
        f4, v4 = card("修复闭环")
        v4.addWidget(notice("一键修复前自动建快照并复检对比，可回滚到修复前。", "info"))
        self._loop_rec = None
        self.lb_loop = QLabel("尚未执行过修复闭环")
        self.lb_loop.setObjectName("Muted")
        self.lb_loop.setWordWrap(True)
        v4.addWidget(self.lb_loop)
        h4 = QHBoxLayout()
        self.btn_loop_rollback = btn("回滚到修复前", "Danger",
                                     on_click=self.loop_rollback)
        self.btn_loop_report = btn("导出闭环报告", on_click=self.export_loop_report)
        self.btn_loop_rollback.setEnabled(False)
        self.btn_loop_report.setEnabled(False)
        h4.addWidget(self.btn_loop_rollback)
        h4.addWidget(self.btn_loop_report)
        h4.addStretch(1)
        v4.addLayout(h4)
        root.addWidget(f4)

        self.progress.connect(self._on_progress)

    # ---------- 生命周期 ----------
    def refresh(self):
        self._loop_rec = S.health_loop_last()
        self._paint_loop()
        self.win.busy("正在体检…")
        weights = health_weights_get(self.win.settings)
        Tasks.run(self,
                  lambda: S.health_scan(
                      weights=weights,
                      on_progress=lambda c, d, t: self.progress.emit(c, d, t)),
                  self._got,
                  on_fail=lambda m: (self.win.idle(),
                                     self.load_fail(self.lb_summary, "体检", m))[1])
        Tasks.run(self, S.deep_health_check, self._got_deep,
                  on_fail=lambda m: self.lb_deep.setText("深度体检失败：%s" % m))

    def _got_deep(self, r):
        r = r or {}
        parts = []
        # 热节流事件
        thermal = r.get("thermal")
        if thermal is None:
            parts.append("热节流事件：读取失败（可能权限不足）")
        elif isinstance(thermal, list):
            parts.append("近 7 天热节流事件：%d 次%s"
                         % (len(thermal),
                            ("（最近 %s）" % thermal[0]) if thermal else ""))
        else:
            parts.append("热节流事件：%s" % thermal)
        # 内存压缩
        mc = r.get("mem_compression")
        parts.append("内存压缩：%s" % ("启用" if mc is True
                                     else "禁用" if mc is False else "未知/默认"))
        # 页面合并
        pc = r.get("page_combining")
        parts.append("页面合并：%s" % ("启用" if pc is True
                                     else "禁用" if pc is False else "未知/默认"))
        self.lb_deep.setText(" · ".join(parts))

    def _on_progress(self, cat, done, total):
        self.lb_summary.setText("正在检查 %s（%d/%d）…" % (cat, done, total))

    def _got(self, r):
        self.win.idle()
        r = r or {}
        self._result = r
        self._issues = r.get("issues") or []
        self.lb_score.setText(str(r.get("score") if r.get("score") is not None else "--"))
        grade = r.get("grade") or "未体检"
        self.pill_grade.setText(grade)
        self.pill_grade.setObjectName(
            {"优秀": "PillOk", "良好": "PillOk", "一般": "PillWarn",
             "较差": "PillErr"}.get(grade, "PillBlue"))
        n = len(self._issues)
        self.lb_summary.setText(
            ("共发现 %d 个问题，耗时 %s 秒" % (n, r.get("time"))) if n
            else "未发现明显问题（%s 秒）" % r.get("time"))
        self._fill()

    # ---------- 渲染 ----------
    def _fill(self):
        self.tb.setSortingEnabled(False)
        self.tb.setRowCount(0)
        for d in self._issues:
            i = self.tb.rowCount()
            self.tb.insertRow(i)
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            chk.setCheckState(Qt.Unchecked)
            chk.setData(Qt.UserRole, d.get("id"))
            self.tb.setItem(i, 0, chk)
            has_fix = bool((d.get("fix") or {}).get("kind"))
            vals = [d.get("severity") or "", d.get("name") or "",
                    d.get("category") or "",
                    "可修复" if has_fix else "仅提示",
                    "-%d" % int(d.get("weighted_deduct",
                                      d.get("deduct")) or 0)]
            for c, v in enumerate(vals, start=1):
                it = SortItem("" if v is None else str(v))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip(d.get("detail") or "")
                self.tb.setItem(i, c, it)
            self.tb.setRowHeight(i, 28)
        self._sync_sel()

    def _sync_sel(self, *_a):
        n = len(self._sel())
        self.lb_sel.setText("已选 %d 项" % n if n else "未选择任何问题")

    def _sel(self):
        out = []
        for r in range(self.tb.rowCount()):
            it = self.tb.item(r, 0)
            if it is not None and it.checkState() == Qt.Checked:
                iid = it.data(Qt.UserRole)
                m = next((x for x in self._issues if x.get("id") == iid), None)
                if m:
                    out.append(m)
        return out

    def _row_clicked(self, row, col):
        """点击问题行（非勾选列）→ goto 类跳页面，可修复类弹确认修复。"""
        if col == 0:
            return
        it = self.tb.item(row, 0)
        if it is None:
            return
        iid = it.data(Qt.UserRole)
        m = next((x for x in self._issues if x.get("id") == iid), None)
        if not m:
            return
        fix = m.get("fix") or {}
        kind = fix.get("kind")
        if kind == "goto":
            self.win.goto(fix.get("target") or "cleanup")
        elif kind:
            self._fix_one(m)

    def _fix_one(self, issue):
        """修复单条问题（点击行触发）。"""
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "修复问题",
                       "将修复：\n%s\n\n确认执行？" % issue.get("name"), danger=True):
            return
        self.win.busy("正在修复…")

        def work():
            r = S.health_fix(issue)
            return {"ok": bool((r or {}).get("ok")),
                    "msg": (r or {}).get("msg") or "已完成"}

        Tasks.run(self, work, lambda r: (self.win.idle(), self._done(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- 动作 ----------
    def fix_selected(self):
        sel = self._sel()
        if not sel:
            return info(self, "请先勾选要修复的问题。")
        goto_items = [i for i in sel if (i.get("fix") or {}).get("kind") == "goto"]
        fix_items = [i for i in sel
                     if (i.get("fix") or {}).get("kind")
                     and (i.get("fix") or {}).get("kind") != "goto"]
        for i in goto_items:
            self.win.goto((i.get("fix") or {}).get("target") or "cleanup")
        if not fix_items:
            if not goto_items:
                return info(self, "所选问题不支持自动修复（仅提示）。")
            return
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        names = "、".join(i.get("name") for i in fix_items[:6])
        if not confirm(self, "修复所选问题",
                       "将修复 %d 项：\n%s\n\n确认执行？" % (len(fix_items), names),
                       danger=True):
            return
        self.win.busy("正在修复…")

        def work():
            notes, ok_all = [], True
            for i in fix_items:
                r = S.health_fix(i)
                ok_all = ok_all and bool((r or {}).get("ok"))
                notes.append("%s：%s" % (i.get("name"),
                                         (r or {}).get("msg") or "已完成"))
            return {"ok": ok_all, "msg": "\n".join(notes)}

        Tasks.run(self, work, lambda r: (self.win.idle(), self._done(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def open_weights(self):
        """弹出 6 类体检权重面板；保存后写回 settings 并立即重新体检。"""
        dlg = QDialog(self)
        dlg.setObjectName("SafetyDialog")
        dlg.setWindowTitle("体检权重")
        dlg.setModal(True)
        dlg.setMinimumWidth(500)
        dlg.setWindowFlags(Qt.Dialog | Qt.WindowCloseButtonHint)

        v = QVBoxLayout(dlg)
        v.setContentsMargins(24, 20, 24, 18)
        v.setSpacing(12)

        head = QLabel("调整 6 类检查的扣分倍率（0.5 ~ 2.0）。"
                      "倍率只影响分数，不影响问题清单。")
        head.setObjectName("Muted")
        head.setWordWrap(True)
        v.addWidget(head)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(2, 1)
        for c, t in enumerate(("检查类别", "权重", "说明")):
            lb = QLabel(t)
            lb.setObjectName("Muted")
            grid.addWidget(lb, 0, c)

        cur = health_weights_get(self.win.settings)
        spins = {}
        for r, (cid, cname) in enumerate(S._HEALTH_CATS, start=1):
            lb = QLabel(cname)
            grid.addWidget(lb, r, 0)
            sp = QDoubleSpinBox()
            sp.setRange(0.5, 2.0)
            sp.setSingleStep(0.1)
            sp.setDecimals(1)
            sp.setValue(float(cur.get(cid, 1.0)))
            sp.setMinimumWidth(88)
            grid.addWidget(sp, r, 1)
            hint = QLabel(_HEALTH_WEIGHT_HINTS.get(cid, ""))
            hint.setObjectName("Muted")
            hint.setWordWrap(True)
            grid.addWidget(hint, r, 2)
            spins[cid] = sp
        v.addLayout(grid)

        def reset_defaults():
            for sp in spins.values():
                sp.setValue(1.0)

        def save_and_rescan():
            weights = {cid: sp.value() for cid, sp in spins.items()}
            health_weights_save(self.win.settings, weights)
            dlg.accept()
            self.reload()

        btns = QHBoxLayout()
        btns.addStretch(1)
        btns.addWidget(btn("恢复默认", on_click=reset_defaults))
        btns.addWidget(btn("保存并重新体检", "Primary", on_click=save_and_rescan))
        b_cancel = btn("取消")
        b_cancel.clicked.connect(dlg.reject)
        btns.addWidget(b_cancel)
        v.addLayout(btns)

        _center_dialog(dlg)
        dlg.exec()

    def export_report(self):
        if not getattr(self, "_result", None):
            return info(self, "请先体检再导出报告。")
        from services.health import health_report_text, health_report_md
        p, _f = QFileDialog.getSaveFileName(self, "导出体检报告", "体检报告.md",
                                            "Markdown (*.md);;文本 (*.txt)")
        if not p:
            return
        content = (health_report_md(self._result) if p.lower().endswith(".md")
                   else health_report_text(self._result))
        try:
            with open(p, "w", encoding="utf-8") as f:
                f.write(content)
            info(self, "已导出报告：%s" % p)
        except OSError as e:
            warn(self, "导出失败：%s" % e)

    def _done(self, r):
        r = r or {}
        info(self, "完成" if r.get("ok") else "未完成", r.get("msg") or "")
        self.reload()

    # ---------- 修复闭环（H2） ----------
    def _paint_loop(self):
        rec = getattr(self, "_loop_rec", None)
        has = bool(rec)
        self.btn_loop_rollback.setEnabled(has and bool(rec.get("snap_id")))
        self.btn_loop_report.setEnabled(has)
        if not has:
            self.lb_loop.setText("尚未执行过修复闭环")
            return
        b, a = rec.get("before") or {}, rec.get("after") or {}
        self.lb_loop.setText(
            "最近一次：%s · 得分 %s → %s · 修复 %d / 失败 %d / 需手工 %d · 快照 %s"
            % (rec.get("time") or "", b.get("score", "--"), a.get("score", "--"),
               len(rec.get("fixed") or []), len(rec.get("failed") or []),
               len(rec.get("skipped") or []), rec.get("snap_id") or "未创建"))

    def loop_fix(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "一键修复并复检",
                       "将自动修复所有可自动修复的问题，并重新体检一次做前后对比。\n"
                       "修复前会先创建系统快照，可随时回滚到修复前。\n\n确认执行？",
                       danger=True):
            return
        self.win.busy("正在修复并复检…")
        weights = health_weights_get(self.win.settings)
        Tasks.run(self, lambda: S.health_loop_fix(weights=weights), self._loop_done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _loop_done(self, rec):
        self.win.idle()
        rec = rec or {}
        self._loop_rec = rec
        self._paint_loop()
        b, a = rec.get("before") or {}, rec.get("after") or {}
        info(self, "修复闭环完成",
             "修复 %d 项，失败 %d 项，需到对应页面处理 %d 项\n得分：%s → %s（%s → %s）\n修复前快照：%s"
             % (len(rec.get("fixed") or []), len(rec.get("failed") or []),
                len(rec.get("skipped") or []), b.get("score", "--"), a.get("score", "--"),
                b.get("grade") or "--", a.get("grade") or "--",
                rec.get("snap_id") or ("未创建（%s）" % (rec.get("snap_err") or ""))))
        self.reload()

    def loop_rollback(self):
        rec = getattr(self, "_loop_rec", None)
        if not rec:
            return info(self, "还没有可回滚的修复记录。")
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "回滚修复",
                       "将回滚到 %s 修复前的系统快照：\n快照：%s\n\n确认回滚？"
                       % (rec.get("time") or "", rec.get("snap_id") or ""), danger=True):
            return
        self.win.busy("正在回滚…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "回滚完成", r.get("msg") or "")
            else:
                warn(self, r.get("msg") or "回滚未全部成功")
            self.reload()

        Tasks.run(self, lambda: S.health_loop_rollback(rec), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def export_loop_report(self):
        rec = getattr(self, "_loop_rec", None) or S.health_loop_last()
        if not rec:
            return info(self, "还没有修复闭环记录，先点「一键修复并复检」。")
        p, _f = QFileDialog.getSaveFileName(self, "导出闭环报告", "体检修复闭环报告.md",
                                            "Markdown (*.md)")
        if not p:
            return
        try:
            with open(p, "w", encoding="utf-8") as f:
                f.write(S.health_loop_report_md(rec))
            info(self, "已导出闭环报告：%s" % p)
        except OSError as e:
            warn(self, "导出失败：%s" % e)
