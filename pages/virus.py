# -*- coding: utf-8 -*-
"""病毒排查页面：Windows 普通病毒只读取证。

依据《从一条驱动报错揪出文件感染型病毒》复盘的排查方法：
  · 枚举自启持久化点（服务/驱动、计划任务、Run 键、启动文件夹、WMI 订阅、
    Winlogon / AppInit_DLLs / IFEO）
  · 文件取证五要素（路径、属性、签名、版本元数据、SHA-256）
  · 多指标交叉（同哈希多副本、同批落盘、多渠道自启）
  · 系统日志线索（7045 服务安装、7000/7023/7026 启动失败）
全程只读：不删文件、不结束进程、不改系统；处置按「复制报告」里的顺序人工执行。
"""

import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFontMetrics
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QWidget, QLabel,
                               QProgressBar, QTableWidgetItem)

import server as S
import theme as T
from ui_base import (Page, Tasks, ScanCtl, warn, info, confirm, copy_text,
                     attach_reveal)
from ui_kit import btn, card, notice, make_table, fill_table, pill, fmt_bytes
from ui_widgets import restyle


class VirusPage(Page):
    title = "病毒排查"

    _LEVEL_COLOR = {"high": "ERR", "warn": "WARN", "info": "TEXT3"}

    def __init__(self, win):
        super().__init__(win)
        self._res = None
        self._rows = []
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.btn_scan = btn("开始排查", "Primary")
        bar.addWidget(self.btn_scan)
        self.ctl_scan = ScanCtl(self.btn_scan, lambda *_: self.scan())
        self.btn_copy = btn("复制报告", on_click=self.copy_report)
        self.btn_copy.setEnabled(False)
        bar.addWidget(self.btn_copy)
        self.btn_contain = btn("止血所选（拆自启）", on_click=self.contain_selected,
                               tip="只拆自启入口（Run 值 / 计划任务 / 启动文件夹 / 服务），"
                                   "先备份可还原；不删文件、不结束进程")
        self.btn_contain.setEnabled(False)
        bar.addWidget(self.btn_contain)
        self.btn_restore = btn("恢复止血", on_click=self.restore_contain,
                               tip="按止血快照把拆掉的自启入口还原")
        self.btn_restore.setEnabled(False)
        bar.addWidget(self.btn_restore)
        bar.addStretch(1)
        self.pill = pill("未排查", "")
        bar.addWidget(self.pill)
        root.addLayout(bar)

        root.addWidget(notice(
            "只读取证：枚举自启入口并对文件做签名/属性/元数据/SHA-256 交叉比对；"
            "「止血所选」只拆自启入口（先备份可还原），不删文件、不结束进程。", "info"))

        self.prog_row = QWidget()
        pr = QHBoxLayout(self.prog_row)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.setSpacing(10)
        self.prog_lb = QLabel("")
        self.prog_lb.setObjectName("Muted")
        self.prog = QProgressBar()
        self.prog.setRange(0, 3)
        self.prog.setValue(0)
        self.prog.setTextVisible(True)
        self.prog.setFormat("%p%")
        self.prog.setMinimumWidth(220)
        pr.addWidget(self.prog_lb, 0)
        pr.addWidget(self.prog, 1)
        self.prog_row.setVisible(False)
        root.addWidget(self.prog_row)

        self.lb_sum = QLabel("点「开始排查」按复盘的「枚举持久化 → 文件取证 → 多指标"
                             "交叉 → 事件日志」做一次只读排查。")
        self.lb_sum.setObjectName("Muted")
        self.lb_sum.setWordWrap(True)
        root.addWidget(self.lb_sum)

        # ---- 可疑项 ----
        f1, v1 = card("可疑项（按证据强度排序：高危 / 可疑 / 提示）")
        self.tb = make_table(["级别", "名称", "自启通道", "位置", "证据"],
                             fit_cols=False, multi=True)
        self.tb.set_empty_text("还没有排查结果 —— 点上方「开始排查」")
        self.tb.setMinimumHeight(220)
        attach_reveal(self.tb, self._reveal)
        v1.addWidget(self.tb, 1)
        root.addWidget(f1, 3)

        # ---- 事件日志线索 ----
        f2, v2 = card("事件日志线索（系统日志 · 最近 30 天）")
        self.tb_ev = make_table(["时间", "事件", "服务 / 名称", "路径 / 说明"],
                                fit_cols=False)
        self.tb_ev.set_empty_text("还没有排查结果")
        self.tb_ev.setMinimumHeight(150)
        v2.addWidget(self.tb_ev, 1)
        root.addWidget(f2, 2)

        self.lb_guide = QLabel(
            "处置顺序（参考复盘）：断网 → 结束可疑进程 → 只备份文档 / 图片 / 代码"
            "（不要带 exe / dll / 安装包）→ 拆自启入口止血 → 离线全盘查杀或格式化重装 → "
            "复查并恢复安全基线（Defender / UAC / Secure Boot）。本页只读取证，"
            "不代替查杀，也不会替你改动系统。")
        self.lb_guide.setObjectName("Muted")
        self.lb_guide.setWordWrap(True)
        root.addWidget(self.lb_guide)

    # ---------- 生命周期 ----------
    def first_show(self):
        if self.loaded:
            return
        self.loaded = True
        self.scan()

    def refresh(self):
        self._scan_token = getattr(self, "_scan_token", 0) + 1
        self._res = None
        self.tb.setRowCount(0)
        self.tb_ev.setRowCount(0)
        self.prog_row.setVisible(False)
        self.btn_copy.setEnabled(False)
        self.btn_contain.setEnabled(False)
        self.pill.setText("未排查")
        restyle(self.pill, "Pill")
        self._refresh_restore_btn()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._res is not None:
            QTimer.singleShot(0, self._apply_widths)

    # ---------- 扫描：三段串行任务（真实进度条） ----------
    def scan(self):
        self._scan_token = getattr(self, "_scan_token", 0) + 1
        token = self._scan_token
        self._res = None
        self.btn_copy.setEnabled(False)
        self.tb.setRowCount(0)
        self.tb_ev.setRowCount(0)
        self.tb.set_empty_text("正在排查…")
        self.tb_ev.set_empty_text("正在排查…")
        self.prog_row.setVisible(True)
        self.prog.setValue(0)
        self.prog_lb.setText("步骤 1/3：枚举自启与持久化入口…")
        self.lb_sum.setText("正在枚举服务 / 驱动、计划任务、Run 键、启动文件夹、"
                            "WMI 订阅与关键注册表项…")
        self.pill.setText("排查中…")
        restyle(self.pill, "Pill")
        self.win.busy("正在做病毒排查（只读）…")
        Tasks.run(self, S.virus_collect,
                  lambda col, tk=token: self._got_collect(tk, col),
                  on_fail=lambda m, tk=token: self._fail(tk, m))

    def _got_collect(self, token, col):
        if token != self._scan_token:
            return
        self._col = col or {}
        n = len(self._col.get("items") or [])
        self.prog.setValue(1)
        self.prog_lb.setText("步骤 2/3：文件取证与多指标交叉…")
        self.lb_sum.setText("已枚举 %d 个持久化入口，正在核验签名 / 属性 / 元数据 / "
                            "SHA-256 并做同哈希、同批落盘、多渠道交叉…" % n)
        Tasks.run(self, lambda c=self._col: S.virus_analyze(c),
                  lambda an, tk=token: self._got_analyze(tk, an),
                  on_fail=lambda m, tk=token: self._fail(tk, m))

    def _got_analyze(self, token, an):
        if token != self._scan_token:
            return
        self._an = an or {}
        self.prog.setValue(2)
        self.prog_lb.setText("步骤 3/3：读取系统事件日志线索…")
        Tasks.run(self, S.virus_events,
                  lambda ev, tk=token: self._got_events(tk, ev),
                  on_fail=lambda m, tk=token: self._got_events(
                      tk, {"installed": [], "failures": [], "error": m}))

    def _got_events(self, token, ev):
        if token != self._scan_token:
            return
        self._ev = ev or {}
        self.prog.setValue(3)
        self.ctl_scan.finish()
        self._res = {"col": self._col, "an": self._an, "ev": self._ev}
        self._render()
        self.prog_row.setVisible(False)
        self.win.idle()

    def _fail(self, token, msg):
        if token != self._scan_token:
            return
        self.ctl_scan.finish()
        self.prog_row.setVisible(False)
        self.win.idle()
        self.pill.setText("排查失败")
        restyle(self.pill, "PillErr")
        self.tb.set_empty_text("排查失败 —— 可点「开始排查」重试")
        warn(self, "病毒排查失败", msg)

    # ---------- 渲染 ----------
    def _reveal(self, table, row):
        it = table.item(row, 0)
        p = it.data(Qt.UserRole) if it is not None else ""
        p = str(p or "")
        if p and os.path.exists(p):
            return p
        return ""

    def _render(self):
        res = self._res or {}
        col, an, ev = res.get("col") or {}, res.get("an") or {}, res.get("ev") or {}
        findings = an.get("findings") or []
        stats = an.get("stats") or {}
        cnt = col.get("counts") or {}
        self._rows = findings
        rows, tips, keys = [], [], []
        for f in findings:
            ev_list = f.get("evidence") or []
            ev_txt = "；".join(ev_list)
            if not f.get("signed"):
                ev_txt = "〔%s〕%s" % (f.get("sign") or "未签名", ev_txt)
            rows.append([f.get("level") or "", f.get("name") or "",
                         f.get("channel_text") or "", f.get("path") or "",
                         ev_txt])
            tip_lines = ["%s（%d 分）  %s" % (f.get("level"), f.get("score", 0),
                                            f.get("name") or ""),
                         "位置：%s" % (f.get("path") or ""),
                         "签名：%s%s" % (f.get("sign") or "",
                                       ("（" + f.get("signer") + "）")
                                       if f.get("signer") else ""),
                         "证据：" + "；".join(ev_list)]
            if f.get("meta_text"):
                tip_lines.append("元数据：%s" % f.get("meta_text"))
            if f.get("sha256"):
                tip_lines.append("SHA-256：%s" % f.get("sha256"))
            if f.get("ctime"):
                tip_lines.append("创建：%s" % f.get("ctime"))
            for r in f.get("refs") or []:
                tip_lines.append("· [%s] %s %s" % (r.get("channel"), r.get("name"),
                                                   r.get("detail") or ""))
            tips.append(["\n".join(tip_lines)] * 5)
            keys.append(f.get("path") if f.get("exists") else "")
        fill_table(self.tb, rows, tooltips=tips, keys=keys)
        dark = self.win.dark
        for i, f in enumerate(findings):
            it = self.tb.item(i, 0)
            if it is not None:
                tok = self._LEVEL_COLOR.get(f.get("level_key"), "TEXT3")
                it.setForeground(QBrush(QColor(T.get_color(tok, dark))))
        self.tb.set_empty_text(
            "未发现需要人工复核的可疑自启项（已检查 %d 个持久化入口）"
            % (stats.get("items_total", 0)) if not findings else "")

        # ---- 事件日志表 ----
        ev_rows, ev_tips = [], []
        for x in ev.get("installed") or []:
            z = "  [非系统目录]" if x.get("zone") == "other" else ""
            ev_rows.append([x.get("time") or "", "7045 安装服务",
                            x.get("service") or "",
                            (x.get("image") or "") + z])
            ev_tips.append(["安装时间：%s\n服务名：%s\n路径：%s\n类型：%s\n账户：%s"
                            % (x.get("time"), x.get("service"), x.get("image"),
                               x.get("type"), x.get("account"))] * 4)
        for x in ev.get("failures") or []:
            ev_rows.append([x.get("last") or "",
                            "%s ×%d" % (x.get("id"), x.get("count", 1)),
                            x.get("service") or "",
                            "%s（首次 %s）" % (x.get("code_text"), x.get("first"))])
            ev_tips.append(["事件 %s 共 %d 次\n服务：%s\n错误码：%s\n首次：%s\n最近：%s"
                            % (x.get("id"), x.get("count", 0), x.get("service"),
                               x.get("code_text"), x.get("first"),
                               x.get("last"))] * 4)
        fill_table(self.tb_ev, ev_rows, tooltips=ev_tips)
        err = ev.get("error") or ""
        if not ev_rows:
            self.tb_ev.set_empty_text(
                ("读取事件日志失败：%s" % err) if err
                else "近 30 天没有服务安装（7045）或启动失败（7000/7023/7026）记录")
        else:
            self.tb_ev.set_empty_text("")
        for i, x in enumerate(ev.get("installed") or []):
            if x.get("zone") == "other":
                it = self.tb_ev.item(i, 3)
                if it is not None:
                    it.setForeground(QBrush(QColor(T.get_color("WARN", dark))))

        # ---- 汇总 ----
        text = ("已检查 %d 个持久化入口（服务 %d / 驱动 %d / 计划任务 %d / Run 键 %d / "
                "启动文件夹 %d / WMI %d / 关键注册表 %d），取证文件 %d 个；"
                "发现可疑 %d 项：高危 %d · 可疑 %d · 提示 %d。"
                % (stats.get("items_total", 0), cnt.get("service", 0),
                   cnt.get("driver", 0), cnt.get("task", 0), cnt.get("run", 0),
                   cnt.get("startup", 0), cnt.get("wmi", 0), cnt.get("reg", 0),
                   stats.get("checked_files", 0), stats.get("findings", 0),
                   stats.get("high", 0), stats.get("warn", 0), stats.get("info", 0)))
        errs = list(col.get("errors") or []) + (["事件日志：" + err] if err else [])
        if errs:
            text += "  注：" + "；".join(errs[:3])
        self.lb_sum.setText(text)
        high, wn = stats.get("high", 0), stats.get("warn", 0)
        total = stats.get("findings", 0)
        if high > 0:
            self.pill.setText("高危 %d 项" % high)
            restyle(self.pill, "PillErr")
        elif wn > 0:
            self.pill.setText("可疑 %d 项" % wn)
            restyle(self.pill, "PillWarn")
        elif total > 0:
            self.pill.setText("提示 %d 项" % total)
            restyle(self.pill, "Pill")
        else:
            self.pill.setText("未发现可疑项")
            restyle(self.pill, "PillOk")
        self.btn_copy.setEnabled(True)
        self.btn_contain.setEnabled(bool(findings))
        self._refresh_restore_btn()
        self._apply_widths()
        # 刚填表时布局可能尚未稳定（viewport 宽度偏小 → 列算窄、行高被撑满）；
        # 补一拍按最终宽度重算列宽与行高
        QTimer.singleShot(150, self._apply_widths)

    # ---------- 列宽 + 动态行高（内容多行可读全） ----------
    def _usable(self, tb):
        try:
            vb = tb.verticalScrollBar()
            vpw = tb.viewport().width()
        except RuntimeError:
            return 600
        return max(420, (vpw or 760) - (max(10, vb.sizeHint().width())
                                        if vb.isVisible() else 0))

    def _apply_widths(self):
        try:
            u = self._usable(self.tb)
            self.tb.horizontalHeader().setStretchLastSection(False)
            ws = [max(54, int(u * 0.08)),      # 级别
                  max(96, int(u * 0.16)),      # 名称
                  max(90, int(u * 0.16)),      # 自启通道
                  max(130, int(u * 0.28))]     # 位置
            for c, w in enumerate(ws):
                self.tb.setColumnWidth(c, w)
            self.tb.setColumnWidth(4, max(110, u - sum(ws)))
            u2 = self._usable(self.tb_ev)
            self.tb_ev.horizontalHeader().setStretchLastSection(False)
            ew = [max(112, int(u2 * 0.16)), max(110, int(u2 * 0.155)),
                  max(140, int(u2 * 0.20))]
            for c, w in enumerate(ew):
                self.tb_ev.setColumnWidth(c, w)
            self.tb_ev.setColumnWidth(3, max(160, u2 - sum(ew)))
        except RuntimeError:
            return
        QTimer.singleShot(0, self._fit_rows)

    def _fit_rows(self):
        try:
            fm = QFontMetrics(self.tb.font())
            for tb in (self.tb, self.tb_ev):
                for row in range(tb.rowCount()):
                    need = 27
                    for c in range(tb.columnCount()):
                        it = tb.item(row, c)
                        if it is None:
                            continue
                        w = max(30, tb.columnWidth(c) - 24)
                        br = fm.boundingRect(0, 0, w, 10000,
                                             int(Qt.TextWordWrap), it.text())
                        need = max(need, br.height() + 14)
                    tb.setRowHeight(row, min(need, 200))
        except RuntimeError:
            pass

    # ---------- 报告 ----------
    def copy_report(self):
        if not self._res:
            return info(self, "还没有排查结果", "请先点「开始排查」。")
        try:
            txt = S.virus_report(self._res.get("col"), self._res.get("an"),
                                 self._res.get("ev"))
            copy_text(txt)
        except Exception as e:
            return warn(self, "复制失败", "生成报告出错：%r" % e)
        self.btn_copy.setText("已复制")
        QTimer.singleShot(1200, lambda: self.btn_copy.setText("复制报告"))

    # ---------- 一键止血（只拆自启入口，可逆） ----------
    def _selected_findings(self):
        rows = sorted({it.row() for it in self.tb.selectedItems()})
        if not rows:
            r = self.tb.currentRow()
            if r >= 0:
                rows = [r]
        out = []
        for r in rows:
            if 0 <= r < len(self._rows):
                out.append(self._rows[r])
        return out

    def _refresh_restore_btn(self):
        try:
            st = S.virus_contain_list()
            n = int(st.get("active") or 0)
        except Exception:
            n = 0
        self.btn_restore.setText("恢复止血（%d）" % n if n else "恢复止血")
        self.btn_restore.setEnabled(n > 0)

    def contain_selected(self):
        if not self._res:
            return info(self, "还没有排查结果", "请先点「开始排查」。")
        fs = self._selected_findings()
        if not fs:
            return info(self, "请先选中可疑项",
                        "在列表里点选要止血的项（可按住 Ctrl / Shift 多选），"
                        "再点「止血所选（拆自启）」。")
        try:
            plan = S.virus_contain_plan(fs)
        except Exception as e:
            return warn(self, "生成止血计划失败", "%r" % e)
        lines, n_ops, n_unsup = [], 0, 0
        for pk in plan or []:
            for op in pk.get("ops") or []:
                if op.get("supported"):
                    n_ops += 1
                    lines.append("· %s —— %s%s"
                                 % (op.get("target") or "",
                                    op.get("action") or "",
                                    "（需管理员）" if op.get("need_admin") else ""))
                else:
                    n_unsup += 1
                    lines.append("· %s —— 不支持自动处置：%s"
                                 % (op.get("target") or "", op.get("reason") or ""))
        if not n_ops:
            return info(self, "没有可自动处置的自启入口",
                        "\n".join(lines[:20]) or "所选项目没有可拆的自启入口。")
        text = ("将只拆掉以下自启入口（不删文件、不结束进程；原始状态会写入快照，"
                "可点「恢复止血」还原）：\n\n" + "\n".join(lines[:24]))
        if len(lines) > 24:
            text += "\n… 另有 %d 项" % (len(lines) - 24)
        if n_unsup:
            text += ("\n\n注意：上面标「不支持自动处置」的 %d 项不会改动，"
                     "请按「复制报告」里的顺序手工处理。" % n_unsup)
        text += ("\n\n注意：止血只拆自启入口、不等于查杀；若未以管理员身份运行，"
                 "需要管理员权限的项会失败并如实报告。")
        if not confirm(self, "拆自启止血", text, danger=True):
            return
        self.btn_contain.setEnabled(False)
        self.win.busy("正在拆自启入口…")
        Tasks.run(self, lambda: S.virus_contain_apply(fs),
                  self._contain_done,
                  on_fail=lambda m: self._contain_fail("止血", m))

    def _contain_done(self, res):
        self.win.idle()
        res = res or {}
        lines = []
        for r in res.get("results") or []:
            lines.append("【%s】" % (r.get("finding") or ""))
            for x in r.get("done") or []:
                lines.append("  ✓ " + x)
            for x in r.get("failed") or []:
                lines.append("  ✗ " + x)
            for x in r.get("skipped") or []:
                lines.append("  – " + x)
        msg = res.get("msg") or "已处理"
        body = msg + ("\n\n" + "\n".join(lines[:30]) if lines else "")
        if res.get("ok"):
            info(self, "止血完成", body)
        else:
            warn(self, "止血未全部成功", body)
        self._refresh_restore_btn()
        self.scan()

    def restore_contain(self):
        try:
            st = S.virus_contain_list()
        except Exception as e:
            return warn(self, "读取止血记录失败", "%r" % e)
        entries = [e for e in (st.get("entries") or []) if not e.get("restored")
                   and int(e.get("n_unrestored") or 0) > 0]
        if not entries:
            return info(self, "没有可恢复的止血记录",
                        "「止血所选」拆掉的自启入口才会记录在原位置。")
        lines = ["· %s  %s（%s，%d 项改动）"
                 % (e.get("at") or "", e.get("finding") or "",
                    e.get("path") or "", int(e.get("n_unrestored") or 0))
                 for e in entries[:16]]
        text = ("将按快照把以下止血记录还原成原样：\n\n" + "\n".join(lines) +
                "\n\n还原会把 Run 值写回、计划任务重新启用、隔离区文件移回启动文件夹、"
                "服务启动类型改回原值。")
        if not confirm(self, "恢复止血", text, danger=False):
            return
        self.btn_restore.setEnabled(False)
        self.win.busy("正在还原止血记录…")
        Tasks.run(self, S.virus_contain_restore, self._restore_done,
                  on_fail=lambda m: self._contain_fail("恢复止血", m))

    def _restore_done(self, res):
        self.win.idle()
        res = res or {}
        lines = []
        for r in res.get("results") or []:
            for x in r.get("done") or []:
                lines.append("  ✓ " + x)
            for x in r.get("failed") or []:
                lines.append("  ✗ " + x)
        body = (res.get("msg") or "已处理") + ("\n\n" + "\n".join(lines[:30])
                                              if lines else "")
        if res.get("ok"):
            info(self, "已恢复止血", body)
        else:
            warn(self, "恢复止血未全部成功", body)
        self._refresh_restore_btn()
        self.scan()

    def _contain_fail(self, act, m):
        self.win.idle()
        self._refresh_restore_btn()
        if self._res is not None:
            self.btn_contain.setEnabled(bool(self._rows))
        warn(self, "%s失败" % act, str(m))
