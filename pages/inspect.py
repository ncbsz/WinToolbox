# -*- coding: utf-8 -*-
"""验机报告页（R03，砍交互测试版）。

只做：静态硬件核对（读 `services/inspect.py::collect()`）+ 电池健康 + 三档结论 +
HTML/MD 导出。**不做**：坏点轮播、104 键可视化（用户拍板砍掉）—— 页面上
「本次不做的三项」明确写出（不烤机 / 不诊断显存 / 不判矿卡）。

三档结论只给「依据」，不给仪表盘：用户要拿这张报告去跟卖家对话，
所以每条依据都是能念出来的中文（"磁盘健康结论：警告" / "电池损耗 32%"）。
"""
import os
import time

from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QVBoxLayout,
                               QWidget)

import server as S
import theme as T
from ui_base import (APP_VER, Page, Tasks, info, warn, open_folder_of)
from ui_kit import btn, card, notice, pill, fmt_bytes

# 分区顺序（collect() 返回的 sections 顺序；导出时也用这个顺序）
_SECTIONS = ("机器", "硬盘", "显示器", "内存", "显卡", "网卡", "电池")


def _fmt(v, indent=0):
    """把分区数据摊成人能读的多行中文文本。

    字段名映射 / 内部字段过滤 / 单位格式化统一在 `services.inspect.fmt_text`，
    页面与导出共用同一套，避免「页面中文、导出英文」的割裂。`indent` 参数保留
    仅为兼容旧调用点，实际由后端统一缩进。
    """
    return S.inspect_fmt_text(v)


