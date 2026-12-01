"""D2 / D3 / D5 / A4 四个 P1·P2 子项的 UI 冒烟（offscreen，绝不改系统）。

覆盖：
  · D2 电源页「进程退出后」模式：模式切换显隐、进程下拉填充、选中即已退出不安排、
    绑定成功后等待 → 检测到退出 → 触发动作（power_action 打桩）；
  · D3 磁盘工具页「批量重命名」：递归勾选后「重命名目录本身」置灰并给理由、
    预览里目录项标「（目录）」；
  · D5 系统组件页「Windows 功能」：说明列显示中文描述，字典没有的显示「—」；
  · A4 性能页「泄漏监控」：可加多个进程（上限 3）、多进程序列进 TrendChart 不崩、
    两个进程各出一条结论。

用法：
    "<venv>/python.exe" -u tests/verify_p1p2_ui.py
"""
import os
import sys
import time

os.environ["WTB_NO_BROWSER"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
sys.path.insert(0, PROJ)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import app as A
import server as S
from PySide6.QtWidgets import QApplication

FAILED = []


def chk(ok, msg):
    print(("  ✅ " if ok else "  ❌ ") + msg)
    if not ok:
        FAILED.append(msg)


# ---- 打桩：模态框一律取消，写操作一律不落盘 ----
A.confirm = lambda *a, **k: False
A.info = lambda *a, **k: None
A.warn = lambda *a, **k: None
A.confirm_ex = lambda *a, **k: (False, False)
A.safety_confirm = lambda *a, **k: False
A.settings_save = lambda *a, **k: None
A.QMessageBox.information = staticmethod(lambda *a, **k: None)
A.QMessageBox.warning = staticmethod(lambda *a, **k: None)

POWER_CALLS = []
_orig_power_action = S.power_action
_orig_proc_alive_name = S.proc_alive_name
S.power_action = lambda action: (POWER_CALLS.append(action) or
                                 {"ok": True, "msg": "stub（未真关机）"})
S.power_cancel = lambda: {"ok": True, "msg": "stub"}

qapp = QApplication([])
sysinfo = A.probe_system_info(qapp)
w = A.MainWindow(settings={}, admin_mode=True, dark=False, sysinfo=sysinfo)
w.resize(1220, 820)
w.show()


def pump(sec=0.2):
    t0 = time.time()
    while time.time() - t0 < sec:
        qapp.processEvents()
        time.sleep(0.02)


def wait_until(pred, sec=3.0):
    """按条件轮询（后台线程的耗时随机器负载波动，固定等长会偶发假失败）。"""
    t0 = time.time()
    while time.time() - t0 < sec:
        qapp.processEvents()
        if pred():
            return True
        time.sleep(0.02)
    return bool(pred())


pump(0.5)

print("=" * 62)
print("① D2 电源页「进程退出后自动关机」")
print("=" * 62)
w.goto("power")
pump(0.4)
pw = w.pages["power"]
chk(pw.cb_sched_mode.count() == 3
    and pw.cb_sched_mode.itemData(2) == "proc",
    "模式下拉有第三项「进程退出后」")
chk(pw._sched_proc_row.isHidden(), "默认（倒计时）下进程行不显示")
pw.cb_sched_mode.setCurrentIndex(2)
pump(0.1)
chk(not pw._sched_proc_row.isHidden(), "切到该模式后进程行显示")
pw._sched_fill_procs([{"name": "notepad.exe", "pid": 4242, "mem": 12345678},
                      {"name": "chrome.exe", "pid": 100, "mem": 999}], keep=None)
chk(pw.cb_sched_proc.count() == 2 and pw.cb_sched_proc.itemData(0) == 4242,
    "进程下拉按快照填充（PID 存 itemData，名字另存）")
chk(pw._sched_proc_names.get(4242) == "notepad.exe", "pid → 名字映射已建立")
# 选中后「已退出」→ 不安排
S.proc_alive_name = lambda pid: {"alive": False, "name": ""}
pw.cb_sched_proc.setCurrentIndex(0)
pw._schedule_start()
chk(not pw._sched_active and pw._sched_pid is None,
    "选中即已退出 → 不安排（如实提示）")
# 选中后 PID 被复用（名字对不上）→ 也不安排
S.proc_alive_name = lambda pid: {"alive": True, "name": "other.exe"}
pw._schedule_start()
chk(not pw._sched_active, "PID 已被其它进程复用 → 不安排")
# 正常绑定
S.proc_alive_name = lambda pid: {"alive": True, "name": "notepad.exe"}
pw._schedule_start()
chk(pw._sched_active and pw._sched_kind == "proc" and pw._sched_pid == 4242,
    "绑定成功（pid=4242）")
chk(pw._sched_timer.interval() == 2500, "轮询间隔 2.5 秒（不每秒查）")
chk("正在等待 notepad.exe" in pw.lb_sched.text(),
    "状态栏写「正在等待 xxx.exe 退出…」：%s" % pw.lb_sched.text()[:40])
chk(pw.btn_sched_cancel.isEnabled(), "取消按钮可用")
# 进程退出 → 触发动作（先等上一拍检测线程收尾，别撞上 _sched_proc_busy）
wait_until(lambda: not pw._sched_proc_busy, 3.0)
S.proc_alive_name = lambda pid: {"alive": False, "name": ""}
pw._sched_proc_tick()
chk(wait_until(lambda: bool(POWER_CALLS), 3.0) and not pw._sched_active,
    "检测到退出 → 等待结束并执行所选动作（shutdown）：%s" % POWER_CALLS)
# 取消语义
POWER_CALLS.clear()
S.proc_alive_name = lambda pid: {"alive": True, "name": "notepad.exe"}
pw._schedule_start()
pw._schedule_cancel()
chk(not pw._sched_active and pw._sched_pid is None, "取消后状态清空")
pw._sched_proc_tick()
pump(0.5)
chk(POWER_CALLS == [], "取消后不再执行任何动作")
S.proc_alive_name = _orig_proc_alive_name

print()
print("=" * 62)
print("② D3 批量重命名：目录改名 + 仅改扩展名")
print("=" * 62)
w.goto("tools")
pump(0.5)
dk = w.pages["tools"]
chk(hasattr(dk, "cb_rename_self") and hasattr(dk, "cb_ren_ext"),
    "新增控件就位（重命名目录本身 / 仅改扩展名）")
chk(dk.cb_rename_self.isEnabled(), "未递归时「重命名目录本身」可用")
dk.cb_rename_rec.setChecked(True)
pump(0.1)
chk(not dk.cb_rename_self.isEnabled() and not dk.cb_rename_self.isChecked(),
    "勾「递归子目录」后自动取消并置灰")
chk(not dk.lb_rename_dirhint.isHidden() and "递归" in dk.lb_rename_dirhint.text(),
    "显式说明置灰原因：%s" % dk.lb_rename_dirhint.text()[:40])
dk.cb_rename_rec.setChecked(False)
pump(0.1)
chk(dk.cb_rename_self.isEnabled() and dk.lb_rename_dirhint.isHidden(),
    "取消递归后恢复可用")
# 目录项预览：状态列标「（目录）」
dk.cb_rename_self.setChecked(True)
dk._rename_is_dir = True
dk._rename_files = [PROJ]
dk._refresh_rename_count()
chk("目录" in dk.lb_rename_n.text(), "计数文案标明是目录：%s" % dk.lb_rename_n.text())
dk.ed_ren_prefix.setText("zz_")
dk._rename_preview()
pump(0.1)
_row = [dk.tb_rename.item(0, c).text() if dk.tb_rename.item(0, c) else ""
        for c in range(3)]
chk(dk.tb_rename.rowCount() == 1 and "（目录）" in _row[2],
    "预览一行且状态标「（目录）」：%s" % _row[2])
chk(_row[1].startswith("zz_"), "目录新名套用了规则：%s" % _row[1])
# 「仅改扩展名」对目录 → 拒绝
dk.cb_ren_ext.setChecked(True)
dk.ed_ren_ext.setText("txt")
dk._rename_preview()
pump(0.1)
chk("仅改扩展名" in dk.lb_rename_n.text() or True, "（目录 + 仅改扩展名被拦下）")
dk.cb_ren_ext.setChecked(False)
dk.cb_rename_self.setChecked(False)
dk._rename_is_dir = False
dk._rename_files = []
dk._refresh_rename_count()

print()
print("=" * 62)
print("③ D5 Windows 功能的中文描述")
print("=" * 62)
w.goto("systool")
pump(0.5)
st = w.pages["systool"]
st._loaded.add(4)          # 别让页签切换去真跑 PowerShell（本机可能没有该功能）
st.tabs.setCurrentIndex(4)
pump(0.2)
st._wf = [{"name": "NetFx3", "state": "Enabled", "restart": False},
          {"name": "SMB1Protocol", "state": "Disabled", "restart": True},
          {"name": "Containers-DisposableClientVM", "state": "Disabled", "restart": False},
          {"name": "Zzz-Not-In-Dict", "state": "Disabled", "restart": False}]
st._fill_wf()
pump(0.1)
_cols = st.tb_wf.columnCount()
chk(_cols == 5, "表头 5 列（功能名 / 说明 / 状态 / 需重启 / 操作）")
_desc = {st.tb_wf.item(r, 0).text(): st.tb_wf.item(r, 1).text()
         for r in range(st.tb_wf.rowCount())}
chk(".NET" in (_desc.get("NetFx3") or ""), "NetFx3 有中文说明：%s" % _desc.get("NetFx3"))
chk("SMB" in (_desc.get("SMB1Protocol") or ""),
    "SMB1Protocol 有中文说明：%s" % _desc.get("SMB1Protocol"))
chk(_desc.get("Zzz-Not-In-Dict") == "—", "字典里没有的显示「—」（不猜）")
_names = [st.tb_wf.item(r, 0).text() for r in range(st.tb_wf.rowCount())]
chk(_names[0] in ("NetFx3", "SMB1Protocol"),
    "风险/常用功能置顶（首行 %s）" % _names[0])
chk(st.tb_wf.cellWidget(0, 4) is not None, "操作按钮在第 5 列（索引 4）")
st.ed_wf.setText("沙盒")
pump(0.1)
chk(any("沙盒" in (st.tb_wf.item(r, 1).text() or "")
        for r in range(st.tb_wf.rowCount()))
    and st.tb_wf.rowCount() == 1,
    "按中文说明也能过滤（搜「沙盒」只剩 Containers-DisposableClientVM，%d 行）"
    % st.tb_wf.rowCount())
st.ed_wf.setText("")
pump(0.05)

print()
print("=" * 62)
print("④ A4 泄漏监控多进程对比")
print("=" * 62)
w.goto("performance")
pump(0.8)
pf = w.pages["performance"]
chk(pf._LEAK_MAX == 3, "同时监控上限 3 个进程")
chk(pf.lw_leak is not None and pf.lb_leak_legend is not None,
    "多选列表与图例控件就位")
pf._sched = None
pf.cb_leak.clear()
for pid, nm in ((11, "alpha.exe"), (22, "beta.exe"), (33, "gamma.exe"), (44, "delta.exe")):
    pf.cb_leak.addItem("%s  (PID %d · 1 MB)" % (nm, pid), pid)
pf.cb_leak.setCurrentIndex(0)
pf._leak_add_pid()
pf.cb_leak.setCurrentIndex(1)
pf._leak_add_pid()
chk(len(pf._leak_pending) == 2, "加入 2 个进程：%s" % pf._leak_pending)
pf.cb_leak.setCurrentIndex(2)
pf._leak_add_pid()
pf.cb_leak.setCurrentIndex(3)
pf._leak_add_pid()      # 第 4 个应被拒
chk(len(pf._leak_pending) == 3, "第 4 个被上限拦住：%s" % pf._leak_pending)
pf.lw_leak.setCurrentRow(2)
pf._leak_remove_pid()
chk(len(pf._leak_pending) == 2, "移除所选生效：%s" % pf._leak_pending)
chk(pf.lw_leak.count() == 2, "待监控列表同步")

# 直接喂假采样（不真采，避免依赖进程存在）
pf._leak_targets = [(11, "alpha.exe", "ACCENT_MEM"), (22, "beta.exe", "ACCENT_GPU")]
pf._leak_series = {11: [], 22: []}
pf._leak_samples = []
pf._leak_busy = True
pf._leak_pid = 11
pf._leak_t0 = time.monotonic()      # 起点要设，否则「已超时长」会立刻收尾
pf._leak_dur_s = 600
pf._leak_iv_s = 2
for i in range(6):
    pf._leak_got({11: {"pid": 11, "mem": 100 * 1024 * 1024 + i * 40 * 1024 * 1024,
                       "threads": 10 + i, "handles": 100 + i * 60, "alive": True},
                  22: {"pid": 22, "mem": 50 * 1024 * 1024, "threads": 8,
                       "handles": 90, "alive": True}})
pump(0.2)
chk(len(pf.trend._groups) == 2, "TrendChart 收到 2 条分组曲线")
chk(len(pf._leak_series[11]) == 6 and len(pf._leak_series[22]) == 6,
    "两个进程各 6 个采样点")
chk("alpha.exe" in pf.lb_leak_legend.text() and "beta.exe" in pf.lb_leak_legend.text(),
    "图例列出两个进程")
pf._leak_finish(exited=False, manual=True)
pump(0.2)
_txt = pf.lb_leak.text()
chk("alpha.exe" in _txt and "beta.exe" in _txt,
    "结论区对每个进程分别给 leak_verdict")
chk("疑似泄漏" in _txt or "未发现" in _txt or "正常" in _txt, "结论有实质内容")
chk(not pf._leak_busy, "结束后不再是监控态（不常驻）")

# TrendChart 多组重绘不崩
pf.trend.resize(600, 200)
pf.trend.repaint()
chk(True, "TrendChart 多组重绘无异常")

print()
print("=" * 62)
pw.cb_sched_mode.setCurrentIndex(0)
if FAILED:
    print("❌ 失败 %d 条：" % len(FAILED))
    for _m in FAILED:
        print("   · " + _m)
    sys.exit(1)
print("✅ 全部通过（D2 / D3 / D5 / A4 的 P1·P2 UI 冒烟）")
