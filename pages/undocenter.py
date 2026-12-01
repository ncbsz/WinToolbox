# -*- coding: utf-8 -*-
"""撤销中心（R05）：把已经存在的还原能力集中到一页。

════════ 这个页面**不实现任何写回逻辑** ════════
所有还原都转发到 `services/history.py` 的适配器表，那边再转发到既有函数
（`reg_backup_restore` / `gpu_alias_restore` / `context_menu_enable` /
`set_startup_enabled` / `oem_restore` / `driver_restore_from`）。
本页只做三件事：**列出来 / 挑一个还原 / 全部还原（带三道闸）**。

三道闸（少一道就会误伤用户）：
  1. **二次确认**：`safety_confirm()` 列出每个批次 + 项数 + 是否需重启；
  2. **跳过不可还原的**：`undoable=False` 的卡片置灰 + 写明原因，不进批量；
  3. **写回执**：还原完往 journal 写一条「已还原 N 项（撤销中心）」，可追溯。

⚠️ `safety_confirm` 必须在**模块顶层** import —— 回归/审计靠
   `_stub` / `_sync_stubs_to_pages` 遍历 `sys.modules` 里 `pages.*` 的属性来打桩，
   藏在函数里 import 就打不到桩，测试会弹真实模态框卡死。
"""
import time

from PySide6.QtWidgets import (QHBoxLayout, QLabel, QSizePolicy,
                               QVBoxLayout, QWidget)

import server as S
import theme as T
from ui_base import Page, Tasks, info, warn, safety_confirm
from ui_kit import btn, card, notice, pill

# 批次 kind → 中文标签（页面上那张小 pill 用）
KIND_CN = {
    "optimize": "系统优化",
    "registry": "注册表清理",
    "gpu": "显卡伪装",
    "contextmenu": "右键菜单",
    "startup": "启动项",
    "service": "服务",
    "oem": "OEM 信息",
    "driver": "驱动",
    "power": "电源",
    "switch": "性能开关",
    "network": "网络",
    "misc": "其它",
}