class InspectPage(Page):
    """验机报告页。"""

    title = "验机"

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        root.addWidget(notice(
            "一键核对硬件与电池健康（只读，不改系统）；结论分正常 / 注意 / 建议退换三档，"
            "每条带依据。", "info"))

        # ---- 三档结论卡（采集完才填） ----
        fv, vv = card("结论")
        self.verdict_title = QLabel("点击「开始检测」")
        self.verdict_title.setObjectName("CardTitle")
        self.verdict_title.setWordWrap(True)
        vv.addWidget(self.verdict_title)
        self.verdict_reasons = QLabel("")
        self.verdict_reasons.setObjectName("Muted")
        self.verdict_reasons.setWordWrap(True)
        self.verdict_reasons.setVisible(False)      # 未检测时不留空行
        vv.addWidget(self.verdict_reasons)
        root.addWidget(fv)

        # ---- 可选判定输入（1.6 收尾 / T09）：用户填了才参与判定，不填跳过 ----
        f_opt, v_opt = card("可选判定输入（不填则跳过这两项）")
        v_opt.setSpacing(6)
        _opt_tip = QLabel("· 卖家声称通电时长（小时）：实测通电小时超过它 → 判「注意」\n"
                          "· 标称容量（GB，十进制）：与实际物理盘总容量比对，短 5% 以上 → 判「建议退换」")
        _opt_tip.setObjectName("Muted")
        _opt_tip.setWordWrap(True)
        v_opt.addWidget(_opt_tip)
        _row1 = QHBoxLayout(); _row1.setSpacing(8)
        _row1.addWidget(QLabel("卖家声称通电时长（小时）"))
        self.claimed_hours_edit = QLineEdit()
        self.claimed_hours_edit.setPlaceholderText("可选，如 2000")
        self.claimed_hours_edit.setMaximumWidth(170)
        _row1.addWidget(self.claimed_hours_edit); _row1.addStretch(1)
        v_opt.addLayout(_row1)
        _row2 = QHBoxLayout(); _row2.setSpacing(8)
        _row2.addWidget(QLabel("标称容量（GB，十进制）"))
        self.nominal_gb_edit = QLineEdit()
        self.nominal_gb_edit.setPlaceholderText("可选，如 512")
        self.nominal_gb_edit.setMaximumWidth(170)
        _row2.addWidget(self.nominal_gb_edit); _row2.addStretch(1)
        v_opt.addLayout(_row2)
        root.addWidget(f_opt)

        # ---- 操作按钮 ----
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.btn_go = btn("开始检测", "Primary", on_click=self.run)
        bar.addWidget(self.btn_go)
        bar.addWidget(btn("导出 HTML", on_click=lambda: self.export("html")))
        bar.addWidget(btn("导出 Markdown", on_click=lambda: self.export("md")))
        bar.addWidget(btn("打开报告目录", on_click=self.open_dir))
        bar.addStretch(1)
        root.addLayout(bar)

        # ---- 分区容器 ----
        self.sec_box = QVBoxLayout()
        self.sec_box.setSpacing(8)
        holder = QWidget()
        holder.setLayout(self.sec_box)
        root.addWidget(holder)
        root.addStretch(1)

        self._data = None
        self._cmp_prev = None      # 上一次检测（#9：与上次对比）

    def refresh(self):
        # 进页不自动跑（磁盘 SMART 要 1~2s 的 PowerShell 往返），等用户点「开始检测」。
        # 但第一次进来给一个空态说明，别让用户看到一整块空白。
        if self._data is None:
            self._clear_sections()
            self.sec_box.addWidget(notice("点击「开始检测」，读取本机硬件与电池健康。", "info"))

    def run(self):
        self.btn_go.setEnabled(False)
        self.win.busy("正在采集硬件信息…")
        Tasks.run(self, S.inspect_collect, self._done, on_fail=self._fail)

    def _fail(self, m):
        self.btn_go.setEnabled(True)
        self.win.idle()
        warn(self, "检测失败", str(m))

    def _done(self, d):
        self.btn_go.setEnabled(True)
        self.win.idle()
        self._data = d
        # 先取上次历史做对比基线，再把本次写进历史（inspect_history 读坏/写坏都静默）
        self._cmp_prev = None
        try:
            hist = S.inspect_history()
            if hist and isinstance(hist[-1], dict) and hist[-1].get("ts") != (d or {}).get("ts"):
                self._cmp_prev = hist[-1]
            S.inspect_history(append=d)
        except Exception:
            self._cmp_prev = None
        verdict = self._judge_from(d)
        self._paint(verdict)

    def _judge_from(self, d):
        """从 collect 结果 + 两个可选输入（卖家声称通电时长 / 标称容量）算判定。"""
        base = S.inspect_verdict_from_collect((d or {}).get("sections") or {})
        base["claimed_hours"] = self._claimed_hours()
        _sect = ((d or {}).get("sections") or {}).get("硬盘") or {}
        _rows = _sect.get("data") or []
        base["capacity_mismatch"] = S.inspect_capacity_mismatch(
            self._nominal_gb(), _rows) or None
        return S.inspect_judge(base)

    def _claimed_hours(self):
        txt = (self.claimed_hours_edit.text() or "").strip()
        try:
            v = int(txt)
        except ValueError:
            return None
        return v if v > 0 else None

    def _nominal_gb(self):
        txt = (self.nominal_gb_edit.text() or "").strip()
        try:
            v = float(txt)
        except ValueError:
            return None
        return v if v > 0 else None

    def _paint(self, verdict):
        # 结论卡
        color = T.get_color(verdict.get("level_color") or "OK", self.win.dark)
        self.verdict_title.setText('<span style="color:%s;font-size:17px;font-weight:700">%s</span>'
                                   % (color, verdict.get("level") or "未知"))
        reasons = verdict.get("reasons") or []
        if reasons:
            self.verdict_reasons.setText("依据：\n" + "\n".join("· " + r for r in reasons))
        else:
            self.verdict_reasons.setText("本次静态核对未发现异常。")
        self.verdict_reasons.setVisible(True)
        # 分区
        self._clear_sections()
        sections = (self._data or {}).get("sections") or {}
        for name in _SECTIONS:
            sect = sections.get(name)
            f, v = card(name)
            if sect is None:
                v.addWidget(notice("未采集到这一项。", "warn"))
            elif sect.get("errors"):
                v.addWidget(notice("读取失败：%s" % "；".join(sect["errors"]), "warn"))
                v.addWidget(QLabel(_fmt(sect.get("data"))))
            else:
                v.addWidget(QLabel(_fmt(sect.get("data"))))
            self.sec_box.addWidget(f)
        # 「本次不做的三项」
        f, v = card("本次不做的三项（边界）")
        v.addWidget(notice(
            "不做烤机 / 压力测试、不诊断显存、不判矿卡（只看 SMART 与外观）。", "info"))
        self.sec_box.addWidget(f)
        # 与上次对比（#9）：第一次检测没有历史就不显示这张卡
        prev = self._cmp_prev
        if isinstance(prev, dict):
            rows = S.inspect_compare(prev.get("sections") or {}, sections)
            f2, v2 = card("与上次对比（%s）" % (prev.get("ts") or "上次"))
            if rows:
                v2.addWidget(notice("与上次检测相比有 %d 处变化：" % len(rows), "info"))
                for r in rows[:15]:
                    lb = QLabel("%s：%s → %s" % (r["path"], r["old"], r["new"]))
                    lb.setWordWrap(True)
                    v2.addWidget(lb)
                if len(rows) > 15:
                    v2.addWidget(notice("另有 %d 处差异未逐条列出。" % (len(rows) - 15), "info"))
            else:
                v2.addWidget(notice("与上次检测一致，没有变化。", "info"))
            self.sec_box.addWidget(f2)

    def _clear_sections(self):
        while self.sec_box.count():
            it = self.sec_box.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def export(self, kind):
        if self._data is None:
            return info(self, "还没有检测结果", "先点「开始检测」再导出。")
        try:
            verdict = self._judge_from(self._data)
            payload = dict(self._data)
            payload["verdict"] = verdict
            if kind == "html":
                html = S.inspect_report_html(payload)
                ext = "html"
            else:
                html = S.inspect_report_md(payload)
                ext = "md"
            out = os.path.join(S.DATA_ROOT, "reports", "inspect-%s.%s"
                               % (time.strftime("%Y%m%d-%H%M%S"), ext))
            d = os.path.dirname(out)
            if d:
                os.makedirs(d, exist_ok=True)
            with open(out, "w", encoding="utf-8") as f:
                f.write(html)
        except Exception as e:
            return warn(self, "导出失败", str(e))
        info(self, "已导出", out)

    def open_dir(self):
        try:
            d = os.path.join(S.DATA_ROOT, "reports")
            os.makedirs(d, exist_ok=True)
            open_folder_of(d)
        except Exception as e:
            warn(self, "打开失败", str(e))
