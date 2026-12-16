# -*- coding: utf-8 -*-
"""系统修复页面：Windows 更新修复 / 服务与缓存修复 / DISM→SFC 向导 / 蓝屏诊断。"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QTextBrowser, QTabWidget,
                               QWidget, QSizePolicy, QLabel, QTableWidgetItem)

import server as S
import theme as T
from ui_base import Page, Tasks, confirm, info, warn
from ui_kit import btn, card, notice, make_table, fill_table, pill, fmt_bytes, SortItem


class SysRepairPage(Page):
    title = "系统修复"

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        self.tabs = QTabWidget()
        self.tabs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.tabs.setMinimumWidth(0)
        self.tabs.setDocumentMode(True)
        root.addWidget(self.tabs, 1)

        self._build_update_tab()
        self._build_fix_tab()
        self._build_file_tab()
        self._build_crash_tab()

    # ==================================================================
    # 页签 1：Windows 更新修复
    # ==================================================================
    def _build_update_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 10, 0, 0)
        v.setSpacing(12)

        f, vv = card("Windows 更新修复")
        vv.addWidget(notice(
            "分阶段定位 S0–S5 + 证据（setupact/setuperr、事件、分区/版本）；"
            "证据指向才改，改前备份、改后回读；版本不匹配会报不可修复。", "info"))
        hb = QHBoxLayout(); hb.setSpacing(8)
        self.btn_diag = btn("开始诊断", "Primary", on_click=self.diagnose)
        self.btn_esp = btn("修复 ESP 分区类型", on_click=self.fix_esp)
        self.btn_esp.setEnabled(False)
        self.btn_esp.setToolTip("诊断发现系统分区类型 GUID 被改写且 BCD/BOOTX64 验证通过时才可用")
        self.btn_residue = btn("清理失败残留", on_click=self.clean_residue)
        self.btn_residue.setEnabled(False)
        self.btn_residue.setToolTip("发现 $WINDOWS.~BT 等升级暂存残留时才可用")
        self.btn_repair = btn("常规修复（重置更新组件）", on_click=self.regular_repair)
        hb.addWidget(self.btn_diag)
        hb.addWidget(self.btn_esp)
        hb.addWidget(self.btn_residue)
        hb.addWidget(self.btn_repair)
        hb.addStretch(1)
        self.pill = pill("未诊断", "")
        hb.addWidget(self.pill)
        vv.addLayout(hb)

        self.tb = make_table(["检查项", "结果", "详情"])
        self.tb.setMinimumHeight(300)
        vv.addWidget(self.tb)

        self.out = QTextBrowser()
        self.out.setMinimumHeight(130)
        self.out.setStyleSheet(self._tb_qss())
        vv.addWidget(self.out)

        v.addWidget(f)
        v.addStretch(1)
        self.tabs.addTab(w, "Windows 更新修复")
        self._esp = None
        self._residue = {}
        self._running = []
        self._unfixable = False

    def _tb_qss(self):
        return ("QTextBrowser { background: %s; color: %s; border: 1px solid %s; }"
                % (T.get_color("PANEL", self.win.dark),
                   T.get_color("TEXT", self.win.dark),
                   T.get_color("LINE", self.win.dark)))

    # ---------- 诊断（只读） ----------
    def diagnose(self):
        self.win.busy("正在诊断 Windows 更新…")
        self.pill.setText("诊断中…")
        Tasks.run(self, lambda: S.wu_update_diag(save=True), self._got_diag,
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
        self.tb.setColumnWidth(0, 180)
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
        unfixable = bool(r.get("unfixable"))
        running = r.get("running") or []
        residue = r.get("residue") or {}
        self._unfixable = unfixable
        self._running = running
        self._residue = residue
        self._esp = r.get("esp")

        if unfixable:
            self.pill.setText("不可修复（版本不匹配）")
        elif running:
            self.pill.setText("更新进行中（只读）")
        elif nbad:
            self.pill.setText("发现 %d 项异常" % nbad)
        else:
            self.pill.setText("未发现异常")

        # 修复按钮门控：版本不匹配 → 全部只报告；更新运行中 → 不写
        self.btn_esp.setEnabled(bool(self._esp) and not unfixable and not running)
        if self._esp:
            self.btn_esp.setToolTip(
                "将把 磁盘%s 分区%s 的 GptType 从 {%s} 改回标准 ESP（BCD/BOOTX64 已验证）"
                % (self._esp.get("disk"), self._esp.get("part"), self._esp.get("gpt")))
        has_res = any(residue.get(k) for k in ("bt", "ws", "newos"))
        self.btn_residue.setEnabled(has_res and not unfixable and not running)
        self.btn_repair.setEnabled(not unfixable and not running)
        self.btn_repair.setToolTip(
            "版本不匹配（目标低于主机）时修复类动作无效，已停用" if unfixable
            else ("更新正在运行，等它结束再操作" if running else ""))

        lines = []
        st = r.get("stage") or {}
        if st.get("stage"):
            lines.append("阶段：%s" % st.get("label"))
            lines.append("依据：%s" % (st.get("basis") or ""))
        else:
            lines.append("阶段：未能判定（没有近期失败日志）")
        ver = r.get("version") or {}
        if ver.get("host") or ver.get("target"):
            lines.append("版本：宿主 %s ｜ 目标 %s%s"
                         % (ver.get("host") or "?", ver.get("target") or "?",
                            "（目标低于宿主 · 不可修复）"
                            if (ver.get("host_newer") or ver.get("target_lower")) else ""))
        lines.append("")
        lines.append("结论：%s" % (r.get("verdict") or ""))
        lines.append("建议：%s" % (r.get("advice") or ""))
        lines.append("")
        lines.append("（本次诊断证据已存一份到 WinToolbox_Data\\backup\\wupdate\\diag_*.json）")
        self.out.setPlainText("\n".join(lines))

    # ---------- 修复 ----------
    def fix_esp(self):
        if not self._esp:
            return info(self, "先点「开始诊断」，确认 ESP 类型异常后再修复。")
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        e = self._esp
        if not confirm(self, "修复 ESP 分区类型",
                       "将把 磁盘%s 分区%s 的 GPT 类型：\n  {%s}\n改回标准 ESP：\n  {%s}\n\n"
                       "身份已验证（BCD + BOOTX64.EFI 均存在）；写前备份原值 + GPT 前 34 扇区；"
                       "改完自动回读。确认？"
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
        if r.get("gpt_backup"):
            lines.append("GPT 头部备份：%s" % r["gpt_backup"])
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

    def clean_residue(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if self._unfixable:
            return info(self, "版本不匹配（目标低于主机），清理残留也装不上这次更新；先按报告处理版本问题。")
        if self._running:
            return info(self, "更新正在运行（%s），请等它结束再清理残留。" % " / ".join(self._running))
        if not confirm(self, "清理失败残留",
                       "将停止更新服务 → 删除：\n  C:\\$WINDOWS.~BT\n  C:\\$WINDOWS.~WS\n"
                       "  C:\\Windows\\Panther\\NewOs\n\n"
                       "（Setup 会复用旧 Panther 的 CompatScanCache，残留会让旧失败重放）确认清理？",
                       danger=True):
            return
        self.win.busy("正在清理更新失败残留…")
        self.out.setPlainText("开始清理更新失败残留…")

        def done(r):
            self.win.idle()
            r = r or {}
            self.out.setPlainText(("✓ " if r.get("ok") else "✗ ") + (r.get("note") or ""))
            if r.get("ok"):
                info(self, "残留已清理", r.get("note") or "")
            else:
                warn(self, "残留清理未完成", r.get("note") or "")
            self.diagnose()

        Tasks.run(self, S.wu_residue_clean, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def regular_repair(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if self._unfixable:
            return info(self, "版本不匹配（目标低于主机），重置更新组件也装不上这次更新；先按报告处理版本问题。")
        if self._running:
            return info(self, "更新正在运行（%s），请等它结束再操作。" % " / ".join(self._running))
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

    # ==================================================================
    # 页签 2：服务与缓存修复（R24–R28）
    # ==================================================================
    def _build_fix_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 10, 0, 0)
        v.setSpacing(10)

        self.btn_fix_print = self._fix_card(
            v, "打印队列修复", "打印卡住 / 无响应 / 任务删不掉",
            "停止 Spooler → 清空打印队列（PRINTERS）→ 启动类型修回手动 → 重启服务并回读状态。",
            "修复打印队列", self.do_print_fix)
        self.btn_fix_audio = self._fix_card(
            v, "音频服务修复", "没声音 / 设备消失 / 音频服务停止",
            "依次重启 AudioEndpointBuilder 与 Audiosrv；若被禁用则恢复默认启动类型（Manual / Automatic）。",
            "修复音频服务", self.do_audio_fix)
        self.btn_fix_time = self._fix_card(
            v, "系统时间校准", "时间漂移 / 证书或登录报错",
            "恢复并启动 w32time → w32tm /resync /force 立即同步 → 读回 w32tm 状态（需联网）。",
            "校准系统时间", self.do_time_fix)
        self.btn_fix_icon = self._fix_card(
            v, "图标 / 缩略图缓存重建", "图标变白 / 缩略图错乱 / 图标不刷新",
            "停止资源管理器 → 删除 iconcache*.db / thumbcache*.db → 重启资源管理器。"
            "会短暂关闭桌面与已打开的文件夹窗口。",
            "重建图标缓存", self.do_icon_fix, danger=True)
        self.btn_fix_font = self._fix_card(
            v, "字体缓存重建", "中文显示残缺 / 字体错乱",
            "停止 FontCache 服务 → 清空 ServiceProfiles 下字体缓存 → 重启 FontCache 服务并回读。",
            "重建字体缓存", self.do_font_fix)

        # ---- R40 关键服务误禁修复 ----
        f, vv = card("关键服务误禁修复")
        lab = QLabel("症状：优化软件把系统 / 音频 / 网络等关键服务禁用了（断网 / 没声音 / 系统异常）")
        lab.setObjectName("Muted")
        vv.addWidget(lab)
        vv.addWidget(notice(
            "按「别碰」服务知识库反查被禁用（Start=4）的关键服务；恢复默认启动类型并尝试启动，"
            "写后回读，可撤销；内核驱动不自动改。", "info"))
        t = make_table(["", "服务名", "默认启动类型", "后果"])
        t.setMinimumHeight(120)
        t.setMaximumHeight(180)
        t.itemChanged.connect(lambda *_: self._update_crit_btn())
        self.tb_crit = t
        vv.addWidget(t)
        hc = QHBoxLayout(); hc.setSpacing(8)
        self.btn_crit_scan = btn("扫描被禁用的关键服务", on_click=self.scan_crit)
        self.btn_crit_fix = btn("恢复勾选的关键服务", "Primary", on_click=self.fix_crit)
        self.btn_crit_fix.setEnabled(False)
        hc.addWidget(self.btn_crit_scan)
        hc.addWidget(self.btn_crit_fix)
        hc.addStretch(1)
        self.lb_crit = QLabel("未扫描")
        self.lb_crit.setObjectName("Muted")
        hc.addWidget(self.lb_crit)
        vv.addLayout(hc)
        v.addWidget(f)

        lab = QLabel("执行结果"); lab.setObjectName("Muted")
        v.addWidget(lab)
        self.fix_out = QTextBrowser()
        self.fix_out.setMinimumHeight(170)
        self.fix_out.setStyleSheet(self._tb_qss())
        self.fix_out.setPlainText("点上方任一修复按钮后，这里显示逐步结果（✓ / ✗）与结论。")
        v.addWidget(self.fix_out)
        v.addStretch(1)
        self.tabs.addTab(w, "服务与缓存修复")

    def _fix_card(self, parent_v, title, symptom, desc, btn_text, handler, danger=False):
        f, v = card(title)
        lab = QLabel("症状：%s" % symptom); lab.setObjectName("Muted")
        v.addWidget(lab)
        v.addWidget(notice(desc, "info"))
        h = QHBoxLayout(); h.setSpacing(8)
        b = btn(btn_text, "Danger" if danger else "Primary", on_click=handler)
        h.addWidget(b)
        h.addStretch(1)
        v.addLayout(h)
        parent_v.addWidget(f)
        return b

    def _run_fix(self, title, confirm_text, fn, danger=False):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, title, confirm_text, danger=danger):
            return
        self.win.busy("正在%s…" % title)
        self.fix_out.setPlainText("【%s】开始执行…" % title)

        def done(r):
            self.win.idle()
            r = r or {}
            lines = ["【%s】%s" % (title, "完成" if r.get("ok") else "未完全成功")]
            for s in (r.get("steps") or []):
                lines.append("%s %s：%s" % ("✓" if s.get("ok") else "✗",
                                            s.get("name") or "", s.get("note") or ""))
            if r.get("note"):
                lines.append("结论：%s" % r.get("note"))
            if r.get("undo_id"):
                lines.append("已记入撤销中心：可在「撤销中心」页面还原修复前的服务启动类型")
            elif title in ("打印队列修复", "音频服务修复", "系统时间校准"):
                lines.append("未改动服务启动类型，无需撤销记录")
            if r.get("status"):
                lines.append("")
                lines.append("时间服务状态（节选）：")
                lines.append(r.get("status"))
            self.fix_out.setPlainText("\n".join(lines))
            if r.get("ok"):
                info(self, "%s 完成" % title, r.get("note") or "")
            else:
                warn(self, "%s 未完全成功" % title, r.get("note") or "")

        Tasks.run(self, fn, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "%s失败" % title, m))[1])

    def do_print_fix(self):
        self._run_fix("打印队列修复",
                      "将：停止 Spooler → 清空打印队列（C:\\Windows\\System32\\spool\\PRINTERS）"
                      "→ 启动类型设为手动 → 启动 Spooler → 回读状态。\n\n正在打印的任务会被清掉，确认？",
                      S.print_queue_fix)

    def do_audio_fix(self):
        self._run_fix("音频服务修复",
                      "将依次重启 AudioEndpointBuilder 与 Audiosrv 两个音频服务；"
                      "若被禁用会恢复默认启动类型。播放中的声音会短暂中断。确认？",
                      S.audio_service_fix)

    def do_time_fix(self):
        self._run_fix("系统时间校准",
                      "将恢复并启动 w32time 服务，再执行 w32tm /resync /force 立即同步网络时间"
                      "（需联网），最后读回时间服务状态。确认？",
                      S.time_sync_fix)

    def do_icon_fix(self):
        self._run_fix("图标 / 缩略图缓存重建",
                      "将重启资源管理器（explorer.exe）：桌面与任务栏会闪烁，已打开的文件夹窗口会关闭；"
                      "随后删除 iconcache / thumbcache 缓存文件并重新启动资源管理器。确认？",
                      S.icon_cache_fix, danger=True)

    def do_font_fix(self):
        self._run_fix("字体缓存重建",
                      "将停止 FontCache 服务 → 清空 ServiceProfiles 下的字体缓存文件 → 重新启动服务。"
                      "过程中新打开的窗口文字可能短暂使用替代字体。确认？",
                      S.font_cache_fix)

    # ---------- R40 关键服务误禁修复 ----------
    def scan_crit(self):
        """只读扫描「别碰」级且被禁用（Start=4）的服务，可恢复项填进表格。"""
        r = S.critical_services_scan() or {}
        items = r.get("items") or []
        extra = r.get("extra") or []
        t = self.tb_crit
        t.blockSignals(True)
        t.setRowCount(len(items))
        for i, x in enumerate(items):
            cb = QTableWidgetItem()
            cb.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            cb.setCheckState(Qt.Checked)
            cb.setData(Qt.UserRole, x.get("name") or "")
            t.setItem(i, 0, cb)
            dflt = "自动（Auto）" if x.get("default") == "Automatic" else "手动（Manual）"
            for col, val in ((1, x.get("name") or ""), (2, dflt),
                             (3, x.get("consequence") or "")):
                it = SortItem(str(val))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip(str(val))
                t.setItem(i, col, it)
        t.blockSignals(False)
        t.setColumnWidth(0, 34)
        t.setColumnWidth(1, 160)
        t.setColumnWidth(2, 110)
        t.setColumnWidth(3, 360)
        self._crit_extra = extra
        if not items and not extra:
            self.lb_crit.setText("没有发现被禁用的关键服务")
        elif not items:
            self.lb_crit.setText("发现 %d 个内核驱动/未知默认项被禁用，需手动处理" % len(extra))
        else:
            self.lb_crit.setText("发现 %d 个可恢复%s" % (
                len(items), ("（另有 %d 个需手动）" % len(extra)) if extra else ""))
        self._update_crit_btn()

    def _crit_checked(self):
        out = []
        t = self.tb_crit
        for i in range(t.rowCount()):
            it = t.item(i, 0)
            if it is not None and it.checkState() == Qt.Checked:
                nm = str(it.data(Qt.UserRole) or "")
                if nm:
                    out.append(nm)
        return out

    def _update_crit_btn(self):
        n = len(self._crit_checked())
        self.btn_crit_fix.setEnabled(n > 0)
        self.btn_crit_fix.setText(("恢复勾选的关键服务（%d）" % n) if n
                                  else "恢复勾选的关键服务")

    def fix_crit(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        names = self._crit_checked()
        if not names:
            return info(self, "先点「扫描被禁用的关键服务」并勾选要恢复的服务。")
        lines = ["将把以下关键服务恢复为 Windows 默认启动类型并尝试启动：", ""]
        for i in range(self.tb_crit.rowCount()):
            it = self.tb_crit.item(i, 0)
            if it is not None and it.checkState() == Qt.Checked:
                nm = str(it.data(Qt.UserRole) or "")
                dtxt = self.tb_crit.item(i, 2).text() if self.tb_crit.item(i, 2) else ""
                lines.append("· %s → %s" % (nm, dtxt))
        lines += ["", "写前会记录原状态（撤销中心可以还原为禁用），写后回读启动类型。确认？"]
        if not confirm(self, "恢复关键服务启动类型", "\n".join(lines), danger=True):
            return
        self.win.busy("正在恢复关键服务启动类型…")
        self.fix_out.setPlainText("【关键服务误禁修复】开始执行…")

        def done(r):
            self.win.idle()
            r = r or {}
            out = ["【关键服务误禁修复】%s" % ("完成" if r.get("ok") else "未完全成功")]
            for s in (r.get("steps") or []):
                out.append("%s %s：%s" % ("✓" if s.get("ok") else "✗",
                                         s.get("name") or "", s.get("note") or ""))
            if r.get("note"):
                out.append("结论：%s" % r.get("note"))
            if r.get("undo_id"):
                out.append("已记入撤销中心：可在「撤销中心」页面还原为禁用状态")
            self.fix_out.setPlainText("\n".join(out))
            if r.get("ok"):
                info(self, "关键服务已恢复", r.get("note") or "")
            else:
                warn(self, "关键服务恢复未完全成功", r.get("note") or "")
            self.scan_crit()

        Tasks.run(self, lambda: S.critical_services_fix(names), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "关键服务恢复失败", m))[1])

    # ==================================================================
    # 页签 3：系统文件修复（R37 DISM→SFC 联合向导）
    # ==================================================================
    def _build_file_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 10, 0, 0)
        v.setSpacing(12)

        f, vv = card("DISM → SFC 联合修复向导")
        vv.addWidget(notice(
            "顺序执行：① DISM /RestoreHealth（需联网，可能几十分钟）→ ② sfc /scannow；"
            "自动中文解读结果。长任务请保持通电。", "info"))
        hb = QHBoxLayout(); hb.setSpacing(8)
        self.btn_fix_dism_sfc = btn("开始联合修复（DISM → SFC）", "Primary",
                                    on_click=self.do_dism_sfc)
        hb.addWidget(self.btn_fix_dism_sfc)
        hb.addStretch(1)
        self.pill_dism = pill("未运行", "")
        hb.addWidget(self.pill_dism)
        vv.addLayout(hb)

        self.dism_out = QTextBrowser()
        self.dism_out.setMinimumHeight(260)
        self.dism_out.setStyleSheet(self._tb_qss())
        self.dism_out.setPlainText("尚未运行。点上方按钮开始（可能几十分钟）。")
        vv.addWidget(self.dism_out)

        v.addWidget(f)
        v.addStretch(1)
        self.tabs.addTab(w, "系统文件修复")

    def do_dism_sfc(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "DISM → SFC 联合修复",
                       "将依次执行：\n 1) DISM /Online /Cleanup-Image /RestoreHealth（需联网）\n"
                       " 2) sfc /scannow\n\n耗时可能几十分钟，期间请保持通电与联网，不要关闭软件。确认开始？"):
            return
        self.win.busy("正在运行 DISM → SFC 联合修复（可能几十分钟）…")
        self.pill_dism.setText("修复中…")
        self.dism_out.setPlainText("① 正在运行 DISM 修复组件存储（需联网，可能几十分钟）…\n"
                                   "完成后会自动继续 ② SFC 扫描。请耐心等待。")

        def done(r):
            self.win.idle()
            r = r or {}
            lines = ["【DISM → SFC 联合修复】%s" % ("完成" if r.get("ok") else "未完全成功"), ""]
            for s in (r.get("steps") or []):
                lines.append("%s %s：%s" % ("✓" if s.get("ok") else "✗",
                                            s.get("name") or "", s.get("note") or ""))
                tail = (s.get("tail") or "").strip()
                if tail:
                    lines.append("── 输出尾部 ──")
                    lines.append(tail)
                    lines.append("")
            if r.get("note"):
                lines.append("结论：%s" % r.get("note"))
            self.dism_out.setPlainText("\n".join(lines))
            self.pill_dism.setText("完成" if r.get("ok") else "未完全成功")
            if r.get("ok"):
                info(self, "DISM → SFC 联合修复完成", r.get("note") or "")
            else:
                warn(self, "DISM → SFC 未完全成功", r.get("note") or "")

        Tasks.run(self, S.dism_sfc_wizard, done,
                  on_fail=lambda m: (self.win.idle(), self.pill_dism.setText("失败"),
                                     warn(self, "联合修复失败", m))[2])

    # ==================================================================
    # 页签 4：蓝屏 / 意外重启诊断（R41，只读）
    # ==================================================================
    def _build_crash_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 10, 0, 0)
        v.setSpacing(12)

        f, vv = card("蓝屏与意外重启诊断（只读）")
        vv.addWidget(notice(
            "读取 Minidump/MEMORY.DMP 与事件日志（41/1001/6008），给中文结论；只读不改系统。",
            "info"))
        hb = QHBoxLayout(); hb.setSpacing(8)
        self.btn_crash_diag = btn("开始诊断", "Primary", on_click=self.diag_crash)
        hb.addWidget(self.btn_crash_diag)
        hb.addStretch(1)
        self.pill_crash = pill("未诊断", "")
        hb.addWidget(self.pill_crash)
        vv.addLayout(hb)

        self.tb_crash = make_table(["类型", "时间", "详情"])
        self.tb_crash.setMinimumHeight(200)
        vv.addWidget(self.tb_crash)

        self.crash_out = QTextBrowser()
        self.crash_out.setMinimumHeight(130)
        self.crash_out.setStyleSheet(self._tb_qss())
        self.crash_out.setPlainText("尚未诊断。点「开始诊断」查看近 30 天的蓝屏 / 异常重启记录。")
        vv.addWidget(self.crash_out)

        v.addWidget(f)
        v.addStretch(1)
        self.tabs.addTab(w, "蓝屏诊断")

    def diag_crash(self):
        self.win.busy("正在读取蓝屏 / 重启记录…")
        self.pill_crash.setText("诊断中…")
        Tasks.run(self, S.crash_reboot_diag, self._got_crash,
                  on_fail=lambda m: (self.win.idle(), self.pill_crash.setText("诊断失败"),
                                     warn(self, "蓝屏诊断失败", m))[2])

    def _got_crash(self, r):
        self.win.idle()
        r = r or {}
        if not r.get("ok"):
            self.pill_crash.setText("诊断失败")
            self.crash_out.setPlainText(r.get("note") or "诊断失败")
            return
        rows = []
        evs = r.get("events") or []
        for e in evs:
            eid = int(e.get("id") or 0)
            kind = {1001: "蓝屏 BugCheck", 41: "异常重启 Kernel-Power",
                    6008: "意外关机 6008"}.get(eid, "事件 %s" % eid)
            rows.append([kind, e.get("t") or "", e.get("m") or ""])
        for d in (r.get("dumps") or []):
            rows.append(["内存转储 " + (d.get("name") or "dmp"), d.get("t") or "",
                         fmt_bytes(d.get("size") or 0)])
        mem = r.get("mem") or {}
        if mem.get("exists"):
            rows.append(["完整内存转储 MEMORY.DMP", mem.get("t") or "",
                         fmt_bytes(mem.get("size") or 0)])
        fill_table(self.tb_crash, rows)
        self.tb_crash.setColumnWidth(0, 170)
        self.tb_crash.setColumnWidth(1, 128)

        counts = r.get("counts") or {}
        if counts.get("bugcheck"):
            self.pill_crash.setText("发现 %d 次蓝屏" % int(counts.get("bugcheck") or 0))
        elif (counts.get("kernel_power") or 0) + (counts.get("unexpected") or 0):
            self.pill_crash.setText("异常重启 %d 次" % (
                int(counts.get("kernel_power") or 0) + int(counts.get("unexpected") or 0)))
        elif r.get("dumps"):
            self.pill_crash.setText("有历史 dump")
        else:
            self.pill_crash.setText("未发现异常")

        lines = ["结论：%s" % (r.get("verdict") or ""),
                 "建议：%s" % (r.get("advice") or ""),
                 "",
                 "统计：%s" % (r.get("note") or "")]
        if r.get("handlers"):
            lines.append("")
            lines.append("错误码解读：")
            for h in r.get("handlers"):
                lines.append("· " + h)
        if not rows:
            lines.append("")
            lines.append("（近 30 天没有蓝屏/异常重启事件，也没有找到 dump 文件）")
        self.crash_out.setPlainText("\n".join(lines))
