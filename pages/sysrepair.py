# -*- coding: utf-8 -*-
"""系统修复页面（首个功能：Windows 更新修复，基于 0x80070003 复盘 playbook）。"""

from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QTextBrowser

import server as S
import theme as T
from ui_base import Page, Tasks, confirm, info, warn
from ui_kit import btn, card, notice, make_table, fill_table, pill


class SysRepairPage(Page):
    title = "系统修复"

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        f, v = card("Windows 更新修复")
        v.addWidget(notice(
            "先分阶段定位，再看权威日志（setuperr.log / 事件日志）；只有证据指向时才改系统，改前备份。", "info"))
        hb = QHBoxLayout(); hb.setSpacing(8)
        self.btn_diag = btn("开始诊断", "Primary", on_click=self.diagnose)
        self.btn_esp = btn("修复 ESP 分区类型", on_click=self.fix_esp)
        self.btn_esp.setEnabled(False)
        self.btn_esp.setToolTip("诊断发现系统分区类型 GUID 被改写时才可用")
        self.btn_repair = btn("常规修复（重置更新组件）", on_click=self.regular_repair)
        hb.addWidget(self.btn_diag)
        hb.addWidget(self.btn_esp)
        hb.addWidget(self.btn_repair)
        hb.addStretch(1)
        self.pill = pill("未诊断", "")
        hb.addWidget(self.pill)
        v.addLayout(hb)

        self.tb = make_table(["检查项", "结果", "详情"])
        self.tb.setMinimumHeight(260)
        v.addWidget(self.tb)

        self.out = QTextBrowser()
        self.out.setMinimumHeight(120)
        self.out.setStyleSheet(
            "QTextBrowser { background: %s; color: %s; border: 1px solid %s; }"
            % (T.get_color("PANEL", self.win.dark),
               T.get_color("TEXT", self.win.dark),
               T.get_color("LINE", self.win.dark)))
        v.addWidget(self.out)

        root.addWidget(f)
        root.addStretch(1)
        self._esp = None

    # ---------- 诊断（只读） ----------
    def diagnose(self):
        self.win.busy("正在诊断 Windows 更新…")
        self.pill.setText("诊断中…")
        Tasks.run(self, S.wu_update_diag, self._got_diag,
                  on_fail=lambda m: (self.win.idle(), self.pill.setText("诊断失败"),
                                     warn(self, m))[2])

    def _got_diag(self, r):
        self.win.idle()
        r = r or {}
        if not r.get("ok"):
            self.pill.setText("诊断失败")
            self.out.setPlainText(r.get("verdict") or "诊断失败")
            return
        rows = []
        for c in (r.get("checks") or []):
            st = c.get("status") or ""
            label = {"ok": "✓ 正常", "warn": "⚠ 注意", "bad": "✗ 异常", "info": "· 信息"}.get(st, st)
            rows.append([c.get("name") or "", label, c.get("detail") or ""])
        fill_table(self.tb, rows)
        self.tb.setColumnWidth(0, 170)
        self.tb.setColumnWidth(1, 80)
        for rr in range(self.tb.rowCount()):
            it = self.tb.item(rr, 1)
            if it is None:
                continue
            txt = it.text()
            key = ("OK" if "✓" in txt else "WARN" if "⚠" in txt
                   else "ERR" if "✗" in txt else "TEXT2")
            it.setForeground(QBrush(QColor(T.get_color(key, self.win.dark))))
        nbad = int(r.get("bad") or 0)
        self.pill.setText(("发现 %d 项异常" % nbad) if nbad else "未发现异常")
        esp = r.get("esp")
        self._esp = esp
        self.btn_esp.setEnabled(bool(esp))
        if esp:
            self.btn_esp.setToolTip(
                "将把 磁盘%s 分区%s 的 GptType 从 {%s} 改回标准 ESP"
                % (esp.get("disk"), esp.get("part"), esp.get("gpt")))
        self.out.setPlainText("结论：%s\n\n建议：%s"
                              % (r.get("verdict") or "", r.get("advice") or ""))

    # ---------- 修复 ----------
    def fix_esp(self):
        if not self._esp:
            return info(self, "先点「开始诊断」，确认 ESP 类型异常后再修复。")
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        e = self._esp
        if not confirm(self, "修复 ESP 分区类型",
                       "将把 磁盘%s 分区%s 的 GPT 类型：\n  {%s}\n改回标准 ESP：\n  {%s}\n\n"
                       "写前把原值备份到 WinToolbox_Data\\backup\\wupdate\\；改完自动回读。确认？"
                       % (e.get("disk"), e.get("part"), e.get("gpt"),
                          "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"),
                       danger=True):
            return
        self.win.busy("正在修复 ESP 分区类型…")
        Tasks.run(self,
                  lambda: S.wu_esp_fix(e.get("disk"), e.get("part"), e.get("gpt") or ""),
                  self._got_esp,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _got_esp(self, r):
        self.win.idle()
        r = r or {}
        lines = [("✓ " if r.get("ok") else "✗ ") + (r.get("note") or "")]
        if r.get("rollback"):
            lines.append("")
            lines.append("回滚命令（管理员 PowerShell）：")
            lines.append(r["rollback"])
        self.out.setPlainText("\n".join(lines))
        if r.get("ok"):
            info(self, "ESP 类型已改回标准值",
                 (r.get("note") or "")
                 + "\n\n接着请到 设置→Windows 更新 点「检查更新」，"
                   "确认出现新的下载事件再下结论。")
        else:
            warn(self, "ESP 修复未成功", r.get("note") or "")
        self.diagnose()

    def regular_repair(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "重置 Windows 更新组件",
                       "将停止更新服务 → 重命名 SoftwareDistribution / catroot2 为 .old → "
                       "重置 WinHTTP 代理 → 重注册更新 DLL → 恢复服务。\n\n完成后建议重启。确认执行？",
                       danger=True):
            return
        self.win.busy("正在重置 Windows 更新组件…")
        self.out.setPlainText("开始重置 Windows 更新组件…")

        def done(r):
            self.win.idle()
            r = r or {}
            lines = []
            for s in (r.get("steps") or []):
                lines.append("%s %s：%s" % ("✓" if s.get("ok") else "✗",
                                            s.get("name") or "", s.get("note") or ""))
            lines.append("")
            lines.append(r.get("note") or "")
            self.out.setPlainText("\n".join(lines))

        Tasks.run(self, S.win_update_repair, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])
