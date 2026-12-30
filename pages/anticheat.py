# -*- coding: utf-8 -*-
"""反作弊服务页面：识别、停用 / 恢复游戏反作弊服务与内核驱动（可逆）。

思路参考开源项目 anticheat-switchboard（MIT）：只用 Windows SCM 标准接口
（sc stop / sc config），不删服务、不删文件、不改驱动、不绕过保护；改动前
把原始启动类型 / 延迟自启 / 运行状态记入自有快照，可一键还原；引导启动的
驱动只读（请走官方退出 / 卸载流程）。
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QLabel, QCheckBox,
                               QTableWidgetItem)

import server as S
from ui_base import Page, Tasks, warn, info, confirm, batch_run
from ui_kit import btn, card, notice, pill, make_table, select_all_button


class AntiCheatPage(Page):
    title = "反作弊"

    def __init__(self, win):
        super().__init__(win)
        self.ac_rows = []
        self._ac_loaded = False
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.btn_scan = btn("重新扫描", "Primary", on_click=self._rescan)
        bar.addWidget(self.btn_scan)
        bar.addStretch(1)
        self.ac_n = pill("0 项", "")
        bar.addWidget(self.ac_n)
        root.addLayout(bar)

        root.addWidget(notice(
            "停用反作弊后对应游戏/平台可能无法启动或进不了线上模式，也可能违反平台条款；"
            "本页只改服务启动类型，可一键恢复。", "warn"))

        self.ac_hint = QLabel(
            "识别范围：EAC / BattlEye / Vanguard / 腾讯 ACE / 完美世界 / FACEIT / mhyprot / "
            "GameGuard / XignCode / PunkBuster（按注册表精确服务名）。身份核验：镜像文件存在 + "
            "有效数字签名 + 签名者匹配厂商 才允许一键停用，未通过标「未核验」仅查看。只用 "
            "Windows 标准服务控制（停止 + 禁用自启），不删文件、不改驱动、不绕过保护；引导启动"
            "的驱动只读（请走官方退出 / 卸载流程）。停用前自动记录原启动类型与运行状态，可用"
            "「恢复所选」按原样还原；可勾选「停用后同时结束关联进程」。")
        self.ac_hint.setObjectName("Muted")
        self.ac_hint.setWordWrap(True)
        root.addWidget(self.ac_hint)

        f, v = card("反作弊组件（本机已安装）")
        self.t4 = make_table(["", "厂商", "服务名", "类型", "状态", "启动类型", "核验", "说明"],
                             sortable=True,
                             min_widths={0: 34, 1: 112, 2: 168, 3: 76, 4: 124, 5: 78, 6: 92})
        self.t4.set_empty_text("未检测到已安装的反作弊组件（EAC / BattlEye / Vanguard / ACE 等）")
        v.addWidget(self.t4, 1)

        b4 = QHBoxLayout()
        self.btn_ac_off = btn("关闭所选（停止+禁用）", "Danger", on_click=self.ac_disable)
        self.btn_ac_on = btn("恢复所选", on_click=self.ac_restore)
        for _b in (self.btn_ac_off, self.btn_ac_on):
            _b.setEnabled(self.win.admin_mode)
            b4.addWidget(_b)
        self.chk_kill = QCheckBox("停用后同时结束关联进程")
        self.chk_kill.setChecked(False)
        self.chk_kill.setToolTip(
            "停用服务后，额外结束与所选组件关联的用户态进程"
            "（如 SGuard64 / SGuardSvc64 / vgtray / WmgpOptimizer）；"
            "只按进程名匹配，系统关键进程受保护不会结束。")
        b4.addWidget(self.chk_kill)
        self.btn_ac_all = select_all_button(self.t4)
        b4.addWidget(self.btn_ac_all)
        b4.addStretch(1)
        self.ac_n2 = pill("0 项", "")
        b4.addWidget(self.ac_n2)
        v.addLayout(b4)
        root.addWidget(f, 1)

        self.lb_guide = QLabel(
            "每次停用前都会把原始启动类型、延迟自启与运行状态写入记录"
            "（WinToolbox_Data\\state\\anticheat_snapshot.json），"
            "随时可点「恢复所选」还原；停用记录也会出现在撤销中心。"
            "本页不删服务、不删文件、不改驱动文件，也不对反作弊做限速 / 注入等操作"
            "（那会被部分反作弊判定为修改客户端）。")
        self.lb_guide.setObjectName("Muted")
        self.lb_guide.setWordWrap(True)
        root.addWidget(self.lb_guide)

    # ---------- 生命周期 ----------
    def refresh(self):
        self.btn_scan.setEnabled(False)
        Tasks.run_cached(self, "ac", S.anticheat_scan, self._got_ac,
                         on_fail=lambda _m: self.btn_scan.setEnabled(True))

    def _rescan(self):
        self.reload()

    def _got_ac(self, rows):
        self.ac_rows = rows or []
        self._ac_loaded = True
        self.btn_scan.setEnabled(True)
        self.paint_ac()

    def _need_admin(self):
        """非管理员时的统一引导：可一键提权重启。"""
        if self.win.admin_mode:
            return False
        if confirm(self, "需要管理员权限",
                   "这个操作要修改 Windows 服务 / 驱动启动类型，必须以管理员身份运行。\n\n"
                   "现在以管理员身份重启 win系统工具箱 吗？\n"
                   "（重启后请再操作一次，当前窗口会保留为普通模式）",
                   danger=True):
            import app as _A
            _A.relaunch_as_admin()
        return True

    # ---------- 列表绘制 ----------
    def _ac_by_name(self, name):
        for x in getattr(self, "ac_rows", []):
            if x.get("name") == name:
                return x
        return None

    def paint_ac(self):
        """填充反作弊列表：可停用 / 可恢复的行可勾选；仅查看行不可勾选。"""
        t = self.t4
        lst = list(getattr(self, "ac_rows", []) or [])
        t.setSortingEnabled(False)
        t.setUpdatesEnabled(False)
        try:
            t.setRowCount(0)
            for x in lst:
                i = t.rowCount()
                t.insertRow(i)
                cb = QTableWidgetItem()
                cb.setFlags((Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                            if (x.get("can_disable") or x.get("can_restore"))
                            else Qt.ItemIsEnabled)
                cb.setData(Qt.UserRole, x["name"])
                cb.setToolTip("勾选后点「关闭所选」停用，或「恢复所选」按记录还原")
                t.setItem(i, 0, cb)
                st = x.get("state_text") or "未知"
                if x.get("recorded"):
                    st += " · 已停用（可恢复）"
                desc = x.get("desc") or ""
                procs = x.get("procs") or []
                if x.get("identity_ok") and procs:
                    desc += " 关联进程：%s。" % " / ".join(procs)
                ident = x.get("identity_text") or ("✓ 已核验" if x.get("identity_ok")
                                                  else "未核验")
                ident_tip = x.get("identity_note") or ""
                if x.get("image_path"):
                    ident_tip += ("\n" if ident_tip else "") + "镜像：" + x["image_path"]
                if not x.get("identity_ok"):
                    desc = ("身份核验未通过，仅查看（请核对官方安装包 / 官方卸载修复）。"
                            + desc)
                elif x.get("readonly"):
                    desc = "引导 / 系统启动组件，仅查看（请用官方退出 / 卸载）。" + desc
                vals = [x["vendor"], x["name"], x["kind"], st,
                        x["start_text"], ident, desc]
                for col, val in enumerate(vals, start=1):
                    it = QTableWidgetItem(str(val))
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    it.setToolTip(ident_tip if (col == 6 and ident_tip) else str(val))
                    t.setItem(i, col, it)
                t.setRowHeight(i, 40)
        finally:
            t.setUpdatesEnabled(True)
            t.setSortingEnabled(True)
        for col, w in ((0, 34), (1, 112), (2, 168), (3, 76), (4, 124),
                       (5, 78), (6, 96), (7, 320)):
            t.setColumnWidth(col, w)
        txt = "%d 项" % len(lst)
        self.ac_n.setText(txt)
        self.ac_n2.setText(txt)
        b = getattr(self, "btn_ac_all", None)
        if b is not None:
            b._refresh()

    def _ac_checked(self):
        out = []
        for r in range(self.t4.rowCount()):
            it = self.t4.item(r, 0)
            if it is not None and (it.flags() & Qt.ItemIsUserCheckable) \
                    and it.checkState() == Qt.Checked:
                nm = it.data(Qt.UserRole)
                if nm:
                    out.append(nm)
        return out

    # ---------- 停用 / 恢复 ----------
    def ac_disable(self):
        """停止所选反作弊组件并禁止开机自启（先记原始状态，可还原）。"""
        if not self.win.admin_mode:
            return self._need_admin()
        names = self._ac_checked()
        if not names:
            return info(self, "请先勾选要停用的反作弊组件。",
                        "未安装的组件不会出现在列表里；引导 / 系统启动的驱动仅查看，不能停用。")
        targets = [n for n in names if (self._ac_by_name(n) or {}).get("can_disable")]
        if not targets:
            return info(self, "所选项目前不需要停用。",
                        "已禁用的项可直接点「恢复所选」还原；仅查看的引导组件请用官方退出 / 卸载流程。")
        kill = bool(self.chk_kill.isChecked())
        tip = ("\n\n⚠️ 停用后：\n"
               "· 对应游戏 / 平台会拒绝启动或无法进入线上模式（属预期行为）；\n"
               "· 游戏更新 / 重装平台可能把它装回来，需要重新停用；\n"
               "· 请勿在对应游戏运行时操作；\n"
               "· 本页只改服务启动类型，不删文件 / 不删服务 / 不绕过保护；\n"
               "  原启动类型已自动记录，可随时用「恢复所选」还原。")
        if kill:
            tip += ("\n· 已勾选「同时结束关联进程」：停用后会按进程名结束对应组件"
                    "的用户态进程（SGuard64 / SGuardSvc64 / vgtray / WmgpOptimizer 等）。")
        if not confirm(
                self, "停用 %d 个反作弊组件" % len(targets),
                "将停止并禁止以下组件开机自启：\n\n%s%s%s"
                % ("\n".join("· " + n for n in targets[:14]),
                   ("\n… 另有 %d 个" % (len(targets) - 14)) if len(targets) > 14 else "",
                   tip),
                danger=True):
            return
        batch_run(self, [(n, (lambda n=n: S.anticheat_disable(n, kill_procs=kill)))
                         for n in targets],
                  "停用反作弊", on_done=lambda res: self._after_ac_many(res, "停用"))

    def ac_restore(self):
        """按停用前记录的原始启动类型还原所选反作弊组件。"""
        if not self.win.admin_mode:
            return self._need_admin()
        names = self._ac_checked()
        if not names:
            return info(self, "请先勾选要恢复的反作弊组件。")
        targets = [n for n in names if (self._ac_by_name(n) or {}).get("can_restore")]
        if not targets:
            return info(self, "所选项目前没有可恢复的记录。",
                        "只有在本页停用过的组件才保存了原始启动类型；"
                        "其他途径禁用的可到「系统服务」页手动改回。")
        if not confirm(
                self, "恢复 %d 个反作弊组件" % len(targets),
                "将按停用前的记录还原以下组件的启动类型（原来在运行的会尝试重新启动）：\n\n%s\n\n"
                "若组件已被游戏更新 / 重装（服务镜像路径变了），会自动跳过并提示，"
                "不会把旧记录套到新组件上。\n"
                "引导启动类的内核驱动可能需要重启后生效。"
                % "\n".join("· " + n for n in targets[:14])):
            return
        batch_run(self, [(n, (lambda n=n: S.anticheat_restore(n))) for n in targets],
                  "恢复反作弊", on_done=lambda res: self._after_ac_many(res, "恢复"))

    def _after_ac_many(self, res, act):
        self.reload()
        okn = sum(1 for _n, ok, _m in res if ok)
        fails = [(n, m) for n, ok, m in res if not ok]
        lines = ["成功 %d / %d 项" % (okn, len(res)), ""]
        for n, ok, m in res:
            lines.append("%s %s%s" % ("✓" if ok else "✗", n, ("：" + m) if m else ""))
        title = ("已%s %d 项" % (act, okn)) if not fails else ("部分%s未成功" % act)
        (warn(self, title, "\n".join(lines)) if fails
         else info(self, title, "\n".join(lines)))
