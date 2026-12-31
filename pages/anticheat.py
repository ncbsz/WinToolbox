# -*- coding: utf-8 -*-
"""反作弊服务页面：识别、停用 / 恢复游戏反作弊服务与内核驱动（可逆）。

思路参考开源项目 anticheat-switchboard（MIT）：只用 Windows SCM 标准接口
（sc stop / sc config），不删服务、不删文件、不改驱动、不绕过保护；改动前
把原始启动类型 / 延迟自启 / 运行状态记入自有快照，可一键还原；引导启动的
驱动只读（请走官方退出 / 卸载流程）。
"""

import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QLabel, QCheckBox,
                               QTableWidgetItem)

import server as S
from ui_base import (Page, Tasks, warn, info, confirm, batch_run, copy_text,
                     attach_reveal, attach_row_menu, reveal_in_explorer)
from ui_kit import btn, card, notice, pill, make_table, select_all_button, fmt_bytes


class AntiCheatPage(Page):
    title = "反作弊"

    def __init__(self, win):
        super().__init__(win)
        self.ac_rows = []
        self.q_rows = []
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
                             min_widths={0: 34, 1: 84, 2: 122, 3: 64, 4: 92, 5: 68, 6: 76})
        self.t4.set_empty_text("未检测到已安装的反作弊组件（EAC / BattlEye / Vanguard / ACE 等）")
        attach_reveal(self.t4, self._reveal)
        attach_row_menu(self.t4, self._row_menu)
        v.addWidget(self.t4, 1)

        b4 = QHBoxLayout()
        self.btn_ac_off = btn("关闭所选（停止+禁用）", "Danger", on_click=self.ac_disable)
        self.btn_ac_on = btn("恢复所选", on_click=self.ac_restore)
        self.btn_ac_uninstall = btn("彻底卸载（删服务+文件）", "Danger",
                                    on_click=self.ac_uninstall,
                                    tip="删除已核验组件所属厂商的服务注册表键（先 .reg 备份），"
                                        "并把驱动 / 程序文件与专属目录移入隔离区（不永久删除）")
        for _b in (self.btn_ac_off, self.btn_ac_on, self.btn_ac_uninstall):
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

        # ---- 卸载隔离区（彻底卸载移出来的旧驱动文件，可在此检查并永久删除）----
        qf, qv = card("卸载隔离区")
        _qhint = QLabel(
            "「彻底卸载」移入这里的旧驱动文件默认保留（不自动销毁）：确认不需要可勾选永久删除；"
            "误删想找回可点「还原所选」放回原位置。删除隔离区不影响以后重装：下次启动使用 ACE 等"
            "反作弊的游戏 / 平台时，会像首次安装一样自动重新安装反作弊组件。")
        _qhint.setObjectName("Muted")
        _qhint.setWordWrap(True)
        qv.addWidget(_qhint)
        self.tq = make_table(["", "时间", "隔离内容", "大小"], sortable=False,
                             fit_cols=False,
                             min_widths={0: 34, 1: 130, 2: 280, 3: 72})
        self.tq.set_empty_text("隔离区为空（没有待处理的卸载隔离文件）")
        self.tq.setMinimumHeight(96)
        self.tq.setMaximumHeight(150)
        qv.addWidget(self.tq)
        qb = QHBoxLayout()
        qb.setSpacing(8)
        self.btn_q_del = btn("永久删除所选隔离项", "Danger", on_click=self.q_delete,
                             tip="永久删除隔离区里的旧驱动文件与同批次服务键备份（不可恢复）；"
                                 "不影响以后重新安装反作弊")
        qb.addWidget(self.btn_q_del)
        self.btn_q_restore = btn("还原所选隔离项", "Primary", on_click=self.q_restore,
                                 tip="把所选隔离批次的文件放回原始位置（误删退路）；"
                                     "服务键由游戏 / 平台重装时重建")
        qb.addWidget(self.btn_q_restore)
        self.btn_q_open = btn("打开隔离区文件夹", on_click=self.q_open)
        qb.addWidget(self.btn_q_open)
        self.btn_q_all = select_all_button(self.tq)
        qb.addWidget(self.btn_q_all)
        qb.addStretch(1)
        self.q_sum = pill("0 批 · 0 B", "")
        qb.addWidget(self.q_sum)
        qv.addLayout(qb)
        root.addWidget(qf)

        self.lb_guide = QLabel(
            "每次停用前都会把原始启动类型、延迟自启与运行状态写入记录"
            "（WinToolbox_Data\\state\\anticheat_snapshot.json），"
            "随时可点「恢复所选」还原；停用记录也会出现在撤销中心。"
            "「彻底卸载（删服务+文件）」会按厂商族删除已核验组件的服务注册表键"
            "（先导出 .reg 备份），并把驱动 / 程序文件与专属目录移入隔离区"
            "（WinToolbox_Data\\state\\anticheat_quarantine\\<时间>，不永久销毁，可手工移回）；"
            "不动游戏本体与共享平台目录。本页不对反作弊做限速 / 注入等操作"
            "（那会被部分反作弊判定为修改客户端）。右键行可定位文件夹 / 复制路径 / 单独卸载。")
        self.lb_guide.setObjectName("Muted")
        self.lb_guide.setWordWrap(True)
        root.addWidget(self.lb_guide)

    # ---------- 生命周期 ----------
    def refresh(self):
        self.btn_scan.setEnabled(False)
        self._load_quar()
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
        self._apply_widths()
        QTimer.singleShot(120, self._apply_widths)
        txt = "%d 项" % len(lst)
        self.ac_n.setText(txt)
        self.ac_n2.setText(txt)
        b = getattr(self, "btn_ac_all", None)
        if b is not None:
            b._refresh()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self._apply_widths)
        if getattr(self, "tq", None) is not None:
            QTimer.singleShot(0, self._apply_quar_widths)

    def _apply_widths(self):
        try:
            t = self.t4
            vb = t.verticalScrollBar()
            u = max(420, (t.viewport().width() or 760)
                    - (max(10, vb.sizeHint().width()) if vb.isVisible() else 0))
            t.horizontalHeader().setStretchLastSection(False)
            ws = [34, max(84, int(u * 0.115)), max(118, int(u * 0.19)),
                  max(62, int(u * 0.085)), max(90, int(u * 0.115)),
                  max(66, int(u * 0.08)), max(76, int(u * 0.095))]
            for c, w in enumerate(ws):
                t.setColumnWidth(c, w)
            t.setColumnWidth(7, max(150, u - sum(ws)))
        except RuntimeError:
            return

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

    def _ac_selected_names(self):
        """本次操作的目标组件：优先取左侧勾选的项；一项都没勾时，退回表格
        当前高亮选中的行（用户习惯「点一行再点按钮」，不能只认复选框 —— 之前
        选中行点「彻底卸载」会弹「请先勾选…」，被吐槽过）。"""
        names = self._ac_checked()
        if names:
            return names
        rows = set()
        try:
            sm = self.t4.selectionModel()
            if sm is not None:
                rows = {ix.row() for ix in sm.selectedIndexes()}
        except Exception:
            rows = set()
        if not rows:
            r = self.t4.currentRow()
            if r >= 0:
                rows = {r}
        out = []
        for r in sorted(rows):
            it = self.t4.item(r, 0)
            nm = it.data(Qt.UserRole) if it is not None else None
            if nm and nm not in out:
                out.append(nm)
        return out

    # ---------- 停用 / 恢复 ----------
    def ac_disable(self):
        """停止所选反作弊组件并禁止开机自启（先记原始状态，可还原）。"""
        if not self.win.admin_mode:
            return self._need_admin()
        names = self._ac_selected_names()
        if not names:
            return info(self, "请先选中要停用的反作弊组件。",
                        "勾选左侧复选框，或直接点选一行，再点「关闭所选」。"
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
        names = self._ac_selected_names()
        if not names:
            return info(self, "请先选中要恢复的反作弊组件。",
                        "勾选左侧复选框，或直接点选一行，再点「恢复所选」。")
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

    # ---------- 行右键 / 定位 ----------
    def _reveal(self, table, row):
        it = table.item(row, 0)
        nm = it.data(Qt.UserRole) if it is not None else None
        x = self._ac_by_name(nm) if nm else None
        if not x:
            return ""
        p = x.get("image_path") or ""
        return p if (p and os.path.exists(p)) else ""

    def _row_menu(self, menu, table, row):
        it = table.item(row, 0)
        nm = it.data(Qt.UserRole) if it is not None else None
        if not nm:
            return
        x = self._ac_by_name(nm) or {}
        a_un = menu.addAction("彻底卸载此组件（删服务+文件）…")
        a_un.setEnabled(self.win.admin_mode and bool(x.get("identity_ok")))
        a_un.triggered.connect(lambda _=False, n=nm: self.ac_uninstall([n]))
        a2 = menu.addAction("复制服务名")
        a2.triggered.connect(lambda _=False, n=nm: copy_text(str(n)))
        a3 = menu.addAction("复制镜像路径")
        p = x.get("image_path") or ""
        a3.setEnabled(bool(p))
        a3.triggered.connect(lambda _=False, pp=p: copy_text(pp))

    # ---------- 彻底卸载（按厂商族删服务键 + 隔离文件/目录） ----------
    def ac_uninstall(self, names=None):
        if not self.win.admin_mode:
            return self._need_admin()
        names = list(names or self._ac_selected_names())
        if not names:
            return info(self, "请先选中要卸载的反作弊组件。",
                        "勾选左侧复选框，或直接点选一行，再点「彻底卸载」。"
                        "右键行也有「彻底卸载此组件」入口。")
        try:
            plan = S.anticheat_uninstall_plan(names, rows=self.ac_rows)
        except Exception as e:
            return warn(self, "生成卸载计划失败", "%r" % e)
        items = plan.get("items") or []
        if not items:
            return info(self, "没有可卸载的服务 / 文件",
                        "所选组件没有对应的服务键或已知文件。")
        lines = []
        svcs = [x for x in items if x.get("kind") == "service"]
        files = [x for x in items if x.get("kind") == "file"]
        dirs = [x for x in items if x.get("kind") == "dir"]
        lines.append("厂商：%s" % " / ".join(plan.get("vendors") or []))
        lines.append("服务注册表键：%d 个（先导出 .reg 备份再删）" % len(svcs))
        for x in svcs[:12]:
            lines.append("  · %s" % x["target"])
        if len(svcs) > 12:
            lines.append("  … 另有 %d 个" % (len(svcs) - 12))
        lines.append("文件：%d 个；目录：%d 个（总 %.1f MB，移入隔离区、不永久删除）"
                     % (len(files), len(dirs),
                        sum(int(x.get("size") or 0) for x in files + dirs) / 1048576.0))
        _procs = list(plan.get("procs") or [])
        if _procs:
            lines.append("会先结束关联进程：%s" % " / ".join(_procs))
        for x in (files + dirs)[:12]:
            lines.append("  · [%s] %s" % ("目录" if x["kind"] == "dir" else "文件",
                                          x["target"]))
        if len(files) + len(dirs) > 12:
            lines.append("  … 另有 %d 项" % (len(files) + len(dirs) - 12))
        text = ("将彻底卸载以下已核验的反作弊组件（按厂商族）：\n\n"
                + "\n".join(lines)
                + "\n\n说明：\n"
                "· 需要管理员权限；身份核验未通过的组件会被拒绝。\n"
                "· 流程：结束关联进程 → 停服务 → 服务键 .reg 备份后 sc delete（SCM 标准删除）"
                "→ 文件 / 目录移入隔离区 → 逐项回读复核。\n"
                "· 内核驱动被占用时服务会被系统标记为「重启后删除」，文件也标「需重启后生效」；"
                "重启后再点一次「彻底卸载」即可清理残余。\n"
                "· 不动游戏本体与共享平台目录（如完美世界竞技平台目录只移走 MessageTransfer.sys）。\n"
                "· 游戏 / 平台下次启动时可能重新安装反作弊组件。\n"
                "· 隔离区：WinToolbox_Data\\state\\anticheat_quarantine\\<时间>，可手工移回。\n\n"
                "确定继续？")
        if not confirm(self, "彻底卸载 %d 项反作弊组件" % len(names), text, danger=True):
            return
        self.btn_ac_uninstall.setEnabled(False)
        self.win.busy("正在卸载反作弊组件…")
        Tasks.run(self, lambda: S.anticheat_uninstall(names, rows=self.ac_rows),
                  self._uninstall_done,
                  on_fail=lambda m: self._ac_fail("卸载", m))

    def _uninstall_done(self, res):
        self.win.idle()
        self.btn_ac_uninstall.setEnabled(self.win.admin_mode)
        res = res or {}
        lines = []
        for r in res.get("results") or []:
            mark = "✓" if r.get("ok") else "✗"
            if r.get("pending"):
                mark = "…"
            lines.append("%s [%s] %s —— %s"
                         % (mark,
                            {"service": "服务键", "file": "文件", "dir": "目录",
                             "proc": "进程"}.get(r.get("kind"), r.get("kind") or ""),
                            r.get("target") or "", r.get("note") or ""))
        _pend = list(res.get("pending") or [])
        _rem = list(res.get("remaining") or [])
        if _pend:
            lines.append("")
            lines.append("需重启后生效 %d 项（重启后再点一次「彻底卸载」清理残余）：" % len(_pend))
            lines += ["  … %s" % x for x in _pend[:12]]
        if _rem:
            lines.append("")
            lines.append("复核仍残留 %d 项：" % len(_rem))
            lines += ["  · %s" % x for x in _rem[:12]]
        body = (res.get("msg") or "已处理") + ("\n\n" + "\n".join(lines[:42])
                                              if lines else "")
        if res.get("ok"):
            info(self, "卸载完成", body)
        else:
            warn(self, "卸载未全部成功", body)
        self.reload()

    def _ac_fail(self, act, m):
        self.win.idle()
        self.btn_ac_uninstall.setEnabled(self.win.admin_mode)
        warn(self, "%s失败" % act, str(m))


    # ---------- 卸载隔离区：列出 / 永久删除 / 打开 ----------
    def _load_quar(self):
        try:
            rows = S.anticheat_quarantine_list() or []
        except Exception:
            rows = []
        self.q_rows = rows
        self._paint_quar()

    def _paint_quar(self):
        t = getattr(self, "tq", None)
        if t is None:
            return
        rows = list(getattr(self, "q_rows", []) or [])
        t.setRowCount(0)
        for x in rows:
            i = t.rowCount()
            t.insertRow(i)
            cb = QTableWidgetItem()
            cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            cb.setCheckState(Qt.Unchecked)
            cb.setData(Qt.UserRole, x.get("name") or "")
            cb.setToolTip("勾选后点「永久删除所选隔离项」")
            t.setItem(i, 0, cb)
            names = [os.path.basename(f.get("name") or "")
                     for f in (x.get("files") or [])]
            short = "、".join(names[:6])
            if len(names) > 6:
                short += " 等 %d 个文件" % len(names)
            vals = [x.get("when") or x.get("name") or "",
                    "%d 个文件：%s" % (int(x.get("count") or 0), short or "（空）"),
                    fmt_bytes(x.get("bytes") or 0)]
            for col, val in enumerate(vals, start=1):
                it = QTableWidgetItem(str(val))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip(str(val))
                t.setItem(i, col, it)
            t.setRowHeight(i, 30)
        total_b = sum(int(x.get("bytes") or 0) for x in rows)
        self.q_sum.setText("%d 批 · %s" % (len(rows), fmt_bytes(total_b)))
        self._apply_quar_widths()
        b = getattr(self, "btn_q_all", None)
        if b is not None:
            try:
                b._refresh()
            except Exception:
                pass

    def _apply_quar_widths(self):
        try:
            t = self.tq
            vb = t.verticalScrollBar()
            u = max(360, (t.viewport().width() or 700)
                    - (max(10, vb.sizeHint().width()) if vb.isVisible() else 0))
            t.horizontalHeader().setStretchLastSection(False)
            ws = [34, max(120, int(u * 0.22)), max(160, int(u * 0.55))]
            for c, w in enumerate(ws):
                t.setColumnWidth(c, w)
            t.setColumnWidth(3, max(70, u - sum(ws)))
        except RuntimeError:
            return

    def _q_checked(self):
        out = []
        t = getattr(self, "tq", None)
        if t is None:
            return out
        for r in range(t.rowCount()):
            it = t.item(r, 0)
            if it is not None and (it.flags() & Qt.ItemIsUserCheckable) \
                    and it.checkState() == Qt.Checked:
                nm = it.data(Qt.UserRole)
                if nm:
                    out.append(nm)
        return out

    def q_delete(self):
        names = self._q_checked()
        if not names:
            return info(self, "请先勾选要删除的隔离项",
                        "在隔离区表格左侧勾选要永久删除的批次（可先点「全选」），"
                        "再点「永久删除所选隔离项」。")
        by = {x.get("name"): x for x in (getattr(self, "q_rows", []) or [])}
        lines = []
        for nm in names:
            x = by.get(nm) or {}
            fs = "、".join(os.path.basename(f.get("name") or "")
                          for f in (x.get("files") or [])[:6]) or "（空）"
            lines.append("· %s —— %d 个文件 %s（%s）"
                         % (x.get("when") or nm, int(x.get("count") or 0),
                            fmt_bytes(x.get("bytes") or 0), fs))
        text = ("将永久删除以下隔离批次（不可恢复；同批次的服务键 .reg 备份一并删除）：\n\n"
                + "\n".join(lines[:12])
                + "\n\n注意：只删隔离区里的旧驱动文件与对应备份，不动系统里其它东西。"
                  "删除后不影响以后重装：下次启动使用 ACE 等反作弊的游戏 / 平台时，"
                  "会像首次安装一样自动重新安装反作弊组件。\n\n确定永久删除？")
        if not confirm(self, "永久删除隔离项", text, danger=True):
            return
        self.btn_q_del.setEnabled(False)
        self.win.busy("正在删除隔离项…")
        Tasks.run(self, lambda: S.anticheat_quarantine_delete(names),
                  self._q_delete_done,
                  on_fail=lambda m: self._q_fail(m))

    def _q_delete_done(self, res):
        self.win.idle()
        self.btn_q_del.setEnabled(True)
        res = res or {}
        lines = []
        for r in res.get("results") or []:
            lines.append("%s %s —— %s"
                         % ("✓" if r.get("ok") else "✗",
                            r.get("name") or "", r.get("note") or ""))
        body = (res.get("msg") or "已处理") + ("\n\n" + "\n".join(lines[:20])
                                              if lines else "")
        if res.get("ok"):
            info(self, "已删除隔离项", body)
        else:
            warn(self, "隔离项未全部删除", body)
        self._load_quar()

    def _q_fail(self, m):
        self.win.idle()
        self.btn_q_del.setEnabled(True)
        warn(self, "删除隔离项失败", str(m))

    def q_restore(self):
        names = self._q_checked()
        if not names:
            return info(self, "请先勾选要还原的隔离项",
                        "在隔离区表格左侧勾选要还原的批次（可先点「全选」），"
                        "再点「还原所选隔离项」。")
        by = {x.get("name"): x for x in (getattr(self, "q_rows", []) or [])}
        lines = []
        for nm in names:
            x = by.get(nm) or {}
            fs = "、".join(os.path.basename(f.get("name") or "")
                          for f in (x.get("files") or [])[:6]) or "（空）"
            lines.append("· %s —— %d 个文件 %s（%s）"
                         % (x.get("when") or nm, int(x.get("count") or 0),
                            fmt_bytes(x.get("bytes") or 0), fs))
        text = ("将把以下隔离批次的文件放回原始位置（误删退路）：\n\n"
                + "\n".join(lines[:12])
                + "\n\n注意：\n· 原位置已有文件时自动跳过（不覆盖）；\n"
                  "· 服务键 .reg 备份会保留（服务由游戏 / 平台重装时自动重建）；\n"
                  "· 还原需要管理员权限。\n\n确定还原？")
        if not confirm(self, "还原隔离项", text):
            return
        self.btn_q_restore.setEnabled(False)
        self.win.busy("正在还原隔离项…")
        Tasks.run(self, lambda: S.anticheat_quarantine_restore(names),
                  self._q_restore_done,
                  on_fail=lambda m: self._q_restore_fail(m))

    def _q_restore_done(self, res):
        self.win.idle()
        self.btn_q_restore.setEnabled(True)
        res = res or {}
        lines = []
        for r in res.get("results") or []:
            lines.append("%s %s —— %s"
                         % ("✓" if r.get("ok") else "✗",
                            r.get("name") or "", r.get("note") or ""))
        body = (res.get("msg") or "已处理") + ("\n\n" + "\n".join(lines[:20])
                                              if lines else "")
        if res.get("ok"):
            info(self, "已还原隔离项", body)
        else:
            warn(self, "隔离项未全部还原", body)
        self._load_quar()

    def _q_restore_fail(self, m):
        self.win.idle()
        self.btn_q_restore.setEnabled(True)
        warn(self, "还原隔离项失败", str(m))

    def q_open(self):
        p = getattr(S, "ANTICHEAT_QUAR_ROOT", "") or ""
        if not p:
            return info(self, "找不到隔离区路径")
        try:
            os.makedirs(p, exist_ok=True)
        except OSError:
            pass
        if not reveal_in_explorer(p):
            info(self, "打开隔离区文件夹失败", p)
