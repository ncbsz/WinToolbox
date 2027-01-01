# -*- coding: utf-8 -*-
"""注册表清理（无效项）：选择预设「推荐清理 / 全部」+ 截断提示 定向冒烟。

历史：本文件早期测的是「分类多选过滤 MultiPick」；该功能已按用户要求整体移除
（注册表清理只剩「一键扫描 / 一键清理」）。2027-01-01 改写为当前 UI 的冒烟：
  · 旧的分类筛选控件不存在（不留两处入口）
  · 结果区有「推荐清理 / 全部」两个预设按钮，扫描前禁用
  · 推荐清理 = 非低置信且未受保护；全部 = 勾上所有可勾行（含低置信/受保护），
    汇总写明「含低置信 N 项」与「受保护 N 项清理时跳过」
  · 勾选状态回写 self.issues（排序后不串行，UserRole 存整数下标）
  · 截断 / 枚举被上限卡住 → 如实提示；无截断 → 隐藏
  · 全程只操作内存里的假数据，不调扫描 / 清理、不写注册表
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "windows")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt                                # noqa: E402
from PySide6.QtWidgets import QApplication                   # noqa: E402
import app as A                                              # noqa: E402

A.settings_save = lambda *a, **k: None
qapp = QApplication.instance() or QApplication(sys.argv)
OK, FAIL = 0, []


def chk(cond, label):
    global OK
    if cond:
        OK += 1
        print("  ok  %s" % label)
    else:
        FAIL.append(label)
        print("  FAIL %s" % label)


win = A.MainWindow(admin_mode=True, dark=False, sysinfo=None)
# regtool 是惰性加载页：直接实例化（不走 goto，避免 goto 触发 refresh 清空数据）
reg = win._resolve_page_cls("regtool")(win)

print("[1] 旧的分类筛选入口已移除")
chk(not hasattr(reg, "mp_issue_cat") and not hasattr(reg, "cb_issue_cat")
    and not hasattr(reg, "issue_cats"),
    "分类多选 / 单选 / 勾选框都不存在（只剩一键扫描 + 一键清理）")

print()
print("[2] 预设按钮：未扫描时禁用")
chk(reg.btn_issue_rec.text() == "推荐清理" and reg.btn_issue_all.text() == "全部",
    "两个预设按钮文案正确")
chk(not reg.btn_issue_rec.isEnabled() and not reg.btn_issue_all.isEnabled(),
    "没有结果时「推荐清理 / 全部」禁用")

print()
print("[3] 灌入假数据（普通 / 低置信 / 受保护）")
reg.issues = [
    {"hive": "HKLM", "path": "\\A1", "value": "", "kind": "invalid_com_server",
     "cat": "com_server", "why": "文件丢失", "weak": False, "_checked": True},
    {"hive": "HKLM", "path": "\\A2", "value": "", "kind": "invalid_firewall",
     "cat": "firewall", "why": "程序不存在", "weak": True, "_checked": False},
    {"hive": "HKLM", "path": "\\A3", "value": "", "kind": "invalid_com_server",
     "cat": "com_server", "why": "系统保护", "weak": True, "protected": True,
     "_checked": False},
]
reg._render_issues()
chk(reg.btn_issue_rec.isEnabled() and reg.btn_issue_all.isEnabled(),
    "有结果后两个预设按钮启用")


def states():
    return [reg.tb_issue.item(r, 0).checkState() == Qt.Checked
            for r in range(reg.tb_issue.rowCount())]


chk(states() == [True, False, False],
    "默认勾选：普通项勾、低置信/受保护不勾（%s）" % states())
chk(reg.lb_issue.text() == "已勾选 1 项（每项先备份）",
    "底部汇总（%r）" % reg.lb_issue.text())

print()
print("[4] 全部 / 推荐清理")
reg._issue_preset("all")
chk(states() == [True, True, True], "全部：三行全勾上（%s）" % states())
chk(all(x.get("_checked") is True for x in reg.issues),
    "勾选状态回写 self.issues（排序/重建不丢）")
_s = reg.lb_issue.text()
chk("已勾选 3 项" in _s and "含低置信 2 项" in _s
    and "受保护 1 项清理时跳过" in _s,
    "汇总写明低置信与受保护跳过（%r）" % _s)
reg._issue_preset("rec")
chk(states() == [True, False, False] and reg.issues[1].get("_checked") is False
    and reg.issues[2].get("_checked") is False,
    "推荐清理：只勾非低置信、未受保护项（%s）" % states())
chk(reg.lb_issue.text() == "已勾选 1 项（每项先备份）",
    "推荐清理后汇总回到无注解（%r）" % reg.lb_issue.text())

print()
print("[5] 排序后勾选状态不串行")
reg.tb_issue.sortItems(2)        # 按「类型」列排序
QApplication.processEvents()
_ok_sort = True
for r in range(reg.tb_issue.rowCount()):
    it = reg.tb_issue.item(r, 0)
    idx = it.data(Qt.UserRole)
    if (not isinstance(idx, int)) or bool(reg.issues[idx].get("_checked")) != (
            it.checkState() == Qt.Checked):
        _ok_sort = False
chk(_ok_sort, "排序后每行勾选状态仍与 self.issues 一致（UserRole 存整数下标）")

print()
print("[6] 截断 / 枚举上限的如实提示")
reg._show_issue_trunc({"truncated": True, "total": 1200, "shown": 800, "cap": 800,
                       "enum_trunc": []})
_t = reg.lb_issue_trunc.text()
chk(not reg.lb_issue_trunc.isHidden() and "1200" in _t and "800" in _t,
    "显示上限截断会写明（%r）" % _t)
reg._show_issue_trunc({"truncated": False,
                       "enum_trunc": [{"where": "HKCR\\Interface", "cap": 50000,
                                       "total": 60000}]})
chk(not reg.lb_issue_trunc.isHidden()
    and "枚举被读取上限卡住" in reg.lb_issue_trunc.text()
    and "HKCR\\Interface" in reg.lb_issue_trunc.text(),
    "枚举阶段被上限卡住也写明（%r）" % reg.lb_issue_trunc.text())
reg._show_issue_trunc({})
chk(reg.lb_issue_trunc.isHidden(), "没有截断时隐藏提示")

print()
print("[7] refresh 清空上次结果")
reg.refresh()
chk(reg.tb_issue.rowCount() == 0, "refresh 后表格清空")

print()
print("=" * 58)
print("结果：%s（ok %d / fail %d）" % ("全通过" if not FAIL else "有失败",
                                      OK, len(FAIL)))
for f in FAIL:
    print("   -", f)

win.hide()
win.deleteLater()
from tests._hard_exit import hard_exit as _hard_exit      # noqa: E402
_hard_exit(0 if not FAIL else 1)
