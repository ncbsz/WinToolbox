# -*- coding: utf-8 -*-
"""系统修复页面：Windows 更新修复 / 服务与缓存修复 / DISM→SFC 向导 / 蓝屏诊断 /
运行环境检测（DirectX / VC++ / .NET / WebView2 等，只读）。"""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFontMetrics
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QTextBrowser, QTabWidget,
                               QWidget, QSizePolicy, QLabel, QTableWidgetItem)

import server as S
import theme as T
from ui_base import Page, Tasks, confirm, info, warn, copy_text
from ui_kit import (btn, card, notice, make_table, fill_table, pill, fmt_bytes,
                    SortItem)
from ui_widgets import restyle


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
        self._build_ext_tab()
        self._build_file_tab()
        self._build_crash_tab()
        self._build_adv_tab()
        # 运行环境检测（页签 7）：首次切到该页签自动跑一次只读检测
        self._env_done = False
        self._env_res = None
        self._build_runtime_tab()
        self.tabs.currentChanged.connect(self._on_tab_changed)

    # ==================================================================
    # 页签 7：运行环境检测（只读：DirectX / VC++ 运行库 / .NET / WebView2 等）
    # ==================================================================
    _ENV_STATE_STYLE = {
        "ok": ("正常", "OK"),
        "partial": ("不完整", "WARN"),
        "missing": ("缺失", "ERR"),
        "info": ("提示", "TEXT3"),
        "na": ("不支持", "TEXT3"),
    }

    def _build_runtime_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(12)

        f, vv = card("运行环境检测（DirectX / VC++ / .NET / 常用运行库）")
        vv.addWidget(notice(
            "只读检测：注册表 + 系统目录 DLL（不装驱动、不改系统），"
            "核对 DirectX / VC++ / .NET 及常用运行库是否装全。", "info"))
        hb = QHBoxLayout()
        hb.setSpacing(8)
        self.btn_env = btn("开始检测", "Primary", on_click=self.do_env_check)
        hb.addWidget(self.btn_env)
        hb.addWidget(btn("复制报告", on_click=self.copy_env_report))
        self.btn_env_dl = btn("下载所选组件",
                              on_click=lambda *_a: self.open_env_download())
        self.btn_env_dl.setEnabled(False)
        self.btn_env_dl.setToolTip("选中缺失的组件行后打开官方下载页（双击行也行）")
        hb.addWidget(self.btn_env_dl)
        self.btn_env_copy_link = btn("复制链接",
                                     on_click=lambda *_a: self.copy_env_link())
        self.btn_env_copy_link.setEnabled(False)
        self.btn_env_copy_link.setToolTip("只把所选组件的官方下载链接复制到剪贴板，不开浏览器")
        hb.addWidget(self.btn_env_copy_link)
        hb.addStretch(1)
        self.pill_env = pill("未检测", "")
        hb.addWidget(self.pill_env)
        vv.addLayout(hb)

        self.lb_env = QLabel("点「开始检测」查看本机运行环境是否齐全。")
        self.lb_env.setWordWrap(True)
        self.lb_env.setObjectName("Muted")
        vv.addWidget(self.lb_env)

        # 本表自己按可用宽度分配列宽 + 按列宽算多行行高（同「功能自检」页做法），
        # 关掉通用 _ColFit 免两套压缩逻辑打架
        self.tb_env = make_table(["分类", "组件", "状态", "版本 / 详情", "建议"],
                                 fit_cols=False)
        self.tb_env.setMinimumHeight(300)
        self.tb_env.itemSelectionChanged.connect(self._env_sync_dl_btn)
        self.tb_env.cellDoubleClicked.connect(
            lambda r, _c: self.open_env_download(r))
        vv.addWidget(self.tb_env, 1)
        vv.addWidget(notice(
            "缺失/不完整按「建议」列补装；「提示」= 可选组件未装，不计入缺失。", "info"))

        v.addWidget(f, 1)
        self._env_tab = w
        self.tabs.addTab(w, "运行环境")

    def _on_tab_changed(self, idx):
        """切到「运行环境」页签：首次自动检测；否则按当前宽度重排列宽/行高。"""
        try:
            if idx == self.tabs.indexOf(self._env_tab):
                if not self._env_done:
                    self.do_env_check()
                else:
                    QTimer.singleShot(0, self._env_apply_widths)
        except Exception:
            pass

    def _env_apply_widths(self):
        """按表格可用宽度分配 5 列列宽（不出横向滚动条），再按列宽算多行行高。"""
        try:
            vb = self.tb_env.verticalScrollBar()
            vpw = self.tb_env.viewport().width()
        except RuntimeError:
            return
        if vb.isVisible():
            usable = max(420, vpw or 760)
        else:
            usable = max(420, (vpw or 760) - max(10, vb.sizeHint().width()))
        self.tb_env.horizontalHeader().setStretchLastSection(False)
        widths = [max(104, int(usable * 0.105)),     # 分类（放得下「VC++ 运行库」不换行）
                  max(150, int(usable * 0.20)),      # 组件
                  max(52, int(usable * 0.072)),      # 状态
                  max(170, int(usable * 0.335))]     # 版本 / 详情
        for c, w in enumerate(widths):
            self.tb_env.setColumnWidth(c, w)
        # 末列（建议）= 剩余宽度（至少 150px），列宽和 == viewport
        self.tb_env.setColumnWidth(4, max(150, usable - sum(widths)))
        # 等 Qt 用新列宽布局完再算行高（同步算读到旧列宽 → 长文本被裁成「…」）
        QTimer.singleShot(0, self._env_fit_rows)

    def _env_fit_rows(self):
        """按当前列宽用 QFontMetrics 精确算行高（详情/建议会自动换行显示全）。"""
        try:
            n = self.tb_env.rowCount()
        except RuntimeError:
            return
        if n <= 0:
            return
        fm = QFontMetrics(self.tb_env.font())
        for row in range(n):
            need = 27
            for c in range(self.tb_env.columnCount()):
                it = self.tb_env.item(row, c)
                if it is None:
                    continue
                w = max(30, self.tb_env.columnWidth(c) - 24)   # 扣单元格内边距
                br = fm.boundingRect(0, 0, w, 10000, int(Qt.TextWordWrap),
                                     it.text())
                need = max(need, br.height() + 20)
            self.tb_env.setRowHeight(row, min(need, 200))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        # 窗口变宽/变窄时重排列宽与行高（只在本页签已出结果时）
        try:
            _et = getattr(self, "_env_tab", None)
            if (self._env_res is not None and _et is not None
                    and self.tabs.currentIndex() == self.tabs.indexOf(_et)):
                QTimer.singleShot(0, self._env_apply_widths)
        except Exception:
            pass

    def do_env_check(self):
        self.win.busy("正在检测运行环境（DirectX / VC++ / .NET）…")
        self.pill_env.setText("检测中…")
        Tasks.run(self, S.runtime_env_check, self._got_env,
                  on_fail=lambda m: (self.win.idle(),
                                     self.pill_env.setText("检测失败"),
                                     self.load_fail(self.lb_env, "运行环境检测结果", m))[1])

    def _got_env(self, r):
        self.win.idle()
        r = r or {}
        self._env_res = r
        self._env_done = True
        rows = r.get("rows") or []
        table_rows = []
        for x in rows:
            st = x.get("state") or "info"
            label = self._ENV_STATE_STYLE.get(st, ("提示", "TEXT3"))[0]
            table_rows.append([x.get("group") or "", x.get("name") or "",
                               label, x.get("detail") or "", x.get("fix") or ""])
        fill_table(self.tb_env, table_rows)
        dark = self.win.dark
        col_of = {"ok": "OK", "partial": "WARN", "missing": "ERR"}
        for i, x in enumerate(rows):
            it = self.tb_env.item(i, 2)
            if it is None:
                continue
            token = col_of.get(x.get("state"))
            if token:
                it.setForeground(QBrush(QColor(T.get_color(token, dark))))
        missing = r.get("missing") or []
        self.lb_env.setText(r.get("summary") or "")
        if r.get("ok"):
            self.pill_env.setText("全部齐全")
            restyle(self.pill_env, "PillOk")
        else:
            self.pill_env.setText("缺 %d 项" % len(missing))
            restyle(self.pill_env, "PillWarn")
        self._env_sync_dl_btn()
        self._env_apply_widths()

    def _env_links_of_row(self, row):
        """第 row 行的官方下载入口 `[[标签, url], ...]`（无则 []）。"""
        try:
            res = self._env_res or {}
            rows = res.get("rows") or []
            if row is None or row < 0 or row >= len(rows):
                return []
            links = rows[row].get("links") or []
            return [l for l in links
                    if isinstance(l, (list, tuple)) and len(l) >= 2 and l[1]]
        except Exception:
            return []

    def _env_sync_dl_btn(self, *a):
        """选中行有下载入口 → 启用「下载所选组件」「复制链接」，否则禁用。"""
        try:
            sm = self.tb_env.selectionModel()
            row = self.tb_env.currentRow() if (sm is not None
                                               and sm.hasSelection()) else -1
            links = self._env_links_of_row(row)
            self.btn_env_dl.setEnabled(bool(links))
            self.btn_env_copy_link.setEnabled(bool(links))
            if links:
                self.btn_env_dl.setToolTip(
                    "用默认浏览器打开官方下载页：\n"
                    + "\n".join("%s\n%s" % (l[0], l[1]) for l in links))
                self.btn_env_copy_link.setToolTip(
                    "复制 %d 条官方下载链接到剪贴板（不开浏览器）：\n%s"
                    % (len(links), "\n".join(str(u) for _l, u in links)))
            else:
                self.btn_env_dl.setToolTip(
                    "选中「缺失 / 不完整 / 提示」的组件行后可打开官方下载页（双击行也行）")
                self.btn_env_copy_link.setToolTip(
                    "选中「缺失 / 不完整 / 提示」的组件行后可复制官方下载链接")
        except Exception:
            pass

    def copy_env_link(self, row=None):
        """把所选行的官方下载链接复制到剪贴板（只复制，不开浏览器）。"""
        if row is None:
            try:
                row = self.tb_env.currentRow()
            except RuntimeError:
                row = -1
        links = self._env_links_of_row(row)
        if not links:
            info(self, "没有可复制链接",
                 "这一项已安装，或没有对应的官方下载页（按「建议」列处理）。")
            return
        txt = "\n".join(str(u) for _l, u in links)
        try:
            copy_text(txt)
        except Exception:
            warn(self, "复制失败", "请手动复制链接：\n" + txt)
            return
        # 无弹窗反馈：按钮文字短暂变「已复制 N 条」，1.2s 后还原（不打断操作）
        try:
            self.btn_env_copy_link.setText(
                ("已复制 %d 条" % len(links)) if len(links) > 1 else "已复制")
            QTimer.singleShot(1200, self._env_reset_copy_text)
        except RuntimeError:
            pass

    def _env_reset_copy_text(self):
        try:
            self.btn_env_copy_link.setText("复制链接")
        except RuntimeError:
            pass

    def open_env_download(self, row=None):
        """用默认浏览器打开所选行的官方下载页（只开链接，不代下载/安装）。"""
        if row is None:
            try:
                row = self.tb_env.currentRow()
            except RuntimeError:
                row = -1
        links = self._env_links_of_row(row)
        if not links:
            info(self, "没有可下载项",
                 "这一项已安装，或没有对应的官方下载页（按「建议」列处理）。")
            return
        ok_n = 0
        try:
            for _lab, url in links:
                if S.open_url(url):
                    ok_n += 1
        except Exception:
            ok_n = 0
        if ok_n == 0:
            warn(self, "没能打开浏览器",
                 "请手动复制链接到浏览器打开：\n"
                 + "\n".join(str(u) for _l, u in links))

    def copy_env_report(self):
        """把检测结果拼成纯文本放剪贴板（便于发群里/对照装运行库）。"""
        r = self._env_res
        if not r:
            info(self, "还没有检测结果", "先点「开始检测」。")
            return
        lines = ["【运行环境检测】" + (r.get("summary") or "")]
        for x in (r.get("rows") or []):
            st = (x.get("state") or "info")
            lines.append("- [%s] %s：%s"
                         % (self._ENV_STATE_STYLE.get(st, ("提示", ""))[0],
                            x.get("name") or "", x.get("detail") or ""))
            if x.get("fix"):
                lines.append("    建议：" + x["fix"])
        copy_text("\n".join(lines))
        info(self, "已复制", "运行环境检测报告已复制到剪贴板。")

    # ==================================================================
    # 页签 6：高级诊断（只读：R34 WMI / R35 BCD / R36 ACL / R39 更新任务）
    # ==================================================================
    def _build_adv_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(12)

        f, vv = card("高级诊断（只读）")
        vv.addWidget(notice(
            "只读检测：WMI 仓库 / 引导 BCD / 权限 ACL / 更新编排任务。"
            "不改任何系统设置，异常只给文字处置建议。", "info"))
        hb = QHBoxLayout()
        hb.setSpacing(8)
        self.btn_adv = btn("开始只读检测", "Primary", on_click=self.do_adv_diag)
        hb.addWidget(self.btn_adv)
        hb.addStretch(1)
        self.pill_adv = pill("未检测", "")
        hb.addWidget(self.pill_adv)
        vv.addLayout(hb)

        self.tb_adv = make_table(["检查项", "结果", "详情"])
        self.tb_adv.setMinimumHeight(170)
        vv.addWidget(self.tb_adv)

        self.adv_out = QTextBrowser()
        self.adv_out.setMinimumHeight(150)
        self.adv_out.setStyleSheet(self._tb_qss())
        self.adv_out.setPlainText("尚未检测。点「开始只读检测」查看 WMI / BCD / ACL / 更新任务状态。")
        vv.addWidget(self.adv_out)

        v.addWidget(f)
        v.addStretch(1)
        self.tabs.addTab(w, "高级诊断")

    def do_adv_diag(self):
        self.win.busy("正在做只读检测（WMI / BCD / ACL / 更新任务）…")
        self.pill_adv.setText("检测中…")
        Tasks.run(self, S.adv_diag_readonly, self._got_adv,
                  on_fail=lambda m: (self.win.idle(), self.pill_adv.setText("检测失败"),
                                     warn(self, "高级诊断失败", m))[2])

    def _got_adv(self, r):
        self.win.idle()
        r = r or {}
        items = r.get("items") or []
        rows = []
        for it in items:
            rows.append([it.get("name") or "", it.get("title") or "",
                         "；".join((it.get("lines") or [])[:2])])
        fill_table(self.tb_adv, rows)
        self.tb_adv.setColumnWidth(0, 120)
        self.tb_adv.setColumnWidth(1, 260)
        bad = int(r.get("bad") or 0)
        self.pill_adv.setText(("需注意 %d 项 · 共 %d 项" % (bad, len(items))) if bad
                              else ("全部正常 · %d 项" % len(items)))
        out = [r.get("note") or ""]
        for it in items:
            out.append("")
            out.append("【%s】%s" % (it.get("name") or "", it.get("title") or ""))
            for ln in (it.get("lines") or []):
                out.append("  · " + str(ln))
        self.adv_out.setPlainText("\n".join(out).strip())

    # 搜索结果标题关键词 → 页签下标（精确到功能：搜「蓝屏」→ 蓝屏诊断，搜「打印」→ 服务与缓存修复）
    _TAB_KW = (
        (6, ("运行环境", "directx", "dx", "vc++", "c++", "vcredist", "运行库",
             ".net", "dotnet", "webview2", "xna", "openal", "physx",
             "java", "jdk", "jre", "vulkan", "msxml", "vb6", "visual basic")),
        (5, ("wmi", "bcd", "acl", "权限", "updateorchestrator", "更新计划任务",
             "编排任务", "高级诊断", "只读检测")),
        (4, ("蓝屏", "意外重启", "minidump", "dump")),
        (3, ("dism", "sfc", "chkdsk", "磁盘错误", "系统文件")),
        (2, ("文件关联", "默认程序", "path", "环境变量", "winre", "恢复环境")),
        (1, ("打印", "音频", "声音", "时间", "图标", "字体", "关键服务", "缩略图")),
        (0, ("更新", "esp", "残留", "0x", "错误码", "阶段", "修复历史")),
    )

    def focus_feature(self, title):
        """全局搜索点进本页时切到对应页签。"""
        t = (title or "").lower()
        if not t:
            return
        for idx, kws in self._TAB_KW:
            if idx < self.tabs.count() and any(k in t for k in kws):
                self.tabs.setCurrentIndex(idx)
                return

    # ==================================================================
    # 页签 1：Windows 更新修复
    # ==================================================================
    def _build_update_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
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
        v.setContentsMargins(14, 12, 14, 12)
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
    # 页签 3：文件与启动项（R30 文件关联 / R31 PATH / R38 WinRE）
    # ==================================================================
    def _build_ext_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)

        # ---- R30 文件关联修复 ----
        f, vv = card("文件关联修复")
        lab = QLabel("症状：.exe / .lnk 打不开、常见文件双击后提示找不到应用")
        lab.setObjectName("Muted")
        vv.addWidget(lab)
        vv.addWidget(notice(
            "检查 .exe/.lnk 默认关联与失效打开方式（ProgID 未注册）；改前 JSON 备份、"
            "写后回读、可撤销。", "info"))
        hb = QHBoxLayout(); hb.setSpacing(8)
        self.btn_assoc_scan = btn("扫描文件关联", on_click=self.scan_assoc)
        self.btn_assoc_fix = btn("修复全部关联问题", "Primary", on_click=self.fix_assoc)
        self.btn_assoc_fix.setEnabled(False)
        hb.addWidget(self.btn_assoc_scan)
        hb.addWidget(self.btn_assoc_fix)
        hb.addStretch(1)
        self.lb_assoc = QLabel("未扫描")
        self.lb_assoc.setObjectName("Muted")
        hb.addWidget(self.lb_assoc)
        vv.addLayout(hb)
        self.tb_assoc = make_table(["类型", "扩展", "问题"])
        self.tb_assoc.setMinimumHeight(110)
        self.tb_assoc.setMaximumHeight(170)
        vv.addWidget(self.tb_assoc)
        v.addWidget(f)
        self._assoc_probs = []

        # ---- R31 PATH 环境变量体检 ----
        f2, v2 = card("PATH 环境变量体检")
        lab2 = QLabel("症状：命令找不到、PATH 里塞满失效或重复路径")
        lab2.setObjectName("Muted")
        v2.addWidget(lab2)
        v2.addWidget(notice(
            "检查空项 / 重复项 / 不存在路径；只删问题项，写前备份，写后回读并广播环境变更。",
            "info"))
        hb2 = QHBoxLayout(); hb2.setSpacing(8)
        self.btn_path_scan = btn("扫描 PATH", on_click=self.scan_path)
        self.btn_path_fix = btn("清理问题项", "Primary", on_click=self.fix_path)
        self.btn_path_fix.setEnabled(False)
        hb2.addWidget(self.btn_path_scan)
        hb2.addWidget(self.btn_path_fix)
        hb2.addStretch(1)
        self.lb_path = QLabel("未扫描")
        self.lb_path.setObjectName("Muted")
        hb2.addWidget(self.lb_path)
        v2.addLayout(hb2)
        self.tb_path = make_table(["作用域", "路径项", "问题"])
        self.tb_path.setMinimumHeight(110)
        self.tb_path.setMaximumHeight(170)
        v2.addWidget(self.tb_path)
        v.addWidget(f2)

        # ---- R38 WinRE 恢复环境 ----
        f3, v3 = card("WinRE 恢复环境")
        lab3 = QLabel("症状：「重置此电脑」/「高级启动」不可用")
        lab3.setObjectName("Muted")
        v3.addWidget(lab3)
        v3.addWidget(notice(
            "检测 Winre.wim 与 reagentc；未启用且 Winre.wim 存在时可 reagentc /enable，"
            "缺失只报告。", "info"))
        hb3 = QHBoxLayout(); hb3.setSpacing(8)
        self.btn_winre_scan = btn("检测 WinRE", on_click=self.scan_winre)
        self.btn_winre_fix = btn("修复（reagentc /enable）", "Primary",
                                 on_click=self.fix_winre)
        self.btn_winre_fix.setEnabled(False)
        hb3.addWidget(self.btn_winre_scan)
        hb3.addWidget(self.btn_winre_fix)
        hb3.addStretch(1)
        self.lb_winre = QLabel("未检测")
        self.lb_winre.setObjectName("Muted")
        hb3.addWidget(self.lb_winre)
        v3.addLayout(hb3)
        v.addWidget(f3)

        lab4 = QLabel("执行结果"); lab4.setObjectName("Muted")
        v.addWidget(lab4)
        self.ext_out = QTextBrowser()
        self.ext_out.setMinimumHeight(150)
        self.ext_out.setStyleSheet(self._tb_qss())
        self.ext_out.setPlainText("点上方扫描 / 修复按钮后，这里显示逐步结果与结论。")
        v.addWidget(self.ext_out)
        v.addStretch(1)
        self.tabs.addTab(w, "文件与启动项")

    def _ext_log(self, title, r):
        r = r or {}
        lines = ["【%s】%s" % (title, "完成" if r.get("ok") else "未完全成功")]
        for s in (r.get("steps") or []):
            lines.append("%s %s：%s" % ("✓" if s.get("ok") else "✗",
                                        s.get("name") or "", s.get("note") or ""))
        if r.get("note"):
            lines.append("结论：%s" % r.get("note"))
        if r.get("undo_id"):
            lines.append("已记入撤销中心：可在「撤销中心」页面还原原值")
        if r.get("backup"):
            lines.append("备份：%s" % r["backup"])
        self.ext_out.setPlainText("\n".join(lines))

    # ---- R30 ----
    def scan_assoc(self):
        r = S.file_assoc_scan() or {}
        probs = r.get("problems") or []
        rows = []
        for p in probs:
            kind = "默认关联" if p.get("kind") == "core" else "失效打开方式"
            rows.append([kind, p.get("ext") or "", p.get("name") or ""])
        fill_table(self.tb_assoc, rows)
        self.tb_assoc.setColumnWidth(0, 100)
        self.tb_assoc.setColumnWidth(1, 70)
        self._assoc_probs = probs
        self.btn_assoc_fix.setEnabled(bool(probs))
        self.lb_assoc.setText(r.get("note") or "扫描失败")

    def fix_assoc(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        probs = getattr(self, "_assoc_probs", None) or []
        if not probs:
            return info(self, "先点「扫描文件关联」并确认有问题项。")
        lines = ["将修复以下文件关联问题：", ""] + \
                ["· " + (p.get("name") or "") for p in probs] + \
                ["", "改前会写 JSON 备份并记入撤销中心（可还原原值）。确认修复？"]
        if not confirm(self, "修复文件关联", "\n".join(lines), danger=True):
            return
        self.win.busy("正在修复文件关联…")
        self.ext_out.setPlainText("【文件关联修复】开始执行…")

        def done(r):
            self.win.idle()
            self._ext_log("文件关联修复", r)
            self.scan_assoc()
            if (r or {}).get("ok"):
                info(self, "文件关联修复完成", (r or {}).get("note") or "")
            else:
                warn(self, "文件关联修复未完全成功", (r or {}).get("note") or "")

        Tasks.run(self, S.file_assoc_fix, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "文件关联修复失败", m))[1])

    # ---- R31 ----
    def scan_path(self):
        r = S.path_env_scan() or {}
        rows = []
        for scope, label in (("user", "用户 PATH"), ("machine", "系统 PATH")):
            d = r.get(scope) or {}
            for e in (d.get("entries") or []):
                if e.get("issues"):
                    rows.append([label, e.get("text") or "(空项)",
                                 "；".join(e.get("issues") or [])])
        fill_table(self.tb_path, rows)
        self.tb_path.setColumnWidth(0, 84)
        self.tb_path.setColumnWidth(1, 350)
        self._path_has = bool(rows)
        self.btn_path_fix.setEnabled(bool(rows))
        self.lb_path.setText(r.get("note") or "扫描失败")

    def fix_path(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not getattr(self, "_path_has", False):
            return info(self, "先点「扫描 PATH」并确认有问题项。")
        rows = []
        for i in range(self.tb_path.rowCount()):
            a = self.tb_path.item(i, 0); b = self.tb_path.item(i, 1); c = self.tb_path.item(i, 2)
            if a and b:
                rows.append("· [%s] %s（%s）" % (a.text(), b.text(), c.text() if c else ""))
        if not confirm(self, "清理 PATH 问题项",
                       "将删除以下 PATH 项：\n\n" + "\n".join(rows[:20]) +
                       "\n\n写前 JSON 备份并记入撤销中心，写后回读校验。确认？",
                       danger=True):
            return
        self.win.busy("正在清理 PATH…")
        self.ext_out.setPlainText("【PATH 环境变量修复】开始执行…")

        def done(r):
            self.win.idle()
            self._ext_log("PATH 环境变量修复", r)
            self.scan_path()
            if (r or {}).get("ok"):
                info(self, "PATH 已清理", (r or {}).get("note") or "")
            else:
                warn(self, "PATH 清理未完全成功", (r or {}).get("note") or "")

        Tasks.run(self, S.path_env_fix, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "PATH 清理失败", m))[1])

    # ---- R38 ----
    def scan_winre(self):
        self.win.busy("正在检测 WinRE…")

        def done(r):
            self.win.idle()
            r = r or {}
            self.lb_winre.setText(r.get("note") or "检测失败")
            self.btn_winre_fix.setEnabled(bool(r.get("ok") and not r.get("enabled")
                                               and r.get("wim_exists")))
            self.ext_out.setPlainText("【WinRE 检测】%s" % (r.get("note") or ""))

        Tasks.run(self, S.winre_scan, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "WinRE 检测失败", m))[1])

    def fix_winre(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "修复 WinRE 恢复环境",
                       "将执行 reagentc /enable 启用 Windows 恢复环境（WinRE），"
                       "写后回读状态。\n若 Winre.wim 缺失会拒绝修改并提示需 ISO 修复。确认？",
                       danger=True):
            return
        self.win.busy("正在修复 WinRE…")
        self.ext_out.setPlainText("【WinRE 修复】开始执行…")

        def done(r):
            self.win.idle()
            r = r or {}
            self._ext_log("WinRE 修复", r)
            self.lb_winre.setText(r.get("note") or "")
            self.btn_winre_fix.setEnabled(False)
            if r.get("ok"):
                info(self, "WinRE 已修复", r.get("note") or "")
            else:
                warn(self, "WinRE 修复未成功", r.get("note") or "")

        Tasks.run(self, S.winre_fix, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "WinRE 修复失败", m))[1])

    # ==================================================================
    # 页签 4：系统文件修复（R37 DISM→SFC 联合向导 + R32 chkdsk /scan）
    # ==================================================================
    def _build_file_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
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

        # ---- R32 磁盘错误只读检查（chkdsk /scan）----
        f2, v2 = card("磁盘错误只读检查（chkdsk /scan）")
        v2.addWidget(notice(
            "只读扫描文件系统错误（chkdsk /scan，不带 /f 不修复）；可能耗时几分钟，需管理员。",
            "info"))
        hb2 = QHBoxLayout(); hb2.setSpacing(8)
        self.btn_chkdsk = btn("开始只读检查", "Primary", on_click=self.do_chkdsk)
        hb2.addWidget(self.btn_chkdsk)
        hb2.addStretch(1)
        self.pill_chkdsk = pill("未运行", "")
        hb2.addWidget(self.pill_chkdsk)
        v2.addLayout(hb2)
        self.chkdsk_out = QTextBrowser()
        self.chkdsk_out.setMinimumHeight(170)
        self.chkdsk_out.setStyleSheet(self._tb_qss())
        self.chkdsk_out.setPlainText("尚未运行。点上方按钮开始只读扫描（不会修改磁盘）。")
        v2.addWidget(self.chkdsk_out)
        v.addWidget(f2)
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

    def do_chkdsk(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "磁盘只读检查",
                       "将运行 chkdsk C: /scan（只读扫描文件系统，不修复、不写盘）。\n"
                       "可能耗时几分钟，期间请勿关闭软件。确认开始？"):
            return
        self.win.busy("正在运行 chkdsk /scan（只读，可能几分钟）…")
        self.pill_chkdsk.setText("扫描中…")
        self.chkdsk_out.setPlainText("正在只读扫描系统盘文件系统（chkdsk /scan）…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("clean") is True:
                self.pill_chkdsk.setText("干净")
            elif r.get("clean") is False:
                self.pill_chkdsk.setText("发现问题")
            else:
                self.pill_chkdsk.setText("完成" if r.get("ok") else "失败")
            lines = ["【磁盘错误只读检查】%s" % (r.get("note") or "")]
            if r.get("seconds") is not None:
                lines.append("耗时：%s 秒" % r.get("seconds"))
            if r.get("tail"):
                lines.append("")
                lines.append("── 输出尾部 ──")
                lines.append(r["tail"])
            self.chkdsk_out.setPlainText("\n".join(lines))
            if r.get("ok"):
                info(self, "磁盘检查完成", r.get("note") or "")
            else:
                warn(self, "磁盘检查未成功", r.get("note") or "")

        Tasks.run(self, S.chkdsk_scan, done,
                  on_fail=lambda m: (self.win.idle(), self.pill_chkdsk.setText("失败"),
                                     warn(self, "磁盘检查失败", m))[2])

    # ==================================================================
    # 页签 5：蓝屏 / 意外重启诊断（R41，只读）
    # ==================================================================
    def _build_crash_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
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