def _ago(ts):
    """把 "YYYY-MM-DD HH:MM:SS" 变成"3 分钟前 / 2 小时前 / 昨天 / 原样"。"""
    try:
        t = time.mktime(time.strptime(str(ts), "%Y-%m-%d %H:%M:%S"))
    except (ValueError, TypeError, OverflowError):
        return str(ts or "—")
    d = max(0, int(time.time() - t))
    if d < 60:
        return "刚刚"
    if d < 3600:
        return "%d 分钟前" % (d // 60)
    if d < 86400:
        return "%d 小时前" % (d // 3600)
    if d < 86400 * 2:
        return "昨天"
    return "%d 天前" % (d // 86400)


class UndoCenterPage(Page):
    """撤销中心：按"一次操作 = 一个批次"列出可还原的历史。"""

    title = "撤销中心"

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        # ---- 顶部说明 + 全局按钮 ----
        self.notice_lb = notice(
            "这里按「一次操作 = 一个批次」列出所有可以退回的改动。<br>"
            "每条记录都指向**当时留下的备份**（注册表 .reg / 值级快照 / 影子区键），"
            "「还原」是把备份写回系统，不是简单地改回一个数字。<br>"
            "备份被清理掉（比如手动删了 <b>WinToolbox_Data\\backup</b>）的批次会置灰，"
            "并写明「无法还原」—— 不谎报成功。", "info")
        root.addWidget(self.notice_lb)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.btn_all = btn("全部还原", "Danger", on_click=self.undo_all_click)
        self.btn_all.setToolTip("把所有「备份完整」的批次依次还原；驱动重装类不参与批量")
        bar.addWidget(self.btn_all)
        bar.addWidget(btn("刷新", on_click=self.reload))
        bar.addStretch(1)
        self.lb_stat = QLabel("")
        self.lb_stat.setObjectName("Muted3")
        bar.addWidget(self.lb_stat)
        root.addLayout(bar)

        # ---- 卡片流 ----
        self.box = QVBoxLayout()
        self.box.setSpacing(8)
        self._holder = QWidget()
        self._holder.setLayout(self.box)
        self._holder.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        root.addWidget(self._holder)
        root.addStretch(1)

    # ------------------------------------------------------------ 数据
    def refresh(self):
        """读探测 + 列表，然后重画。**读失败与没有记录必须分开显示**。"""
        probe = {"state": "bad", "count": 0, "err": ""}
        try:
            probe = S.history_probe() or probe
        except Exception as e:
            probe = {"state": "bad", "count": 0, "err": str(e)[:80]}
        if probe.get("state") == "bad":
            # 项目铁律：读不到 ≠ 没有。这里必须说"读取失败"，不能显示空态。
            self.load_fail(self.lb_stat, "操作记录", probe.get("err") or "")
            self.btn_all.setEnabled(False)
            self._clear_cards()
            self._add_placeholder(
                "读取失败：%s\n\n多半是 WinToolbox_Data\\state\\history.json 被占用或"
                "内容损坏。修好之前不会显示任何记录，也不会覆盖它。"
                % (probe.get("err") or "未知原因"), warn_style=True)
            return
        try:
            batches = S.history_list(80) or []
        except Exception as e:
            self.load_fail(self.lb_stat, "操作记录", str(e)[:80])
            self.btn_all.setEnabled(False)
            self._clear_cards()
            return
        self._paint(batches)

    def _clear_cards(self):
        while self.box.count():
            it = self.box.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _add_placeholder(self, text, warn_style=False):
        lb = QLabel(text)
        lb.setWordWrap(True)
        lb.setObjectName("Muted" if not warn_style else "Muted3")
        if warn_style:
            lb.setStyleSheet("color: %s;" % T.get_color("WARN", self.win.dark))
        self.box.addWidget(lb)

    # ------------------------------------------------------------ 画卡片
    def _paint(self, batches):
        self._clear_cards()
        if not batches:
            self.lb_stat.setText("没有可撤销的操作")
            self.btn_all.setEnabled(False)
            self._add_placeholder(
                "还没有任何可撤销的操作。\n\n"
                "去「系统优化」「注册表清理」「显卡伪装」「右键菜单」「启动与服务」"
                "做一次修改，这里就会出现对应的批次。")
            return
        n_undo = sum(1 for b in batches if b.get("undoable") and not b.get("undone"))
        n_item = sum(int(b.get("impact") or 0) for b in batches
                     if b.get("undoable") and not b.get("undone"))
        n_bad = sum(1 for b in batches if not b.get("undoable"))
        txt = "共 %d 个批次 · 可还原 %d 个（%d 项）" % (len(batches), n_undo, n_item)
        if n_bad:
            txt += " · %d 个备份不完整" % n_bad
        self.lb_stat.setText(txt)
        self.btn_all.setEnabled(n_undo > 0)
        for b in batches:
            self.box.addWidget(self._batch_card(b))

    def _batch_card(self, b):
        """一个批次一张卡：标题 + 状态 pill + 时间/来源/项数 + [还原]。"""
        f, v = card()
        v.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel(str(b.get("title") or b.get("id") or "操作"))
        title.setObjectName("CardTitle")
        title.setWordWrap(True)
        head.addWidget(title, 1)
        kind = str(b.get("kind") or "misc")
        head.addWidget(pill(KIND_CN.get(kind, kind), "blue"))
        if b.get("undone"):
            head.addWidget(pill("已还原", "ok"))
        elif b.get("undoable"):
            head.addWidget(pill("可还原", "ok"))
        else:
            head.addWidget(pill("无法还原", "warn"))
        v.addLayout(head)

        # 元信息：时间（相对）· 来源 · 项数 · 成功/失败
        meta = "%s（%s）· 来源：%s · %d 项" % (
            b.get("ts") or "—", _ago(b.get("ts")),
            b.get("source") or KIND_CN.get(kind, kind),
            int(b.get("impact") or 0))
        if b.get("failed"):
            meta += " · 失败 %d 项" % int(b.get("failed") or 0)
        lb_meta = QLabel(meta)
        lb_meta.setObjectName("Muted3")
        lb_meta.setWordWrap(True)
        v.addWidget(lb_meta)

        if b.get("detail"):
            lb_d = QLabel(str(b["detail"]))
            lb_d.setObjectName("Muted")
            lb_d.setWordWrap(True)
            v.addWidget(lb_d)

        # 不能还原 / 部分缺失 / 已还原：**必须写在卡片上**，不能让用户点了才报错
        why = str(b.get("why") or "")
        if b.get("undone"):
            v.addWidget(self._line("这条已经还原过了（%s）。再点一次会重写同一份备份。"
                                   % (b.get("undone") or ""), "TEXT2"))
        elif not b.get("undoable"):
            v.addWidget(self._line("无法还原：%s。备份文件可能已被清理，"
                                   "这种情况不会算进「全部还原」。" % (why or "备份不完整"),
                                   "WARN"))
        elif why:
            v.addWidget(self._line("注意：%s。" % why, "WARN"))
        if not b.get("bulk_ok") and b.get("undoable"):
            v.addWidget(self._line(
                "这一批里有驱动重装项（可能几分钟、可能要重启）——"
                "不参与「全部还原」，请到「驱动卸载」页操作。", "TEXT2"))

        # 前几条明细（最多 4 条）：让用户知道"还原这次改动"具体会动什么
        items = b.get("items") or []
        for it in items[:4]:
            lb = QLabel("· " + str(it.get("label") or "—")[:120])
            lb.setObjectName("Muted3")
            lb.setWordWrap(True)
            v.addWidget(lb)
        if len(items) > 4:
            lb = QLabel("· 还有 %d 项…" % (len(items) - 4))
            lb.setObjectName("Muted3")
            v.addWidget(lb)

        row = QHBoxLayout()
        row.setSpacing(8)
        b_undo = btn("还原这次改动", "Primary",
                     on_click=lambda _c=False, _b=b: self.undo_one(_b))
        b_undo.setEnabled(bool(b.get("undoable")))
        if not b.get("undoable"):
            b_undo.setToolTip(why or "备份不完整，无法还原")
        row.addWidget(b_undo)
        row.addStretch(1)
        v.addLayout(row)
        return f

    def _line(self, text, color_key="Muted3"):
        lb = QLabel(text)
        lb.setWordWrap(True)
        lb.setObjectName("Muted3")
        try:
            lb.setStyleSheet("color: %s;" % T.get_color(color_key, self.win.dark))
        except Exception:
            pass                # 刻意静默：取色失败就退回默认色，不能因此画不出卡片
        return lb

    # ------------------------------------------------------------ 还原
    def undo_one(self, batch):
        """还原单个批次（二次确认 → 后台执行 → 真重读）。"""
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        bid = batch.get("id")
        n = int(batch.get("impact") or 0)
        items = [str(it.get("label") or "—")[:110] for it in (batch.get("items") or [])]
        if not safety_confirm(
                self, self.win.dark, "确认还原这次改动",
                "即将把「%s」这 %d 项改动写回原值。用的是当时的备份，"
                "写回后会逐项回读复核。" % (batch.get("title") or bid, n),
                items[:40], risky=0,
                warn_text="还原会真实修改系统设置。若备份里的原值是被其它软件改过的，"
                          "回读不一致会如实报错（不会假装成功）。"):
            return
        self.win.busy("正在还原…")
        Tasks.run(self, lambda: S.batch_undo(bid), self._one_done(batch),
                  on_fail=self._done_fail)

    def _one_done(self, batch):
        def done(r):
            self.win.idle()
            r = r or {}
            msg = str(r.get("msg") or "")
            skip = r.get("skipped") or []
            if r.get("ok"):
                # 真重读：不只改界面数字（否则用户看到"已还原"但页面还显示旧值）
                self.win.notify_all_changed()
                self.reload()
                if r.get("failed") or skip:
                    warn(self, "部分还原", "%s。\n\n未还原的项：\n%s"
                         % (msg, "\n".join(skip[:8])))
                else:
                    info(self, "已还原", msg)
            else:
                warn(self, "还原失败", "%s\n\n%s" % (msg or "一项都没还原成功",
                                         "\n".join(skip[:8]) if skip else ""))
                self.reload()
        return done

    def undo_all_click(self):
        """全部还原：三道闸的第一道（二次确认，逐批次列清单）。"""
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        try:
            batches = [b for b in (S.history_list(200) or [])
                       if b.get("undoable") and not b.get("undone") and b.get("bulk_ok")]
        except Exception as e:
            return warn(self, "全部还原", "读不到操作记录：%s" % e)
        if not batches:
            return info(self, "全部还原", "没有可批量还原的批次。\n\n"
                              "（备份不完整的、以及驱动重装类的批次不参与批量还原。）")
        total = sum(int(b.get("impact") or 0) for b in batches)
        items = []
        for b in batches:
            n = int(b.get("impact") or 0)
            items.append("%s　%s　%d 项%s"
                         % (KIND_CN.get(str(b.get("kind") or ""), "其它"),
                            b.get("ts") or "—", n,
                            "（含驱动重装，需重启）" if not b.get("bulk_ok") else ""))
        if not safety_confirm(
                self, self.win.dark, "确认全部还原",
                "共 %d 个批次 / %d 项改动将按备份写回原值。备份不完整的批次已自动排除，"
                "不会参与本次还原。" % (len(batches), total),
                items, risky=0,
                warn_text="这是批量写系统设置，过程中请勿关闭本程序。"
                          "每项还原都会回读复核，失败会逐条列出，不会谎报成功。"):
            return
        ids = [b.get("id") for b in batches]
        self.win.busy("正在批量还原…")
        Tasks.run(self, lambda: S.undo_all(ids), self._all_done,
                  on_fail=self._done_fail)

    def _all_done(self, r):
        self.win.idle()
        r = r or {}
        self.win.notify_all_changed()
        self.reload()
        msg = str(r.get("msg") or "")
        skip = r.get("skipped") or []
        if r.get("failed") or skip:
            warn(self, "全部还原", "%s\n\n未还原/跳过的项：\n%s" % (msg, "\n".join(skip[:10])))
        else:
            info(self, "全部还原", msg)

    def _done_fail(self, m):
        self.win.idle()
        warn(self, "撤销中心", str(m))
