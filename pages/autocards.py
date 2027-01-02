# -*- coding: utf-8 -*-
"""设置页的两张 1.8 新卡：规则库在线更新（H1）与 定时自动化（H4）。

放在单独模块里，避免本就 1100+ 行的 settings.py 继续膨胀。
每个 make_* 返回 (QFrame, api)：api["refresh"]() 由设置页 refresh() 调用。
"""
from PySide6.QtWidgets import (QCheckBox, QComboBox, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QVBoxLayout)
import server as S
from ui_base import Tasks, confirm, info, warn
from ui_kit import btn, card, notice

_MODE_LABELS = ("每天", "间隔")


def make_rule_update_card(page):
    """规则库在线更新：检查 → 应用（先备份后替换）。"""
    win = page.win
    f, v = card("规则库在线更新")
    v.addWidget(notice("从 GitHub 拉取最新 rules.json，校验通过并备份旧文件后才替换。", "info"))
    hb = QHBoxLayout()
    lb = QLabel("—")
    lb.setObjectName("Muted")
    lb.setWordWrap(True)
    hb.addWidget(lb, 1)
    st = {"data": None, "busy": False}
    btn_apply = btn("应用更新", "Primary", on_click=lambda: _apply())

    def _paint_local():
        loc = S.rules_local_info()
        if loc.get("ok"):
            lb.setText("当前规则库：v%s · %d 条规则" % (loc.get("version"), loc.get("count")))
        else:
            lb.setText("读取本地规则库失败：%s" % (loc.get("err") or ""))

    def _check():
        if st["busy"]:
            return
        st["busy"] = True
        btn_apply.setVisible(False)
        lb.setText("正在检查更新…")

        def done(r):
            st["busy"] = False
            r = r or {}
            if not r.get("ok"):
                lb.setText("检查失败：%s" % (r.get("err") or "网络不可用"))
                return
            if r.get("has_new"):
                st["data"] = r.get("data")
                lb.setText("发现新版本 v%s（远端 %d 条 / 本地 v%s %d 条，经 %s）" % (
                    r.get("remote_version"), r.get("remote_count") or 0,
                    r.get("local_version") or "?", r.get("local_count") or 0,
                    r.get("via") or ""))
                btn_apply.setVisible(True)
            else:
                lb.setText("已是最新：远端 v%s（%d 条，经 %s）" % (
                    r.get("remote_version") or "?", r.get("remote_count") or 0,
                    r.get("via") or ""))

        Tasks.run(page, S.rules_check_update, done,
                  on_fail=lambda m: (st.__setitem__("busy", False),
                                     lb.setText("检查失败：%s" % m), None)[1])

    def _apply():
        d = st.get("data")
        if not d:
            return
        loc = S.rules_local_info()
        if not confirm(page, "更新规则库",
                       "将把本地规则库（v%s · %d 条）替换为远端版本。\n"
                       "更新前会自动备份旧文件到 backup\\rules\\。\n\n确认更新？"
                       % (loc.get("version") or "?", loc.get("count") or 0), danger=False):
            return
        win.busy("正在更新规则库…")

        def done(r):
            win.idle()
            r = r or {}
            st["data"] = None
            btn_apply.setVisible(False)
            _paint_local()
            if r.get("ok"):
                lb.setText("已更新到 v%s（%d 条规则，旧文件已备份）" % (
                    r.get("to") or "?", r.get("count") or 0))
                info(page, "规则库已更新", r.get("msg") or "")
            else:
                warn(page, r.get("msg") or "更新失败")

        Tasks.run(page, lambda: S.rules_apply_update(d), done,
                  on_fail=lambda m: (win.idle(), warn(page, m))[1])

    hb.addWidget(btn("检查更新", on_click=_check))
    btn_apply.setVisible(False)
    hb.addWidget(btn_apply)
    v.addLayout(hb)
    _paint_local()

    def _refresh():
        _paint_local()

    return f, {"refresh": _refresh}


