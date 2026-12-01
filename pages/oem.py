# -*- coding: utf-8 -*-
"""OEM 信息页面。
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

# OEM 6 字段 → 中文标签（与 server.OEM_FIELDS 顺序一致）
_OEM_LABELS = (
    ("Manufacturer", "制造商"),
    ("Model", "型号"),
    ("SupportURL", "支持网址"),
    ("SupportPhone", "支持电话"),
    ("SupportHours", "支持时间"),
    ("Logo", "Logo（.bmp）"),
)


class OemPage(Page):
    title = "OEM 信息"

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        f1, v1 = card("OEM 信息定制")
        v1.addWidget(notice(
            "改的是注册表 <code>HKLM\\...\\OEMInformation</code> 里的 6 个字段，"
            "「系统属性 → 关于」里显示的「制造商 / 型号 / 支持信息」就来自这里。"
            "首次应用前会自动备份（.reg + 值级快照），可随时「还原出厂」。", "info"))

        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(10)
        g.setColumnStretch(1, 1)
        self.edits = {}
        for i, (key, label) in enumerate(_OEM_LABELS):
            g.addWidget(QLabel(label), i, 0)
            ed = QLineEdit()
            ed.setMinimumHeight(38)
            ed.setPlaceholderText("留空表示清除该字段")
            self.edits[key] = ed
            if key == "Logo":
                row = QHBoxLayout()
                row.setSpacing(8)
                row.addWidget(ed, 1)
                row.addWidget(btn("浏览…", on_click=self._pick_logo))
                g.addLayout(row, i, 1)
                ed.textChanged.connect(self._update_preview)
            else:
                g.addWidget(ed, i, 1)
        v1.addLayout(g)

        self.lb_preview = QLabel("未选择 Logo")
        self.lb_preview.setObjectName("GpuPreview")
        self.lb_preview.setAlignment(Qt.AlignCenter)
        self.lb_preview.setMinimumHeight(72)
        self.lb_preview.setWordWrap(True)
        v1.addWidget(self.lb_preview)

        self.lb_state = QLabel("")
        self.lb_state.setObjectName("Muted")
        self.lb_state.setWordWrap(True)
        v1.addWidget(self.lb_state)

        r1 = QHBoxLayout()
        r1.setSpacing(10)
        r1.addWidget(btn("应用", "Primary", on_click=self.apply))
        r1.addWidget(btn("还原出厂", on_click=self.restore))
        r1.addWidget(btn("打开系统属性页", on_click=self.open_sysprops))
        r1.addStretch(1)
        v1.addLayout(r1)
        root.addWidget(f1)
        root.addStretch(1)

    # ---------- 生命周期 ----------
    def refresh(self):
        Tasks.run_cached(self, "oem", S.oem_info, self._got,
                         on_fail=lambda m: self.load_fail(self.lb_state, "OEM 信息", m))

    def _got(self, r):
        r = r or {}
        vals = r.get("values") or {}
        for key, _label in _OEM_LABELS:
            ed = self.edits[key]
            ed.blockSignals(True)
            ed.setText(str(vals.get(key, "")))
            ed.blockSignals(False)
        self._update_preview()
        self.lb_state.setText("已备份原值，可「还原出厂」" if r.get("has_backup")
                              else "尚未备份（首次应用时自动备份）")

    # ---------- 渲染 ----------
    def _update_preview(self, *_a):
        p = self.edits["Logo"].text().strip().strip('"')
        p = os.path.expandvars(p)
        if p and os.path.isfile(p) and p.lower().endswith(".bmp"):
            pm = QPixmap(p)
            if not pm.isNull():
                self.lb_preview.setPixmap(pm.scaledToHeight(
                    64, Qt.SmoothTransformation))
                self.lb_preview.setToolTip(p)
                return
        self.lb_preview.setText("未选择 Logo（仅支持 .bmp）")
        self.lb_preview.setToolTip("")

    def _pick_logo(self):
        p, _f = QFileDialog.getOpenFileName(self, "选择 Logo", "",
                                            "位图 (*.bmp)")
        if p:
            self.edits["Logo"].setText(p)

    # ---------- 动作 ----------
    def apply(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        fields = {k: e.text() for k, e in self.edits.items()}
        if not confirm(self, "应用 OEM 信息",
                       "将写入以下信息到系统 OEM 信息区：\n\n"
                       "· 制造商：%s\n· 型号：%s\n· 支持网址：%s\n"
                       "· 支持电话：%s\n· 支持时间：%s\n· Logo：%s\n\n"
                       "确认执行？（首次会先自动备份）"
                       % (fields["Manufacturer"], fields["Model"],
                          fields["SupportURL"], fields["SupportPhone"],
                          fields["SupportHours"], fields["Logo"] or "（无）"),
                       danger=True):
            return
        self.win.busy("正在写入 OEM 信息…")

        def _fin(r):
            # 撤销中心（1.6 / R05）：写成功才记批次；还原走既有 `oem_restore()`
            # （值级快照优先、.reg 兜底，函数内已逐值回读复核）。
            try:
                if isinstance(r, dict) and r.get("ok"):
                    S.history_record(
                        "oem", "OEM 信息写入", "OEM 信息",
                        "制造商 / 型号 / 支持信息 / Logo",
                        [{"label": "OEM 信息（值级快照）",
                          "undo": {"type": "oem_fields"}}],
                        ok=1, failed=0)
            except Exception:
                pass        # 刻意静默：记账失败不能拦住写入
            self._done(r)

        Tasks.run(self, lambda: S.oem_apply(fields),
                  lambda r: (self.win.idle(), _fin(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def restore(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "还原 OEM 信息",
                       "将把 OEM 信息还原为首次备份时的原值。确认执行？",
                       danger=True):
            return
        self.win.busy("正在还原 OEM 信息…")
        Tasks.run(self, S.oem_restore,
                  lambda r: (self.win.idle(), self._done(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def open_sysprops(self):
        r = S.oem_open_sysprops()
        if not (r or {}).get("ok"):
            warn(self, (r or {}).get("msg") or "打开失败")

    def _done(self, r):
        r = r or {}
        info(self, "完成" if r.get("ok") else "未完成", r.get("msg") or "")
        self.reload()
