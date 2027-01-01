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
from ui_kit import btn, card, notice, pill, make_table, fill_table

_KIND_CN = {"service": "服务", "task": "计划任务", "startup": "启动项"}


class SnapshotPage(Page):
    title = "系统快照"

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        root.addWidget(notice(
            "快照记下「服务 / 启动项 / 计划任务禁用状态 + 电源计划 + 优化项注册表值」。"
            "折腾前存一个，出问题一键回滚。", "info"))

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

        # ---- Windows 系统还原点（和上面的 JSON「系统状态快照」不是一回事）----
        self.rp_rows = None                  # None=还没读过（按需读，进页不跑 PowerShell）
        f_rp, v_rp = card("Windows 系统还原点")
        v_rp.addWidget(notice(
            "Windows 自带还原点（系统还原用），与上面的「系统状态快照」不是一回事。"
            "清理只保留最新 1 个，最早那个删不掉会如实说明。", "info"))
        rpb = QHBoxLayout()
        rpb.setSpacing(8)
        self.pill_rp = pill("未读取", "")
        rpb.addWidget(self.pill_rp)
        self.lb_rp = QLabel("")
        self.lb_rp.setObjectName("Muted3")
        rpb.addWidget(self.lb_rp, 1)
        self.btn_rp_scan = btn("刷新列表", on_click=self._rp_scan)
        rpb.addWidget(self.btn_rp_scan)
        self.btn_rp_clean = btn("清理多余还原点", "Danger", on_click=self._ask_clean_rp)
        self.btn_rp_clean.setEnabled(False)
        rpb.addWidget(self.btn_rp_clean)
        v_rp.addLayout(rpb)
        # 具体清单：只显示「N 个还原点 + 最新一条」用户看不到每个点（2026-12-31 反馈）
        self.tb_rp = make_table(["#", "描述", "类型", "创建时间"],
                                stretch_first=False, wrap=False)
        self.tb_rp.setColumnWidth(0, 56)
        self.tb_rp.setColumnWidth(1, 340)
        self.tb_rp.setColumnWidth(2, 84)
        self.tb_rp.setVisible(False)          # 还没读过 → 先不占位
        v_rp.addWidget(self.tb_rp)
        root.addWidget(f_rp)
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
        opt = rec.get("optimize") or []
        items = ["%s：与该时刻的禁用集合双向同步（快照里记着禁用 %d 项）"
                 % (_KIND_CN.get(k, k), len(dis.get(k) or []))
                 for k in ("service", "startup", "task")]
        items.append("电源计划：切回「%s」" % (pw.get("name") or pw.get("guid") or "未记录"))
        if opt:
            items.append("优化项：把 %d 个注册表值写回快照时刻" % len(opt))
        summary = ("会把服务 / 启动项 / 计划任务的禁用状态、电源计划和优化项注册表值，"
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
                if x.get("skipped"):
                    # 受系统保护写不进的值（WinError 5）不算失败，用「·」单列出来
                    lines.append("　· 跳过「%s」%s" % (x.get("name"),
                                                     x.get("note") or ""))
                elif not x.get("ok"):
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

    # ---------------------------------------------------- Windows 系统还原点
    def _rp_scan(self):
        """读 Windows 还原点列表（按需读：进页不跑 PowerShell，避免拖慢切换）。"""
        if not getattr(self.win, "admin_mode", False):
            self.pill_rp.setText("需要管理员权限才能读取")
            self.btn_rp_clean.setEnabled(False)
            return
        self.pill_rp.setText("读取中…")
        Tasks.run(self, S.list_restore_points, self._rp_got,
                  on_fail=lambda m: (self.pill_rp.setText("读取失败：%s" % str(m)[:24]),
                                     self.btn_rp_clean.setEnabled(False))[1])

    def _rp_got(self, rows):
        rows = rows or []
        self.rp_rows = list(rows)
        if rows:
            top = rows[0]
            self.pill_rp.setText("%d 个还原点" % len(rows))
            self.lb_rp.setText("最新：#%s  %s  %s" % (top.get("seq") or "?",
                                                   top.get("when") or top.get("raw_date") or "",
                                                   top.get("desc") or ""))
            fill_table(self.tb_rp, [
                ["#%s" % (p.get("seq") or "?"), p.get("desc") or "",
                 p.get("type") or "", p.get("when") or p.get("raw_date") or ""]
                for p in rows])
            self.tb_rp.setFixedHeight(min(240, 52 + 28 * len(rows)))
            self.tb_rp.setVisible(True)
        else:
            self.pill_rp.setText("没有还原点（或系统保护未开启）")
            self.lb_rp.setText("")
            self.tb_rp.setRowCount(0)
            self.tb_rp.setVisible(False)
        self.btn_rp_clean.setEnabled(len(rows) > 1)

    def _ask_clean_rp(self):
        """清理多余还原点：保留最新 1 个，删其余；删不掉的（最早那个）如实报。"""
        if not getattr(self.win, "admin_mode", False):
            return self.win._warn_readonly()
        rows = self.rp_rows
        if rows is None:
            # 还没读过列表 → 先读再回来问（读完 _rp_got 有数据，再进本函数走确认）
            self.win.busy("正在读取 Windows 还原点…")

            def got(r):
                self.win.idle()
                self._rp_got(r)
                self._ask_clean_rp()

            Tasks.run(self, S.list_restore_points, got,
                      on_fail=lambda m: (self.win.idle(), warn(self, m))[1])
            return
        if len(rows) <= 1:
            return info(self, "不需要清理",
                        "当前只有 %d 个 Windows 还原点（保留最新 1 个即可）。" % len(rows))
        keep, drop = rows[0], rows[1:]
        if not confirm(self, "清理多余还原点",
                       "当前 %d 个 Windows 还原点，只保留最新 1 个：\n\n"
                       "· 保留：#%s  %s  %s\n"
                       "· 尝试删除 %d 个：%s\n\n"
                       "注意：\n"
                       "· 删除后这些时间点不能再用于系统还原 / 回滚；\n"
                       "· Windows 强制保留最早的那个还原点，删不掉属正常（结果里会如实列出）；\n"
                       "· 只动 Windows 系统还原点，上面的「系统状态快照」不受影响。"
                       % (len(rows), keep.get("seq") or "?", keep.get("raw_date") or "",
                          keep.get("desc") or "", len(drop),
                          "、".join("#%s" % (p.get("seq") or "?") for p in drop[:10])
                          + ("…" if len(drop) > 10 else "")),
                       danger=True):
            return
        self.win.busy("正在清理 %d 个多余还原点…" % len(drop))
        self.btn_rp_clean.setEnabled(False)

        def done(r):
            self.win.idle()
            r = r or {}
            info(self, "清理还原点完成" if r.get("ok") else "部分还原点未能删除",
                 r.get("msg") or ("删除 %d 个 / 失败 %d 个"
                                  % (len(r.get("removed") or []),
                                     len(r.get("failed") or []))))
            self._rp_scan()              # 重读列表（真列表以系统为准，不信本地推算）

        def fail(m):
            self.win.idle()
            self.btn_rp_clean.setEnabled(True)
            warn(self, m)

        Tasks.run(self, S.prune_restore_points, done, on_fail=fail)
