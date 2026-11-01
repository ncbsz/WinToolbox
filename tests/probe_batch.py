# -*- coding: utf-8 -*-
"""「启动与服务」页多选/批量验证（**只读**，不真的启停任何东西）。

验证：
  ① 启动项/服务/任务三张表都是 ExtendedSelection（能 Ctrl/Shift 多选）
  ② 其它表格仍是单选（没被顺手改坏）
  ③ picked_keys() 在多选时返回多个 key，未选中时退回当前行
  ④ 批量入口存在（startup_switch / remove_startup / svc / task 不报错地引用 picked_keys）
"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import app as A                                                   # noqa: E402
from PySide6.QtCore import Qt, QItemSelectionModel                # noqa: E402
from PySide6.QtWidgets import QAbstractItemView, QApplication      # noqa: E402

BAD = []


def chk(cond, label):
    print(("  OK   " if cond else "  FAIL ") + label)
    if not cond:
        BAD.append(label)


qapp = QApplication.instance() or QApplication([])
A.settings_save = lambda *a, **k: None
w = A.MainWindow(settings={"close_action": "ask", "check_update": False,
                           "accent": "#2B8CFF"},
                 admin_mode=True, dark=False, sysinfo=A.probe_system_info(qapp))
w.setAttribute(Qt.WA_DontShowOnScreen, True)
w.resize(1180, 780)
w.show()


def pump(sec):
    t0 = time.time()
    while time.time() - t0 < sec:
        qapp.processEvents()
        time.sleep(0.03)


try:
    w.goto("startup")
    pump(4.0)
    page = w.pages.get("startup")
    chk(page is not None, "拿到「启动与服务」页")
    EXT = QAbstractItemView.ExtendedSelection
    SGL = QAbstractItemView.SingleSelection

    for nm, tb in (("启动项 t1", page.t1), ("服务 t2", page.t2), ("任务 t3", page.t3)):
        chk(tb.selectionMode() == EXT,
            "%s 支持多选（selectionMode=%s）" % (nm, tb.selectionMode()))

    # 别的表格不能被顺手改坏：电源页的电源计划表是单选
    w.goto("power")
    pump(2.5)
    pw = w.pages.get("power")
    if pw is not None and hasattr(pw, "pow_table"):
        chk(pw.pow_table.selectionMode() == SGL,
            "电源计划表仍是单选（multi 默认 False 生效）")

    # picked_keys 行为
    w.goto("startup")
    pump(2.5)
    page = w.pages.get("startup")
    n = page.t1.rowCount()
    chk(n > 0, "启动项表有数据（%d 行）" % n)
    page.t1.clearSelection()
    # ⚠️ 不能用 selectRow() 模拟 Ctrl 多选 —— 它等价于 ClearAndSelect，会把之前的选择清掉。
    # 真正的多选要走 selectionModel.select(..., Select | Rows)。
    sm = page.t1.selectionModel()
    md = page.t1.model()
    sm.select(md.index(0, 0),
              QItemSelectionModel.Select | QItemSelectionModel.Rows)
    if n > 1:
        sm.select(md.index(1, 0),
                  QItemSelectionModel.Select | QItemSelectionModel.Rows)
    keys = A.picked_keys(page.t1)
    chk(len(keys) == min(2, n), "选 2 行 → picked_keys 返回 %d 个（%s）" % (len(keys), keys))

    page.t1.clearSelection()
    page.t1.setCurrentCell(0, 0)
    k1 = A.picked_keys(page.t1)
    chk(len(k1) == 1, "未选中时退回当前行 → %d 个" % len(k1))

    # 批量入口签名
    for meth in ("startup_switch", "remove_startup", "svc", "task",
                 "_after_switch_many", "_after_remove_many",
                 "_after_svc_many", "_after_task_many"):
        chk(hasattr(page, meth), "方法存在：%s" % meth)
    chk(A.batch_run is not None, "batch_run 可用")

    # 全局进度条（卸载等长任务的可视反馈）
    print()
    print("[5] 全局进度条 / 核心服务保护")
    w.busy("测试")
    chk(not w.pb_busy.isHidden(), "busy() 时进度条可见")
    chk(w.pb_busy.minimum() == 0 and w.pb_busy.maximum() == 0,
        "不定模式（0,0 → 色块来回滚）")
    w.idle()
    chk(w.pb_busy.isHidden(), "idle() 后进度条隐藏")

    import server as S                                          # noqa: E402
    cs = getattr(S, "CRITICAL_SERVICES", frozenset())
    chk("rpcss" in cs and "winmgmt" in cs and "plugplay" in cs,
        "CRITICAL_SERVICES 覆盖 RPC / WMI / 即插即用（%d 项）" % len(cs))
    chk("self.win" not in cs and all(x == x.lower() for x in cs),
        "核心服务表全是小写（比对时统一 lower）")

    # [6] 批量启停：worker 必须能把 dict 返回值归一化
    # （用户截图里那个 `ValueError: too many values to unpack (expected 2)` 的回归）
    print()
    print("[6] 批量启停 —— dict 返回值归一化")
    import server as S2                                        # noqa: E402
    _orig_sse = S2.set_startup_enabled
    _calls = []
    A.confirm = lambda *a, **k: True
    A.info = lambda *a, **k: _calls.append(("info", a[1] if len(a) > 1 else ""))
    A.warn = lambda *a, **k: _calls.append(("warn", a[1] if len(a) > 1 else ""))
    S2.set_startup_enabled = lambda *a, **k: {"ok": True, "msg": "已禁用",
                                              "verified": True}
    try:
        w.goto("startup")
        pump(2.0)
        sp = w.pages["startup"]
        sp.t1.selectAll()
        n_sel = len(A.picked_keys(sp.t1))
        sp.startup_switch(False)
        pump(4.0)                 # batch_run 是后台 Task，等它跑完再断言
        got = bool(_calls)
        chk(got, "批量禁用跑完了（选中 %d 行）" % n_sel)
        chk(not any(t == "warn" for t, _m in _calls),
            "没有出现「部分失败」（实际：%s）" % _calls)
        chk(any("已禁用" in m for _t, m in _calls),
            "汇总走的是成功路径（%s）" % _calls)
    finally:
        S2.set_startup_enabled = _orig_sse
finally:
    try:
        w.hide()
        w.deleteLater()
    except Exception:
        pass

print()
print("结果：%s" % ("全过" if not BAD else "失败 %d 项 -> %s" % (len(BAD), BAD)))
sys.stdout.flush()
os._exit(1 if BAD else 0)