def make_automation_card(page):
    """定时自动化：每项任务 = 启用勾选 + 每天/间隔 + 时间 + 立即运行 + 状态行。"""
    win = page.win
    f, v = card("定时自动化")
    v.addWidget(notice("只在 WinToolbox 运行时生效；到点自动清理 / 快照 / 体检 / 还原点。", "info"))
    grid = QGridLayout()
    grid.setHorizontalSpacing(8)
    grid.setVerticalSpacing(4)
    grid.setColumnStretch(5, 1)
    v.addLayout(grid)
    rows = {}
    guard = {"on": False}

    def _lbl(t):
        lb = QLabel(t)
        lb.setObjectName("Muted3")
        return lb

    def _collect():
        out = []
        for kind, r in rows.items():
            t = r["task"]
            t["enabled"] = bool(r["cb"].isChecked())
            t["mode"] = "interval" if r["combo"].currentIndex() == 1 else "daily"
            txt = (r["edit"].text() or "").strip()
            if t["mode"] == "daily":
                hm = txt.replace("：", ":").replace(".", ":")
                parts = hm.split(":")
                try:
                    h, m = int(parts[0]), int(parts[1])
                    if 0 <= h <= 23 and 0 <= m <= 59:
                        t["time"] = "%02d:%02d" % (h, m)
                except (ValueError, IndexError):
                    t["time"] = t.get("time") or "03:00"
            else:
                try:
                    n = int(float(txt))
                except ValueError:
                    n = int(t.get("interval_min") or 1440)
                t["interval_min"] = max(15, min(7 * 24 * 60, n))
            out.append(t)
        return out

    def _save():
        if guard["on"]:
            return
        S.automation_save(_collect())
        _paint()

    def _paint():
        guard["on"] = True
        try:
            for t in S.automation_tasks():
                r = rows.get(t.get("kind"))
                if not r:
                    continue
                r["task"] = t
                r["cb"].setChecked(bool(t.get("enabled")))
                iv = t.get("mode") == "interval"
                r["combo"].setCurrentIndex(1 if iv else 0)
                r["edit"].setText(str(int(t.get("interval_min") or 1440)) if iv
                                  else (t.get("time") or "03:00"))
                r["unit"].setText("分钟" if iv else "")
                lr = t.get("last_run") or "从未"
                if t.get("last_ok") is False:
                    lr += " ✗"
                elif t.get("last_ok") is True:
                    lr += " ✓"
                nxt = S.automation_next_run(t) if t.get("enabled") else "未启用"
                msg = "上次：%s · 下次：%s" % (lr, nxt)
                if t.get("last_msg"):
                    msg += " · " + str(t.get("last_msg"))[:60]
                r["st"].setText(msg)
        finally:
            guard["on"] = False

    def _run_now(kind):
        t = next((x for x in S.automation_tasks() if x.get("kind") == kind), None)
        if not t:
            return
        if not confirm(page, "立即运行", "现在执行「%s」？\n（写操作，可能修改系统）" % (t.get("name") or kind),
                       danger=True):
            return
        win.busy("正在执行定时任务…")

        def done(r):
            win.idle()
            r = r or {}
            _paint()
            if r.get("ok"):
                info(page, "已执行", r.get("msg") or "")
            else:
                warn(page, r.get("msg") or "执行失败")

        Tasks.run(page, lambda: S.automation_run_now(kind), done,
                  on_fail=lambda m: (win.idle(), warn(page, m))[1])

    for i, t in enumerate(S.automation_tasks()):
        kind = t.get("kind")
        cb = QCheckBox(t.get("name") or kind)
        combo = QComboBox()
        combo.addItems(list(_MODE_LABELS))
        combo.setFixedWidth(64)
        edit = QLineEdit(t.get("time") or "03:00")
        edit.setFixedWidth(64)
        unit = _lbl("")
        b_run = btn("立即运行", on_click=(lambda _k=kind: _run_now(_k)))
        st = _lbl("")
        r = {"task": t, "cb": cb, "combo": combo, "edit": edit, "unit": unit,
             "btn_run": b_run, "st": st}
        rows[kind] = r

        def _mode_changed(_i, _k=kind):
            if guard["on"]:
                return
            rr = rows[_k]
            if rr["combo"].currentIndex() == 1:
                rr["edit"].setText(str(int(rr["task"].get("interval_min") or 1440)))
                rr["unit"].setText("分钟")
            else:
                rr["edit"].setText(rr["task"].get("time") or "03:00")
                rr["unit"].setText("")
            _save()

        cb.toggled.connect(lambda _c, *_a: _save())
        combo.currentIndexChanged.connect(_mode_changed)
        edit.editingFinished.connect(_save)
        base = i * 2
        grid.addWidget(cb, base, 0)
        grid.addWidget(combo, base, 1)
        grid.addWidget(edit, base, 2)
        grid.addWidget(unit, base, 3)
        grid.addWidget(b_run, base, 4)
        grid.addWidget(st, base + 1, 0, 1, 6)
    v.addWidget(_lbl("提示：每天任务错过 3 小时以上不补跑；间隔任务最短 15 分钟。"))
    _paint()

    def _refresh():
        _paint()

    return f, {"refresh": _refresh}
