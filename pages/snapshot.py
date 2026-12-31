# -*- coding: utf-8 -*-
"""系统快照页：新建 / 回滚 / 删除「时间点快照」。

快照内容（见 services/snapshot.py）：
  服务 / 启动项 / 计划任务 的禁用状态 + 当前电源计划。

回滚三道闸（复用撤销中心的做法，少一道就会误伤）：
  1. `safety_confirm` 二次确认；
  2. 回滚结果逐项回读复核，成败如实报；
  3. 读不到快照 / 文件损坏 → 如实说「读取失败」，不假装「没有」。

⚠️ `safety_confirm` 必须在**模块顶层** import（回归/审计靠 `_stub` /
   `_sync_stubs_to_pages` 打桩，藏在函数里 import 就打不到桩，测试会弹真框卡死）。
"""
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QVBoxLayout)

import server as S
from ui_base import Page, Tasks, confirm, info, warn, safety_confirm
from ui_kit import btn, card, notice

_KIND_CN = {"service": "服务", "task": "计划任务", "startup": "启动项"}


class SnapshotPage(Page):
    title = "系统快照"

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        root.addWidget(notice(
            "快照记下当前「服务 / 启动项 / 计划任务的禁用状态 + 电源计划」。"
            "折腾前存一个，出问题一键回滚。回滚会双向同步禁用集合，"
            "服务恢复为自动启动。", "info"))

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.ed_name = QLineEdit()
        self.ed_name.setPlaceholderText("给快照起个名（可选）")
        bar.addWidget(self.ed_name, 1)
        self.btn_cap = btn("新建快照", "Primary", on_click=self._capture)
        bar.addWidget(self.btn_cap)
        root.addLayout(bar)

        self.box = QVBoxLayout()
        self.box.setSpacing(8)
        root.addLayout(self.box)
        root.addStretch(1)

        self.refresh()

    # ---------------------------------------------------------------- 列表
    def _clear(self):
        while self.box.count():
            it = self.box.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def refresh(self):
        self._clear()
        try:
            snaps = S.snapshot_list() or []
        except Exception as e:
            self.load_fail(self.btn_cap, "快照列表", str(e)[:80])
            return
        if not snaps:
            lb = QLabel("还没有快照。先在「新建快照」存一个时间点。")
            lb.setObjectName("Muted3")
            self.box.addWidget(lb)
            return
        for d in snaps:
            self._card(d)

    def _card(self, d):
        dis = d.get("disabled") or {}
        counts = " · ".join("%s %d" % (_KIND_CN.get(k, k), len(v))
                            for k, v in dis.items() if v)
        p = d.get("power") or {}
        pname = p.get("name") or p.get("guid") or "（未记录）"

        f, v = card(d.get("name") or d.get("id"))
        t = QLabel("%s　　已禁：%s" % (d.get("time") or "", counts or "无"))
        t.setObjectName("Muted3")
        v.addWidget(t)
        pw = QLabel("电源计划：%s" % pname)
        pw.setObjectName("Muted3")
        v.addWidget(pw)

        hb = QHBoxLayout()
        hb.setSpacing(8)
        hb.addWidget(btn("回滚", "Danger",
                         on_click=lambda _c=False, rec=d: self._ask_restore(rec)))
        hb.addWidget(btn("删除", on_click=lambda _c=False, sid=d["id"]: self._ask_delete(sid)))
        hb.addStretch(1)
        v.addLayout(hb)
        self.box.addWidget(f)

    # ---------------------------------------------------------------- 动作
    def _capture(self):
        name = (self.ed_name.text() or "").strip()
        self.btn_cap.setEnabled(False)
        self.win.busy("正在记录快照…")

        def done(r):
            self.btn_cap.setEnabled(True)
            self.win.idle()
            ok, sid, err = r
            if ok:
                self.ed_name.clear()
                info(self, "快照已保存：%s" % sid)
                self.reload()
            else:
                warn(self, "快照失败：%s" % (err or "未知原因"))

        Tasks.run(self, lambda: S.snapshot_capture(name), done,
                  on_fail=lambda m: (self.btn_cap.setEnabled(True),
                                     self.win.idle(), warn(self, m))[2])

    def _ask_restore(self, rec):
        # ⚠️ safety_confirm 的签名是 (parent, dark, title, summary, items, ...) ——
        #    必须 5 个实参。2026-12-31 之前这里只传了 3 个，真实点击必抛
        #    TypeError（tests 把 safety_confirm 桩成 *a，所以没拦住）→「回滚没反应」。
        sid = rec.get("id") or ""
        dis = rec.get("disabled") or {}
        pw = rec.get("power") or {}
        items = ["%s：与该时刻的禁用集合双向同步（快照里记着禁用 %d 项）"
                 % (_KIND_CN.get(k, k), len(dis.get(k) or []))
                 for k in ("service", "startup", "task")]
        items.append("电源计划：切回「%s」" % (pw.get("name") or pw.get("guid") or "未记录"))
        summary = ("会把服务 / 启动项 / 计划任务的禁用状态和电源计划，"
                   "恢复到该快照时刻（%s）。确定？" % (rec.get("time") or sid))
        if not safety_confirm(self, self.win.dark, "回滚到快照", summary, items):
            return
        self.win.busy("正在回滚…")

        def done(r):
            self.win.idle()
            r = r or {}
            done_n, fail_n = r.get("done", 0), r.get("failed", 0)
            lines = [r.get("msg") or ("回滚完成：成功 %d / 失败 %d" % (done_n, fail_n))]
            for x in r.get("results") or []:
                if not x.get("ok"):
                    lines.append("　✘ %s「%s」%s" % (x.get("action"), x.get("name"),
                                                     x.get("note") or ""))
            info(self, "\n".join(lines))
            self.reload()

        Tasks.run(self, lambda: S.snapshot_restore(sid), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _ask_delete(self, sid):
        # 删除不需要安全清单，用普通 confirm；之前同样错用 safety_confirm(3 实参)
        # → 点「删除」抛 TypeError 没反应。
        if not confirm(self, "删除快照", "删除后不可恢复。确定？", danger=True):
            return

        def done(r):
            ok, err = r
            if ok:
                self.reload()
            else:
                warn(self, err or "删除失败")

        Tasks.run(self, lambda: S.snapshot_delete(sid), done,
                  on_fail=lambda m: warn(self, m))
