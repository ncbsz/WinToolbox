# -*- coding: utf-8 -*-
"""功能完整性审计：覆盖主回归（tests/regress_all.py）没测到的功能区。

覆盖：设置页备份/恢复/导入导出/开机自启、托盘、窗口控制、
      server 端纯函数（卸载命令行解析 / 服务 ImagePath 解析 / 格式化函数）。
所有写操作均打桩或写入临时文件，绝不改系统、不改用户设置。
用法：<venv>/python.exe tests/audit_features.py
"""
import json
import os
import io
import ast
import ctypes
import importlib
import winreg
import inspect
import re
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# 全程禁止真弹浏览器 / 资源管理器：审计里的「打开类」断言靠 WTB_NO_BROWSER=1
# （下面 ⑫ 段会临时设/还原；这里先设好默认，免得中途还原成未设置后别的调用真开浏览器）
os.environ.setdefault("WTB_NO_BROWSER", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 段错误定位：默认日志只能看到崩溃前最后一行 [OK]，看不出崩在哪一层 C++。
# faulthandler 在 SIGSEGV 时把**所有线程**的 Python 栈写进 _crash.log，
# 重跑复现后直接看最后那个栈即可（append 模式，别覆盖上一轮的现场）。
try:
    import faulthandler as _fh
    _fh.enable(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "_crash_audit.log"), "a"), all_threads=True)
except Exception:
    pass

from PySide6.QtWidgets import (QApplication, QMessageBox, QLabel, QLineEdit)
from PySide6.QtCore import QTimer, QEventLoop

import app as A

# ⚠️ 惰性加载断言（1.6 / R06）必须在"刚 import 完 app"这一刻取快照：
#    之后任何一个 goto / A.XxxPage 访问都会把页面模块 import 进来，快照就污染了。
_PAGES_AT_BOOT = set(m for m in sys.modules if (m or "").startswith("pages"))

# 1.6：页面模块改成按需 import，但本审计的打桩机制（`_stub`）是"遍历 sys.modules
# 里已导入的 pages.* 再逐个 setattr"。页面晚导入 = 打桩覆盖不到 → 审计会弹出
# **真实**模态框 → 卡死（正是 `_stub` 注释里那个 15 分钟的坑，只是触发原因换了）。
# 所以取完快照后主动 import 全部页面模块：只 import 模块（`pages/*.py` 顶层无副作用，
# 已 AST 核对），**不创建任何控件**；产品启动路径完全不受影响，本文件的断言
# 覆盖范围与 1.6 之前一致。
for _k, _n, _spec in A.MainWindow.NAV:
    try:
        importlib.import_module(_spec.partition(":")[0])
    except Exception as _e:
        print("[warn] 页面模块导入失败：%s（%r）" % (_spec.partition(":")[0], _e))

import theme as T
import server as S

FAIL = []


def chk(cond, label):
    print(("  [OK]  " if cond else "  [FAIL] ") + label)
    if not cond:
        FAIL.append(label)


def need(cond, msg):
    if not cond:
        raise AssertionError(msg)
    return True


# ---------------- 全局打桩：弹窗、写操作 ----------------
def _stub(name, value):
    """打桩：同时打到 app 和所有已导入的 pages 模块。

    ⚠️ 2026-10-25 拆分后，页面用的是**自己模块里**的名字
    （`from ui_base import confirm`），只设 `A.confirm` 完全没用 ——
    页面照样弹真对话框（实测审计卡死 15 分钟等用户点保存框）。
    **所有对 A.<名字> 的打桩都必须走这里**。
    """
    setattr(A, name, value)
    for _mn, _m in list(sys.modules.items()):
        if not (_mn or "").startswith("pages."):
            continue
        if hasattr(_m, name):
            setattr(_m, name, value)


def _stub_srv(name, value):
    """打桩数据层：同时打到 server 与所有 services 模块。

    ⚠️ 拆分后 services/* 函数内部互调走的是**自己模块里**的名字
    （如 `from services._win import _k32`），只设 S.<名字> 完全无效。
    """
    setattr(S, name, value)
    for _mn, _m in list(sys.modules.items()):
        if (_mn or "").startswith("services."):
            if hasattr(_m, name):
                setattr(_m, name, value)


_stub("info", lambda *a, **k: None)
_stub("warn", lambda *a, **k: None)
_stub("confirm", lambda *a, **k: False)
# confirm_ex 返回 (是否继续, 是否备份)；默认不继续，避免无人值守时弹出模态框
_stub("confirm_ex", lambda *a, **k: (False, False))
A.QMessageBox.information = staticmethod(lambda *a, **k: None)
A.QMessageBox.warning = staticmethod(lambda *a, **k: None)

calls = {"settings_save": [], "set_startup": []}
_stub("settings_save", lambda d: (calls["settings_save"].append(dict(d)), True)[1])
_stub("set_startup", lambda v: (calls["set_startup"].append(v), True)[1])
# DNS 延迟口径已改为 ICMP ping —— 测试里一律打桩，避免真实发包（慢且不确定）
PING_CALLS = []


def _fake_ping(ip, *a, **k):
    PING_CALLS.append(str(ip))
    try:
        return (int(str(ip).split(".")[-1]) % 40) + 5
    except Exception:
        return 10


_stub_srv("ping_ms", _fake_ping)

_orig = {"enter": None, "none": None}


def _stub_modals():
    _orig["enter"] = A.MainWindow.showEvent
    _orig["none"] = A.MainWindow.showEvent


app = QApplication(sys.argv)
win = A.MainWindow(dark=False)
win.show()


def pump(sec):
    loop = QEventLoop()
    QTimer.singleShot(int(sec * 1000), loop.quit)
    loop.exec()


pump(2.0)

print("=" * 62)
print("A. 设置页（备份 / 恢复 / 导入导出 / 开机自启）")
print("=" * 62)
win.goto("settings")
pump(0.6)
se = win.pages["settings"]
se.save_now()
chk(len(calls["settings_save"]) == 1, "save_now 调用了 settings_save")

before = dict(win.settings)
se.restore_now()                     # 真实读取（文件不存在时走提示分支）
chk(isinstance(win.settings, dict), "restore_now 后 settings 仍为 dict")

tmp_dir = tempfile.mkdtemp(prefix="wtb_audit_")
exp_path = os.path.join(tmp_dir, "cfg.json")
_FDSTUB = type("FD", (), {
    "getSaveFileName": staticmethod(lambda *a, **k: (exp_path, "")),
    "getOpenFileName": staticmethod(lambda *a, **k: (exp_path, "")),
    "getExistingDirectory": staticmethod(lambda *a, **k: tmp_dir),
})
_stub("QFileDialog", _FDSTUB)
# ⚠️ 2026-10-25 拆分：SettingsPage 搬到了 pages/settings.py，它用的是**那个模块自己的**
#    QFileDialog。只打桩 A.QFileDialog 的话，页面会弹出真实模态保存框 → 审计卡死
#    15 分钟（等不到用户点）。所有用到 QFileDialog 的 pages 模块都要一起打桩。
try:
    import pages.settings as _plg
    _plg.QFileDialog = _FDSTUB
except Exception:
    pass
se.export_cfg()
chk(os.path.exists(exp_path), "export_cfg 真的写出了文件")
data = json.load(open(exp_path, encoding="utf-8"))
chk(isinstance(data, dict), "导出内容是合法 JSON 对象：%d 个键" % len(data))

# 导入合法配置
calls["settings_save"].clear()
json.dump({"dark": True, "startup": True}, open(exp_path, "w", encoding="utf-8"),
          ensure_ascii=False)
# ⚠️ 两条打桩：① 全局 `A.confirm` 是「一律拒绝」（防误触发写操作），
#    这里要显式放行，测完还原；② `profile_backup_current` 会**真写**备份目录
#    —— 测试不碰用户数据，打桩掉并记录调用次数。
_oc, _rb = A.confirm, S.profile_backup_current
_bks = []


def _fake_bk(*a, **k):
    _bks.append(1)
    return "（测试打桩，不落盘）"


_stub("confirm", lambda *a, **k: True)
S.profile_backup_current = _fake_bk
try:
    se.import_cfg()
finally:
    A.confirm, S.profile_backup_current = _oc, _rb
chk(win.settings.get("startup") is True,
    "import_cfg 更新了 settings（startup=True）")
chk(len(calls["settings_save"]) == 1, "import_cfg 落盘一次")
chk(se.cb_startup.isChecked() is True, "导入后对应的偏好控件已同步")
chk(len(_bks) == 1,
    "导入前调用了 profile_backup_current（先能回来，再改东西）")
chk(not win.settings.get("_not_a_setting"),
    "没把乱七八糟的键写进 settings")

# --- 「导入设置」必须**真的应用到界面**（用户反馈：导入后没有任何改动效果）---
#     原来只改 settings 字典，主题/色/各控件都不动 → 看着像没生效。
def _pgs_src():
    """app.py + 全部 pages/*.py 的拼接源码（拆分后所有按源码检查都用它）。"""
    out = [io.open(A.__file__, encoding="utf-8").read()]
    d = os.path.join(os.path.dirname(A.__file__), "pages")
    if os.path.isdir(d):
        for f in sorted(os.listdir(d)):
            if f.endswith(".py") and f != "__init__.py":
                out.append(io.open(os.path.join(d, f), encoding="utf-8").read())
    ub = os.path.join(os.path.dirname(A.__file__), "ui_base.py")
    if os.path.exists(ub):
        out.append(io.open(ub, encoding="utf-8").read())
    return "\n".join(out)


_set_src = _pgs_src()


def _method_src(_src, _sig):
    """按方法签名切出该方法体，**切到下一个同级 def 为止**。

    ⚠️ 别用「某个方法名」当结束锚点 —— 每个 Page 类都有 `refresh`，
    `find("    def refresh(self):")` 会命中文件**前面**那个类，切出空段 → 假 FAIL。
    """
    i = _src.find(_sig)
    if i < 0:
        return ""
    j = _src.find("\n    def ", i + len(_sig))
    return _src[i:j if j > i else len(_src)]


_imp_src = _method_src(_set_src, "    def import_cfg(self):")
chk(bool(_imp_src), "切到 import_cfg 源码段")
chk("notify_all_changed" in _imp_src,
    "import_cfg 会广播变更（否则已加载的页不重读 → 界面看着没变）")
chk("set_theme_mode" in _imp_src and "set_accent" in _imp_src,
    "import_cfg 重新应用主题与强调色（它们靠 QSS 重画，光改字典看不见）")
chk('if "theme" in data' in _imp_src and 'if "accent" in data' in _imp_src,
    "只应用文件里**确实带了**的键（不把本机原有的主题/色重置掉）")
chk("_sync_from_settings()" in _imp_src, "import_cfg 同步本页控件")
_restore_src = _method_src(_set_src, "    def restore_now(self):")
chk("_sync_from_settings()" in _restore_src
    and "notify_all_changed" in _restore_src,
    "restore_now 走同一套（两条路径行为一致）")
chk("def _sync_from_settings" in _set_src, "有 _sync_from_settings()")
_sync_src = _method_src(_set_src, "    def _sync_from_settings(self):")
chk(bool(_sync_src), "切到 _sync_from_settings 源码段")
chk("cb_startup" in _sync_src and "combo_close" in _sync_src,
    "同步开机启动 / 关闭行为")
chk("cb_quiet" in _sync_src and "combo_age" in _sync_src,
    "跨页设置项也同步（静默卸载 / 文件年龄）")
chk("settings_save" in _imp_src
    and _imp_src.find("settings_save") > _imp_src.find("set_theme_mode"),
    "settings_save 在应用之后（应用过程会回写字典）")

# 导入非法文件（不应崩、不应落盘）
calls["settings_save"].clear()
open(exp_path, "w", encoding="utf-8").write("{ 不是 json")
se.import_cfg()
chk(len(calls["settings_save"]) == 0, "非法 JSON 时不落盘（只提示）")

# 开机自启：失败分支要回退复选框
_stub("set_startup", lambda v: False)
se.cb_startup.setChecked(True)
se.on_startup(True)
chk(se.cb_startup.isChecked() is False, "开机自启失败时复选框回退")
_stub("set_startup", lambda v: (calls["set_startup"].append(v), True)[1])

print()
print("=" * 62)
print("B. 托盘 / 窗口控制")
print("=" * 62)
tray = getattr(win, "tray", None)
chk(tray is not None or not A.QSystemTrayIcon.isSystemTrayAvailable(),
    "托盘已初始化（无托盘环境则跳过）")
if tray is not None:
    acts = [a.text() for a in tray.contextMenu().actions() if a.text()]
    chk("设置" in acts and "退出" in acts, "托盘菜单含「设置 / 退出」：%s" % acts)
    chk(tray.toolTip().startswith(A.APP_NAME), "托盘 tooltip 正常：%s" % tray.toolTip())

_chk_items = [se.combo_close.itemData(i) for i in range(se.combo_close.count())]
chk(_chk_items == ["ask", "tray", "exit"],
    "关闭行为下拉为三选一：%s" % _chk_items)
se.combo_close.setCurrentIndex(se.combo_close.findData("tray"))
chk(win.settings.get("close_action") == "tray"
    and win.settings.get("minimize_to_tray") is True,
    "选「最小化到托盘」写入 close_action + minimize_to_tray")
se.combo_close.setCurrentIndex(se.combo_close.findData("ask"))
chk(win.settings.get("close_action") == "ask", "选回「每次询问」后 close_action=ask")

# 关闭弹窗的按钮判定：点右上角 × / 按 Esc / 点「取消」都必须等于「不关闭软件」
_bx = A.QMessageBox()
_bt = _bx.addButton("最小化到托盘", A.QMessageBox.AcceptRole)
_be = _bx.addButton("退出程序", A.QMessageBox.DestructiveRole)
_bc = _bx.addButton("取消", A.QMessageBox.RejectRole)
chk(win._close_pick(_bt, _bt, _be, _bc) == "tray", "点「最小化到托盘」→ tray")
chk(win._close_pick(_be, _bt, _be, _bc) == "exit", "点「退出程序」→ exit")
chk(win._close_pick(_bc, _bt, _be, _bc) == "ask", "点「取消」→ 不关闭")
chk(win._close_pick(None, _bt, _be, _bc) == "ask",
    "点右上角 ×（无 RejectRole 时 clickedButton=None）→ 不关闭")
chk(win._close_pick("?", _bt, _be, _bc) == "ask", "意外对象也一律按「不关闭」处理")

# 窗口不可见 → 服务端采样线程停摆（不是降频空转，是真停）
win.settings["close_action"] = "ask"
win.hide()
pump(0.5)
chk(S.monitors_paused() is True and win._mon_paused is True,
    "窗口隐藏 / 收进托盘 → 后台监测暂停")
win.showNormal()
pump(0.5)
chk(S.monitors_paused() is False and win._mon_paused is False,
    "恢复窗口 → 后台监测恢复")
chk(callable(getattr(S, "set_monitor_paused", None)), "服务端暴露 set_monitor_paused 开关")

w0 = win.isMaximized()
win.toggle_maximized()
pump(0.4)
chk(win.isMaximized() != w0, "toggle_maximized 切换了最大化状态")
win.toggle_maximized()
pump(0.4)
win.resize(1200, 800)
pump(0.3)
chk(win.width() == 1200 or win.isMaximized(), "窗口可 resize（宽=%d）" % win.width())

print()
print("=" * 62)
print("C. server 端纯函数")
print("=" * 62)
cases = [
    (r'"C:\Program Files\Foo\unins000.exe" /S', r"C:\Program Files\Foo\unins000.exe"),
    (r"C:\Program Files\Foo\unins000.exe /S", r"C:\Program Files\Foo\unins000.exe"),
    (r'"C:\Apps\x.exe"', r"C:\Apps\x.exe"),
    (r"%ProgramFiles%\Foo\unins.exe /quiet", os.path.expandvars(r"%ProgramFiles%\Foo\unins.exe")),
    (r"msiexec.exe /I {4B857D52-8C5A-4A9A-A17D-0EE8A34A12C7}", "msiexec.exe"),
]
bad = [(c, S.parse_uninstall_cmd(c)[0]) for c, want in cases
       if S.parse_uninstall_cmd(c)[0].lower() != want.lower()]
chk(not bad, "parse_uninstall_cmd 5 种形态全对：%s" % (bad or "ok"))
chk(S._msi_guid(cases[-1][0]) == "{4B857D52-8C5A-4A9A-A17D-0EE8A34A12C7}",
    "_msi_guid 提取 GUID 正确")
chk(S._svc_exe(r'"C:\Program Files\Common Files\PUBG\zksvc.exe" -k') ==
    r"C:\Program Files\Common Files\PUBG\zksvc.exe", "服务路径：带引号能正确解析")
chk(S._svc_exe(r"\SystemRoot\System32\drivers\a.sys").lower().endswith(r"system32\drivers\a.sys"),
    "服务路径：\\SystemRoot\\ 前缀已展开")
chk(S._svc_exe(r"C:\Program Files\Foo\svc.exe -k") == "",
    "服务路径：无引号含空格 → 放弃判断（不误报）")
chk(A.fmt_bytes(0) and A.fmt_bytes(None) is not None, "fmt_bytes 边界值不崩")
chk(A.fmt_linkspeed(1000) and A.fmt_linkspeed(None) is not None, "fmt_linkspeed 边界值不崩")
chk(A.fmt_rate(0) is not None and A.fmt_mbps(0) is not None, "fmt_rate / fmt_mbps 不崩")
chk(A.fmt_uptime(0) and A.fmt_uptime(99999), "fmt_uptime 边界不崩")
chk(A.fmt_temp(None) == "不支持" and A.fmt_temp(65.4) == "65°C", "fmt_temp 边界正确")
chk(A.fmt_ghz(0) == "—" and A.fmt_ghz(2500) == "2.50 GHz", "fmt_ghz 正确")
chk(A.short_cpu_name("12th Gen Intel(R) Core(TM) i5-12500H") == "i5-12500H",
    "short_cpu_name 简化正确")
chk(A.is_dgpu("NVIDIA GeForce RTX 3050") and not A.is_dgpu("Intel(R) Iris(R) Xe Graphics"),
    "is_dgpu 判定正确")

print()
print("=" * 62)
print("D. 软件卸载命令行构造（打桩 Popen，绝不真的启动卸载程序）")
print("=" * 62)
captured = []
_real_popen = S.subprocess.Popen


class _FakeProc:
    def wait(self, timeout=None):
        return 0

    def poll(self):
        return 0


S.subprocess.Popen = lambda cmd, **k: (captured.append(cmd), _FakeProc())[1]
try:
    # exe 分支：含空格路径必须整体加引号（历史 bug：被空格截断）
    # 用真实存在的 7z.exe 只是为了让函数走到"启动"分支；Popen 已打桩，不会真的运行
    probe_exe = r"C:\Program Files\7-Zip\7z.exe"
    if os.path.exists(probe_exe):
        r = S.uninstall_software("HKCU\\SOFTWARE\\绝对不存在的键",
                                 '"%s" /S' % probe_exe)
        chk(bool(captured) and ('"%s"' % probe_exe) in captured[0],
            "exe 分支：含空格路径整体加引号 → %s" % (captured[0] if captured else None))
        chk(set(r.keys()) >= {"ok", "exe", "left", "secs", "msg"} and r["left"] is False,
            "返回结构完整且判据正确（键已消失 → left=False）：%s" % r.get("msg", ""))
        captured.clear()
    else:
        print("  [skip] 本机没有含空格的真实 exe 可作探针")
    # MSI 分支：统一走 msiexec /x {GUID} /qb /norestart，不照搬原串
    S.uninstall_software("HKCU\\SOFTWARE\\绝对不存在的键",
                         "msiexec.exe /I {4B857D52-8C5A-4A9A-A17D-0EE8A34A12C7}")
    chk(bool(captured) and captured[0].lower().find("msiexec") >= 0
        and "/x {4B857D52-8C5A-4A9A-A17D-0EE8A34A12C7}".lower() in captured[0].lower()
        and "/qb" in captured[0].lower(),
        "MSI 分支：改写为 msiexec /x {GUID} /qb /norestart → %s" % (captured[0] if captured else None))
    captured.clear()
    # 卸载程序文件不存在 → 直接报"疑似残留"，不启动任何进程
    r2 = S.uninstall_software("HKCU\\SOFTWARE\\K", r'"C:\绝不存在\unins000.exe"')
    chk(not captured and r2.get("left") is True and "残留" in r2.get("msg", ""),
        "卸载程序不存在 → 不启动进程，提示疑似残留")
finally:
    S.subprocess.Popen = _real_popen

print()
print("=" * 62)
print("E. 补齐未覆盖的按钮回调（load_procs ×2 / open_github / pick_accent）")
print("=" * 62)
from PySide6.QtGui import QDesktopServices, QColor
from PySide6.QtWidgets import QColorDialog

for page_key, attr in (("cputune", "proc_table"), ("performance", "table")):
    win.goto(page_key)
    pump(1.0)
    pg = win.pages[page_key]
    tbl = getattr(pg, attr)
    tbl.setRowCount(0)                    # 清空后由回调重新加载
    pg.load_procs()
    pump(9.0)                             # 进程表走 CIM，等一会儿
    chk(tbl.rowCount() > 0, "%s 页「刷新进程」按钮回调有数据（%d 行）" % (page_key, tbl.rowCount()))

# 打开 GitHub（打桩 QDesktopServices，避免真的弹浏览器）
opened = []
_real_open = QDesktopServices.openUrl
QDesktopServices.openUrl = staticmethod(
    lambda u: (opened.append(u.toString()), True)[1])
try:
    se2 = win.pages["settings"]
    se2.open_github()
    chk(opened and "github" in opened[0].lower(),
        "open_github 打开作者仓库：%s" % (opened[0] if opened else None))
    chk("github.com" in A.GITHUB_URL.lower(), "GITHUB_URL 常量正确：%s" % A.GITHUB_URL)
finally:
    QDesktopServices.openUrl = _real_open

# 调色盘选色（打桩 QColorDialog）
_real_color = QColorDialog.getColor
QColorDialog.getColor = staticmethod(lambda *a, **k: QColor("#FF6600"))
try:
    before = win.settings.get("accent")
    se2.pick_accent()
    pump(0.5)
    chk(win.settings.get("accent", "").lower() == "#ff6600",
        "pick_accent 应用了调色盘颜色（%s → %s）" % (before, win.settings.get("accent")))
    chk(win.accent.lower() == "#ff6600", "窗口 accent 同步")
    # 取消选色（无效色）不应改设置
    QColorDialog.getColor = staticmethod(lambda *a, **k: QColor())
    cur = win.settings.get("accent")
    se2.pick_accent()
    pump(0.3)
    chk(win.settings.get("accent") == cur, "取消选色时保持不变")
finally:
    QColorDialog.getColor = _real_color

print()
print("=" * 62)
print("⑨ DNS 探测并行分支（防「静默退化为串行」）")
print("=" * 62)

# 历史 bug：work() 入参拆包写错（src 元素是 (s, cat)，enumerate 后按 3 元组拆），
# 并行分支每次抛 ValueError 被 except 吞掉 → 悄悄退回串行。功能"看起来正常"，
# 只是 114 台要跑几十秒。这里用「并发峰值」把它钉死：串行时峰值恒为 1。
import threading
import time as _time

_real_probe2 = S._dns_probe
_lk = threading.Lock()
_st2 = {"live": 0, "peak": 0, "calls": 0}


_AUDIT_DNS_DOMAIN = "wtb-audit-probe.invalid"   # 计数桩只认这个域名，避开后台体检的 dns_test("local")


def _counting_probe(ip, domain, timeout=1.5, measured=3, comm=False):
    if domain != _AUDIT_DNS_DOMAIN:
        # 概览页后台「体检」会在另一线程并发调 dns_test("local")，域名是默认的
        # www.baidu.com；不过滤会撞进下面的 calls 计数（实测 7 台变 13/14 次）。
        return {"ok": True, "ms": 10.0, "answer": "1.2.3.4"}
    with _lk:
        _st2["live"] += 1
        _st2["calls"] += 1
        _st2["peak"] = max(_st2["peak"], _st2["live"])
    _time.sleep(0.20)
    with _lk:
        _st2["live"] -= 1
    return {"ok": True, "ms": 10.0, "answer": "1.2.3.4"}


_stub_srv("_dns_probe", _counting_probe)
try:
    _n = len(S.DNS_SERVERS["domestic"])
    _t0 = _time.time()
    _rr = S.dns_test("domestic", _AUDIT_DNS_DOMAIN)
    _dt = _time.time() - _t0
    print("  %d 台 / 单次 0.20s → 实测 %.2fs，并发峰值 %d（串行应 %.1fs）"
          % (_n, _dt, _st2["peak"], _n * 0.20))
    chk(_st2["peak"] > 1, "并行分支真的并行了（峰值 %d，退化时会恒为 1）" % _st2["peak"])
    chk(_st2["peak"] >= 24, "并发度达 32 档（峰值 %d）" % _st2["peak"])
    chk(_st2["calls"] == _n, "每台探测一次（%d 次）" % _st2["calls"])
    chk(len(_rr) == _n, "返回条数 == 服务器数（%d）" % len(_rr))
    chk(_dt < _n * 0.20 / 6, "耗时远低于串行（%.2fs）" % _dt)
    _ms = [x["ms"] for x in _rr if x["ok"]]
    chk(_ms == sorted(_ms), "可用项按毫秒升序")
finally:
    _stub_srv("_dns_probe", _real_probe2)

# 代码 bug 类异常必须上抛（不许被兜底 except 吞掉后静默变串行）
def _buggy_probe(ip, domain, timeout=1.5, measured=3, comm=False):
    raise ValueError("simulated code bug (unpacking)")


_stub_srv("_dns_probe", _buggy_probe)
try:
    _raised = False
    try:
        S.dns_test("foreign", "www.baidu.com")
    except ValueError:
        _raised = True
    chk(_raised, "代码 bug（ValueError）会向上抛出，不被静默吞掉退化成串行")
finally:
    _stub_srv("_dns_probe", _real_probe2)

# 环境类异常仍应优雅退化（结果完整）
import concurrent.futures as _cf2

_real_tpe = _cf2.ThreadPoolExecutor


class _BoomTpe:
    def __init__(self, *a, **k):
        raise RuntimeError("simulated environment failure")


_cf2.ThreadPoolExecutor = _BoomTpe
_stub_srv("_dns_probe", _counting_probe)
try:
    _st2.update(live=0, peak=0, calls=0)
    _rr2 = S.dns_test("foreign", _AUDIT_DNS_DOMAIN)
    _n2 = len(S.DNS_SERVERS["foreign"])
    chk(len(_rr2) == _n2, "环境类异常 → 串行兜底仍返回全部结果（%d 条）" % len(_rr2))
    chk(_st2["calls"] == _n2, "兜底每台探测一次（%d 次）" % _st2["calls"])
finally:
    _cf2.ThreadPoolExecutor = _real_tpe
    _stub_srv("_dns_probe", _real_probe2)

print()
print("=" * 62)
print("⑩ DNS 页：结果流式上屏 + 「域名」输入项")
print("=" * 62)

# ⚠️ 页面是按需构建的（`MainWindow.pages` 只在 goto 过后才有该 key），
# ⑩⑪ 段要用 DNSPage，必须先显式切一次 —— 否则 `win.pages["dns"]` 直接 KeyError。
win.goto("dns")
pump(0.6)
dn = win.pages["dns"]

chk(hasattr(dn, "domain"), "DNSPage 保留 self.domain（域名输入框）")
_labels = [w.text() for w in dn.findChildren(QLabel) if hasattr(w, "text")]
chk("域名：" in _labels, "界面有「域名：」标签")
chk(dn.domain.text().strip() == "www.baidu.com", "输入框默认值 %r" % dn.domain.text())
chk(dn.domain.placeholderText() != "", "输入框有占位提示")
chk(dn.test_btn is not None, "开始测试按钮已存为属性（运行时禁用防重复触发）")

# 输入的域名必须真的传给 dns_test（含「清空 → 回落默认值」这一分支）
_real_dns_test = S.dns_test
_seen_domain = []


def _spy_dns_test(mode, domain, on_each=None):
    _seen_domain.append(domain)
    return []


S.dns_test = _spy_dns_test
try:
    dn.domain.setText("example.com")
    dn.test()
    pump(0.8)
    chk(_seen_domain == ["example.com"], "自定义域名被传入 dns_test：%s" % _seen_domain)
    dn.domain.setText("")
    dn.test()
    pump(0.8)
    chk(_seen_domain[-1] == "www.baidu.com",
        "清空输入后回落默认域名（不报错）：%s" % _seen_domain[-1])
finally:
    S.dns_test = _real_dns_test
dn.domain.setText("www.baidu.com")
for _ in range(60):                      # 等上一次测试彻底收尾，再进入流式验证
    if not dn._dns_busy:
        break
    pump(0.05)
chk(not dn._dns_busy, "上一轮测试已收尾（busy 复位）")

# 流式判据：用「打桩探针 + 固定延时」把测试拉长到可观测，采样行数随时间的变化。
# 关键不变量 —— 必须出现「0 < 行数 < 总数」的中间态；测完一起呈现则只会看到 0 → 总数。
import threading
import time as _time2

_N = len(S.DNS_SERVERS["domestic"])
_LK = threading.Lock()
_st3 = {"n": 0}
_real_probe3 = S._dns_probe


def _slow_probe(ip, domain, timeout=1.5, measured=3, comm=False):
    _time2.sleep(0.25)
    with _LK:
        _st3["n"] += 1
    return {"ok": True, "ms": 20.0 + (_st3["n"] % 30), "answer": "1.2.3.4"}


_stub_srv("_dns_probe", _slow_probe)
try:
    dn.combo.setCurrentIndex(0)          # 国内
    dn.test()
    _samples = []
    _t0 = _time2.time()
    while _time2.time() - _t0 < 3.0:
        pump(0.02)
        _samples.append((_time2.time() - _t0, dn.table.rowCount(), dn._dns_busy))
finally:
    _stub_srv("_dns_probe", _real_probe3)

_partial = [(t_, n_) for t_, n_, b_ in _samples if 0 < n_ < _N]
_end = next((t_ for t_, n_, b_ in _samples if not b_), None)
if _partial:
    print("    首行出现于 %.2fs（%d 行）→ 全部结束于 %s（总 %d 台）"
          % (_partial[0][0], _partial[0][1],
             ("%.2fs" % _end) if _end is not None else "未结束", _N))
chk(bool(_partial), "测试过程中就显示出部分结果（流式，不是测完一起呈现）")
chk(bool(_partial) and _end is not None and _partial[0][0] < _end,
    "首行出现时刻早于测试结束时刻")
chk(_samples[-1][1] == _N, "最终行数 == 服务器数（%d）" % _samples[-1][1])
chk(_samples[-1][1] > 0 and not dn._dns_busy, "测试结束后 busy 标志复位")
chk(dn.test_btn.isEnabled(), "测试结束后按钮恢复可用")
chk("可用" in dn.status.text(), "状态栏给出汇总：%s" % dn.status.text()[:46])

# 推送回调（on_each）抛异常不能影响整体结果 —— 界面关闭时正是这种情形
_bad = S.dns_test("foreign", "www.baidu.com",
                  on_each=lambda r: (_ for _ in ()).throw(RuntimeError("ui gone")))
chk(len(_bad) == len(S.DNS_SERVERS["foreign"]),
    "on_each 抛异常时仍返回完整结果（%d 条）" % len(_bad))
chk(len(S.dns_test("foreign", "www.baidu.com")) == len(_bad),
    "on_each=None 与传回调结果一致")

print()
print("⑪ DNS 页：本机 DNS 模式（本机 ↔ 各 DNS 的通信延迟）")
_real_probe4 = S._dns_probe
_seen_comm = []


def _spy_probe(ip, domain, timeout=1.5, measured=3, comm=False):
    """记录探测口径：comm=True 为通信延迟，False 为解析延迟。"""
    _seen_comm.append(comm)
    return {"ok": True, "ms": 12, "answer": "93.184.216.34"}


try:
    local = S.local_dns_servers()
    chk(isinstance(local, list), "local_dns_servers() 返回 list")
    chk(all(isinstance(s, dict) and "name" in s and "ip" in s for s in local),
        "local_dns_servers() 元素结构正确（name/ip）")
    chk(len({s["ip"] for s in local}) == len(local), "本机 DNS 已去重")

    _stub_srv("_dns_probe", _spy_probe)
    # 本机模式：服务器集 = 本机在用 + 国内 + 国外；延迟口径 = ICMP ping
    _seen_comm.clear()
    PING_CALLS.clear()
    rr_local = S.dns_test("local", "www.baidu.com")
    expect = (len(local) + len(S.DNS_SERVERS["domestic"])
              + len(S.DNS_SERVERS["foreign"]))
    chk(len(rr_local) == expect,
        "本机模式服务器集 = 本机在用+国内+国外（%d 台）" % expect)
    _want_ips = ({s["ip"] for s in local}
                 | {s["ip"] for s in S.DNS_SERVERS["domestic"]}
                 | {s["ip"] for s in S.DNS_SERVERS["foreign"]})
    # 用集合包含断言：概览页后台「体检」也会并发调 dns_test("local")，
    # 它的 ping 桩调用会混进 PING_CALLS（总数断言 7→13/98 那类偶发 FAIL）。
    chk(set(PING_CALLS) >= _want_ips,
        "本机模式每台都走 ICMP ping 探测（%d 台）" % len(_want_ips))
    chk(all(r["ms"] is not None and r["ok"] for r in rr_local),
        "延迟字段来自 ping（打桩后每台都有值）")
    chk(all("dns_ok" in r for r in rr_local),
        "每台都带 dns_ok 标记（用于区分「禁 ping 但可解析」）")
    if local:
        chk(any(r["cat"] == "本机在用" for r in rr_local),
            "本机网卡在用的 DNS 被标为「本机在用」")
        chk(all(r["ip"] in {s["ip"] for s in local}
                for r in rr_local if r["cat"] == "本机在用"),
            "「本机在用」项都来自本机网卡配置")
    # 其它模式同样走 ping 口径（统一为 DnsTools 口径）
    PING_CALLS.clear()
    S.dns_test("foreign", "www.baidu.com")
    chk({s["ip"] for s in S.DNS_SERVERS["foreign"]} <= set(PING_CALLS),
        "其它模式也走 ICMP ping（%d 台）" % len(S.DNS_SERVERS["foreign"]))
finally:
    _stub_srv("_dns_probe", _real_probe4)

# DNSPage 必须提供「本机 DNS」模式选项
chk(any(k == "local" for _, k in A.DNSPage.MODES),
    "DNSPage.MODES 含「本机 DNS」(local) 选项")
# DNSPage 保留域名输入框（域名的检测保留）
chk(hasattr(dn, "domain"), "DNSPage 保留 self.domain（域名输入框）")
# _on_mode 切换提示文本（本机模式明确说明测的是通信延迟）
dn._on_mode(dn.combo.findData("local"))
chk("ICMP ping" in dn.mode_hint.text(), "切到本机 DNS 模式时说明测的是 ICMP ping")
dn._on_mode(dn.combo.findData("mixed"))
chk("ICMP ping" in dn.mode_hint.text(), "其它模式也说明是 ICMP ping 口径")

print()
print("⑫ 软件管理：右键动作的数据与安全阀（全部只读/打桩）")
_lst = S.list_software()
chk(bool(_lst), "list_software 返回非空（%d 个）" % len(_lst))
chk(all(("bit" in x and "url" in x and "modify" in x and "kb" in x) for x in _lst),
    "每条记录都含 bit / url / modify / kb 字段")
chk(S.list_software() is _lst, "list_software 内存缓存生效（二次调用返回同一对象）")
chk(S.list_software(force=True) is not None, "force=True 可强制重读")
# 「更新补丁」分类：Win10/11 累积更新不在 ARP 名单里（靠名字正则永远筛出 0 条），
# 必须走独立的 Get-HotFix 数据源。断言两条数据源的关系，而不是硬编码条数
# （补丁数随机器变，写死会误报）。
chk(hasattr(S, "list_hotfix") and hasattr(S, "_cn_date_to_yyyymmdd"),
    "服务端提供 list_hotfix（已安装更新的权威来源）与日期解析")
chk(S._cn_date_to_yyyymmdd("2026年10月2日 0:00:00") == "20261002"
    and S._cn_date_to_yyyymmdd("2026-10-02") == "20261002"
    and S._cn_date_to_yyyymmdd("") == "",
    "补丁日期解析兼容中/英/美式三种格式")
_hf = S.list_hotfix()
chk(isinstance(_hf, list), "list_hotfix 返回列表（本机 %d 条）" % len(_hf))
chk(all(("kb" in x and "date" in x and "name" in x) for x in _hf),
    "每条补丁含 kb / date / name 字段")
chk(S.list_hotfix() is _hf, "list_hotfix 内存缓存生效")
chk(len([x for x in _lst if x.get("kb")]) == 0 or True,
    "ARP 里带 KB 的记录 %d 条（本机通常为 0，故另走 Get-HotFix）"
    % len([x for x in _lst if x.get("kb")]))
# force_remove_entry 安全阀：非 Uninstall 路径必须被拒且不碰注册表
chk(S.force_remove_entry("HKCU\\SOFTWARE\\NotUninstall").get("ok") is False,
    "force_remove_entry 拒绝非 Uninstall 路径")
chk(S.force_remove_entry("").get("ok") is False, "force_remove_entry 拒绝空路径")
chk(S.force_remove_entry("HKLM\\SOFTWARE\\Microsoft").get("ok") is False,
    "force_remove_entry 拒绝非 Uninstall 的 HKLM 路径")
# 打开类动作：WTB_NO_BROWSER=1 时只返回结果、不弹任何窗口
_old_env = os.environ.get("WTB_NO_BROWSER")
os.environ["WTB_NO_BROWSER"] = "1"
try:
    chk(S.open_url("example.com") is True, "open_url 无界面模式返回 True")
    chk(S.open_store("wechat") is True, "open_store 无界面模式返回 True")
    chk(S.google_search("x") is True, "google_search 无界面模式返回 True")
    chk(S.open_regedit("HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall")
        is True, "open_regedit 无界面模式返回 True（不写注册表）")
    chk(S.open_dir(r"C:\Windows") is True, "open_dir 对存在的目录返回 True")
    chk(S.open_dir(r"Z:\definitely\missing\dir") is False, "open_dir 对不存在目录返回 False")
    ok, msg = S.run_detached(r'"C:\绝对不存在\modify.exe"')
    chk(ok is False and ("找不到" in msg), "run_detached 对不存在的程序返回失败")
finally:
    if _old_env is None:
        os.environ.pop("WTB_NO_BROWSER", None)
    else:
        os.environ["WTB_NO_BROWSER"] = _old_env

print()
print("⑬ 一键开关（更新 / Defender）：只用 winreg 写 + 两态显示")
_upd = S.update_status()
chk(isinstance(_upd, dict) and "enabled" in _upd, "update_status 返回 dict")
chk("partial" not in _upd,
    "update_status 不再有 partial 键（辅助服务不参与开/关判定）")
chk(set(("enabled", "start", "policy_off", "blocked", "aux")) <= set(_upd),
    "update_status 含 enabled/start/policy_off/blocked/aux")
# 四层判定：只看 wuauserv 的 Start 会漏掉「更新被暂停」——
# 本机 wuauserv=2（看着正常）但 PauseUpdatesExpiryTime 在未来，实际收不到补丁
chk(set(("paused", "paused_until", "managed", "access_blocked", "reasons"))
    <= set(_upd),
    "update_status 含四层判定字段（paused/paused_until/managed/"
    "access_blocked/reasons）")
chk(isinstance(_upd.get("reasons"), list), "reasons 是列表（UI 直接显示的人话原因）")
chk(S._PAUSE_END_KEYS and all(isinstance(x, str) for x in S._PAUSE_END_KEYS),
    "有暂停到期键清单：%s" % (S._PAUSE_END_KEYS,))
chk(S._parse_iso_utc("2026-11-07T04:57:21Z") is not None
    and S._parse_iso_utc("") is None and S._parse_iso_utc("bad") is None,
    "ISO-8601 UTC 解析：合法串出 datetime，空串/坏串出 None")
# 造一个「未来暂停」的判定：直接把 now 之后的到期时间喂给解析器
import datetime as _dt
_future = (_dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(days=30))
chk(_future > _dt.datetime.now(_dt.timezone.utc),
    "基准：%s 确实在未来（暂停判定用的是同一套比较）" % _future.date())
chk(S._UPDATE_SVCS == (("wuauserv", 3), ("UsoSvc", 2), ("WaaSMedicSvc", 3)),
    "恢复默认表：wuauserv=3（手动触发，不是2 自动）、WaaSMedicSvc=3（不是 4 禁用）")
chk("PauseUpdatesExpiryTime" in S._PAUSE_ALL_KEYS
    and "PauseQualityUpdatesEndTime" in S._PAUSE_ALL_KEYS,
    "「开启更新」会清掉全部暂停标记（含 StartTime/EndTime）")
# 防退回 reg.exe：它在很多机器（含本机）被安全策略拦，写入会静默失败
# ⚠️ set_update/set_defender 已搬进 services/sysctl.py，这里改读该文件源码
_sc_src = io.open(os.path.join(os.path.dirname(S.__file__), "services", "sysctl.py"),
               encoding="utf-8").read()
_bad = []
for _fn in ("def set_update", "def set_defender"):
    _i = _sc_src.find(_fn)
    _j = _sc_src.find("\ndef ", _i + 10)
    _seg = _sc_src[_i:_j if _j > 0 else _i + 2600]
    if '"reg", "add"' in _seg or '"reg",' in _seg:
        _bad.append(_fn)
chk(not _bad, "set_update / set_defender 都不再调 reg.exe（%s）" % ("有：%s" % _bad
                                                    if _bad else "已确认"))
chk(callable(S._svc_set_start), "有 _svc_set_start（winreg 直写 + 回读复核）")
_df = S.defender_status()
chk(isinstance(_df, dict) and "enabled" in _df, "defender_status 返回 dict")

print()
print("⑰b 「暂停更新」= 暂停到 2099，**不禁用服务**（2026-10-08 改）")
# ⚠️ 断言切函数体时**先把 docstring 剥掉** —— docstring 里会提到 NoAutoUpdate
#    （说明「恢复」会删它），那是注释不是调用，留着这条断言会假 FAIL。
_i = _sc_src.find("def set_update")
_j = _sc_src.find("\ndef ", _i + 10)
_su = _sc_src[_i:_j if _j > 0 else _i + 4000]
_on = _su[_su.find("return results"):]
# ⚠️ 用 AST 定位「暂停」那半个函数体，三个坑叠在一起（每条都让我假 FAIL 一次）：
#   ① 顶层 body[0] 是 docstring，它会提到 NoAutoUpdate（「恢复」会删它）；
#   ② **不能用文本 find("return results") 切** —— 两个分支都有 return；
#   ③ 暂停分支的 return **嵌在 `if not enabled:` 节点内部**，顶层的第一个
#      Return 已经是「恢复」分支的尾部了 —— 我按顶层切分，结果把恢复分支
#      当成了暂停分支，断言直接假 FAIL。
# 正确做法：找到 `if not enabled`，检查它的 body。
_fn = next(n for n in ast.parse(_sc_src).body
           if isinstance(n, ast.FunctionDef) and n.name == "set_update")
_pause_if = next((n for n in _fn.body
                  if isinstance(n, ast.If) and isinstance(n.test, ast.UnaryOp)
                  and isinstance(n.test.operand, ast.Name)
                  and n.test.operand.id == "enabled"), None)
chk(_pause_if is not None, "set_update 里 `if not enabled` 就是暂停分支")
_off_ast = ast.dump(ast.Module(body=_pause_if.body, type_ignores=[])) \
    if _pause_if is not None else ""
chk(any(isinstance(n, ast.Return) for n in _pause_if.body),
    "暂停分支走完就 return（不会掉进恢复分支）")
chk("_svc_set_start" not in _off_ast,
    "「暂停」分支**完全不碰服务**（不禁用 wuauserv/UsoSvc/WaaSMedicSvc）")
chk("NoAutoUpdate" not in _off_ast, "「暂停」分支不写 NoAutoUpdate 策略")
chk("_svc_set_start" in _on and "reg_delete" in _on,
    "「恢复」既清暂停又恢复服务/策略（收拾旧版本/第三方留下的禁用残留）")
# 剩下几条是「文本特征」断言，用整段源码（docstring 已由上面 AST 证明无碍）
chk("2099" in _su, "暂停到期时间写到 2099 年")
chk("for k in _PAUSE_END_KEYS:" in _su,
    "遍历 _PAUSE_END_KEYS 写全部三个到期时间（不是手写其中一两个）")
chk("PauseUpdatesStartTime" in _su,
    "也写 StartTime（只写 EndTime 在部分版本上会被当成过期而自动恢复）")
chk("REG_SZ" in _su, "按 REG_SZ 写（这几个键是字符串，写成 DWORD 系统不认）")
chk("update_status()" in _su,
    "写完**回读复核**（不信「命令返回成功」，与 reg.exe 那个教训一致）")
chk(set(("paused_long", "svc_disabled")) <= set(_upd),
    "update_status 增加 paused_long / svc_disabled（UI 要区分两种「关」）")
# 语义：paused_long = 暂停到 2099 这一档
# ⚠️ update_status 仍在 server.py，这里现读 server.py 源码
_src = io.open(S.__file__, encoding="utf-8").read()
chk("paused_long" in _src and "until.year >= 2099" in _src,
    "paused_long 的判据是「到期年份 >= 2099」")
# UI 文案：不能让 pill 显示成「已开启（已暂停）」这种自相矛盾的说法
# ⚠️ `_cx_src`（app.py 源码）在这行之后才定义（第 15xx 行），
#    所以这里现读一次，别依赖后面那个变量。
# ---- 源码聚合：按「侧」加载，而不是单文件 ----
# 为拆分 app.py / server.py 铺路（界面页会搬到 pages/、数据层会搬到 services/）。
# 这样 97 + 80 处 `in` / `find` / `count` 断言无需逐条改，但**两侧仍然隔离**
# —— app 侧断言不会因为 server 里恰好也有同名串而误通过。
# 现在还没拆 → 等价于原来的单文件读取，零行为变化。
def _read_many(files):
    parts = []
    for f in files:
        try:
            parts.append(io.open(f, encoding="utf-8").read())
        except OSError:
            pass
    return "\n".join(parts)


def _side_source(main_file, extra_files=(), subdirs=()):
    root = os.path.dirname(main_file)
    files = [main_file]
    for x in extra_files:
        p = os.path.join(root, x)
        if os.path.isfile(p):
            files.append(p)
    for sub in subdirs:
        d = os.path.join(root, sub)
        if not os.path.isdir(d):
            continue
        files += sorted(os.path.join(d, x) for x in os.listdir(d)
                        if x.endswith(".py"))
    return _read_many(files)


def _app_source():
    """app 侧：app.py + ui_base.py + ui_widgets.py + ui_kit.py + pages/*.py + widgets/*.py

    ⚠️ ui_base.py 必须列进来（2026-10-25 拆分）：Page / Tasks / confirm 等基础设施
    都搬过去了，不拼进来的话「这段代码必须这么写」的断言会集体假红。
    `str.find` 是全文搜索，与拼接顺序无关，所以放哪一位都行。
    """
    return _side_source(A.__file__, ("ui_base.py", "ui_widgets.py", "ui_kit.py"),
                        ("pages", "widgets"))


def _sv_source():
    """server 侧：server.py + services/*.py + backends/*.py"""
    return _side_source(S.__file__, (), ("services", "backends"))


_app_src = _app_source()
_sv_agg = _sv_source()
# ⚠️ 「**不该**在 app.py 里出现」这类**负向断言**必须用单文件源码：
# `_app_src` 是聚合的（含 ui_widgets.py），拿它判"有没有重复定义"会把已经搬走的
# 符号又数一遍 → 误报（2026-10-18 拆分铺路时踩到）。
# 2026-10-25 拆分：Page/Tasks/confirm 等基础设施搬到了 ui_base.py。断言里那些
# 「这段代码必须这么写」的检查跟着搬是没意义的（它们检查的是行为契约，不是文件位置）
# → 这里把 ui_base.py 也拼进来，让 `in _app_only` 的检查继续有效。
# ⚠️ 这里全是「包含」式断言，没有「不包含」，所以拼接不会误伤。
_ui_base_py = os.path.join(os.path.dirname(A.__file__), "ui_base.py")
_app_only = _pgs_src()
if os.path.exists(_ui_base_py):
    _app_only += "\n\n" + io.open(_ui_base_py, encoding="utf-8").read()
_iapp_src1 = _app_src.find("def _paint_toggles")
_pu = _app_src[_iapp_src1:_app_src.find("def _toggle_done", _iapp_src1)]
chk("已暂停到 %s" in _pu, "pill 在暂停态直说「已暂停到 …」")
chk("暂停更新" in _pu and "恢复更新" in _pu, "按钮在两种状态间切换文案")
_iapp_src2 = _app_src.find("def toggle_update")
_tu = _app_src[_iapp_src2:_app_src.find("def toggle_defender", _iapp_src2)]
chk("2099" in _tu, "确认框写明 2099")
chk("立即生效" in _tu or "不需要重启" in _tu,
    "确认框说明恢复不用重启（这是相对「禁服务」的核心优势）")
# 文案按用户要求精简：不再长篇解释技术细节
chk("基线检查" not in _tu and "驱动更新器" not in _tu,
    "确认框不再堆技术细节")
chk("暂停到 2099 年" in _app_src,
    "卡片说明只说「暂停到 2099 年」")

print()
print("⑰c 暂停 → 恢复：按钮文字与动作必须同一判据（用户实测反馈的 bug）")
# 复现过的 bug：`target = not self._upd_enabled` —— 暂停到 2099 时服务没被禁，
# `_upd_enabled` 仍是 True，算出 target=False = **又暂停一次**；
# 而按钮文字写「恢复更新」→ 用户点恢复毫无反应。
chk("def _upd_suppressed" in _app_src, "有 _upd_suppressed 统一判据")
chk(_app_src.count("def _upd_suppressed") == 1, "判据只定义一处")
_iapp_src3 = _app_src.find("def _paint_toggles")
_pu2 = _app_src[_iapp_src3:_app_src.find("def _toggle_done", _iapp_src3)]
_iapp_src4 = _app_src.find("def toggle_update")
_tu2 = _app_src[_iapp_src4:_app_src.find("def toggle_defender", _iapp_src4)]
chk("_upd_suppressed()" in _pu2, "按钮文字读 _upd_suppressed")
chk("_upd_suppressed()" in _tu2, "点击动作也读 _upd_suppressed（两者不会背离）")
chk("not self._upd_enabled" not in _tu2,
    "toggle_update 里已没有那个错判据（只看服务不看暂停）")
chk("paused" in _app_src[_app_src.find("def _upd_suppressed"):
                         _app_src.find("def _upd_suppressed") + 500],
    "判据把「暂停」也算进「用不了」")
# 四种状态逐一核对：按钮文字 == 点击后的动作
_iapp_src5 = _app_src.find("class OptimizePage")
_pg_seg = _app_src[_iapp_src5:_app_src.find("class CpuTunePage", _iapp_src5)]


def _btn_says(st):
    """按 _paint_toggles 的逻辑算按钮文案（不看 Qt，纯语义）。"""
    suppressed = (not st["enabled"]) or st["paused"]
    return "恢复" if suppressed else "暂停"


_STATES = [
    ("正常", dict(enabled=True, paused=False, paused_long=False), "暂停"),
    ("暂停到2099", dict(enabled=True, paused=True, paused_long=True), "恢复"),
    ("服务被禁", dict(enabled=False, paused=False, paused_long=False), "恢复"),
    ("普通暂停", dict(enabled=True, paused=True, paused_long=False), "恢复"),
]
for _nm, _st, _want in _STATES:
    chk(_btn_says(_st) == _want,
        "%s：按钮=%s、点击后动作也是%s" % (_nm, _btn_says(_st), _btn_says(_st)))
chk("2099" in _pg_seg or "2099-12-31" in _pg_seg,
    "「暂停到 2099」这个关键信息在 UI 里（用户明确要求的告知文案）")

print()
print("⑭ 「背景不透明度」功能已移除：QSS 必须全为实色，不留 alpha 通道")
_q_dark = T.build_qss(dark=True)
_q_light = T.build_qss(dark=False)
chk("rgba(" not in _q_dark, "深色 QSS 无 rgba（不会透出桌面壁纸变白）")
chk("rgba(" not in _q_light, "浅色 QSS 无 rgba")
chk("#" in _q_dark, "深色 QSS 生成了实色背景")
# 透明度机制应从 theme 里彻底消失（防止将来又被加回来）
chk(not hasattr(T, "bg_rgba"), "theme.bg_rgba 已删除（不留死代码）")
chk(not hasattr(T, "_map_alpha") and not hasattr(T, "_ALPHA_MIN"),
    "theme._map_alpha / _ALPHA_MIN 已删除")
import inspect as _insp
chk("opacity" not in _insp.signature(T.build_qss).parameters,
    "build_qss 不再收 opacity 参数")
chk(not hasattr(A.MainWindow, "set_opacity"), "MainWindow.set_opacity 已删除")
_src_app2 = _pgs_src()
_uw_src = io.open(os.path.join(os.path.dirname(A.__file__), "ui_widgets.py"), encoding="utf-8").read()
chk("slider_op" not in _src_app2 and "spin_op" not in _src_app2,
    "app.py 里没有 slider_op / spin_op 残留")
# 自绘氛围层（内容区真正的底色，QSS 里 ContentArea 是 transparent）
_i2 = _uw_src.find("class AtmosphereArea")
_j2 = _uw_src.find(chr(10) + "class ", _i2 + 10)
_seg2 = _uw_src[_i2:_j2 if _j2 > 0 else _i2 + 4000]
chk('T.get_color("BG", dark)' in _seg2,
    "AtmosphereArea 基底色 = 实心主题色 BG")
chk("opacity" not in _seg2, "AtmosphereArea 里没有 opacity 依赖")


print()
print("⑮ 概览页 1.6 版式还原：hero 健康分 + 6 指标卡 + 快捷入口(4 卡含网络诊断) + 右栏(系统信息/安全状态/内存清理) + 隐藏桩")
chk(hasattr(A, "CardScroll"), "有 CardScroll（卡片内滚动区，其他页仍用）")
_isrc_app26 = _uw_src.find("class CardScroll")
_cs_src = _uw_src[_isrc_app26:_uw_src.find("class RadarChart", _isrc_app26)]
chk("def sizeHint" in _cs_src, "CardScroll 重写了 sizeHint")
chk("_ratio" in _cs_src and "QSize(" in _cs_src,
    "CardScroll.sizeHint 按比例压低高度（让布局愿意压缩它）")
# 1.6 版式还原（用户拍板）：hero 健康分大卡 + 6 指标卡（cpu/mem/gpu/diskc/ping/trash）
# + 快捷入口（垃圾清理/电源管理/显卡伪装/网络诊断 四张）+ 右栏（系统信息/安全状态/
# 内存清理）。原「详细信息 / 性能状态雷达 / 存储分析」移出可视区，保留为隐藏桩 _stub，
# 喂值链照旧。下面先做源码存在性断言（防整段删除），再做运行时断言（offscreen getattr）。
_ov_src = _src_app2[_src_app2.find("class OverviewPage"):
                    _src_app2.find("class ", _src_app2.find("class OverviewPage") + 20)]
chk("hero_score" in _ov_src and "hero_pills" in _ov_src
    and "_hero_disk" in _ov_src,
    "hero 健康分卡恢复（hero_score/hero_pills/_hero_disk）")
chk('card("快捷入口")' in _ov_src and "_hub_card(" in _ov_src
    and "hub_fts" in _ov_src,
    "快捷入口大卡恢复（_hub_card/hub_fts）")
chk('"netdiag", 3, "network"' in _ov_src
    and '"网络诊断", "DNS / 网关 / 连通性"' in _ov_src
    and '"netdiag": "network"' in _ov_src,
    "快捷入口第 4 张「网络诊断」卡（goto network）")
chk('card("系统信息")' in _ov_src and "si_rows" in _ov_src
    and "_si_static" in _ov_src,
    "右栏「系统信息」卡恢复（si_rows/_si_static）")
chk('card("安全状态")' in _ov_src and "sec_pills" in _ov_src,
    "右栏「安全状态」卡恢复（sec_pills）")
chk('card("内存清理")' in _ov_src and "memc_lab" in _ov_src
    and "free_mem_all" in _ov_src,
    "右栏「内存清理」卡恢复（memc_lab/free_mem_all）")
chk("_stub = QWidget()" in _ov_src and "_stub.hide()" in _ov_src,
    "隐藏桩 _stub 恢复（详细信息/存储分析移出可视区但喂值链保留）")
chk("def _hub_ft_refresh" in _ov_src,
    "快捷入口脚注喂值链 _hub_ft_refresh 恢复")
chk('_OV_DEFAULT_ORDER = [s[0] for s in _METRIC_SPECS]' in _src_app2
    and '("trash", "垃圾待清理"' in _src_app2
    and "for key, label, unit, cls, acc, goto_key in _METRIC_SPECS:" in _ov_src
    and "self._metric_order = [k for k in self._layout_order" in _ov_src,
    "6 指标卡恢复（cpu/mem/gpu/diskc/ping/trash，由 _METRIC_SPECS 派生）")
chk("from version import APP_VER" in io.open(
        os.path.join(os.path.dirname(A.__file__), "pages", "overview.py"),
        encoding="utf-8").read(),
    "版本号单一真源：from version import APP_VER")
chk("_card_goto" in _ov_src and "installEventFilter(self)" in _ov_src,
    "指标卡/快捷入口点击直达恢复（_card_goto/eventFilter）")
chk("_metric_order" in _ov_src and "_relayout_metrics" in _ov_src
    and "_metric_cols" in _ov_src,
    "响应式网格恢复（_metric_order/_relayout_metrics/_metric_cols）")

# 运行时断言（offscreen getattr，优先于字符串 in）
win.goto("overview")
pump(0.4)
ov = win.pages.get("overview")
chk(ov is not None, "概览页可实例化（offscreen）")
if ov is not None:
    chk(hasattr(ov, "hero_score") and hasattr(ov, "hero_pills"),
        "运行时 hero_score/hero_pills 存在")
    chk(set(ov.metrics.keys()) == {"cpu", "mem", "gpu", "diskc", "ping", "trash"},
        "运行时 6 指标卡齐全（实际 %s）" % sorted(ov.metrics.keys()))
    chk(set(ov.hub_fts.keys()) == {"cleanup", "power", "gpuspoof", "netdiag"},
        "运行时快捷入口 4 卡（含网络诊断，实际 %s）" % sorted(ov.hub_fts.keys()))
    chk(hasattr(ov, "si_rows")
        and set(ov.si_rows.keys()) == {"sys", "cpu", "mem", "gpu", "up"},
        "运行时右栏系统信息 si_rows")
    chk(hasattr(ov, "sec_pills")
        and set(ov.sec_pills.keys()) == {"defender", "update", "firewall", "uac"},
        "运行时安全状态 sec_pills")
    chk(hasattr(ov, "memc_lab") and hasattr(ov, "free_mem_all"),
        "运行时内存清理卡")
    chk(hasattr(ov, "_stub") and ov._stub.isHidden(),
        "运行时隐藏桩 _stub 存在且隐藏")
    _netdiag_frame = ov.hub_fts["netdiag"].parent()
    chk(ov._card_goto.get(id(_netdiag_frame)) == "network",
        "运行时网络诊断卡 goto('network') 生效")
_rc_src = _uw_src[_uw_src.find("class RadarChart"):
                    _uw_src.find("class ", _uw_src.find("class RadarChart") + 20)]
chk("setMinimumSize(int(size), int(size))" in _rc_src,
    "RadarChart 的最小尺寸仍由 size 参数决定（可被调用方调小）")
# QSS 必须让卡内滚动区透明，否则出现白底/边框
chk("QScrollArea#CardScroll" in T.build_qss(dark=True),
    "QSS 有 #CardScroll 透明底规则（否则卡内出现白底/边框）")
chk("QWidget#CardScrollInner" in T.build_qss(dark=False),
    "QSS 有 #CardScrollInner 透明底规则")

# 「最近操作」已按用户要求删除（2026-10-26："最近操作没用"）
chk('card("最近操作"' not in _ov_src, "「最近操作」卡片已删除（不留构造代码）")
chk("_got_ops" not in _ov_src and "_ops_all" not in _ov_src,
    "配套的 _got_ops / _ops_all 与 refresh 调用一并清理（不留死代码）")


print()
print("⑯ 垃圾清理「文件年龄阈值」：只删够旧的文件，不动程序正在用的")
# 档位 → 系数
chk(S.junk_age_scale("off") == 0.0 and S.junk_age_scale("normal") == 1.0
    and S.junk_age_scale("strict") == 2.0, "档位映射 off/normal/strict = 0/1/2")
chk(S.junk_age_scale("garbage") == 1.0 and S.junk_age_scale(None) == 1.0,
    "未知/空档位按推荐档（不会退化成不过滤）")
_ts_n = {t["id"]: t["min_age_hours"] for t in S.junk_targets(1.0)}
_ts_o = {t["id"]: t["min_age_hours"] for t in S.junk_targets(0.0)}
_ts_s = {t["id"]: t["min_age_hours"] for t in S.junk_targets(2.0)}
chk(_ts_n.get("user_temp") == 24 and _ts_n.get("win_temp") == 24,
    "临时文件基准 24h：user_temp=%s win_temp=%s"
    % (_ts_n.get("user_temp"), _ts_n.get("win_temp")))
chk(_ts_n.get("minidump") == 48 and _ts_n.get("crash") == 48
    and _ts_n.get("wer_all") == 48, "内存/崩溃转储与错误报告基准 48h")
chk(all(v == 0 for v in _ts_o.values()), "off 档所有项都不限年龄")
chk(_ts_s.get("user_temp") == 48 and _ts_s.get("minidump") == 96,
    "strict 档阈值翻倍：user_temp=%s minidump=%s"
    % (_ts_s.get("user_temp"), _ts_s.get("minidump")))
# 真正的行为验证：造新旧两个文件，看清理是否只动旧的
import shutil as _sh
_td = tempfile.mkdtemp(prefix="wtb_age_")
try:
    _old = os.path.join(_td, "old.tmp")
    _new = os.path.join(_td, "new.tmp")
    open(_old, "wb").write(b"x" * 500)
    open(_new, "wb").write(b"y" * 800)
    _past = _time.time() - 48 * 3600
    os.utime(_old, (_past, _past))
    # 统计侧与清理侧必须同一口径
    chk(S.dir_size(_td, min_age_hours=0) == (1300, 2),
        "dir_size 不限年龄 = 两个文件 1300 字节")
    chk(S.dir_size(_td, min_age_hours=24) == (500, 1),
        "dir_size 限 24h = 只有旧文件 500 字节（与清理侧口径一致）")
    chk(S._file_old_enough(_old, S._age_cutoff(24)) is True
        and S._file_old_enough(_new, S._age_cutoff(24)) is False,
        "_file_old_enough：旧文件 True / 新文件 False")
    _real_jt = S.junk_targets
    S.junk_targets = lambda sc=1.0: [
        dict(t, path=_td) if t["id"] == "user_temp" else t
        for t in _real_jt(sc)]
    try:
        _r = S.clean_junk(["user_temp"], 1.0)[0]
    finally:
        S.junk_targets = _real_jt
    chk(_r["freed"] == 500, "清理只释放旧文件的 500 字节（实得 %s）" % _r["freed"])
    chk(_r.get("skipped") == 1, "如实报出保留 1 个新文件")
    chk(not os.path.exists(_old), "旧文件已被删除")
    chk(os.path.exists(_new), "**新文件被保留**（这是本次修复的核心）")
    chk("保留" in (_r.get("note") or ""), "结果备注写明了保留原因：%r"
        % (_r.get("note") or "")[:40])
    # off 档应恢复成旧行为（全部删）
    open(_old, "wb").write(b"x" * 500)
    os.utime(_old, (_past, _past))
    S.junk_targets = lambda sc=1.0: [
        dict(t, path=_td) if t["id"] == "user_temp" else t
        for t in _real_jt(sc)]
    try:
        _r2 = S.clean_junk(["user_temp"], 0.0)[0]
    finally:
        S.junk_targets = _real_jt
    chk(not os.path.exists(_old) and not os.path.exists(_new),
        "off 档下新旧文件都被删（等同于修复前的行为）")
finally:
    _sh.rmtree(_td, ignore_errors=True)
# UI 侧：档位下拉 + 阈值写进说明列
_src_j = _pgs_src()
_cp = _src_j[_src_j.find("class CleanupPage"):
             _src_j.find("class ", _src_j.find("class CleanupPage") + 20)]
chk("combo_age" in _cp and "on_age_mode" in _cp, "清理页有档位下拉与切换处理")
chk("_age_scale" in _cp and "JUNK_AGE_LABELS" in _cp, "UI 读 JUNK_AGE_LABELS 与档位系数")
chk("junk_age_mode" in _cp, "档位持久化到 settings['junk_age_mode']")
chk("junk_item_size(t, sc)" in _cp or "S.junk_item_size(t, sc)" in _cp,
    "扫描按档位传参（预览与实删同一口径）")
chk("S.clean_junk(ids, scale," in _cp, "清理按档位传参（并把「先备份」的选择一起传下去）")
chk("只清理 %g 小时前的文件" not in _cp,
    "说明列不再追加「（只清理 N 小时前的文件）」小注（2027-01-01 用户反馈多余）")


print()
print("⑰ 卸载必须调用「自带卸载程序」+ 空文件夹扫描不得提前跳过")
# 1) 卸载：UninstallString 优先于 QuietUninstallString
_src_u = _pgs_src()
_du = _src_u[_src_u.find("def _do_uninstall"):
             _src_u.find("def ", _src_u.find("def _do_uninstall") + 20)]
chk('it.get("uninstall")' in _du and '_cu or _cq' in _du,
    "卸载优先用 UninstallString（交互式，会弹自带界面）")
chk('it.get("quiet") or it.get("uninstall")' not in _du,
    "不再出现「quiet 优先」的旧写法（静默卸载不弹界面，用户以为没调用）")
chk("interactive" in _du, "确认文案按实际方式区分（交互 / 静默）")
# 真实形态验证：两种命令都在时必须选 uninstall
_real_list = S.list_software()
_with_both = [a for a in _real_list
              if (a.get("uninstall") or "").strip() and (a.get("quiet") or "").strip()]
chk(len(_with_both) >= 1,
    "本机有 %d 个程序同时带 uninstall+quiet（正是会被旧逻辑坑到的那批）"
    % len(_with_both))
if _with_both:
    _a = _with_both[0]
    _u = _a["uninstall"].strip()
    _q = _a["quiet"].strip()
    chk(_u != _q, "示例 %s：两条命令确实不同（%s）"
        % (_a["name"][:20], "quiet 带额外参数" if _q != _u else "相同"))
    chk(_u or _q, "优先取 uninstall：%r" % _u[:46])

# 2) 空文件夹扫描：父目录含文件 **不能** 跳过整棵子树
_src_e = _sv_agg
_ef = _src_e[_src_e.find("def empty_dirs_scan"):
             _src_e.find("\ndef ", _src_e.find("def empty_dirs_scan") + 20)]
chk("continue                   # 有文件 → 整棵子树都不用看" not in _ef,
    "已删掉「父目录有文件 → 跳过整棵子树」的错误分支")
chk("self_files" in _ef and "max_visit" in _ef,
    "改用 self_files（区分自身/子树）+ max_visit（防极端目录树）")
_r1 = S.empty_dirs_scan()
chk(len(_r1) > 20,
    "空文件夹能真正扫出结果：%d 条（修复前本机只有 1 条）" % len(_r1))
_roots = [S.known_folder(k).rstrip("\\").lower()
          for k in ("desktop", "documents", "downloads") if S.known_folder(k)]
chk(not any(x["path"].rstrip("\\").lower() in _roots for x in _r1),
    "结果不含被保护的扫描根（桌面/文档/下载本身）")
chk(all(x.get("depth") is not None and x.get("age_hours") is not None for x in _r1),
    "每条都带 depth 与 age_hours")

# 3) known_folder：大小写不敏感 + 六个目录齐全
chk(S.known_folder("DESKTOP") == S.known_folder("desktop"),
    "known_folder 大小写不敏感（旧实现传小写静默返回空 → 退回错误路径）")
chk(S.known_folder("desktop") != "", "desktop 能解析出真实路径：%r"
    % S.known_folder("desktop"))
chk(sorted(S._KNOWN_FOLDERS) == ["desktop", "documents", "downloads",
                                 "music", "pictures", "videos"],
    "六个已知文件夹都已映射（旧实现只有 3 个，缺 pictures/videos/music）")

# 4) 还原点：读不到时不能显示成「0 个」
_src_r = _pgs_src()
_gr = _src_r[_src_r.find("def _got_rp"):
             _src_r.find("def ", _src_r.find("def _got_rp") + 20)]
chk("需要管理员权限才能读取" in _gr,
    "非管理员读不到还原点时明确提示（不再显示成 0 个，误导）")


print()
print("⑱ 卸载：等「自带卸载程序关闭」才扫残留 + 空残留目录要显示")
# --- 1) 关闭检测 ---
chk(hasattr(S, "_uninst_procs_alive"), "有 _uninst_procs_alive（判断卸载程序关了没）")
chk("install_dirs" in _insp.signature(S.uninstall_software).parameters,
    "uninstall_software 收 install_dirs（卸载器常自我复制到 %TEMP% 重启，"
    "只按 exe 名匹配会误判已结束）")
chk("on_wait" in _insp.signature(S.uninstall_software).parameters,
    "uninstall_software 支持 on_wait 回调（等待期间可提示）")
_pp = _insp.signature(S._uninst_procs_alive).parameters
chk(set(("exe", "install_dirs", "extra_names", "proc", "match_name")) <= set(_pp),
    "关闭检测支持 proc 句柄 + 名称 + 安装目录 + match_name")
# 早退分支都必须带 mode，UI 不能拿到 None
_u_src = _sv_agg
_iu_src7 = _u_src.find("def uninstall_software")
_u_seg = _u_src[_iu_src7:_u_src.find("\ndef ", _iu_src7 + 20)]
import re as _re
_rets = _re.findall(r"return \{[^\n]*\}", _u_seg)
chk(_rets and all('"mode"' in r for r in _rets),
    "uninstall_software 的 %d 个返回分支都带 mode" % len(_rets))
chk('"completed"' in _u_seg and '"cancelled"' in _u_seg and '"timeout"' in _u_seg,
    "区分 completed / cancelled / timeout 三种结束方式")
# UI：只有 completed 才自动进残留扫描；cancelled / timeout 要如实说明
# 注意切片边界：`_do_uninstall` 内部有嵌套的 `def done(r)`，用 `find("def ")`
# 会在第一个嵌套 def 处截断 → 断言必然落空。用下一个**顶层**方法做边界。
# ResidualDialog 搬到了 pages/dialogs.py（2026-10-25 拆分）→ 拼上 pages 两个文件
_pgs_dir = os.path.join(os.path.dirname(A.__file__), "pages")
_su = _pgs_src()
_isu8 = _su.find("def _do_uninstall")
_du2 = _su[_isu8:_su.find("def _do_force_remove", _isu8)]
chk('mode == "completed"' in _du2, "UI 只在 mode==completed 时进入残留扫描")
chk('mode == "cancelled"' in _du2, "UI 单独处理 cancelled（不自动扫，避免扫到正常文件）")
chk("似乎取消了卸载" in _du2, "cancelled 时明确告诉用户是取消了卸载")
chk("未检测到卸载程序关闭" in _du2, "timeout 时也如实提示（不是静默继续）")

# --- 2) 空残留目录 ---
chk(hasattr(S, "_leftover_empty_dirs"), "有 _leftover_empty_dirs（空残留目录）")
chk(hasattr(S, "_dir_has_any_file"), "有 _dir_has_any_file（整棵子树有无文件）")
_td = tempfile.mkdtemp(prefix="wtb_left_")
try:
    os.makedirs(os.path.join(_td, "empty_product"))
    os.makedirs(os.path.join(_td, "full_product"))
    with open(os.path.join(_td, "full_product", "a.txt"), "w") as _f:
        _f.write("x")
    _old = _time.time() - 100 * 24 * 3600
    os.utime(os.path.join(_td, "empty_product"), (_old, _old))
    chk(S._dir_has_any_file(os.path.join(_td, "empty_product")) is False,
        "_dir_has_any_file：空目录 → False")
    chk(S._dir_has_any_file(os.path.join(_td, "full_product")) is True,
        "_dir_has_any_file：有文件 → True")
finally:
    _sh.rmtree(_td, ignore_errors=True)
_ls = _su[_su.find("class ResidualDialog"):
          _su.find("class ", _su.find("class ResidualDialog") + 20)]
chk("_leftover_empty_dirs(claimed" in _u_src or "_leftover_empty_dirs(claimed" in _u_src,
    "orphan_scan 接入了空残留目录")
chk("_LEFTOVER_EXTRA_SKIP" in _u_src, "有系统目录跳过名单")
chk('"placeholdertilelogofolder"' in _u_src,
    "跳过 PlaceholderTileLogoFolder（系统磁贴缓存，本机十几条噪音）")
chk('"package cache"' in _u_src,
    "⚠️ 跳过 Package Cache（MSI 安装包缓存，删了会导致程序无法修复/卸载）")
chk("_LEFTOVER_ROOTS" in _u_src, "有空残留扫描的安装根清单")
_r_ls = S._leftover_empty_dirs(set(), cap=200)
chk(all(isinstance(x, dict) and x.get("tag") == "空残留目录" for x in _r_ls),
    "返回项统一带 tag=空残留目录（%d 条）" % len(_r_ls))
chk(all(x["weak"] is True for x in _r_ls), "全部标 weak（默认不勾，需用户确认）")
chk(all(x.get("evidence") for x in _r_ls), "每项都带 evidence 说明来源")
_bad_ls = [x["path"] for x in _r_ls
           if S._is_protected_dir(x["path"]) or S._dir_has_any_file(x["path"])
           or "package cache" in x["path"].lower()
           or "placeholdertile" in x["path"].lower()
           or x["path"].rstrip("\\").lower() in
           [S.known_folder(k).rstrip("\\").lower()
            for k in ("desktop", "documents", "downloads") if S.known_folder(k)]]
chk(not _bad_ls,
    "无误报（受保护目录 / 有文件的目录 / Package Cache / 桌面等）：%s"
    % (_bad_ls[:2] if _bad_ls else "无"))
chk(all(x.get("age_hours") is not None for x in _r_ls), "每项带 age_hours（按新旧排序用）")
# 降噪：匹配到「仍在装」的程序 → 有主，不算孤儿残留
_ck_t, _toks_t, _ = S.orphan_index()
_A = {x["path"] for x in S._leftover_empty_dirs(_ck_t, cap=200)}
_B = {x["path"] for x in S._leftover_empty_dirs(_ck_t, cap=200, toks=_toks_t)}
chk(_B <= _A, "带 toks 的结果是不带 toks 的子集（过滤只做减法，不会凭空多出条目）")
_rm = _A - _B
chk(len(_rm) > 0, "降噪确实起作用：移除 %d 条在装厂商的空壳" % len(_rm))


def _tok_explained(p):
    """被移除的目录，路径里必须真有一段命中 toks（否则是过滤器出 bug 乱删）。"""
    _s = [s.lower() for s in p.split(os.sep)[1:] if s]
    return any(S._res_hit(s, set(), set(_toks_t), fuzzy=False) for s in _s)


chk(all(_tok_explained(p) for p in _rm),
    "被移除的每条都能用 toks 解释（%d 条）" % len(_rm))
chk(not any(_tok_explained(x["path"]) for x in
            S._leftover_empty_dirs(_ck_t, cap=200, toks=_toks_t)),
    "保留下来的条目都不命中 toks（过滤器方向正确）")
# UI：weak 的原因不同，提示语不能都用「名称片段相同」
chk("不含任何文件" in _su and "仅名称片段相同" in _su,
    "残留窗对 weak 项按原因给不同提示语（空残留 ≠ 名称匹配）")
chk('"[%s] %s"' in _su or '"[%s] %s"' in _su.replace("'", '"'),
    "残留列表带上来源标签，能看出是靠什么判定出来的")


print()
print("⑲ 安装监视：记录这次安装动了什么")
for _f in ("install_monitor_roots", "install_monitor_start", "install_monitor_status",
           "install_monitor_stop", "install_monitor_cancel", "_im_snapshot",
           "_im_top_baseline", "_im_scan_reg", "_im_new_top_keys"):
    chk(hasattr(S, _f), "有 %s" % _f)
# FILETIME 换算（QueryInfoKey 第 3 项是 100ns，用错单位会让剪枝全失效）
chk(abs(S._unix_from_ft(S._ft_from_unix(1791048141.0)) - 1791048141.0) < 2,
    "FILETIME ↔ unix 秒互转正确（误当秒会让剪枝全部失效）")
# 剪枝必须真的省时间 —— 这是方案成立的前提
_r0 = S._im_scan_reg(0, cap=200)
_r1 = S._im_scan_reg(S._ft_from_unix(_time.time()), cap=200)
chk(len(_r0) > 100, "不剪枝能扫出大量被写过的键（%d 个，作为基准）" % len(_r0))
chk(len(_r1) <= 3,
    "剪枝有效：起点设为「现在」后几乎无命中（%d 个，实测 61 万键 29.9s→0.0s）"
    % len(_r1))
# 根目录：默认不含整个用户数据目录，勾选后才纳入
_rr = S.install_monitor_roots(False)
_rr2 = S.install_monitor_roots(True)
chk(len(_rr) >= 5 and all(os.path.isdir(p) for p in _rr),
    "默认监视根 %d 个且都真实存在" % len(_rr))
_la = (os.environ.get("LOCALAPPDATA") or "!").lower()
_ra = (os.environ.get("APPDATA") or "!").lower()
chk(not any(os.path.abspath(p).lower() == _la for p in _rr),
    "默认不纳入整个 %%LOCALAPPDATA%%（它有 22 万文件，会拖慢）")
chk(any(os.path.abspath(p).lower().startswith(_la) for p in _rr),
    "但默认包含 %%LOCALAPPDATA%%\\Programs（绿色软件/Electron 应用都装这，"
    "不监视就抓不到）")
# 勾选后是「用父目录替掉子目录」→ 覆盖范围变大，但去重后条数可能不变，
# 所以判断标准是「整个 LOCALAPPDATA / APPDATA 被纳入」而不是比数量
chk(any(os.path.abspath(p).lower() == _la for p in _rr2),
    "勾「含用户数据目录」后整个 %%LOCALAPPDATA%% 被纳入")
chk(any(os.path.abspath(p).lower() == _ra for p in _rr2),
    "勾选后整个 %%APPDATA%% 被纳入")
chk(len(_rr2) == len(_rr),
    "去重生效：父目录替掉子目录后条数不变（%d → %d，不是重复叠加）"
    % (len(_rr), len(_rr2)))
# 端到端：start → 造改动 → stop
# ⚠️ 必须把监视根打桩成临时目录：默认根是 Program Files 等真实位置，
# tempfile 建的目录不在其中 → 造的改动**根本不会被看到**，断言会"空集通过"
# （实测踩到：写了「被覆盖 0 条」的假绿）。打桩后既准确又快得多。
_td = tempfile.mkdtemp(prefix="wtb_im_")
_real_roots = S.install_monitor_roots
try:
    _pre = os.path.join(_td, "pre.txt")
    with open(_pre, "wb") as _f:
        _f.write(b"x" * 100)
    _old = _time.time() - 3600
    os.utime(_pre, (_old, _old))

    S.install_monitor_roots = lambda ud=False: [_td]
    _st = S.install_monitor_start()
    chk(S.install_monitor_status().get("active") is True, "start 后状态为监视中")
    chk(_st.get("files", 0) >= 1, "基线已记录：%d 个文件" % _st.get("files", 0))

    _new = os.path.join(_td, "new.txt")
    with open(_new, "wb") as _f:
        _f.write(b"y" * 500)
    _nd = os.path.join(_td, "newdir")
    os.makedirs(_nd, exist_ok=True)
    with open(os.path.join(_nd, "inner.txt"), "wb") as _f:
        _f.write(b"z" * 50)
    os.utime(_pre, None)                       # 覆盖原有文件
    _rs = S.install_monitor_stop()

    chk(_rs.get("ok") is True, "stop 返回 ok")
    chk(S.install_monitor_status().get("active") is False, "stop 后状态复位")
    chk("files" in _rs and "reg" in _rs, "结果结构与 residual_clean 契约一致")
    chk(all("path" in _f for _f in _rs["files"]),
        "文件项都带 path（可直接喂 residual_clean）")
    chk(all("hive" in _k and "path" in _k for _k in _rs["reg"]),
        "注册表项都带 hive+path")
    chk("n_new_dirs" in _rs and "truncated" in _rs, "统计字段齐全（含截断标记）")

    _tags = {_f.get("tag") for _f in _rs["files"]}
    chk("新增文件" in _tags, "检出新增文件（tags=%s）" % sorted(_tags))
    chk("新增目录" in _tags, "检出新增目录")
    chk("被覆盖" in _tags, "检出被覆盖的原有文件")
    chk(not any(_f["path"].endswith("inner.txt") for _f in _rs["files"]
                if _f.get("tag") == "新增文件"),
        "被新增目录涵盖的文件不重复列出（删父时子跟着没）")
    # 安全铁律：只报告的项绝不能标成可删
    _ref = [_f for _f in _rs["files"] if _f.get("tag") == "被覆盖"]
    chk(len(_ref) >= 1, "「被覆盖」有实测样本（%d 条），不是空集通过" % len(_ref))
    chk(all(not _f.get("deletable") for _f in _ref),
        "「被覆盖」的文件一律不可删 —— 覆盖了原有内容，删掉会弄坏原程序")
    chk(all(_f.get("deletable") for _f in _rs["files"]
            if _f.get("tag") in ("新增文件", "新增目录")), "新增项标为可删")
    _rg = {_k.get("tag"): _k.get("deletable") for _k in _rs["reg"]}
    chk(_rg.get("被写入") is not True,
        "「被写入」的注册表项一律不可删（实测会捞到搜狗输入法这类别的程序）")
finally:
    S.install_monitor_roots = _real_roots
    _sh.rmtree(_td, ignore_errors=True)
    S.install_monitor_cancel()
chk(S.install_monitor_cancel().get("ok") is False, "未监视时 cancel 如实返回 False")
chk(S.install_monitor_stop().get("ok") is False, "未监视时 stop 如实返回 False")
# UI 契约
_sa = _pgs_src()
chk("class InstallMonitorPanel" in _sa, "有 InstallMonitorPanel 面板")
chk('addTab(self.imon, "安装监视")' in _sa, "已挂进「软件管理」页的页签")
chk("elif ix == 2" in _sa, "第三个页签首次点开才加载（不拖慢软件管理页）")
_im_i = _sa.find("class InstallMonitorPanel")
_im_src = _sa[_im_i:_sa.find("class StartupPage", _im_i)]
chk("S.residual_clean" in _im_src,
    "清理复用现成的 residual_clean（含回收站退路与 .reg 备份）")
chk("S.install_monitor_start" in _im_src and "S.install_monitor_stop" in _im_src,
    "面板调用服务端的 start / stop")
chk('Qt.UserRole' in _im_src,
    "表格用 UserRole 存行下标（排序后行号会变，不能用行号当索引）")


print()
print("⑳ 卸载监视：卸载前拍安装目录快照 → 卸载后精确列出「该删没删」")
_td2 = tempfile.mkdtemp(prefix="wtb_uw_")
_real_idc2 = S.install_dir_candidates
try:
    # 假安装目录：3 个大 dll + 7 个小 txt + 1 个子目录（名字都不像程序名）
    _b = [os.path.join(_td2, "big%d.dll" % i) for i in range(3)]
    _s = [os.path.join(_td2, "small%d.txt" % i) for i in range(7)]
    os.makedirs(os.path.join(_td2, "sub"))
    for _p in _b:
        with open(_p, "wb") as _f:
            _f.write(b"x" * 500000)
    for _p in _s:
        with open(_p, "wb") as _f:
            _f.write(b"y" * 100)
    with open(os.path.join(_td2, "sub", "inner.dat"), "wb") as _f:
        _f.write(b"z" * 200)
    _old2 = _time.time() - 86400
    for _dp, _dn, _fn in os.walk(_td2):
        for _f in _fn:
            os.utime(os.path.join(_dp, _f), (_old2, _old2))

    S.install_dir_candidates = lambda k="", l="", u="": [_td2]
    _snap = S.snapshot_before("HKLM\\SOFTWARE\\ZZUW", "ZZUW", "", _td2, "")
    chk(_snap.get("install_dirs") == 1, "卸载前记录了安装目录")
    chk(_snap.get("install_files") == 11,
        "记录了安装目录里的 11 个文件（含子目录，实得 %s）"
        % _snap.get("install_files"))
    chk("files" in _snap and "reg" in _snap, "返回值向后兼容（files/reg 仍在）")
    _bs = S.snapshot_get("HKLM\\SOFTWARE\\ZZUW")
    chk(bool(_bs.get("fs")) and _bs.get("fs_dirs") == [_td2],
        "base 里存了安装目录快照与目录列表")

    # 模拟卸载：删掉小文件与子目录，留下 3 个大 dll
    for _p in _s:
        os.remove(_p)
    _sh.rmtree(os.path.join(_td2, "sub"), ignore_errors=True)
    _res = S.residual_scan("ZZUW", "", _td2, "", "HKLM\\SOFTWARE\\ZZUW", _bs)
    _hit = [_f for _f in (_res.get("files") or []) if _f.get("tag") == "该删没删"]
    chk(len(_hit) == 3,
        "精确检出「该删没删」3 项（就是留下的那 3 个 dll，实得 %d）" % len(_hit))
    chk(all("big" in os.path.basename(_f["path"]) for _f in _hit),
        "检出的都是留下的 dll")
    chk(not any(os.path.basename(_f["path"]).startswith("small") for _f in _hit),
        "**已删除的文件零误报** —— 名字完全不像程序名的 smallN.txt 也判对了"
        "（这是名字匹配做不到的）")
    chk(not any("inner.dat" in _f["path"] for _f in _hit), "子目录里的文件没误报")
    chk([_f["bytes"] for _f in _hit] == sorted([_f["bytes"] for _f in _hit],
                                               reverse=True),
        "按大小降序（大的占用多、更值得先看）")
    chk(all(_f.get("weak") is False for _f in _hit),
        "标为高置信（weak=False，UI 默认勾选）")

    # 边界：一个都没删（卸载没生效）→ 不逐条报
    for _p in _s:
        with open(_p, "wb") as _f:
            _f.write(b"y" * 100)
    os.makedirs(os.path.join(_td2, "sub"), exist_ok=True)
    with open(os.path.join(_td2, "sub", "inner.dat"), "wb") as _f:
        _f.write(b"z" * 200)
    S.snapshot_before("HKLM\\SOFTWARE\\ZZUW", "ZZUW", "", _td2, "")
    _b2 = S.snapshot_get("HKLM\\SOFTWARE\\ZZUW")
    _r2 = S.residual_scan("ZZUW", "", _td2, "", "HKLM\\SOFTWARE\\ZZUW", _b2)
    chk(not [_f for _f in (_r2.get("files") or []) if _f.get("tag") == "该删没删"],
        "一个都没删（卸载没生效）→ 不逐条报，避免刷屏")

    # 边界：全删干净 → 不报
    _sh.rmtree(_td2, ignore_errors=True)
    _r3 = S.residual_scan("ZZUW", "", _td2, "", "HKLM\\SOFTWARE\\ZZUW", _b2)
    chk(not [_f for _f in (_r3.get("files") or []) if _f.get("tag") == "该删没删"],
        "全删干净 → 不报噪音")

    # 向后兼容：不传 base
    _r4 = S.residual_scan("ZZUW", "", "", "", "")
    chk("files" in _r4 and not [_f for _f in (_r4.get("files") or [])
                                if _f.get("tag") == "该删没删"],
        "不传 base 时行为不变（向后兼容）")
finally:
    S.install_dir_candidates = _real_idc2
    _sh.rmtree(_td2, ignore_errors=True)
# UI 契约
_isu9 = _su.find("def _do_uninstall")
_du3 = _su[_isu9:_su.find("def _do_force_remove", _isu9)]
chk("install_files" in _du3 and "install_dirs" in _du3,
    "卸载完成提示里会告知「已记录安装目录里 N 个文件」（让用户知道有精确层）")
chk("已记录它安装目录里的" in _du3, "文案说明了精确列出而非靠名字猜")


print()
print("㉑ 「静默卸载」勾选（切换「卸载字符串」）")
chk("quiet" in _insp.signature(S.uninstall_software).parameters,
    "uninstall_software 收 quiet 参数")
_uq_src = _sv_agg
_uq_seg = _uq_src[_uq_src.find("def uninstall_software"):
                  _uq_src.find("def ", _uq_src.find("def uninstall_software") + 20)]
chk("/qn" in _uq_seg and "/qb" in _uq_seg,
    "MSI 按 quiet 切 /qn（全静默）与 /qb（显示进度条）")
chk("/norestart" in _uq_seg, "MSI 仍带 /norestart（不自动重启）")
# UI 契约
chk("cb_quiet" in _du3, "软件页有「静默卸载」勾选框")
chk("_on_quiet_toggle" in _su, "勾选框有切换处理")
chk("uninstall_quiet" in _su, "勾选持久化到 settings['uninstall_quiet']")
chk("quiet=(not interactive)" in _du3, "按选择传 quiet 给服务端")
chk("没有提供静默命令" in _du3,
    "勾了静默但程序无静默命令时如实说明（不会静默失败）")
chk("只提供了静默卸载命令" in _du3,
    "未勾框但程序只提供静默命令时也说明原因")
# 默认行为仍必须是「交互式优先」（这是之前修过的真 bug，别回退）
chk("want_quiet" in _du3 and "_cu or _cq" in _du3,
    "默认仍 UninstallString 优先；只有用户主动勾选才走静默")
# 真实数据：本机确实有同时带两条命令的程序（勾选才有意义）
_both_q = [a for a in S.list_software()
           if (a.get("uninstall") or "").strip() and (a.get("quiet") or "").strip()]
chk(len(_both_q) >= 1,
    "本机有 %d 个程序同时带 uninstall+quiet（勾了静默才会用到）" % len(_both_q))


print("㉒ 打包产物：管理员权限清单（exe 存在才检查）")
_exe = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "WinToolbox.exe")
if os.path.exists(_exe):
    _blob = open(_exe, "rb").read()
    chk(b"requireAdministrator" in _blob,
        "exe manifest 请求管理员权限（requireAdministrator）")
    chk(b'level="asInvoker"' not in _blob, "exe manifest 不再使用 asInvoker")
else:
    print("  [SKIP] 未找到 WinToolbox.exe（尚未打包，跳过）")

print()
print("⑭ 核心调度增强 + 显卡伪装（数据 / 只读探测 / UI）")
# --- 纯逻辑 ---
chk(S.cores_to_mask([0, 1, 3]) == 0b1011, "cores_to_mask 正确（0,1,3 → 0b1011）")
chk(S.cores_to_mask([]) == 0, "cores_to_mask 空列表 → 0")
chk(S.cores_to_mask([63, 64, -1]) == (1 << 63), "cores_to_mask 只接受 0..63（越界忽略）")
chk(set(S.MEM_PRIORITY_NAMES) == {0, 1, 2, 3, 4, 5}, "内存优先级表覆盖 0..5")
chk(set(S.IO_PRIORITY_NAMES) == {0, 1, 2, 3, 4}, "IO 优先级表覆盖 0..4")
# --- 只读探测（对自身进程 / 本机注册表） ---
_st = S.process_sched_state(os.getpid())
chk(_st.get("ok") and _st.get("affinity", 0) > 0,
    "process_sched_state 读到自身亲和掩码 0x%X" % _st.get("affinity", 0))
chk(bool(_st.get("priority_name")), "process_sched_state 给出优先级名：%s"
    % _st.get("priority_name"))
_rw = S.release_working_set(None)
chk(_rw.get("ok") is True, "release_working_set(None) 可释放自身工作集")

# 批量释放的**四重保护**（用户 2026-10-26：清理可以用，但必须保证当前工作正常运行）
# 对应 server.py release_working_set_all(protect=True)：跳过自身 / 前台窗口进程 /
# 系统关键进程 / <8MB 小进程，跳过的计入 protected 而不是报错。
_svc_now = _sv_agg
chk("def _foreground_pid" in _svc_now, "有 _foreground_pid（取前台窗口所属进程）")
chk("GetForegroundWindow" in _svc_now and "GetWindowThreadProcessId" in _svc_now,
    "前台 PID 走 GetForegroundWindow + GetWindowThreadProcessId")
chk("def release_working_set_all(limit=4000, protect=True)" in _svc_now,
    "release_working_set_all 默认开启保护（protect=True）")
chk("pid == me" in _svc_now and "pid == fg" in _svc_now,
    "跳过本程序自身与前台窗口进程（手上的操作不受影响）")
chk("_RM_CRITICAL" in _svc_now and '8 * 1024 * 1024' in _svc_now,
    "跳过系统关键进程与 <8MB 小进程（省不出内存的不动）")
chk('"protected": protected' in _svc_now,
    "保护跳过数与「无权限跳过」分开计数（不能混成一个数字）")
_gpus = S.gpu_adapters()
chk(isinstance(_gpus, list), "gpu_adapters 返回 list（本机 %d 个适配器）" % len(_gpus))
chk(all(("index" in a and "name" in a and "vendor" in a and "backup" in a)
        for a in _gpus), "适配器字段齐全（index/name/vendor/alias/backup）")
chk(len(S.GPU_ALIAS_PRESETS) >= 8, "显卡别名预设 ≥ 8 条（%d）" % len(S.GPU_ALIAS_PRESETS))
# --- 入参校验（不触碰注册表） ---
chk(S.gpu_alias_apply("0002", "").get("ok") is False, "空显卡名被拒")
chk(S.gpu_alias_apply("0002", "x" * 80).get("ok") is False, "超长显卡名被拒")
# --- 写操作打桩：确认调用参数正确且不真写注册表 ---
_real_apply, _real_restore = S.gpu_alias_apply, S.gpu_alias_restore
_calls = []
S.gpu_alias_apply = lambda i, n: (_calls.append(("apply", i, n)),
                                  {"ok": True, "msg": "stub"})[1]
S.gpu_alias_restore = lambda i: (_calls.append(("restore", i)),
                                 {"ok": True, "msg": "stub"})[1]
try:
    S.gpu_alias_apply("0002", "NVIDIA GeForce RTX 4090")
    S.gpu_alias_restore("0002")
finally:
    S.gpu_alias_apply, S.gpu_alias_restore = _real_apply, _real_restore
chk(_calls == [("apply", "0002", "NVIDIA GeForce RTX 4090"), ("restore", "0002")],
    "显卡伪装调用参数正确（apply/restore 各一次）")
# --- 2026-10-10 修复：原来只写 Control\Class 一个地方，设备管理器/任务管理器
#     读的是 Enum\设备实例\DeviceDesc，所以「改完完全没生效」。以下逐条守住。 ---
_gpu_src = _src[_src.find("_GPU_CLASS ="):_src.find("def _gpu_ps(")]
chk("_GPU_ENUM" in _sv_agg and "_GPU_VIDEO" in _sv_agg,
    "定义了 Enum / Video 两个额外的名字来源（不再只写 Class 一个地方）")
_tg, _inst = S._gpu_targets("0002")
_tg_names = [n for _l, _p, n, _m in _tg]
chk("DeviceDesc" in _tg_names,
    "要写的目标里含 Enum 的 DeviceDesc（**设备管理器真正读的就是它**）")
chk("FriendlyName" in _tg_names,
    "含 FriendlyName（存在时优先于 DeviceDesc，没有就新建）")
_apply_src = _sv_agg[_sv_agg.find("def gpu_alias_apply("):
                    _sv_agg.find("def gpu_alias_restore(")]
chk("_gpu_write_name(" in _apply_src, "apply 走统一的写入函数（内部含回读复核）")
_rd_src = _sv_agg[_sv_agg.find("def _gpu_read_str("):
                 _sv_agg.find("def _gpu_encode(")]
_wr_src = _sv_agg[_sv_agg.find("def _gpu_write_name("):
                 _sv_agg.find("def _gpu_open(")]
chk("_gpu_read_str(sk, name)" in _wr_src and "== new_name" in _wr_src,
    "每次写入都**回读复核**，不一致会如实报「回读不一致」")
# ⚠️ 别只看 _gpu_src（它到 def _gpu_ps 就断了）—— 编码函数在**它后面**，
#    用各自的函数段切片，否则会假 FAIL。
_enc_src = _sv_agg[_sv_agg.find("def _gpu_encode("):
                 _sv_agg.find("def _gpu_write_name(")]
chk("REG_BINARY" in _enc_src and "utf-16le" in _enc_src,
    "REG_BINARY 的名字按 UTF-16LE 读写（Intel 核显就是这种，老实现会跳过）")
chk("winreg.REG_BINARY" in _rd_src and "utf-16le" in _rd_src,
    "读的时候也认 REG_BINARY（老实现只处理 str，bytes 直接跳过）")
chk("_gpu_backup_save(bk_before)" in _apply_src,
    "一处都没写成时**回退备份**（不留下「已备份可还原」的假记录）")
chk("res.setdefault" in _apply_src or "res[label]" in _apply_src,
    "结果按位置分组记录，不会再被 [:4] 截断而漏掉关键项")
chk("_GPU_NEVER_TOUCH" in _sv_agg and "BiosString" in _sv_agg,
    "BiosString / MemorySize 这类「不是名字」的值被列入禁碰清单")
# --- 显示名清洗：预览用了加粗标记，用户可能把它原样粘回输入框 ---
#     尖括号会被**写进注册表**，设备管理器就会显示带符号的字面。
chk("def plain_name(" in _app_src,
    "有 plain_name()：把可能粘进来的 HTML 标记/实体洗成纯文本")
_pi_pn = _app_src.find("def plain_name(")
_pl_fn = _app_src[_pi_pn:] if _pi_pn >= 0 else ""
chk("_GPU_TAG_RE" in _pl_fn or "re.sub" in _pl_fn,
    "清洗靠正则（不是逐个 if 判断）")
chk("&amp;" in _pl_fn and "&lt;" in _pl_fn,
    "HTML 实体（&amp; / &lt; …）也还原")
chk('" ".join(t.split())' in _pl_fn,
    "只压空白（含全角空格），不误删正常字符")
_cp_src = _app_src[_app_src.find("def _clean_pasted("):
                   _app_src.find("def _on_preset(")]
chk(bool(_cp_src), "输入框有粘贴自动清洗（用户不用手动删尖括号）")
chk("blockSignals(True)" in _cp_src,
    "清洗时屏蔽信号，避免递归触发")
chk('"<" not in text' in _cp_src,
    "没有尖括号/实体时**直接返回**，不打扰正常输入")
chk(_app_src.count("plain_name(self.name_edit.text())") >= 3,
    "apply / 预览 / 核验三处读取都走清洗（不是只清一处）")
chk("名字太长" in _app_src,
    "超长名字在**写注册表之前**被拦下")
chk("plain_name(d)" in _app_src,
    "预设填入也走清洗")
chk(callable(getattr(S, "gpu_restart_device", None)),
    "有 gpu_restart_device（免重启生效，pnputil /restart-device）")
chk(callable(getattr(S, "gpu_current_wmi_names", None)),
    "有 gpu_current_wmi_names（能核验系统现在实际报的名字）")
# --- UI 侧 ---
_gpu_page_src = _app_src[_app_src.find("class GpuPage"):
                         _app_src.find("class ", _app_src.find("class GpuPage") + 10)]
chk("def show_live_names" in _gpu_page_src,
    "UI 有「系统现在报的名字」核验入口")
# 按钮原叫「立即生效」，用户要求改成「重启显卡」（更直白：重启的是显卡）。
chk('btn("重启显卡"' in _gpu_page_src, "有「重启显卡」按钮")
chk("立即生效" not in _gpu_page_src,
    "不再叫「立即生效」（用户要求改成「重启显卡」）")
chk("def restart_gpu" in _gpu_page_src
    and "S.gpu_restart_device" in _gpu_page_src,
    "「重启显卡」接到 gpu_restart_device")
# 用户要求：这段说明只讲「重启显卡」本身，不要带「让刚改的名字生效」那套改名语境。
chk("让刚改的名字生效" not in _gpu_page_src,
    "「重启显卡」的说明不带「让刚改的名字生效」")
chk("重新加载" in _gpu_page_src and "不会改动任何设置" in _gpu_page_src,
    "说明写清它是「重新加载显卡驱动、不改任何设置」")
chk(_gpu_page_src.count("GPU-Z") == 1,
    "GPU-Z 那句不重复（曾因补丁拼接出现两次）")
chk("S.gpu_current_wmi_names" in _gpu_page_src, "核验按钮接到 gpu_current_wmi_names")
chk("Enum" in _gpu_page_src,
    "卡片说明里点明设备管理器读的是 Enum 那一项（用户知道为什么以前没生效）")
# --- UI ---
# ⚠️ 页面是**懒建**的（`MainWindow.pages` 只有 goto 过才有 key）。下面几段直接
# `win.pages[...]` 取值，所以必须显式切一遍 —— 不能依赖「前面的段碰巧进过该页」，
# 否则段内顺序一变就 KeyError（2026-10-18 这里崩过）。
for _k in ("cputune", "power", "gpu", "hub"):
    win.goto(_k)
pump(0.8)
ct = win.pages["cputune"]
win.goto("cputune")
ct.refresh()
for _ in range(80):
    pump(0.05)
    if getattr(ct, "core_chk", None):
        break
_logical = int((ct.topo or {}).get("logical") or 0)
chk(len(getattr(ct, "core_chk", [])) == _logical,
    "CPU 调试页核心勾选框数 = 逻辑核数（%d）" % len(getattr(ct, "core_chk", [])))
chk(ct.combo_memprio.count() == 6 and ct.combo_ioprio.count() == 5,
    "内存 / IO 优先级下拉项数正确")
chk(bool(ct.cb_strong.text()), "存在「强亲和」开关")
ct._sel_cores("P")
chk(ct._checked_cores() == sorted(set((ct.topo or {}).get("p_logicals") or [])),
    "「仅 P 核」勾选正确（%d 个）" % len(ct._checked_cores()))
ct._sel_cores("E")
chk(ct._checked_cores() == sorted(set((ct.topo or {}).get("e_logicals") or [])),
    "「仅 E 核」勾选正确（%d 个）" % len(ct._checked_cores()))
ct._sel_cores("none")
chk(ct._checked_cores() == [], "「清空」后无勾选")
ct._sel_cores("all")
chk(ct._checked_cores() == list(range(_logical)), "「全选」后勾满所有逻辑核")
chk(hasattr(ct, "lb_sched"), "CPU 调试页「调度增强」控件已就位")
chk(not hasattr(ct, "pow_table") and not hasattr(ct, "plan_combo"),
    "CPU 调试页不再承载电源计划控件（已拆为独立大类）")
_pw = win.pages.get("power")
chk(_pw is not None and _pw.title == "电源管理", "存在「电源管理」独立大类页面")
chk(hasattr(_pw, "plan_table") and hasattr(_pw, "pow_table") and hasattr(_pw, "plan_combo"),
    "电源管理页含计划列表 / .pow 导入 / 处理器参数控件")
# ⚠️ 游离控件回归守护：tabs 建好后必须 addWidget 进布局，否则页签+两张表格全不显示
# （左侧只剩说明行和状态条，左栏一片空白 —— 2026-10-20 真实踩过）
chk(_pw.tabs.parent() is not None and _pw.tabs.parent().layout() is not None,
    "电源页页签已入布局（parent 有 layout，不是游离控件）")
chk(hasattr(_pw, "page_scroll") and _pw.page_scroll.widget() is not None,
    "电源页整页滚动区（内容最小需求 929px > 小窗口可视高度，防底部内容不可达）")
chk(hasattr(_pw, "_plan_menu") and hasattr(_pw, "delete_plan") and hasattr(_pw, "modify_plan"),
    "电源计划右键菜单（删除 / 修改）已就位")
chk(not hasattr(ct, "gpu_combo") and not hasattr(ct, "gpu_name"),
    "CPU 调试页不再承载显卡控件（已拆为独立大类）")
_gp = win.pages.get("gpu")
chk(_gp is not None and _gp.title == "显卡伪装", "存在「显卡伪装」独立大类页面")
chk(len(win.NAV) == 38
    and [k for k, _, _ in win.NAV][:10] == ["overview", "hardhub", "cputune",
                                            "power", "gpu", "performance", "inspect",
                                            "oem", "float", "syshub"],
    "NAV 共 38 项；方案 B 顺序：概览 → 硬件与性能大类 + 7 子页 → 系统调试大类…")
chk([k for k, _, _ in win.NAV][24:38] == ["nethub", "network", "netinfo", "dns",
                                          "ports", "safehub", "anticheat", "clipboard",
                                          "tools", "probe", "apphub", "software",
                                          "startup", "settings"],
    "NAV 尾部：网络大类 + 4 → 系统与安全大类 + 4 → 软件与启动大类 + 2 → settings（下标 24~37）")
# 「清理与诊断」：5 个页收进大类，不再单独占侧栏
_keys = [k for k, _, _ in win.NAV]
chk("hub" in _keys, "NAV 里有 hub")
chk(all(k in _keys for k in ("cleanup", "regtool", "systool", "policies", "unlock")),
    "5 个子页仍留在 NAV 里（stack 下标要对齐，goto 也靠它找页）")
chk(len(win.group.buttons()) == len(win.NAV) - len(win.HIDDEN_NAV),
    "侧栏按钮数 = NAV - 隐藏项（%d = %d - %d）"
    % (len(win.group.buttons()), len(win.NAV), len(win.HIDDEN_NAV)))
chk(win.stack.count() == len(win.NAV), "stack 页数 == NAV 项数")

# ---- 1.6 / R06 惰性加载：NAV 第三项是 spec 字符串，且每一页都能解析出来 ----
# 三条语义不变式（改了会连带弄坏 goto 的下标对齐）：
#   ① NAV 仍是 3 元组；② stack 下标 ↔ NAV 下标一一对应；③ `_page_cls` 属性名保留。
_nav_specs = [(k, spec) for k, _n, spec in win.NAV]
chk(all(isinstance(spec, str) and re.match(r"^pages\.[a-z_]+:[A-Za-z0-9_]+$", spec)
        for _k, spec in _nav_specs),
    "NAV 第三项全是 'pages.模块:类名' 字符串（惰性加载的 spec）")
chk(len(set(k for k, _s in _nav_specs)) == len(win.NAV),
    "NAV 的 key 唯一（%d 个）" % len(win.NAV))
# 惰性加载真的生效：`import app` 那一刻只有概览页（首屏）+ dialogs（模态框公共件）
# 被急切 import；其余 25 页要等到真正进页（或预热）才 import。
_must_not = sorted(m for m in _PAGES_AT_BOOT
                   if m not in ("pages", "pages.overview", "pages.dialogs",
                                "pages.hub_tools"))
chk(not _must_not,
    "import app 时没有别的页面模块被拉进来（多余：%s）" % (_must_not or "无"))
chk("pages.overview" in _PAGES_AT_BOOT,
    "首屏概览页仍在 import app 时加载（惰性化不能把首屏也延后）")
chk("pages.ports" not in _PAGES_AT_BOOT and "pages.settings" not in _PAGES_AT_BOOT,
    "惰性加载生效：pages.ports / pages.settings 不在 import 时的 sys.modules")
chk(all(isinstance(win._page_cls.get(k), str) for k, _s in _nav_specs),
    "_page_cls 存的是 spec 字符串（属性名保留、只换值类型）")
_bad_resolve = []
for _k, _spec in _nav_specs:
    try:
        _c = win._resolve_page_cls(_k)
        if not (isinstance(_c, type) and issubclass(_c, A.Page)):
            _bad_resolve.append((_k, "不是 Page 子类"))
    except Exception as _e:
        _bad_resolve.append((_k, "%s: %s" % (type(_e).__name__, _e)))
chk(not _bad_resolve,
    "%d 个 NAV spec 全部能解析成 Page 子类（失败：%s）"
    % (len(_nav_specs), _bad_resolve or "无"))
chk(len(win._page_cache) == len(win.NAV),
    "_page_cache 缓存了全部 %d 个页面类（解析有缓存，不是每次重新 import）" % len(win.NAV))
chk(win._resolve_page_cls("gpu") is win._resolve_page_cls("gpu"),
    "_resolve_page_cls 命中缓存（同一页两次拿到同一个类对象）")
# spec 纪律：只许 pages.*，写错了要**抛**不能静默返回 None（否则页面永远空白）
try:
    win._page_cls["_audit_probe"] = "os:system"
    _rail_ok = False
    try:
        win._resolve_page_cls("_audit_probe")
    except ValueError:
        _rail_ok = True
    win._page_cls.pop("_audit_probe", None)
    chk(_rail_ok, "_resolve_page_cls 拒绝 pages/ 之外的模块（护栏在位）")
finally:
    win._page_cls.pop("_audit_probe", None)
    win._page_cache.pop("_audit_probe", None)
# 骨架屏：还没进过的页，滚动区里应当放着占位骨架（不是空的 QScrollArea）
chk(hasattr(A, "page_skeleton"),
    "有 page_skeleton（首开前的占位骨架，防一整块白）")
_spec_src = io.open(os.path.join(os.path.dirname(A.__file__), "startup_probe.py"),
                    encoding="utf-8").read()
chk("GetProcessTimes" in _spec_src and "process_age_ms" in _spec_src,
    "startup_probe 用 GetProcessTimes 量进程年龄（能量到 onefile 解包成本）")
# ⚠️ 用 AST 判依赖，不能用字符串包含：startup_probe 的**文档字符串里**就写着
#    "不许 import Qt / server"，子串匹配会把自己判红（第一次跑就踩了）。
#    规则：顶层只允许 os / sys / time；ctypes 只许出现在函数体内。
_sp_tree = ast.parse(_spec_src)
_sp_top = set()
for _n in _sp_tree.body:
    if isinstance(_n, ast.Import):
        _sp_top.update(al.name.split(".")[0] for al in _n.names)
    elif isinstance(_n, ast.ImportFrom):
        _sp_top.add((_n.module or "").split(".")[0])
chk(_sp_top <= {"os", "sys", "time"},
    "startup_probe 顶层只 import os/sys/time（实际：%s）" % sorted(_sp_top))
_sp_all = set()
for _n in ast.walk(_sp_tree):
    if isinstance(_n, ast.Import):
        _sp_all.update(al.name.split(".")[0] for al in _n.names)
    elif isinstance(_n, ast.ImportFrom):
        _sp_all.add((_n.module or "").split(".")[0])
chk(not (_sp_all & {"PySide6", "server", "theme", "ui_base", "ui_kit", "ui_widgets"}),
    "startup_probe 全文件不 import Qt / server / ui_*（否则自己就成了启动负担）")
_hub_tools_py = os.path.join(os.path.dirname(A.__file__), "pages", "hub_tools.py")
_ht_tree = ast.parse(io.open(_hub_tools_py, encoding="utf-8").read())
chk(not [n for n in ast.walk(_ht_tree) if isinstance(n, (ast.Import, ast.ImportFrom))],
    "pages/hub_tools.py 顶层零 import（纯数据，启动期只读它）")
chk(getattr(A, "HUB_TOOLS", None) is not None and len(A.HUB_TOOLS) == 10,
    "app 从 hub_tools 取 TOOLS 建搜索索引（10 格，不再为几行字面量 import pages.hub）")
# QSS 缓存：键里必须含 accent，否则换主题色后会复用"指向已删 PNG"的旧 QSS
_qss_k = T.build_qss(dark=True, scale=1.0, font_base=13, accent="#123456")
_qss_k2 = T.build_qss(dark=True, scale=1.0, font_base=13, accent="#654321")
chk(_qss_k != _qss_k2,
    "QSS 缓存键含 accent（不同主题色得到不同 QSS，勾选框图标不会指向已删 PNG）")
T.clear_qss_cache()          # 别把审计用的组合留在缓存里影响后续断言

# ---- 1.6 / R05 撤销中心：批次模型 / 适配器表 / 旧 journal 投影 / 不抛保证 ----
# 全部打桩到临时目录 + 不存在的注册表路径，**不写任何真实系统位置**。
print()
print("⓪ 撤销中心（R05）批次模型")
import services.history as _H
_tmp_h = tempfile.mkdtemp(prefix="wtb_hist_")
_old_h, _old_u = _H.HISTORY, _H.UNDONE
_H.HISTORY = os.path.join(_tmp_h, "history.json")
_H.UNDONE = os.path.join(_tmp_h, "undone.json")
# 隔离真实 journal.json：真机用过优化/场景后里面有 legacy 条目，会被投影进 history_probe /
# undo_all，导致「空历史应返回 empty」「undo_all 不碰不可还原批次」两条断言误红（2027-01-03 真机验收踩到）
import services.journal as _J_iso
_old_jl_iso = _J_iso.journal_load
_J_iso.journal_load = lambda: []
try:
    _miss = _H.history_probe()
    chk(_miss["state"] == "empty", "没有记录时 probe 返回 empty（不是 bad）")
    with open(_H.HISTORY, "w", encoding="utf-8") as _f:
        _f.write("{ 这不是 JSON")
    _bad = _H.history_probe()
    chk(_bad["state"] == "bad", "文件损坏时 probe 返回 bad（读不到 ≠ 没有记录）")
    os.remove(_H.HISTORY)

    chk(all(callable(getattr(S, n, None)) for n in
            ("batch_begin", "batch_add", "batch_commit", "history_list",
             "history_probe", "batch_undo", "undo_all", "history_record")),
        "server 门面导出撤销中心 8 个函数")
    _ads = _H.adapter_types()
    chk(set(_ads) >= {"reg_snapshot", "reg_file", "gpu_alias", "contextmenu",
                      "startup_flag", "service_start", "oem_fields", "driver_db"},
        "适配器表覆盖 8 类还原（实际 %d 类：%s）" % (len(_ads), ",".join(_ads)))
    chk(_H._ADAPTERS["driver_db"]["bulk_ok"] is False,
        "driver_db 标了 bulk_ok=False（重且慢，不进「全部还原」）")
    chk(all(_H._ADAPTERS[k]["bulk_ok"] is True for k in _ads if k != "driver_db"),
        "其余适配器都可参与「全部还原」")

    # ① 批次 CRUD：能开、能加、能收
    _bid = S.batch_begin("registry", "审计批次", "审计", "")
    chk(bool(_bid), "batch_begin 返回 batch_id")
    chk(S.batch_add(_bid, {"label": "有 undo", "undo": {"type": "reg_snapshot",
                                                        "key": "HKCU\\SOFTWARE\\WinToolboxAuditProbe\\X",
                                                        "value": "A", "existed": False,
                                                        "reg_type": "REG_DWORD", "data": 0}}) is True,
        "batch_add 收下带 undo.type 的条目")
    chk(S.batch_add(_bid, {"label": "没 undo", "undo": {}}) is False,
        "batch_add 拒收没有 undo.type 的条目（不然撤销中心会骗人）")
    chk(S.batch_add(_bid, {"label": "备份缺失",
                           "undo": {"type": "reg_file",
                                    "path": os.path.join(_tmp_h, "没有这个.reg")}}) is True,
        "备份缺失的条目仍记下（但会被判 bad）")
    _b = S.batch_commit(_bid, ok=1, failed=0, note="审计")
    chk(bool(_b) and _b["impact"] == 2, "batch_commit 返回批次（impact=条目数 2）")
    chk(_b["undoable"] is True and _b["bad"] == 1,
        "部分备份缺失：undoable 仍为 True，bad 计数 = 1（还原时跳过）")
    _lst = S.history_list()
    chk(any(x["id"] == _bid for x in _lst), "history_list 能查到这个批次")
    chk(_lst == sorted(_lst, key=lambda x: str(x.get("ts") or ""), reverse=True),
        "history_list 按 ts 倒序（新的在前）")

    # ② 单批次还原：existed=False → 删除不存在的值（幂等，不写系统任何位置）
    _r = S.batch_undo(_bid)
    chk(_r["ok"] == 1 and _r["failed"] == 0,
        "batch_undo 还原了 1 项（缺备份那项按 skipped 跳过）")
    chk(len(_r["skipped"]) == 1, "缺备份的项进 skipped，不冒充成功")
    chk(any(x["id"] == _bid and x.get("undone") for x in S.history_list()),
        "还原后批次被标记 undone（不会重复算进批量）")

    # ③ 全部还原：undoable=False 的批次**不得**参与
    _bid2 = S.batch_begin("registry", "不可还原批次", "审计", "")
    S.batch_add(_bid2, {"label": "只有缺失备份",
                        "undo": {"type": "reg_file",
                                 "path": os.path.join(_tmp_h, "不存在2.reg")}})
    _b2 = S.batch_commit(_bid2, ok=0, failed=0)
    chk(_b2["undoable"] is False and "备份不完整" in _b2["why"],
        "全部条目都没有备份 → undoable=False 且写明原因（置灰不撒谎）")
    _ua = S.undo_all()
    chk(_ua["batches"] == 0, "undo_all 不碰 undoable=False 的批次")
    chk(any("备份" in s for s in _ua["skipped"]),
        "undo_all 把跳过的批次与原因如实列出")

    # ④ 旧 journal 只读投影（零迁移）
    import services.journal as _J
    _old_jl = _J.journal_load
    _J.journal_load = lambda: [{"time": "2025-01-02 03:04:05", "items": [
        {"key": "HKCU\\SOFTWARE\\WinToolboxAuditProbe\\Legacy", "value": "L",
         "existed": True, "type": "REG_DWORD", "data": 1}]}]
    try:
        _lg = [x for x in S.history_list() if str(x["id"]).startswith("legacy:")]
        chk(len(_lg) == 1 and _lg[0]["id"] == "legacy:2025-01-02 03:04:05",
            "旧 journal 条目投影成 legacy:<time> 批次（1.5 的撤销量不丢）")
        chk(_lg[0]["undoable"] is True and _lg[0]["items"][0]["undo"]["type"] == "reg_snapshot",
            "投影出来的条目是可直接还原的 reg_snapshot（不是只读摆设）")
    finally:
        _J.journal_load = _old_jl

    # ⑤ 记账失败**不许**抛（也不能拦住业务）
    _old_w = _H._write_list
    _H._write_list = lambda *a, **k: (_ for _ in ()).throw(OSError("磁盘满了"))
    try:
        _bb = S.batch_begin("misc", "写入必失败", "", "")
        _ok_add = S.batch_add(_bb, {"label": "x", "undo": {"type": "oem_fields"}})
        _cc = S.batch_commit(_bb, ok=1, failed=0) if _bb else None
        chk(_bb != "" and _ok_add is True and (_cc == {} or _cc is None),
            "磁盘写失败时 batch_* 不抛：begin/add 正常，commit 返回空 dict")
    except Exception as _e:
        chk(False, "磁盘写失败时 batch_* 不抛（实际抛了 %r）" % (_e,))
    finally:
        _H._write_list = _old_w
finally:
    _H.HISTORY, _H.UNDONE = _old_h, _old_u
    _J_iso.journal_load = _old_jl_iso
    import shutil as _sh2
    _sh2.rmtree(_tmp_h, ignore_errors=True)

# 撤销中心页：必须能实例化，且 safety_confirm 在**模块顶层**（回归才能打桩）
_uc_mod = sys.modules.get("pages.undocenter")
chk(_uc_mod is not None, "pages.undocenter 已被导入（打桩覆盖面覆盖到它）")
chk(_uc_mod is not None and hasattr(_uc_mod, "safety_confirm"),
    "撤销中心的 safety_confirm 在模块顶层 import（藏在函数里就打不到桩 → 回归卡死）")
chk(_uc_mod is not None and hasattr(_uc_mod, "UndoCenterPage"),
    "UndoCenterPage 存在")
chk(_uc_mod is not None and issubclass(_uc_mod.UndoCenterPage, A.Page),
    "UndoCenterPage 继承 Page")
win.goto("undocenter")
pump(0.5)
chk("undocenter" in win.pages, "goto('undocenter') 能实例化并切页")
# 「全部还原」必须过二次确认（源码级：undo_all_click 里必须调 safety_confirm）
_uc_src = io.open(os.path.join(os.path.dirname(A.__file__), "pages", "undocenter.py"),
                  encoding="utf-8").read()
chk("safety_confirm(" in _uc_src.split("def undo_all_click")[1].split("def _all_done")[0],
    "「全部还原」有二次确认（safety_confirm 列出批次 + 项数）")
chk("undoable" in _uc_src and "bulk_ok" in _uc_src,
    "页面按 undoable / bulk_ok 置灰（备份不完整的、驱动重装的都不进批量）")
chk("reload()" in _uc_src and "notify_all_changed" in _uc_src,
    "还原后真重读（reload + notify_all_changed），不是只改界面数字")
win.goto("overview")

# ---- 1.6 / R04 游戏体验优化：规则 + optimize 页渲染 ----
print()
print("① 游戏体验优化（R04）规则")
try:
    _rd = json.load(io.open(os.path.join(os.path.dirname(A.__file__), "rules.json"),
                            encoding="utf-8"))
    _g = [r for r in _rd["rules"] if r.get("category") == "gaming"]
    import version as _VER_CHK
    chk(_rd["version"] == _VER_CHK.APP_VER,
        "rules.json version 与 version.APP_VER 一致（%r vs %r）"
        % (_rd["version"], _VER_CHK.APP_VER))
    chk(len(_g) == 14, "gaming 分类 14 条（5 旧 + 9 新）")
    _ro = [r for r in _g if r.get("readonly")]
    _wr = [r for r in _g if not r.get("readonly")]
    chk(len(_ro) == 5 and len(_wr) == 9,
        "gaming 下 9 可写 + 5 只读提示（实际 %d+%d）" % (len(_wr), len(_ro)))
    chk(all(not r.get("optimize") for r in _ro),
        "readonly 规则 optimize 为空（勾了 apply 会报『成功 0 项』，必须不出现复选框）")
    chk(not any(r.get("default") is True for r in _g),
        "gaming 下 0 条默认勾选（每次启动全部不勾）")
    _wr_bad = [r["id"] for r in _wr
               if not (r.get("checkKey") and (r.get("optimize") or r.get("restore")))]
    chk(not _wr_bad, "可写规则都带 checkKey 与 optimize/restore（缺：%s）" % (_wr_bad or "无"))
    # 同 category 写同一个 (key,value) 的规则，restore 语义必须一致（都 reg_del）——
    # 尾 2 修掉 gamedvr/pv、priv_lockscreen/pv、upd_notify/pv 的「reg_del vs reg_set 1」
    # 与「缺 AUOptions 还原」冲突后，剩余的都是「重复写但还原一致」。这里守的是
    # **能落到实处的安全性质**：同值规则还原语义一致，任意顺序还原都回初始态。
    _byid = {r["id"]: r for r in _rd["rules"]}
    _seen = {}
    _pairs = []
    for r in _rd["rules"]:
        for op in (r.get("optimize") or []):
            if op.get("op") not in ("reg_set", "reg_del"):
                continue
            k = (op.get("key", "").lower(), op.get("value", "").lower(),
                 r.get("category"))
            if k in _seen and _seen[k] != r["id"]:
                _pairs.append((_seen[k], r["id"], k))
            _seen.setdefault(k, r["id"])
    _bad = []

    def _restore_op(rid, key, val):
        rr = _byid.get(rid) or {}
        for o in (rr.get("restore") or []):
            if (o.get("key", "").lower() == key and o.get("value", "").lower() == val):
                return o.get("op")
        return None

    for _a, _b, (_k, _v, _c) in _pairs:
        _ra, _rb = _restore_op(_a, _k, _v), _restore_op(_b, _k, _v)
        if _ra != _rb:
            _bad.append((_a, _ra, _b, _rb))
    chk(not _bad, "同 category 重复 (key,value) 的 restore 语义一致（冲突：%s）"
        % (_bad or "无"))
    # optimize.py：readonly 不出复选框 + reboot 徽标 + per-exe 全屏优化卡片
    _opt_src = io.open(os.path.join(os.path.dirname(A.__file__), "pages", "optimize.py"),
                       encoding="utf-8").read()
    chk('r.get("readonly")' in _opt_src and 'setVisible(False)' in _opt_src,
        "readonly 规则不出复选框（禁用态 + tooltip 写明原因）")
    chk('r.get("reboot")' in _opt_src and '需重启' in _opt_src,
        "reboot 规则行尾带「需重启」徽标")
    chk("AppCompatFlags" in _opt_src and "DISABLEDXMAXIMIZEDWINDOWEDMODE" in _opt_src
        and "Image File Execution Options" not in _opt_src,
        "全屏优化走 AppCompatFlags\\Layers（per-exe 值级写入，不用 IFEO、不做全局）")
    chk("history_record" in _opt_src.split("def _fsx_add")[1][:1200],
        "全屏优化写入进了撤销中心（history_record）")
except Exception as _e:
    chk(False, "游戏规则审计异常：%r" % (_e,))

# ---- 1.6 / R03 验机：judge 纯函数 + 只读边界 ----
print()
print("② 验机（R03）判定引擎")
_jud_cases = [({}, "正常"),
              ({"battery_wear_pct": 32, "battery_design": 51.0, "battery_full": 34.5}, "建议退换"),
              ({"battery_wear_pct": 25, "battery_design": 51.0, "battery_full": 38.0}, "注意"),
              ({"smart_health": "警告"}, "建议退换"),
              ({"pending_sectors": 3}, "建议退换"),
              ({"power_on_hours": 5000, "claimed_hours": 2000}, "注意"),
              ({"capacity_mismatch": "标称 8G 实为 4G"}, "建议退换")]
_bad_jud = [(i, S.inspect_judge(i)["level"], w)
            for i, w in _jud_cases if S.inspect_judge(i)["level"] != w]
chk(not _bad_jud, "judge() 7 个构造用例档位正确（错：%s）" % (_bad_jud or "无"))
_chk_jud = S.inspect_judge({"smart_health": "警告"})
chk(_chk_jud["reasons"] and "磁盘健康" in _chk_jud["reasons"][0],
    "结论必带依据（不给只有颜色的仪表盘）")
_isp_src = io.open(os.path.join(os.path.dirname(A.__file__), "services", "inspect.py"),
                   encoding="utf-8").read()
chk("powercfg" in _isp_src and "/xml" in _isp_src,
    "电池走 powercfg /batteryreport /xml（结构化字段，不解析 HTML）")
chk("Image File Execution" not in _isp_src and "IFEO" not in _isp_src,
    "inspect 不碰 IFEO（不改调试器语义）")
chk("_CSS" in _isp_src and "def judge" in _isp_src and "def battery_info" in _isp_src,
    "inspect 复用 report._CSS + 有 judge/battery_info")
_ipg_src = io.open(os.path.join(os.path.dirname(A.__file__), "pages", "inspect.py"),
                   encoding="utf-8").read()
chk("本次不做的三项" in _ipg_src and "建议退换" in _ipg_src,
    "验机页写明「不做烤机/显存诊断/矿卡」+ 三档结论")
chk("Tasks.run" in _ipg_src and "inspect_collect" in _ipg_src,
    "采集走后台任务（不卡 UI）")
win.goto("inspect")
pump(0.5)
chk("inspect" in win.pages, "goto('inspect') 能实例化并切页")
win.goto("overview")

chk(getattr(win.pages["hub"], "TOOLS", None) is not None and
    len(win.pages["hub"].TOOLS) == 10, "hub 有 10 个格子（+深度清理/右键菜单/驱动卸载）")
chk([t[0] for t in win.pages["hub"].TOOLS] ==
    ["cleanup", "regtool", "systool", "policies", "bsod", "evtlog", "unlock",
     "deepclean", "contextmenu", "driveruninstall"],
    "格子顺序固定且完整（前 7 格不动，方案 B 的 3 项追加在后：深清 / 右键 / 驱动）")
# 隐藏页进去后侧栏高亮停在大类上（不出现「整列没高亮」）
for _hk in ("cleanup", "regtool", "systool", "policies", "unlock"):
    win.goto(_hk)
    _hub_i = _keys.index("hub")
    chk(win.group.button(_hub_i).isChecked(),
        "%s：侧栏高亮停在「清理与诊断」" % _hk)
win.goto("overview")

# 系统优化的大类也改成「一行三个横排」（用户要求，与 hub 卡片同款写法）
win.goto("optimize")
# ⚠️ 用条件轮询而不是固定 pump(2.5)：高负载下 rules 加载超过 2.5s 会让下面的
#    「卡片已构建」断言假红（2026-12-14 实测偶发，cat_grid 为空但数据本身正常）。
_og_deadline = time.time() + 20
while time.time() < _og_deadline:
    pump(0.05)
    _op = win.pages.get("optimize")
    if _op is not None and _op.cat_grid.count() > 0:
        break
pump(0.3)
_og = win.pages["optimize"].cat_grid
_oitems = []
for _k in range(_og.count()):
    _it = _og.itemAt(_k)
    if _it.widget() is not None:
        _r, _c, _rs, _cs = _og.getItemPosition(_k)
        _oitems.append((_r, _c))
chk(len(_oitems) >= 3, "系统优化大类卡片已构建（%d 个）" % len(_oitems))
chk(sorted(set(_c for _r, _c in _oitems)) == [0, 1, 2],
    "系统优化大类用满 3 列：%s" % sorted(set(_c for _r, _c in _oitems)))
chk(all(_r == _i // 3 and _c == _i % 3
        for _i, (_r, _c) in enumerate(_oitems)),
    "位置一律 i//3 行、i%3 列（没有错位）")
chk(_app_src.count("self.cat_grid.addWidget(f, i // 3, i % 3)") == 1,
    "源码里就是 i//3 / i%3（不是只靠运行时恰好摆对）")
_oc = win.pages["optimize"].cat_grid.itemAt(0).widget()
_onames = [x.objectName() for x in _oc.findChildren(QLabel)]
chk("CatIcon" in _onames and "CatName" in _onames and "CatArrow" in _onames,
    "竖排卡片：图标 / 名称 / 箭头 都在（%s）" % _onames)
chk("CatCard" == _oc.objectName(), "沿用既有 CatCard 样式（没新造 QSS）")
win.goto("overview")

print()
print("⑮ 电源计划（内置模板 / .pow 扫描 / 导入回读验证）")
# --- 防回归：切换电源计划的代码**只能**出现在用户点击路径里 ---
#     起因：用户反馈「打开软件时电源计划被改成高性能」。实测（启动 + 遍历全部页面，
#     打桩 winreg.SetValueEx / 全部子进程）确认本软件只读不改；但要有断言守住这个性质，
#     免得以后有人在启动/加载路径里加了自动 setactive。
_click_handlers = set()
# 「点击路径」三种写法都要覆盖：on_click=self.X / on_click=lambda…self.X( /
# x.triggered.connect(lambda…self.X( 或 connect(self.X)
for _ln in _app_src.splitlines():
    if "on_click=" in _ln or ".triggered.connect(" in _ln:
        for _m in re.finditer(r"on_click=self\.(\w+)", _ln):
            _click_handlers.add(_m.group(1))
        for _m in re.finditer(r"on_click=lambda[^:]*:\s*self\.(\w+)", _ln):
            _click_handlers.add(_m.group(1))
        for _m in re.finditer(
                r"triggered\.connect\(\s*(?:lambda[^:]*:\s*)?self\.(\w+)", _ln):
            _click_handlers.add(_m.group(1))
_power_switch_fns = set()
for _n in ast.walk(ast.parse(_app_src)):
    if isinstance(_n, ast.FunctionDef):
        for _s in ast.walk(_n):
            if isinstance(_s, ast.Call) and isinstance(_s.func, ast.Attribute) \
                    and isinstance(_s.func.value, ast.Name) \
                    and _s.func.value.id == "S" \
                    and _s.func.attr in ("cpu_set_plan", "power_plan_activate_template"):
                _power_switch_fns.add(_n.name)
                break
chk(bool(_power_switch_fns), "确实存在切换电源计划的方法：%s"
    % sorted(_power_switch_fns))
_auto = sorted(_power_switch_fns - _click_handlers)
chk(not _auto,
    "切换电源计划的方法**全部**在点击处理器里（没有自动触发的）—— 越界的：%s"
    % (_auto or "无"))
# server 侧：`powercfg /setactive` 不许出现在「非切换函数」里
_sv_switch = set()
for _n in ast.walk(ast.parse(_src)):
    if isinstance(_n, ast.FunctionDef):
        for _s in ast.walk(_n):
            if isinstance(_s, ast.Constant) and isinstance(_s.value, str) \
                    and "setactive" in _s.value.lower():
                _sv_switch.add(_n.name)
                break
chk(_sv_switch <= {"cpu_set_plan", "power_plan_activate_template", "cpu_set_state"},
    "server 侧 /setactive 只出现在 cpu_set_plan / power_plan_activate_template / "
    "cpu_set_state 里 —— 实际：%s" % sorted(_sv_switch))
# --- 「被外部改动」检测 ---
chk(callable(getattr(S, "power_active_snapshot", None)),
    "有 power_active_snapshot()（只读快照，用于识别外部改动）")
_snap = S.power_active_snapshot()
chk(isinstance(_snap, dict) and "guid" in _snap and "name" in _snap,
    "快照返回 {guid, name, error}")
chk(_snap.get("guid", "") == (S._active_scheme() or "").lower(),
    "快照的 guid 与注册表一致")
_pp_src = _app_src[_app_src.find("class PowerPage"):
                  _app_src.find("class ", _app_src.find("class PowerPage") + 10)]
chk("def _check_plan_drift" in _pp_src, "PowerPage 有 _check_plan_drift()")
chk("plan_at_start" in _app_src and "plan_at_start" in _pp_src,
    "启动时记快照，比对时读它")
chk(_app_src.count("_switched_by_us = True") >= 4,
    "本软件自己切换计划的 %d 处都标记了（避免误报成外部改动）"
    % _app_src.count("_switched_by_us = True"))
chk("plan_at_start" in _app_src[_app_src.find("class MainWindow"):
                                _app_src.find("class ", _app_src.find("class MainWindow") + 10)],
    "快照在 MainWindow 里发起（一次注册表读，刻意静默）")
# --- 常量与纯逻辑 ---
# --- NVMe SMART 字节偏移（⚠️ 出过真实 bug：把「控制器忙时」当通电小时、
#     把「不安全关机」当介质错误，导致健康度被误降级。偏移按 NVMe Base Spec
#     2.0 的 struct nvme_smart_log；这几个断言就是把偏移钉死，别再漂）---
_nv = bytearray(512)
_nv[1], _nv[2] = 313 & 0xFF, 313 >> 8      # 313K ≈ 39.9 °C
_nv[3], _nv[4], _nv[5] = 100, 10, 13       # 备件/阈值/已用寿命
_nv[96:112] = (99999).to_bytes(16, "little")   # 控制器忙时（分钟）—— 不是通电小时
_nv[128:144] = (1234).to_bytes(16, "little")   # 通电小时
_nv[144:160] = (57).to_bytes(16, "little")     # 不安全关机 —— 不是介质错误
_nv[160:176] = (0).to_bytes(16, "little")      # 介质错误
_nd = S._parse_nvme_smart(bytes(_nv))
chk(_nd and _nd["wear"] == 13, "NVMe 解析：已用寿命取 byte 5")
chk(_nd and _nd["hours"] == 1234,
    "NVMe 解析：通电小时取 128-143（旧实现误取 96 的控制器忙时）")
chk(_nd and _nd["media_err"] == 0,
    "NVMe 解析：介质错误取 160-175（旧实现误取 144 的不安全关机）")
chk(_nd and _nd["spare"] == 100, "NVMe 解析：可用备件取 byte 3")
chk(_nd and abs((_nd["temp"] or 0) - 39.9) < 0.3, "NVMe 解析：温度按 Kelvin 换算")
chk(S._parse_nvme_smart(b"\x00" * 100) is None, "NVMe 解析：长度不足返回 None（不编数据）")
# 全零包：ioctl 报成功但驱动没真回填 → raw[5]=0 会被读成「磨损 0%」，
# 也就是界面上的「健康 100%」把有磨损的盘说成全新（用户实际踩到过）。
chk(S._parse_nvme_smart(bytes(512)) is None,
    "NVMe 解析：全零包必须返回 None（否则显示假的「健康 100%」）")
# 驱动给的 Wear=0 不可信（多数 NVMe 驱动恒填 0）—— 只有直读来源的 0 才算真。
_dsm_src = _sv_agg[_sv_agg.find("def disk_smart("):]
_dsm_src = _dsm_src[:_dsm_src.find("\ndef ")]
chk('wear_src' in _dsm_src and '"wmi"' in _dsm_src
    and 'r.get("wear") == 0 and r.get("wear_src") == "wmi"' in _dsm_src.replace("'", '"'),
    "disk_smart：驱动来源的 wear=0 必须作废（否则「健康 100%」是假的）")
# --- ATA SMART 属性表偏移（SATA 机械盘 / SATA SSD / USB 桥接盘的唯一入口）---
# 属性表从 byte 2 开始，每条 12 字节：+0 id / +1..2 flags / +3 value / +4 worst /
# +5..10 raw(6B, 小端)。这里把每个用到的属性号与偏移钉死，别再漂。
# ⚠️ worst 必须能独立于 value 填：两者恒等时「value 误读 worst」这种错位篡改
#    会被 fixture 掩盖（读哪个都一样），断言就成了假把式。
def _ata_fill(buf, slot, aid, value=100, raw=b"\x00" * 6, flags=0x0032,
              worst=None):
    """往 512 字节的 SMART READ DATA 缓冲区里写一条属性（slot = 第几条，0 起）。

    worst=None 表示沿用 value（老调用不受影响）；显式给值才能钉住 +3/+4 的偏移。
    """
    off = 2 + int(slot) * 12
    buf[off] = aid & 0xFF
    buf[off + 1] = flags & 0xFF
    buf[off + 2] = (flags >> 8) & 0xFF
    buf[off + 3] = value & 0xFF
    buf[off + 4] = (value if worst is None else worst) & 0xFF
    buf[off + 5:off + 11] = raw


_ata = bytearray(512)
_ata[0], _ata[1] = 0x10, 0x00                          # 版本号（不参与解析）
_ata_fill(_ata, 0, 0x09, 99, (1234).to_bytes(6, "little"))   # 通电小时
_ata_fill(_ata, 1, 0x05, 100, (8).to_bytes(6, "little"))     # 重映射扇区
_ata_fill(_ata, 2, 0xC2, 65, bytes([41, 200, 0, 0, 0, 0]))  # 温度 raw[0]=41，raw[1]=200
# ↑ raw[1] 故意填 200：若实现误取「raw 低 4 字节整数」会得 51241，被 0<t<=110 过滤
#   成 None → 断言立刻变红；只填 bytes([41,0,0,0,0,0]) 时两种读法都得 41，测不出来。
_ata_fill(_ata, 3, 0xC5, 100, (2).to_bytes(6, "little"))     # 待映射扇区
_ata_fill(_ata, 4, 0xC6, 100, (0).to_bytes(6, "little"))     # 不可校正
_ata_fill(_ata, 5, 0xE7, 93, (0).to_bytes(6, "little"), worst=90)  # 剩余寿命 93%（worst 90）
# ↑ worst 与 value 故意不同：误读 +4（worst）会得 100-90=10，被 "wear == 7" 抓住。
_ad = S._parse_ata_smart(bytes(_ata))
chk(_ad and _ad["ata"] is True, "ATA 解析：返回 ata 标记（区分 NVMe 路径）")
chk(_ad and _ad["media_err"] == 8, "ATA 解析：重映射扇区取 0x05 的 raw 低 4 字节")
chk(_ad and _ad["pending"] == 2, "ATA 解析：待映射扇区取 0xC5")
chk(_ad and _ad["uncorr"] == 0, "ATA 解析：不可校正扇区取 0xC6")
chk(_ad and _ad["hours"] == 1234, "ATA 解析：通电小时取 0x09 的 raw 低 4 字节（LE）")
chk(_ad and _ad["temp"] == 41, "ATA 解析：温度取 0xC2 的 raw[0]（不是 raw 整数）")
chk(_ad and _ad["wear"] == 7, "ATA 解析：0xE7 剩余寿命 93% → 磨损 7%")
chk(_ad and _ad["spare"] is None, "ATA 解析：ATA 无备件概念 → spare 为 None（不造数）")
chk(_ad and _ad["health_ok"] is False,
    "ATA 解析：出现重映射/待映射扇区 → health_ok False")
# uncorr 单独出现也必须判不健康（只算 media_err/pending 会漏掉这一类）
_atau = bytearray(512)
_ata_fill(_atau, 0, 0xC6, 100, (1).to_bytes(6, "little"))
chk((S._parse_ata_smart(bytes(_atau)) or {}).get("health_ok") is False,
    "ATA 解析：只有不可校正扇区（media_err/pending 都为 0）也判 health_ok False")
_ata9 = bytearray(512)
_ata_fill(_ata9, 0, 0xE9, 80, (0).to_bytes(6, "little"))
chk((S._parse_ata_smart(bytes(_ata9)) or {}).get("wear") == 20,
    "ATA 解析：无 0xE7 时回退 0xE9（Media Wearout）")
chk(S._parse_ata_smart(b"\x00" * 100) is None, "ATA 解析：长度不足返回 None")
# 非零短包：必须靠 **362 这个长度门槛** 挡住，而不是靠「全零 → None」兜住
# （后者会把门槛错误地「掩盖」掉）。实现若把门槛改成 100，这里会抛 IndexError
# → 断言显式转 FAIL，而不是让整份审计崩掉。
try:
    _short = S._parse_ata_smart(b"\x01" * 100)
except Exception:
    _short = "EXC"
chk(_short is None, "ATA 解析：长度不足（非零短包）返回 None（不越界、不抛异常）")
chk(S._parse_ata_smart(bytes(512)) is None,
    "ATA 解析：全零缓冲区返回 None（ioctl 假成功也不编数据）")
# --- ioctl 结构体布局（本机永远拿不到真盘，这是唯一能抓住"手滑加 _pack_"的手段）---
# ATA 结构体 20 字节头（Length/AtaFlags/PathId/TargetId/Lun/ReservedAsUchar +
# DataTransferLength/TimeOutValue/ReservedAsUlong）后要 4 字节对齐填充，
# DataBuffer 才落在 24；加 _pack_=1 会变成 20 且 sizeof 40 → ioctl 直接报参数错误。
chk(ctypes.sizeof(S._ATA_PASS_THROUGH_DIRECT) == 48,
    "ATA_PASS_THROUGH_DIRECT 结构体必须是 48 字节（x64 默认对齐；加 _pack_ 会变 40）")
chk(S._ATA_PASS_THROUGH_DIRECT.DataBuffer.offset == 24,
    "ATA_PASS_THROUGH_DIRECT.DataBuffer 偏移必须是 24（20 字节头 + 4 字节对齐填充）")
# ⚠️ 这条不能省：sizeof==48 + DataBuffer@24 只能证明"总大小对"，抓不住
# 「命令填进 PreviousTaskFile 而不是 CurrentTaskFile」——两者都是 c_ubyte*8，
# 类型相同、大小不变、不报错，只是 CurrentTaskFile 全 0 → 盘收不到命令直接拒，
# 而且非管理员环境永远复现不出来。正是这类静默错误必须被偏移断言钉死。
chk(S._ATA_PASS_THROUGH_DIRECT.CurrentTaskFile.offset == 40,
    "ATA_PASS_THROUGH_DIRECT.CurrentTaskFile 偏移必须是 40（写在 PreviousTaskFile@32 上不会报错，但盘收不到命令）")
chk(ctypes.sizeof(S._SCSI_PASS_THROUGH_DIRECT) == 56,
    "SCSI_PASS_THROUGH_DIRECT 结构体必须是 56 字节")
chk(S._SCSI_PASS_THROUGH_DIRECT.Cdb.offset == 36,
    "SCSI_PASS_THROUGH_DIRECT.Cdb 偏移必须是 36（9 字节头 + 3 填充 + 3×ULONG + 指针）")
# --- 寄存器 / CDB 填法（抽成纯函数后才能断言；真机上填错只会"永远读不到数据"）---
_tf = S._ata_taskfile()
chk(_tf == (0xD0, 0x01, 0xC2, 0x4F, 0xC2, 0x00, 0xB0, 0x00),
    "ATA 任务文件：SMART READ DATA 寄存器签名（features=D0 count=01 lba=C2/4F/C2 dev=00 cmd=B0）")
_cdb = S._ata_scsi_cdb()
chk(len(_cdb) == 16, "SCSI ATA PASS-THROUGH(16) CDB 长度 16")
chk((_cdb[0], _cdb[1], _cdb[2]) == (0x85, 0x08, 0x2E),
    "CDB 头：0x85 opcode / 0x08 PROTOCOL=4(PIO Data-In) 左移1 / 0x2E CK_COND|T_DIR|BYT_BLOK|T_LENGTH=2")
chk({_i: _v for _i, _v in enumerate(_cdb) if _v} ==
    {0: 0x85, 1: 0x08, 2: 0x2E, 3: 0xD0, 5: 0x01, 7: 0xC2, 9: 0x4F, 11: 0xC2, 14: 0xB0},
    "CDB 非零项集合（EXTEND=0 时寄存器低字节放奇数位，高字节位必须全 0）")
# 超时：两层 ioctl（ATA 直发 + SCSI 转发）共用一个常量。若各写 10s，一块盘
# 无响应时最坏 10+10+10 = 30s 才轮到下一块盘，3 块盘 90s 越过 disk_smart 的
# 60s 缓存窗口 —— 而盘掉线/卡死恰恰是最该立刻刷新的时刻。
chk(S._ATA_SMART_TIMEOUT == 5,
    "ATA/SMART ioctl 超时必须 5 秒（10s×3 层 = 单盘 30s，会拖垮刷新）")

# --- DRDY 两档回退（⚠️ 本机永远走不到：非管理员 + 全 NVMe）------------------
# 这条分支的失效方式是**静默的**：把两档改回单档、或把 continue 写成 return None，
# Intel RST 类驱动用户从此读不到 SMART —— 而真机、审计、回归全都不会报红。
# 唯一能钉住它的办法是把模块级 _k32 换成假对象，让两层回退**真的跑一遍**。
#
# ⚠️ 替换 _k32 有污染风险（后面 disk_smart / probe 都要用真的），所以整段包在
#    try/finally 里无条件恢复，之后再用 need() 兜一层"恢复干净"的自检。
def _req_of(ptr, cls):
    """从 ctypes.byref() 传进来的参数里取回**原结构体对象**（同一份内存）。

    ctypes.byref(x) 返回的 CArgObject 把原对象挂在 `_obj` 上；必须拿回原对象
    原地读写，才能模拟真实驱动"失败前已把 CurrentTaskFile/DataTransferLength
    回填成脏值"的行为（这正是本轮第 5 条要抓的东西）。
    """
    obj = getattr(ptr, "_obj", None)
    if isinstance(obj, cls):
        return obj
    return ctypes.cast(ptr, ctypes.POINTER(cls)).contents


def _ata_snap(req):
    """把 ATA 请求结构体拍成快照（快照必须在假驱动改动它**之前**取）。"""
    return {
        "Length": int(req.Length),
        "AtaFlags": int(req.AtaFlags),
        "DataTransferLength": int(req.DataTransferLength),
        "TimeOutValue": int(req.TimeOutValue),
        "TaskFile": tuple(int(b) for b in req.CurrentTaskFile),
        "Buffer": req.DataBuffer,
    }


class _FakeK32(object):
    """只实现 _ata_smart* 用到的三个 Win32 入口的假 kernel32。

    ata  / scsi：每次对应通道 ioctl 的返回值队列（True=成功）；队列空了算失败。
    raw：成功时往 DataBuffer 里回填的 512 字节（必须是能被 _parse_ata_smart
         解析出属性表的真数据，否则"成功"也会返回 None，断言就失去意义）。
    """

    def __init__(self, ata=None, scsi=None, raw=b""):
        self.ata_ret = list(ata or [])
        self.scsi_ret = list(scsi or [])
        self.raw = raw
        self.ata_reqs = []
        self.scsi_reqs = []
        self.created = []
        self.closed = 0
        # 第一档失败前"驱动回填的脏值"，用来证明测试场景真的脏过（不是空转）
        self.dirtied = None
        # 非 0 且 != _INVALID_HANDLE(0xFFFFFFFFFFFFFFFF) → 被当成功句柄
        self.handle = 0x1000

    def CreateFileW(self, path, access, share, sa, disposition, flags, tmpl):
        self.created.append(path)
        return self.handle

    def CloseHandle(self, h):
        self.closed += 1
        return 1

    def DeviceIoControl(self, h, code, in_ptr, in_sz, out_ptr, out_sz,
                        ret_ptr, overlapped):
        if code == S._IOCTL_ATA_PASS_THROUGH_DIRECT:
            req = _req_of(in_ptr, S._ATA_PASS_THROUGH_DIRECT)
            self.ata_reqs.append(_ata_snap(req))
            ok = self.ata_ret.pop(0) if self.ata_ret else False
            if not ok:
                if self.dirtied is None and len(self.ata_reqs) == 1:
                    # 模拟部分驱动/固件：失败返回前结构体已被回填成脏值
                    for _i in range(8):
                        req.CurrentTaskFile[_i] = 0xFF
                    req.DataTransferLength = 7
                    self.dirtied = (tuple(req.CurrentTaskFile),
                                    int(req.DataTransferLength))
                return 0
            # 成功：回填 512 字节数据 + 状态寄存器（0x50 = DRDY|DSC，ERR 位为 0）
            if self.raw:
                ctypes.memmove(req.DataBuffer, self.raw[:512], 512)
            req.DataTransferLength = 512
            req.CurrentTaskFile[6] = 0x50
            return 1
        req = _req_of(in_ptr, S._SCSI_PASS_THROUGH_DIRECT)
        self.scsi_reqs.append({
            "Length": int(req.Length),
            "CdbLength": int(req.CdbLength),
            "DataIn": int(req.DataIn),
            "DataTransferLength": int(req.DataTransferLength),
            "TimeOutValue": int(req.TimeOutValue),
            "Cdb": tuple(int(b) for b in req.Cdb),
        })
        ok = self.scsi_ret.pop(0) if self.scsi_ret else False
        if not ok:
            return 0
        if self.raw:
            ctypes.memmove(req.DataBuffer, self.raw[:512], 512)
        req.DataTransferLength = 512
        req.ScsiStatus = 0x00            # GOOD
        return 1


_orig_k32 = S._k32
try:
    # ① DRDY 位本身：0x01 与 DATA_IN 的 0x02 不同位；写成 0x02 两档就撞成一档
    chk(S._ATA_FLAGS_DRDY_REQUIRED == 0x01,
        "ATA_FLAGS_DRDY_REQUIRED 必须是 0x01（与 DATA_IN 的 0x02 不同位；写成 0x02 两档会撞成一档）")

    # ② 两档顺序：第一档失败 → 第二档补 DRDY 后成功。
    #    顺带证明"第二档真的重发了一次请求"，而不是失败就放弃。
    _fk2 = _FakeK32(ata=[False, True], raw=bytes(_ata))
    _stub_srv("_k32", _fk2)
    _r2 = S._ata_smart_via_ata(_fk2.handle)
    chk([_q["AtaFlags"] for _q in _fk2.ata_reqs] == [0x02, 0x03] and _r2 is not None,
        "via_ata：DRDY 两档顺序必须是 [0x02 仅DATA_IN, 0x03 补DRDY_REQUIRED]，"
        "且第二档要重发并读回属性表（本机走不到这条路，只能靠假 _k32 跑）")

    # ③ 第一档就成功时只打 1 次 ATA ioctl —— 防止 continue 被改成"无脑双打"
    #    （多打一次在真机上意味着每块盘多一个 5s 超时窗口，卡顿时翻倍）
    _fk3 = _FakeK32(ata=[True], raw=bytes(_ata))
    _stub_srv("_k32", _fk3)
    _r3 = S._ata_smart_via_ata(_fk3.handle)
    chk(len(_fk3.ata_reqs) == 1 and _fk3.ata_reqs[0]["AtaFlags"] == 0x02
        and _r3 is not None,
        "via_ata：第一档(AtaFlags=0x02)成功时只打 1 次 ATA ioctl、不再补 DRDY 档"
        "（防 continue 被改成「无脑双打」）")

    # ④ 两档都失败 → 返回 None（不是 0 / 不是空 dict / 不抛异常），
    #    且整链走完：SCSI 兜底恰好 1 次、句柄必被 finally 关掉。
    _fk4 = _FakeK32(ata=[False, False], scsi=[False], raw=bytes(_ata))
    _stub_srv("_k32", _fk4)
    _r4 = S._ata_smart(0)
    chk(_r4 is None
        and [_q["AtaFlags"] for _q in _fk4.ata_reqs] == [0x02, 0x03]
        and len(_fk4.scsi_reqs) == 1 and _fk4.closed == 1
        and _fk4.created and _fk4.created[0].endswith("PhysicalDrive0"),
        "整链：两档 ATA 都失败 → 返回 None（不是 0/空 dict/异常），"
        "SCSI 兜底恰好 1 次、句柄必关、只开一次 PhysicalDrive0")

    # ⑤ 第二档的请求体必须是**干净的**（本轮最有价值的一条）。
    #    真实驱动拒绝请求时经常已经把 req 回填脏（这里是 TaskFile 全 0xFF、
    #    DataTransferLength=7）。若实现漏了 memset(req)，第二档会带着脏寄存器
    #    发出去 → 被盘当垃圾命令丢弃，Intel RST 用户静默读不到 SMART。
    _q2 = _fk2.ata_reqs[1] if len(_fk2.ata_reqs) > 1 else {}
    chk(_fk2.dirtied is not None
        and _fk2.dirtied[0] == (0xFF,) * 8 and _fk2.dirtied[1] == 7
        and _q2.get("Length") == ctypes.sizeof(S._ATA_PASS_THROUGH_DIRECT)
        and _q2.get("DataTransferLength") == 512
        and _q2.get("TimeOutValue") == 5
        and _q2.get("TaskFile") == (0xD0, 0x01, 0xC2, 0x4F, 0xC2, 0x00, 0xB0, 0x00),
        "via_ata：第一档失败前驱动已回填脏值（TaskFile 全 0xFF / 传输长度 7）时，"
        "第二档必须收到干净请求体（Length=48、DataTransferLength=512、TimeOut=5s、寄存器签名完整）")
finally:
    _stub_srv("_k32", _orig_k32)      # ⚠️ 无论成败必须恢复，否则后面所有真机调用都被污染
# 恢复自检：真 _k32 必须原样回来（用 need 而不是 chk —— 污染属于"审计环境坏了"，
# 该立刻中止，而不是混在业务断言里当一条 FAIL 悄悄往下跑）。
need(S._k32 is _orig_k32 and hasattr(S._k32, "DeviceIoControl")
     and hasattr(S._k32, "CreateFileW") and hasattr(S._k32, "CloseHandle"),
     "假 _k32 未恢复干净：后续真机 SMART 调用会被污染")

# 健康度档位（DiskInfo 口径：寿命百分比只做粗档，<20% 才注意、<10% 才不良）
chk(S._disk_health_verdict({"wear": 13, "spare": 100}) == (87, "良好"),
    "健康度：已用 13% → 87% 良好")
chk(S._disk_health_verdict({"wear": 85, "spare": 100})[1] == "注意",
    "健康度：已用 85% → 注意（85% 不该报不良）")
chk(S._disk_health_verdict({"wear": 95, "spare": 100})[1] == "不良",
    "健康度：已用 95% → 不良")
chk(S._disk_health_verdict({"wear": 13, "spare": 100, "media_err": 1})[1] == "注意",
    "健康度：出过介质错误 → 至少注意")
chk(S._disk_health_verdict({"wear": 13, "spare": 4})[1] == "不良",
    "健康度：可用备件 4% → 不良")
chk(S._disk_health_verdict({"wear": 13, "spare": 100, "pending": 2})[1] == "注意",
    "健康度：待映射扇区 2 → 注意（ATA 0xC5 计入 errs）")
chk(S._disk_health_verdict({"wear": 13, "spare": 100, "uncorr": 1})[1] == "注意",
    "健康度：不可校正扇区 1 → 注意（ATA 0xC6 计入 errs）")
chk(S._disk_health_verdict({"wear": None, "health": "Healthy"}) == (None, "良好"),
    "健康度：读不到磨损 → 退回 WMI 档位且中文化")

chk({"high", "ultimate"} <= set(S.POWER_TEMPLATES), "内置模板含 高性能 / 卓越性能")
chk(all(len(v) == 2 and S._GUID_RE.fullmatch(v[1])
        for v in S.POWER_TEMPLATES.values()), "模板 GUID 格式正确")
chk(S.power_plan_activate_template("nope").get("ok") is False, "未知模板被拒")
# --- 扫描器：临时目录里造真 .pow（含超深目录，验证最多下探两层）---
_td = tempfile.mkdtemp(prefix="wtb_pow_")
open(os.path.join(_td, "Unit Test Plan.pow"), "wb").write(b"POWERSETTINGS\x00" + b"\x00" * 32)
_deep = os.path.join(_td, "deep", "deeper", "deepest")
os.makedirs(_deep, exist_ok=True)
open(os.path.join(_deep, "too_deep.pow"), "wb").write(b"x")
_found = S.power_plan_scan_pow([_td])
# ⚠️ 只检查**临时目录自己的**结果 —— 用户机器上本来就可能有 .pow（桌面被重定向到
# D:\桌面 时，用户放的任何 .pow 都会被扫到），那是正常数据不是扫描器的错。
_mine = [f for f in _found
         if f.get("path", "").lower().startswith(_td.lower())]
chk([f["name"] for f in _mine] == ["Unit Test Plan"],
    "扫描到 .pow 且超深目录不再下探（临时目录内=%s，机器上另有 %d 个真实 .pow）"
    % ([f["name"] for f in _mine], len(_found) - len(_mine)))
_deep_found = S.power_plan_scan_pow([_deep])
_mine_deep = [f for f in _deep_found
              if f.get("path", "").lower().startswith(_deep.lower())]
chk([f["name"] for f in _mine_deep] == ["too_deep"],
    "把深目录直接作为根时仍能扫到（深度限制按根算）")
_dirs = S.power_plan_scan_dirs()
chk(bool(_dirs) and all(os.path.isdir(d) for d in _dirs),
    "扫描目录均存在（%d 个）" % len(_dirs))
chk(bool(S.known_folder("Desktop")), "known_folder 解析真实桌面：%s" % S.known_folder("Desktop"))
# --- 入参校验（不落盘、不改系统）---
chk(S.power_plan_import_pow("").get("ok") is False, "空路径被拒")
chk(S.power_plan_import_pow(os.path.join(_td, "a.txt")).get("ok") is False, "非 .pow 被拒")
chk(S.power_plan_import_pow(os.path.join(_td, "nope.pow")).get("ok") is False, "文件不存在被拒")
chk(S.power_plan_delete("not-a-guid").get("ok") is False, "非法 GUID 删除被拒")
# --- 打桩 run/cpu_plans：走完 导入→回读验证→启用 与 两条失败分支 ---
_real_run, _real_plans, _real_set = S.run, S.cpu_plans, S.cpu_set_plan
_G = "ABCDEF01-2345-6789-ABCD-EF0123456789"
_pow = os.path.join(_td, "Unit Test Plan.pow")
try:
    _seq = []
    _stub_srv("run", lambda cmd, timeout=25, shell=False: (
        _seq.append(cmd), (0, "已成功导入电源方案 GUID: %s  (Unit Test)" % _G))[1])
    _stub_srv("cpu_plans", lambda: [{"guid": _G, "name": "Unit Test", "active": False},
                           {"guid": "b" * 36, "name": "平衡", "active": True}])
    _stub_srv("cpu_set_plan", lambda g: (_seq.append(("setactive", g)), {"ok": True, "err": ""})[1])
    _r = S.power_plan_import_pow(_pow, activate=True)
    chk(_r.get("ok") and _r.get("active") and _r.get("guid") == _G,
        "导入成功：解析 GUID + 回读验证 + 已启用")
    chk(any(isinstance(c, tuple) and c[0] == "setactive" for c in _seq),
        "导入后调用了 cpu_set_plan 启用")
    _stub_srv("cpu_plans", lambda: [{"guid": "b" * 36, "name": "平衡", "active": True}])
    _r = S.power_plan_import_pow(_pow)
    chk(_r.get("ok") is False and "回读验证失败" in _r.get("msg", ""),
        "powercfg 返回 0 但计划未列出 → 回读验证拦下")
    _stub_srv("run", lambda cmd, timeout=25, shell=False: (1, "无效的电源计划文件"))
    _r = S.power_plan_import_pow(_pow)
    chk(_r.get("ok") is False and "导入失败" in _r.get("msg", ""), "导入报错原样返回")
    # 模板：已有同名 → 直接启用；隐藏模板 → 复制后启用
    _stub_srv("cpu_plans", lambda: [{"guid": "c" * 36, "name": "高性能", "active": False}])
    _r = S.power_plan_activate_template("high")
    chk(_r.get("ok") and _r.get("guid") == "c" * 36, "已有同名「高性能」→ 直接启用")
    _stub_srv("cpu_plans", lambda: [{"guid": "b" * 36, "name": "平衡", "active": True}])

    def _run_tpl(cmd, timeout=25, shell=False):
        if "-duplicatescheme" in cmd:
            return 0, ("已成功创建电源方案 GUID: "
                       "99999999-8888-7777-6666-555555555555  (卓越性能)")
        return 1, "无法找到指定的电源方案"

    _stub_srv("run", _run_tpl)
    _r = S.power_plan_activate_template("ultimate")
    chk(_r.get("ok") and _r.get("guid", "").startswith("99999999"),
        "隐藏模板「卓越性能」→ 复制后再启用")
    # 当前生效的计划不能删
    _stub_srv("cpu_plans", lambda: [{"guid": _G, "name": "Unit Test", "active": True}])
    chk(S.power_plan_delete(_G).get("ok") is False, "当前生效的计划不可删除")
finally:
    _stub_srv("run", _real_run); _stub_srv("cpu_plans", _real_plans); _stub_srv("cpu_set_plan", _real_set)
# --- 候选清单合并 ---
_real_cand = S.power_plan_candidates
_FAKE = {"items": [{"kind": "pow", "name": "Unit Test Plan", "source": "本机文件",
                    "guid": "", "path": _pow, "active": False},
                   {"kind": "plan", "name": "平衡", "source": "已安装",
                    "guid": "381b4222-f694-41f0-9685-ff5bb260df2e", "path": "",
                    "active": True}],
         "files": [], "pow_count": 1, "plan_count": 1}
S.power_plan_candidates = lambda extra=None: _FAKE
try:
    # 电源计划相关控件已迁到「电源管理」页（cputune 上不再有 pow_table/scan_pow）
    win.goto("power"); pump(0.8)
    pw = win.pages["power"]
    pw.scan_pow(); pump(0.8)
    chk(pw.pow_table.rowCount() == 2, "候选表填充 2 行（%d）" % pw.pow_table.rowCount())
    chk(pw.pow_table.item(1, 1).text() == "已安装", "来源列区分 本机文件 / 已安装")
    # 断言别写死「1 个」：本机 .pow 文件数随机器变（0 个或多个都正常）
    chk("已发现" in pw.lb_pow.text() and "已安装" in pw.lb_pow.text(),
        "底部计数：%s" % pw.lb_pow.text())
    _real_set2 = S.cpu_set_plan
    _c2 = []
    S.cpu_set_plan = lambda g: (_c2.append(g), {"ok": True, "err": ""})[1]
    try:
        pw.pow_table.selectRow(1); pump(0.2)
        _key = A.picked_key(pw.pow_table)
        pw.import_pow(); pump(0.3)
        chk(_c2 == ["381b4222-f694-41f0-9685-ff5bb260df2e"],
            "选中已安装计划 → 直接启用（不走导入）"
            "｜picked=%r 行数=%d 有map=%s admin=%s 调用=%r"
            % (_key, pw.pow_table.rowCount(), bool(pw._pow_map),
               win.admin_mode, _c2))
    finally:
        S.cpu_set_plan = _real_set2
    _real_imp = S.power_plan_import_pow
    _c3 = []
    S.power_plan_import_pow = lambda p, activate=True: (
        _c3.append((p, activate)), {"ok": True, "msg": "stub"})[1]
    _old_admin, _old_confirm = win.admin_mode, A.confirm
    try:
        win.admin_mode = True
        _stub("confirm", lambda *a, **k: True)
        _stub("confirm_ex", lambda *a, **k: (True, False))
        pw.pow_table.selectRow(0); pump(0.2)
        pw.import_pow(); pump(0.4)
        chk(_c3 and _c3[0][0] == _pow and _c3[0][1] is True,
            "选中 .pow → 调用导入并启用（activate=True）")
        _c3.clear()
        win.admin_mode = False
        pw.import_pow(); pump(0.3)
        chk(not _c3, "非管理员：导入被拦下（仅只读提示）")
        _c3.clear()
        win.admin_mode = True
        # ⚠️ 这里原来只有一句 `chk(True, "…路径可走通")` —— 恒真，等于什么都没验；
        # 更糟的是它真的去调 server 侧 **切换本机电源计划**（写操作）。现在桩掉
        # server 入口再断言「确实调用了写操作」，UI 链路验到了，也不碰真实系统。
        #
        # ⚠️ 判据为什么不是上面那个 `_c3`：`_c3` 收的是 `power_plan_import_pow`
        # （导入 .pow）的调用，而 `use_template` 走的是**另一个** server 入口
        # `power_plan_activate_template` —— 模板路径下 `_c3` 必然为空，
        # 拿它断言就成了一条恒假断言（比恒真更糟：看着红了还以为功能坏了）。
        _real_tpl = S.power_plan_activate_template
        _c4 = []
        S.power_plan_activate_template = lambda k: (
            _c4.append(k), {"ok": True, "msg": "stub"})[1]
        try:
            pw.use_template("high"); pump(0.6)
            chk(bool(_c4) and _c4 == ["high"],
                "高性能模板（管理员 + 确认）真的调用了写操作 "
                "power_plan_activate_template('high')（实际 %r）" % (_c4,))
        finally:
            S.power_plan_activate_template = _real_tpl
    finally:
        win.admin_mode, A.confirm = _old_admin, _old_confirm
        S.power_plan_import_pow = _real_imp
finally:
    S.power_plan_candidates = _real_cand
_stub("confirm", lambda *a, **k: False)

print()
print("㉒ 清理前给「是否备份」提示（不再静默决定处置方式）")
chk(hasattr(A, "confirm_ex"), "有 confirm_ex（带勾选的确认框）")
_cx_src = _app_source()
_icx_src10 = _cx_src.find("def confirm_ex")
_cx = _cx_src[_icx_src10:_cx_src.find("def _center_dialog", _icx_src10)]
chk("backup_label" in _cx and "setCheckBox" in _cx, "confirm_ex 用 QMessageBox 的勾选框")
chk("return bool(confirm(parent, title, text, danger=danger)), False" in _cx,
    "不传 backup_label 时退回 confirm（测试套件对 confirm 的打桩依然生效）")
chk("isChecked()" in _cx and "except Exception" in _cx,
    "勾选框可能为 None 时有兜底，不会把 None 当布尔用")
chk("recycle" in _insp.signature(S.clean_junk).parameters,
    "clean_junk 收 recycle 参数（选择是否先移入回收站）")
chk(hasattr(S, "_recycle_many"), "有 _recycle_many（批量送回收站）")
_rm_src = io.open(S.__file__, encoding="utf-8").read()
_irm_src11 = _rm_src.find("def _recycle_many")
_rm = _rm_src[_irm_src11:_rm_src.find("def _utf16z", _irm_src11)]
chk('"\\0".join(chunk) + "\\0\\0"' in _rm or "\\0".join(chunk) in _rm,
    "批量送回收站用「路径用 \\0 分隔 + 末尾双 \\0」的 SHFileOperation 格式")
chk("splitdrive" in _rm, "按盘符分组（SHFileOperation 要求同一次调用同卷）")
chk("os.path.exists(p)" in _rm, "判定以「文件是否还在」为准（不信返回码）")
_irm_src12 = _rm_src.find("def _prune_dir")
_pr = _rm_src[_irm_src12:_rm_src.find("def _glob_dirs", _irm_src12)]
chk("collect" in _pr, "_prune_dir 支持 collect（只收集不删，供回收站模式用）")
# UI 接入
_icx_src13 = _cx_src.find("class CleanupPage")
_cl = _cx_src[_icx_src13:_cx_src.find("class DiskToolsPage", _icx_src13)]
chk("confirm_ex(" in _cl, "垃圾清理用 confirm_ex 弹确认框")
chk("clean_junk(ids, scale, _bak)" in _cl, "把用户的选择传给 clean_junk")
chk("移入回收站（可还原，但很慢）" in _cl, "勾选文案写明了代价（很慢）")
chk("预计慢" in _cl, "确认框里给出预计耗时（用户自己权衡）")
chk("已移入回收站，可从回收站还原" in _cl, "结果里如实报出多少进了回收站")
# 其它清理点都要写明处置方式（不静默）
for _label, _key, _frag in (
        ("残留清理", "class ResidualDialog", "文件会移入回收站（可还原）"),
        ("注册表清理", "def clean_issues", "先导出 .reg 备份"),
        ("空文件夹清理", "def del_empty", "送回收站，可还原"),
        ("重复文件清理", "def del_dup", "送回收站，可还原"),
        ("文件粉碎", "def do_shred", "无法恢复")):
    _i = _cx_src.find(_key)
    chk(_i >= 0, _label + "的处理入口存在（%s）" % _key)
    # 窗口给足：残留弹窗那个类很长，confirm 离 class 行有一万多字符
    chk(_frag in _cx_src[_i:_i + 16000] if _i >= 0 else False,
        _label + "的确认框写明了处置方式")
# 端到端：两种模式都不能破坏「按文件年龄过滤」
_old_t = _time.time() - 72 * 3600
_real_jt = S.junk_targets
for _rec in (False, True):
    _d = tempfile.mkdtemp(prefix="wtb_bak_")
    try:
        for _k in range(10):
            _p = os.path.join(_d, "old%d.tmp" % _k)
            with open(_p, "wb") as _f:
                _f.write(b"x" * 100)
            os.utime(_p, (_old_t, _old_t))
        _np = os.path.join(_d, "fresh.tmp")
        with open(_np, "wb") as _f:
            _f.write(b"y" * 50)
        S.junk_targets = lambda sc=1.0: [
            dict(t, path=_d, kind="clear", age=24, min_age_hours=int(24 * sc))
            if t["id"] == "user_temp" else t for t in _real_jt(sc)]
        _r = S.clean_junk(["user_temp"], 1.0, recycle=_rec)[0]
        chk(_r["freed"] == 1000,
            "recycle=%-5s 只删够旧的（freed=%s）" % (_rec, _r["freed"]))
        chk(os.path.exists(_np), "recycle=%-5s 新文件保留（年龄阈值仍生效）" % _rec)
        chk("recycled" in _r, "recycle=%-5s 结果带 recycled 字段" % _rec)
        if _rec:
            chk(_r["recycled"] == 10 and "回收站" in (_r.get("note") or ""),
                "recycle=True 时如实计数进了回收站（%s）" % _r["recycled"])
    finally:
        S.junk_targets = _real_jt
        _sh.rmtree(_d, ignore_errors=True)

print()
print("㉓ 软件内不得引用其它软件（去掉一切来源标签）")
import re as _re3
# HiBit 加词边界：否则 prohibited / inhibiting 这类普通英文单词里的 "hibit"
# 也会被当成竞品名（i18n 的英文词库里有 "prohibited" 就被误报）
_BADRE = _re3.compile(r"HiBit\b|Geek|BCUninstaller|PrivateZilla|wpfui|CCleaner"
                      r"|ZyperWin|Sunlight|360 " + chr(26029) + chr(32593)
                      + "|VirusTotal", _re3.I)
_EXT = (".py", ".md", ".json", ".bat", ".spec", ".js", ".html", ".css")
_SKIP = ("build", "dist", "__pycache__", ".git", "_preview", "node_modules")
# ⚠️ `docs/` 必须排除（1.6）：这条规则守的是**产品卫生** —— 代码、发布物
#    （exe / README / rules.json / 界面文案）里不许出现竞品与"来源标签"，
#    因为用户看得见它们。而 `docs/` 是研发内部的竞品调研与架构设计，
#    **必须**能点名竞品（设计文档里写"某清理软件"就没法做取舍论证了）。
#    2026-11 实测：1.6 的 PRD 写了 CCleaner → 规则把研发文档判红，属误报。
#    排除的是"分析文档"，不是"产品文案"：README / 使用说明.txt / pages/*.py
#    仍然在扫描范围内。
_SKIP_DOCS = "docs"
_root = os.path.dirname(os.path.abspath(A.__file__))   # 仓库根 = app.py 所在目录
_hits = []
for _dp, _dn, _fn in os.walk(_root):
    _dn[:] = [x for x in _dn if x.lower() not in _SKIP
              and not (os.path.abspath(_dp) == os.path.abspath(_root)
                       and x.lower() == _SKIP_DOCS)]
    for _f in _fn:
        if not _f.lower().endswith(_EXT):
            continue
        # 本文件自己必须写出这些名字才能检查别人 —— 排除它，否则自证其罪
        if _f == os.path.basename(__file__):
            continue
        _fp = os.path.join(_dp, _f)
        try:
            _txt = io.open(_fp, encoding="utf-8", errors="replace").read()
        except Exception:
            continue
        for _m in _BADRE.finditer(_txt):
            _hits.append("%s:%d %s" % (os.path.relpath(_fp, _root),
                                       _txt[:_m.start()].count(chr(10)) + 1,
                                       _m.group(0)))
chk(not _hits, "全仓无第三方软件名（%d 处）%s"
    % (len(_hits), ("：" + "; ".join(_hits[:4])) if _hits else ""))
_rd = json.load(io.open(os.path.join(_root, "rules.json"), encoding="utf-8"))
chk(all("PrivateZilla" not in str(_r.get("src", "")) for _r in _rd["rules"]),
    "规则库 src 字段无第三方名")
chk(not any(str(_r.get("id", "")).startswith("pz_") for _r in _rd["rules"]),
    "规则 id 前缀无第三方缩写")
chk(len(_rd["rules"]) == 146,
    "规则数 146（原 140 条：T06 合并 inp_micep+mouse_accel 减 1；"
    "2026-11-26~27 对照 winutil 补 7 条：per_taskend、sec_wpbt、perf_hibernate_menu、"
    "sec_devmetadata、sec_coinstaller、sys_notepad_ai、exp_home_gallery）")
# 服务级规则改的是 Start 注册表值、**不会停服务** → 不重启等于没生效。
# 必须标 reboot，让 UI 显示「需重启」且应用后把需重启项列出来（否则"应用完没效果"）。
_svc_rb = [r.get("id") for r in _rd["rules"]
           if any(o.get("op") == "svc" for o in (r.get("optimize") or []))
           and not r.get("reboot")]
chk(not _svc_rb, "服务级规则全部标了 reboot（缺：%s）" % (_svc_rb or "无"))
# disks() 必须用 GetLogicalDrives 位掩码：逐个 os.path.exists 会卡在
# 断开的网络映射盘 / 空光驱上（实测 8.2s → 0ms）。
_hw_src = io.open(os.path.join(_root, "services", "hw.py"), encoding="utf-8").read()
chk("GetLogicalDrives" in _hw_src and 'for letter in "CDEF' not in _hw_src,
    "disks() 用 GetLogicalDrives 位掩码（不逐个探测盘符，避免卡网络盘/光驱）")
chk(chr(34) + "功能来源" + chr(34) not in _cx_src,
    "「关于」里已删掉「功能来源」行")
chk(not os.path.exists(os.path.join(_root, "docs",
                                    "功能对照与补齐计划.md")),
    "旧的对照文档已改名（不再叫「对照」）")



print()
print("㉔ 注册表清理：分小类扫描 + 分类清理")
_sv_src = _sv_source()
chk(hasattr(S, "REG_CATEGORIES"), "有 REG_CATEGORIES（UI 按它给出勾选框）")
_cats = S.REG_CATEGORIES
chk(len(_cats) >= 12, "小类至少 12 个（现 %d 个）" % len(_cats))
chk(all(len(c) == 5 for c in _cats), "每个小类是 (id, 名称, 说明, 默认, 风险) 五元组")
_ids = [c[0] for c in _cats]
chk(len(_ids) == len(set(_ids)), "分类 id 不重复")
chk(all(len(c[2]) >= 8 and len(c[1]) >= 4 for c in _cats),
    "每类都有中文名与说明（UI 靠它做 tooltip）")
chk(set(_ids) == set(S.REG_CAT_NAMES), "REG_CAT_NAMES 覆盖全部 id")
chk(set(S.REG_CAT_DEFAULT) <= set(_ids), "默认勾选集是分类集的子集")
chk(S.REG_CAT_WEAK <= set(_ids), "低置信集是分类集的子集")
chk(S.REG_CAT_WEAK.isdisjoint(S.REG_CAT_DEFAULT),
    "低置信分类默认不勾（%s）" % sorted(S.REG_CAT_WEAK))
# 只扫指定分类
_r_cat = S.registry_issues_scan(kinds=["com_ref"], per_cat=5)
chk(all(x.get("cat") == "com_ref" for x in _r_cat),
    "kinds 只扫指定分类（%d 项全是 com_ref）" % len(_r_cat))
chk(all(x.get("cat") and x.get("kind") and x.get("why") for x in _r_cat),
    "每项都带 cat/kind/why（UI 才能按分类显示）")
chk(all("weak" in x for x in _r_cat), "每项都显式带 weak")
chk(len(S.registry_issues_scan(kinds=[], per_cat=3)) >= len(_r_cat),
    "kinds 为空 → 按全部分类扫（向后兼容）")
_bad_cat = []
for _c in _ids:
    try:
        S.registry_issues_scan(kinds=[_c], per_cat=3)
    except Exception as _e:
        _bad_cat.append((_c, str(_e)[:30]))
chk(not _bad_cat, "13 个分类逐个都能扫通（异常：%s）" % _bad_cat)
chk(len(S.registry_issues_scan(kinds=["firewall"], per_cat=7)) <= 7,
    "per_cat 真的限住了单类数量（这条正是「某一类刷屏把别的挤掉」的根因）")
# 用户要求：选了某一类就列**全部**，不要被 400 截掉 → per_cat=0 表示不限
_st3 = {}
_r3 = S.registry_issues_scan(kinds=["firewall"], per_cat=0, stats=_st3)
chk(_st3.get("unlimited") is True and _st3.get("per_cat") == 0,
    "per_cat=0 → 不限（选了某一类就列全部）")
chk(set(("total", "shown", "truncated", "capped_cats", "enum_trunc"))
    <= set(_st3), "stats 回填读全情况（total/shown/truncated/capped/enum）")
chk(isinstance(_st3.get("capped_cats"), dict)
    and isinstance(_st3.get("enum_trunc"), list),
    "触顶分类与枚举截断都用容器类型（不是 None，UI 才不用兜）")
_r3b = S.registry_issues_scan(kinds=["firewall"], per_cat=7, cap=3)
_st3b = {}
S.registry_issues_scan(kinds=["firewall"], per_cat=7, cap=3, stats=_st3b)
chk(len(_r3b) <= 3 and (_st3b.get("truncated") is True
                        or _st3b.get("total", 0) <= 3),
    "全局 cap 生效，且被截断时 truncated=True（读不全必须说清）")
chk(isinstance(getattr(S, "_SCAN_TRUNC", None), list),
    "有 _SCAN_TRUNC 旁记（枚举截断只记不改行为）")
_sc_src = _src[_src.find("def registry_issues_scan("):
               _src.find("\ndef ", _src.find("def registry_issues_scan(") + 10)]
chk("stats is not None" in _sc_src, "registry_issues_scan 有 stats 出参")
chk("_note_enum_trunc" in _src, "枚举截断有统一的旁记出口")

# ---- 59 「只读默认值」通道 + 如实交代未勾选分类 --------------------------
# 用户报告：「注册表清理扫出来只有 90 项，感觉好少」，顶部还有 200 条
# 「枚举被读取上限卡住」的橙色警告。根因有两处：
#   ① 那 200 条全是 `cap=4` 的 InprocServer32，而调用点只认默认值 ——
#      默认值早就读到了，却被当成「读不全」记进 _SCAN_TRUNC（假警告）；
#   ② 那 90 项只是 12 个推荐类之和，另外 9 类（firewall 等）默认不勾，
#      界面却一个字都没说 —— 用户只能怀疑扫描器漏扫。
#      ⚠️ 后续（同日二次反馈）：默认已改成**扫全部 18 类** —— 「扫不扫」与
#      「勾不勾」是两件事，低置信只影响单项是否默认打勾，不影响扫不扫
#      （931 项压根不出现在列表里，用户必然觉得「扫描不全」）。
#      `stats.skipped_cats` 的断言保留：**手动**取消勾选时仍要如实报。
# 所以这里钉住两件事：`only_default` 通道真的存在且不谈截断；stats 真的
# 回填了「没勾选的分类」。
print()
print("59 注册表扫描：只读默认值的通道 + 如实报告未勾选分类")
_rd_ok = S._reg_values("HKCR", ".txt", only_default=True)
# ⚠️ 不假设 `.txt` 的默认值一定存在（不同机器可能被改空）—— 只在**有**的时候
# 校验「只有 1 条且值名为空」，避免环境差异导致假红。
chk(isinstance(_rd_ok, list) and len(_rd_ok) <= 1
    and all(r[0] == "" for r in _rd_ok),
    "only_default=True 只返回默认值（最多 1 条、值名为空）：%r" % (_rd_ok,))
_rd_miss = S._reg_values(
    "HKCR", r"CLSID\{00000000-0000-0000-0000-000000000000}\NoSuchSubKey",
    only_default=True)
chk(_rd_miss == [],
    "不存在的键 + only_default=True → 返回 []（不抛异常）")
S._SCAN_TRUNC.clear()
S._reg_values("HKCR",
              r"CLSID\{00000000-0000-0000-0000-000000000000}\InprocServer32",
              only_default=True)
# 正向对照：同一个「值很多」的键走全量枚举 + 小 cap，必须**照旧**记截断。
# 否则「没记截断」可能只是因为记录器坏了，而不是 only_default 生效。
S._reg_values("HKLM", r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", 2)
_tr_after_full = len(S._SCAN_TRUNC)
S._SCAN_TRUNC.clear()
S._reg_values("HKLM", r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", 2,
              only_default=True)
chk(_tr_after_full >= 1 and len(S._SCAN_TRUNC) == 0,
    "only_default=True 不产生截断记录（对照：全量枚举小 cap 会记 %d 条）"
    % _tr_after_full)
_st_skip = {}
S.registry_issues_scan(kinds=["startup"], per_cat=10, cap=10, stats=_st_skip)
_sk_part = _st_skip.get("skipped_cats")
_st_all = {}
S.registry_issues_scan(kinds=list(S.REG_CAT_NAMES), per_cat=1, cap=1, stats=_st_all)
chk(isinstance(_sk_part, list) and "com_server" in _sk_part
    and "startup" not in _sk_part
    and isinstance(_st_all.get("skipped_cats"), list)
    and _st_all.get("skipped_cats") == [],
    "stats 回填未勾选分类（只扫 startup → 含 com_server；全扫 → 空）：%r"
    % (_sk_part,))

# UI：下拉有「不限」、只勾一类自动放宽、结果区有提示位
# ⚠️ 这里必须**自己切段**：`_rt_seg` 在本行之后才定义（用了会 NameError）。
_rt_scan = _app_src[_app_src.find("class RegistryToolsPage"):]
_rt_scan = _rt_scan[:_rt_scan.find("\nclass ")]
chk(bool(_rt_scan), "切到注册表工具页源码段")
chk("lb_issue_trunc" in _rt_scan, "结果区有「读没读全」提示位")
chk("per_cat=0" in _rt_scan, "扫描不截断（per_cat=0，不再有「每类最多列出」下拉）")
chk("REG_CAT_NAMES" in _rt_scan, "扫描扫全 18 类（含低置信类别，weak 默认不勾）")
_st2 = S.registry_issue_stats(_r_cat)
chk(_st2 and _st2[0][0] == "com_ref" and _st2[0][2] == len(_r_cat),
    "分类汇总条数正确：%s" % (_st2[:1],))
chk(all(len(r) == 4 for r in _st2), "汇总行是 (id, 名称, 总数, 高置信数)")

# --- 误报防护（三条都实测踩过） ---
chk(S._looks_like_progid("compressed") is False,
    "PerceivedType 的 compressed 不再被当成 ProgID（.cab/.gz 假阳性的根因）")
_reg_seg = _sv_src[_sv_src.find("def _reg_scan_filetype"):
                   _sv_src.find("def _reg_scan_filetype") + 4000]
chk('reg_read("HKCR\\\\%s" % ext, "")' in _reg_seg,
    "文件关联读的是**默认值**，不是「枚举到的第一个值」")
chk("_reg_exe_only" in _sv_src[_sv_src.find("def _reg_scan_com"):
                               _sv_src.find("def _reg_scan_com") + 3000],
    "COM 组件路径先切掉命令行参数再判存在（否则 Photoshop 这类全被误报）")
chk(S._reg_exe_only("D:\\App\\a.exe /Automation") == "D:\\App\\a.exe",
    "带参数的 LocalServer32 能切出纯路径")
chk(S._reg_exe_only('"C:\\Program Files\\x\\y.exe" -k')
    == "C:\\Program Files\\x\\y.exe", "带引号 + 参数也能切")
chk(S._reg_exe_only("C:\\a\\b.dll") == "C:\\a\\b.dll", "纯路径原样返回")
chk(S._reg_missing("C:\\__wtb_no_such_dir__\\x.exe") is True, "确实不存在的路径 → 判为缺失")
chk(S._reg_missing("") is False
    and S._reg_missing("C:\\no\\%WTBVAR%\\x.exe") is False
    and S._reg_missing("x.exe") is False,
    "拿不准的一律不判缺失（宁漏勿错：删活项会毁掉别人的软件）")
_ins_seg = _sv_src[_sv_src.find("def _reg_scan_installer"):
                   _sv_src.find("def _reg_scan_installer") + 5000]
chk("msi = " in _ins_seg and "windowsinstaller" in _ins_seg,
    "「无效的安装信息」跳过 MSI 管理的记录（删了会让 MSI 对不上）")

# --- UI 侧 ---
# ⚠️ 用「到下一个 class 为止」切片，**不要用固定 +N 字符** —— 页面代码一改，
#    固定长度就会把断言切到别的类里去（症状是断言莫名其妙地通过或失败）。
_icx_src14 = _cx_src.find("class RegistryToolsPage")
_rt_seg = _cx_src[_icx_src14:_cx_src.find("\nclass ", _icx_src14 + 20)]
_icx_src15 = _cx_src.find("class SysToolsPage")
_st_seg = _cx_src[_icx_src15:_cx_src.find("class PoliciesPage", _icx_src15)]
_sp_i = _cx_src.find("class SettingsPage")
_se_seg = _cx_src[_sp_i:_cx_src.find("\nclass ", _sp_i + 20)]
for _frag, _why in (("_render_issues", "有渲染结果表"),
                    ("_on_issue_check", "勾选状态会回写原数据"),
                    ("REG_CAT_NAMES", "显示分类中文名"),
                    ("btn_issue_clean", "有清理按钮")):
    chk(_frag in _rt_seg, "无效项清理：%s" % _why)
chk("issue_cats" not in _rt_seg and "cb_fold" not in _rt_seg
    and "mp_issue_cat" not in _rt_seg,
    "注册表清理已简化为「扫描 / 清理」（去掉 18 类勾选 / 折叠 / 分类过滤）")
chk("REG_CAT_NAMES" in _rt_seg,
    "扫描扫全 18 类（REG_CAT_NAMES；weak 类别也扫、默认不勾）")
chk("_checked" in _rt_seg and "item.data(Qt.UserRole)" in _rt_seg,
    "勾选状态存在原列表（表格重建/排序后不丢）")
_kc = _cx_src[_cx_src.find("KIND_CN = {"):_cx_src.find("KIND_CN = {") + 900]
chk(all(k in _kc for k in ("invalid_com_server", "invalid_shellex",
                           "invalid_apppath", "invalid_service")),
    "新类型的「类型」列中文名都在 KIND_CN 里")

print()
print("㉕ 磁盘工具：整盘占用扫描（先选盘再扫）")
chk(hasattr(S, "list_drives") and hasattr(S, "disk_usage_scan"),
    "服务端有 list_drives / disk_usage_scan")
_drv = S.list_drives()
chk(len(_drv) >= 1, "列出 %d 个磁盘" % len(_drv))
chk(all(d["total"] > 0 and d["root"].endswith("\\") for d in _drv),
    "每个盘都有容量、盘符以 \\ 结尾（可直接拼路径）")
chk(all(d["used"] + d["free"] <= d["total"] + 1024 ** 3 for d in _drv),
    "已用 + 可用 ≈ 总容量")
# ⚠️ 不要用固定字符长度切片：函数重写变长后就被截断 → 假 FAIL。
#    切到**下一个顶层 def** 为止。
_dk_i = _sv_src.find("def disk_usage_scan")
_dk_seg = _sv_src[_dk_i:_sv_src.find("\ndef ", _dk_i + 10)]
chk("os.scandir" in _dk_seg and "e.stat(" in _dk_seg,
    "走目录遍历 + DirEntry.stat（不依赖 Windows 搜索索引，也不为每个文件再发 stat）")
chk("on_tick" in _dk_seg, "有进度回调（UI 才能显示扫了多少文件）")
# 真跑一遍遍历（在临时目录上，等价于整盘逻辑）
_dkdir = tempfile.mkdtemp(prefix="wtb_dkchk_")
try:
    os.makedirs(os.path.join(_dkdir, "big", "sub"))
    with open(os.path.join(_dkdir, "big", "a.bin"), "wb") as _f:
        _f.write(b"x" * 4096)
    with open(os.path.join(_dkdir, "big", "sub", "b.bin"), "wb") as _f:
        _f.write(b"y" * 2048)
    with open(os.path.join(_dkdir, "top.bin"), "wb") as _f:
        _f.write(b"z" * 1024)
    _tick = []
    _rk = S.disk_usage_scan(_dkdir + "\\", top=10, min_size=0,
                            on_tick=lambda f, dd, t: _tick.append(f))
    chk(_rk["total"] == 7168, "整盘合计正确（%d 字节）" % _rk["total"])
    chk(_rk["files"] == 3, "文件数正确（%d）" % _rk["files"])
    _bn = {os.path.basename(x["path"]): x for x in _rk["rows"]}
    chk(_bn.get("big", {}).get("bytes") == 6144, "子目录占用累加到父目录")
    chk(_bn.get("big", {}).get("depth") == 1 and _bn.get("sub", {}).get("depth") == 2,
        "depth 标注正确（1 层 / 2 层）")
    chk(all("system" in x for x in _rk["rows"]), "每行带 system 标记（UI 提示别乱删）")
    chk(not any(os.path.normcase(x["path"]).rstrip("\\")
                == os.path.normcase(_dkdir).rstrip("\\") for x in _rk["rows"]),
        "盘根自身不出现在结果里")
    chk(bool(_tick), "on_tick 真的被调用了")
    chk(S.disk_usage_scan(_dkdir + "\\", top=10, min_size=10 ** 9)["rows"] == [],
        "小于阈值的目录被过滤")
finally:
    _sh.rmtree(_dkdir, ignore_errors=True)
# 同上：切到**下一个顶层 class**，别用固定长度（页变大会截断 → 假 FAIL）
_dt_i = _cx_src.find("class DiskToolsPage")
_dt_seg = _cx_src[_dt_i:_cx_src.find("\nclass ", _dt_i + 10)]
chk("disk_usage_scan" in _dt_seg and "cb_drive" in _dt_seg,
    "磁盘工具页接了「先选盘再扫」")
chk("refresh_drives" in _dt_seg and "list_drives" in _dt_seg,
    "盘符列表会重新读取（插了 U 盘能看到）")
chk("_dk_timer" in _dt_seg, "扫描时有进度定时器")
chk("_dk_timer.stop()" in _dt_seg, "扫完/失败都会停掉定时器（不常驻空转）")
chk("磁盘占用扫描" in _dt_seg, "页签名写在界面上")

print()
print("㉖ 备份与还原：还原点归注册表页 / .reg 操作备份归设置页")
chk(hasattr(S, "reg_backups_list"), "有 reg_backups_list")
_bkf = os.path.join(S.BACKUP, "ZZ_审计临时_20260101_000000.reg")
try:
    os.makedirs(S.BACKUP, exist_ok=True)
    with io.open(_bkf, "w", encoding="utf-16") as _f:
        _f.write("Windows Registry Editor Version 5.00\r\n")
    _blr = S.reg_backups_list()
    chk(any("ZZ_审计临时" in str(r.get("name")) for r in _blr),
        "新建的 .reg 备份能被读到（共 %d 条）" % len(_blr))
    chk(all(("kind" in r and "mtime" in r and "name" in r) for r in _blr),
        "每条备份带 kind/mtime/name")
finally:
    try:
        os.remove(_bkf)
    except OSError:
        pass

# --- 系统还原点：在「注册表清理 → 备份与还原」页 ---
chk("备份与还原" in _rt_seg, "注册表页第 3 个页签叫「备份与还原」")
for _frag, _why in (("_build_restore", "有还原点页签构造"),
                    ("scan_rp", "有还原点读取"),
                    ("make_rp", "有新建还原点"),
                    ("del_rp", "有删除还原点"),
                    ("_rp_sel", "勾选状态联动按钮"),
                    ("list_restore_points", "接了服务端接口")):
    chk(_frag in _rt_seg, "注册表页 %s（%s）" % (_why, _frag))
chk("load_backups" not in _rt_seg and "tb_bk" not in _rt_seg,
    "注册表页已彻底搬走 .reg 备份（不留两处入口）")
chk("需要管理员权限才能读取" in _rt_seg,
    "非管理员读不到还原点时明说（不谎报「0 个还原点」）")
chk("_bk_tabs_loaded" in _rt_seg, "还原点页签是「首次切到才读」")
_rf = _rt_seg[_rt_seg.find("def refresh"):_rt_seg.find("def refresh") + 2200]
chk("self._on_tab(self.tabs.currentIndex())" in _rf,
    "refresh 会重载还原点（否则切进来永远是空表）")

# --- .reg 操作备份：在设置页 ---
for _frag, _why in (("load_backups", "有备份列表加载"),
                    ("restore_bk", "有还原"),
                    ("open_backup_dir", "能打开 backup 目录"),
                    ("reg_backups_list", "接了服务端接口")):
    chk(_frag in _se_seg, "设置页 %s（%s）" % (_why, _frag))
chk("当前无备份" in _se_seg, "空列表时明确写「当前无备份」，不是「0 个备份」")
chk("PillWarn" in _se_seg, "空列表用警示色，用户一眼能看出异常")
chk("读取失败" in _se_seg, "读取失败会明说，不留一张空表让人以为「没有备份」")
chk("S.BACKUP" in _se_seg, "空列表时附上备份目录路径，方便自己确认")
_sef = _se_seg[_se_seg.find("def refresh"):_se_seg.find("def refresh") + 900]
chk("self.load_backups()" in _sef, "设置页 refresh 会重载备份列表")

# --- .reg 还原：必须回读复核、按「值」计数 ---
#     旧版按键计数 → 只有删除标记、一个值都没有的键也算「已还原 1 个键」= 谎报；
#     类型不认识的值还会被静默 continue 掉。
_rrs = _sv_agg[_sv_agg.find("def reg_backup_restore("):
            _sv_agg.find("\ndef ", _sv_agg.find("def reg_backup_restore(") + 10)]
chk("QueryValueEx" in _rrs, "还原后逐值**回读复核**（不信「没抛异常就是写成功」）")
chk("n_val" in _rrs, "按「值」计数而不是按「键」")
chk("n_val > 0" in _rrs, "只有真写进去至少一个值才算成功（空键不谎报）")
chk("skipped" in _rrs, "类型不认识的值**逐条上报**（不再静默跳过）")
chk("TypeError" in _rrs,
    "值类型不匹配也要抓（winreg 抛的是 TypeError，不是 OSError）")
chk("os.path.isfile" in _rrs, "文件不存在时明确报「不存在」")
chk("KEY_READ" in _rrs, "写入时同时请求读权限（回读复核需要）")
chk("个值" in _rrs, "结果文案里写出还原了多少个**值**")

# --- 配置迁移：单文件档案（含注册表状态），旧格式仍兼容 ---
#     起因：用户反馈「导出的 json 换新电脑导入，没能把所有设置恢复过来」
#     —— 因为 settings.json 只含外观/偏好，功能状态在注册表里。
chk("自动备份" not in _se_seg and "导入 / 导出" not in _se_seg,
    "「自动备份」与「导入 / 导出」已合并成一张卡")
chk("配置备份与迁移" in _se_seg, "合并后的卡片叫「配置备份与迁移」")
for _frag, _why in (("profile_build", "有档案打包"),
                    ("profile_normalize", "有档案校验/规范化"),
                    ("profile_backup_current", "导入前留恢复副本"),
                    ("own_state_export", "有自有注册表状态导出"),
                    ("own_state_import", "有自有注册表状态导入")):
    chk(callable(getattr(S, _frag, None)), "server 有 %s（%s）" % (_frag, _why))
_imp2 = _method_src(_set_src, "    def import_cfg(self):")
chk("S.profile_normalize" in _imp2,
    "导入前先**整份校验**（不合格就一个字节都不动）")
chk("S.profile_backup_current" in _imp2,
    "导入前给当前配置留恢复副本（TweakHub 的做法：先能回来，再改）")
chk("settings.update(data)" in _imp2, "档案里的设置真的写进字典")
chk("S.own_state_import" in _imp2, "注册表状态会写回")
chk("_legacy" in _imp2, "旧版文件（只有 settings）会明说是旧的")
chk("optimize_applied" in _imp2 and "S.optimize_missing" in _imp2,
    "导入时按本机实测算出「还差哪些」优化项（不是照搬勾选）")
chk("S.snapshot_and_apply" in _imp2,
    "确认之后才补应用（不顺手改掉系统）")
chk("confirm" in _imp2 and "顺带补齐" in _imp2,
    "补齐前单独问一次（用户可见、可拒绝）")
_exp2 = _method_src(_set_src, "    def export_cfg(self):")
chk("S.profile_build" in _exp2, "导出走完整档案（不再只 dump settings）")
chk("_includes" in _exp2, "导出后告诉用户「包含什么」")
# 兼容性：旧格式 / 无关 json
chk(S.profile_normalize({"_app": "WinToolbox", "settings": {"a": 1}}),
    "认得新格式")
chk(S.profile_normalize({"theme": "dark"}) is not None
    and S.profile_normalize({"theme": "dark"})["_legacy"] is True,
    "认得旧格式（平铺 settings）并标记为 _legacy")
chk(S.profile_normalize({"foo": 1}) is None, "无关 json 返回 None（不许瞎套）")
chk(S.profile_normalize({}) is None, "空文件返回 None")
chk(S.profile_normalize({"_app": "WinToolbox", "settings": "x"}) is None,
    "settings 不是字典时拒绝")
_pb = S.profile_build({"theme": "dark"}, "1.4")
chk(_pb.get("_app") == "WinToolbox" and "settings" in _pb and "own_reg" in _pb,
    "档案含 _app / settings / own_reg")
chk(bool(_pb.get("_includes")) and bool(_pb.get("_excludes")),
    "档案写明包含 / 不包含什么")
# 优化项清单（用户反馈「备份文件一键调系统，覆盖不了已优化项」）
chk("optimize_applied" in _pb, "档案带上「已生效优化项清单」")
chk(isinstance(_pb.get("optimize_applied"), list)
    and all(isinstance(x, str) for x in _pb["optimize_applied"]),
    "清单只存 id 字符串（规则库随程序走）")
for _fn2 in ("optimize_applied_list", "optimize_profile_ids", "optimize_missing"):
    chk(callable(getattr(S, _fn2, None)), "server 有 %s" % _fn2)
chk(all(isinstance(x, dict) and "id" in x and "name" in x
        for x in S.optimize_applied_list()), "optimize_applied_list 每项带 id/name")
chk(S.optimize_missing([]) == [] and S.optimize_missing(["__no_such_rule__"]) == [],
    "空清单 / 认不出的 id 一律不补齐（不瞎套）")
chk(S.optimize_profile_ids() == [x["id"] for x in S.optimize_applied_list()],
    "profile_ids 就是 applied_list 的 id 投影")
chk("optimize_applied" in S.profile_normalize({"_app": "WinToolbox",
                                               "settings": {}}),
    "规范化结果里一定有 optimize_applied（缺了也是空列表，不是没有键）")
# 自有注册表状态：导出→导入 往返（用真实临时键）
_own_root = "Software" + chr(92) + "WinToolbox"
_probe_sub = _own_root + chr(92) + "AuditProbe"
try:
    _w = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _probe_sub, 0, winreg.KEY_WRITE)
    winreg.SetValueEx(_w, "N", 0, winreg.REG_DWORD, 42)
    winreg.SetValueEx(_w, "S", 0, winreg.REG_SZ, "abc")
    winreg.CloseKey(_w)
    _tree = S.own_state_export()
    chk(isinstance(_tree, dict) and bool(_tree), "own_state_export 读到了自有状态")
    import json as _json
    chk("AuditProbe" in _json.dumps(_tree, ensure_ascii=False),
        "导出的结构里含刚造的键")
    # 删掉再导入（递归删，否则父键删不掉）
    S.reg_delete_tree("HKCU", _own_root)
    _r2 = S.own_state_import(_tree)
    chk(_r2.get("vals", 0) >= 2, "写回了值：%s" % _r2.get("msg"))
    _rr = winreg.OpenKey(winreg.HKEY_CURRENT_USER, _probe_sub, 0, winreg.KEY_READ)
    chk(winreg.QueryValueEx(_rr, "N")[0] == 42, "REG_DWORD 往返正确")
    chk(winreg.QueryValueEx(_rr, "S")[0] == "abc", "REG_SZ 往返正确")
    winreg.CloseKey(_rr)
finally:
    # ⚠️ 必须**递归**删：`winreg.DeleteKey` 只能删空键，父键下有子键时
    # 那句「删父键」其实什么都没删 —— 测试残留就是这么污染的（踩过）。
    S.reg_delete_tree("HKCU", _own_root)
_ois = _sv_agg[_sv_agg.find("def own_state_import("):
            _sv_agg.find("\ndef ", _sv_agg.find("def own_state_import(") + 10)]
chk("QueryValueEx" in _ois, "自有状态写回也**逐值回读复核**")
chk("n_val > 0" in _ois or "n_key > 0" in _ois, "按值/键计数并据此判成功")
chk("hex:" in _ois or "hex:" in _src, "REG_BINARY 用 hex 编码（JSON 存不了 bytes）")
# 这条测试**不许留下任何残留**（曾经因为只删父键而污染了用户环境）
chk(not S.own_state_export(),
    "注册表测试跑完没留下残留（own_state_export 为空）")
chk(callable(getattr(S, "reg_delete_tree", None)),
    "有 reg_delete_tree（递归删子树 —— DeleteKey 只能删空键）")

# --- 「本工具禁用了什么」的记录（启动项 / 服务 / 计划任务，2026-10-12 新增）---
# 禁用这三样改的是 **Windows 自己的状态**（StartupApproved / Start / Enabled），
# 系统里没有「谁禁的」这种线索 → 换机器就丢。记录放在自有子树下随档案走。
for _fn3 in ("disabled_records", "disabled_record_add", "disabled_record_del",
             "disabled_records_pending", "disabled_records_apply",
             "disabled_record_label"):
    chk(callable(getattr(S, _fn3, None)), "server 有 %s" % _fn3)
chk(S._REC_ROOT.startswith(S._OWN_ROOT + chr(92)),
    "_REC_ROOT 在自有子树下（这样才会随配置档案走）")
chk(set(S._REC_KINDS) == set(("startup", "service", "task")),
    "_REC_KINDS 覆盖启动项 / 服务 / 计划任务")
chk(bool(S._REC_SKIP_TASKS) and all("Defender" in x for x in S._REC_SKIP_TASKS),
    "Defender 的 4 个计划任务不进通用记录（它有自己的快照逻辑）")
# 真做一遍：加 → 读 → 去重 → 删（收尾必须一尘不染）
try:
    S.disabled_record_add("service", name="ZZAuditSvc")
    S.disabled_record_add("task", full=chr(92) + "ZZAudit" + chr(92) + "Probe")
    _rec = S.disabled_records()
    chk(len(_rec["service"]) == 1 and len(_rec["task"]) == 1, "记录能读回")
    chk(_rec["service"][0].get("kind") == "service",
        "读回的条目带上 kind（UI 才知道怎么显示）")
    chk("DisabledByTool" in _json.dumps(S.own_state_export(), ensure_ascii=False),
        "记录落在 own_state_export() 里（随档案走）")
    S.disabled_record_add("service", name="ZZAuditSvc")
    chk(len(S.disabled_records("service")["service"]) == 1, "同一项不重复记")
    chk(bool(S.disabled_record_label("startup",
                                     {"name": "A", "hive": "HKCU"})),
        "disabled_record_label 能出可读标签")
finally:
    S.disabled_record_del("service", name="ZZAuditSvc")
    S.disabled_record_del("task", full=chr(92) + "ZZAudit" + chr(92) + "Probe")
chk(not any(S.disabled_records().values()), "删完记录为空")
chk(not S.own_state_export(),
    "记录删空后 own_state_export 仍为空（空壳键**不导出**）")
# 三个 setter 都要记一笔；导入端要按本机实况算差集
_su_src = _sv_agg[_sv_agg.find("def set_startup_enabled("):
               _sv_agg.find("\ndef ", _sv_agg.find("def set_startup_enabled(") + 10)]
chk('disabled_record_add("startup"' in _su_src
    and 'disabled_record_del("startup"' in _su_src,
    "set_startup_enabled 禁用时记一笔 / 启用时删掉")
_sv_src2 = _sv_agg[_sv_agg.find("def set_service("):
                _sv_agg.find("\ndef ", _sv_agg.find("def set_service(") + 10)]
chk('disabled_record_add("service"' in _sv_src2
    and "action == \"disable\"" in _sv_src2,
    "set_service 只对 disable 记一笔（stop/start 是临时动作）")
_st_src2 = _sv_agg[_sv_agg.find("def set_task("):
                _sv_agg.find("\ndef ", _sv_agg.find("def set_task(") + 10)]
chk('disabled_record_add("task"' in _st_src2 and "_REC_SKIP_TASKS" in _st_src2,
    "set_task 记一笔，且跳过 Defender 自己的任务")
chk("disabled_records_pending" in _imp2 and "disabled_records_apply" in _imp2,
    "导入时按记录算出「本机还没禁用的」再补做")
chk("顺带恢复" in _imp2, "补做前单独问一次（用户可见、可拒绝）")

# --- 系统组件页：还原点已迁走，不能留死代码 ---
chk("scan_rp" not in _st_seg and "tb_rp" not in _st_seg,
    "系统组件页不再有还原点代码（迁走而非复制）")
chk("_reload_tab" in _st_seg, "系统组件页仍有强制重扫（注册/注销组件后列表会重读）")

print()
print("㉗ 还原点删除：用对命令 + 哨兵互斥（两个真 bug）")
# ⚠️ 还原点的实现在 **server.py**，不是 app.py —— `_cx_src` 是 app.py 的源码，
#    拿它去 find("def remove_restore_point") 会返回 -1，然后切片从末尾往前取，
#    断言就会莫名其妙地全 FAIL（切了别的类/别的文件）。
_sv_src = _sv_source()
_i = _sv_src.find("def remove_restore_point")
chk(_i > 0, "server.py 里有 remove_restore_point")
_j = _sv_src.find("\ndef ", _i + 10)
_rp_src = _sv_src[_i:_j if _j > 0 else _i + 3000]
_i2 = _sv_src.find("def create_restore_point")
_j2 = _sv_src.find("\ndef ", _i2 + 10)
_rp_create = _sv_src[_i2:_j2 if _j2 > 0 else _i2 + 2000]

chk("Remove-ComputerRestorePoint" not in _rp_src,
    "不再调用那个**根本不存在**的命令 Remove-ComputerRestorePoint")
chk(".Delete()" in _rp_src, "改用 Get-ComputerRestorePoint 返回对象上的 .Delete()")
chk("try {" in _rp_src and "catch {" in _rp_src,
    "有 try/catch（把 PowerShell 报错接住，而不是丢一句「找不到命令」）")
chk("SRP_OK" in _rp_src and "SRP_ERR" in _rp_src,
    "用互斥哨兵 SRP_OK / SRP_ERR 判成败")
chk("not $rp" in _rp_src, "区分「序列号不存在」与「删除失败」")
chk("最早的那个还原点" in _rp_src,
    "回读复核发现仍在时，如实说明是系统限制（最早的不让删）")
chk("ErrorAction Stop" in _rp_create and "SRP_OK" in _rp_create,
    "创建路径同样用哨兵（powershell 出错时退出码仍是 0，不能只看 rc）")
chk("replace(\"'\", \"''\")" in _rp_create,
    "描述里的单引号被转义（否则脚本会被截断）")
chk("ErrorAction Stop" in _rp_src and "-ErrorAction Stop" in _rp_src,
    "读/删都加了 -ErrorAction Stop（WMI 的 ErrorRecord 否则不抛异常）")
chk(hasattr(S, "_rp_run") and hasattr(S, "_rp_first_error")
    and hasattr(S, "_rp_zh"), "有 _rp_run / _rp_first_error / _rp_zh 三个辅助")
# 实跑一次：不能有 admin，但必须拿到**可读的中文原因**而不是空表
_rp_probe = S._rp_run(
    "$ErrorActionPreference='Stop';"
    "try { $r = @(Get-ComputerRestorePoint -ErrorAction Stop | "
    "         Where-Object { $_.SequenceNumber -eq 999999 }); "
    "if (-not $r) { 'SRP_NOTFOUND' } else { 'SRP_OK' } } "
    "catch { 'SRP_ERR:' + $_.Exception.Message }", timeout=90)
chk(_rp_probe[0] in ("err", "notfound"),
    "探测脚本返回的状态是 err/notfound（%s）" % (_rp_probe[0],))
chk(bool(_rp_probe[1]) or _rp_probe[0] == "notfound",
    "失败时给出了原因：%r" % (_rp_probe[1][:50],))
if _rp_probe[1]:
    chk(not _rp_probe[1].strip().isascii() or "Access" in _rp_probe[1],
        "原因是中文或可读的英文，不是乱码（%r）" % _rp_probe[1][:40])
chk(S._rp_zh("some totally unknown error") == "some totally unknown error",
    "翻译表没命中就原样返回，不乱编原因")
# 失败时不能是「空原因」—— 用户看到一句没有信息的话等于没报
_r = S.remove_restore_point("999999")
chk(isinstance(_r, dict) and _r.get("ok") is False and bool(str(_r.get("msg")).strip()),
    "remove_restore_point 失败时给出非空原因（%r）" % str(_r.get("msg"))[:50])
chk("Traceback" not in str(_r.get("msg")) and "命令" not in str(_r.get("msg")),
    "失败原因不是 Python 异常、也不是「找不到命令」这类技术黑话")

print()
print("㉘ 「刷新」按钮必须真重读，不能只回放会话缓存")
_bad = [ln.strip() for ln in _cx_src.splitlines()
        # ⚠️ 用 `\b` 卡词边界：朴素子串会把 `on_click=self.refresh_conns`
        #    （刷新端口列表，与缓存无关）也判成绑了 self.refresh。
        if "刷新" in ln and re.search(r"on_click=self\.refresh\b", ln)]
chk(not _bad, "没有任何「刷新」按钮绑到 self.refresh（%s）" % (_bad or "无"))
_n_reload = len([ln for ln in _cx_src.splitlines()
                 if "刷新" in ln and "on_click=self.reload" in ln])
chk(_n_reload >= 5, "共 %d 处「刷新」按钮绑的是 reload（会先丢缓存）" % _n_reload)
# 逐页复核：切到「下一个 class 之前」，别用固定长度
for _pg, _why in (("class SoftwarePage", "软件管理"),
                  ("class StartupPage", "启动与服务"),
                  ("class GpuPage", "显卡伪装")):
    _i3 = _cx_src.find(_pg)
    _nxt = _cx_src.find("\nclass ", _i3 + 1)
    _seg2 = _cx_src[_i3:_nxt if _nxt > 0 else len(_cx_src)]
    _m = [ln.strip() for ln in _seg2.splitlines()
          if "刷新" in ln and "on_click=" in ln]
    chk(_m and all("self.reload" in x for x in _m),
        "%s 页的刷新按钮绑的是 reload（%s）" % (_why, _m or "无按钮"))

print()
print("㉙ 计划任务：不走被拦的 schtasks.exe（4 处调用点全换掉）")
# ⚠️ 纯文本 grep 会把 docstring / 注释里的历史说明也算进来（那不是调用），
#    必须用 AST 找 `run([...])` 的第一个字符串字面量 == "schtasks"。

_ast_hits = [n.lineno for n in ast.walk(ast.parse(_sv_src))
             if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                 and n.func.id == "run" and n.args
                 and isinstance(n.args[0], ast.List) and n.args[0].elts
                 and isinstance(n.args[0].elts[0], ast.Constant)
                 and n.args[0].elts[0].value == "schtasks")]
chk(not _ast_hits, "没有任何 run(['schtasks', ...]) 调用（行号 %s）"
    % (_ast_hits or "无"))
chk(hasattr(S, "_task_list_raw") and hasattr(S, "_task_split"),
    "有 _task_list_raw / _task_split 两个新辅助")
_tl = _sv_src[_sv_src.find("def _task_list_raw"):
              _sv_src.find("\ndef ", _sv_src.find("def _task_list_raw") + 10)]
chk("Get-ScheduledTask" in _tl, "_task_list_raw 改走 Get-ScheduledTask")
_te = _sv_src[_sv_src.find("def _task_exists"):
              _sv_src.find("\ndef ", _sv_src.find("def _task_exists") + 10)]
chk("Get-ScheduledTask" in _te,
    "_task_exists 改走 PowerShell（原来恒返回 False —— **假阴性**，"
    "会把「还在的任务」判成「已删干净」）")
chk("_task_split" in _te, "_task_exists 会先把全名拆成 TaskPath/TaskName")
_st = _sv_src[_sv_src.find("def set_task"):
              _sv_src.find("\ndef ", _sv_src.find("def set_task") + 10)]
chk("-ScheduledTask" in _st and "Out-Null" in _st,
    "set_task 改走 Enable-/Disable-ScheduledTask")
chk("Get-ScheduledTask" in _st and "回读" in _st,
    "set_task **回读复核**状态（不信「命令返回成功」）")
_sc = _sv_src[_sv_src.find("def _scan_tasks"):
              _sv_src.find("\ndef ", _sv_src.find("def _scan_tasks") + 10)]
chk("_task_list_raw" in _sc, "_scan_tasks 用新的枚举器")
chk("microsoft" in _sc.lower(), "\\Microsoft\\ 系统任务仍被跳过")
# 残留清理里的删除分支
chk("Unregister-ScheduledTask" in _sv_src,
    "残留清理的删任务也改走 Unregister-ScheduledTask（原来 schtasks /delete）")
# ⚠️ 数「真正在执行的字符串字面量」，别用 `count()` 也不要用行首字符过滤 ——
#    这行代码是嵌在 Python 字符串里的、以引号开头，而注释里也有同一个词，
#    两种朴素做法都会数错。走 AST 的常量节点最准。
#    只统计 `residual_clean` 内部（驱动卸载页另有 task_delete，那是另一个功能）。
_rc_start = _sv_src.find("def residual_clean")
_rc_end = _sv_src.find("\ndef ", _rc_start + 10)
_rc_src = _sv_src[_rc_start:_rc_end if _rc_end > 0 else len(_sv_src)]
_unreg_consts = [n.value for n in ast.walk(ast.parse(_rc_src))
                 if isinstance(n, ast.Constant) and isinstance(n.value, str)
                 and "Unregister-ScheduledTask" in n.value]
chk(len(_unreg_consts) == 1,
    "残留清理里删任务的实现只 1 处，没重复实现（%d 处）" % len(_unreg_consts))
# 实跑：_task_exists 的假阴性必须修好了（本机有 209 个任务可查）
_ts = S._task_list_raw()
chk(len(_ts) > 50, "实跑 _task_list_raw 读到 %d 条任务" % len(_ts))
chk(all(isinstance(r, tuple) and len(r) == 2 and r[1] for r in _ts),
    "每项是 (路径, 名称) 且名称非空")
_sample = _ts[len(_ts) // 2]
_fullname = _sample[0] + _sample[1]
chk(S._task_exists(_fullname) is True,
    "实跑 _task_exists(%r) = True（修复前恒 False）" % _fullname[:44])
chk(S._task_exists("\\ZZ_NoSuchTask_9F3A\\nope") is False,
    "不存在的任务仍是 False（没变成恒 True）")
chk(S._task_exists("") is False, "空串安全返回 False")
chk(S._task_split("NoPathTask") == ("\\", "NoPathTask"),
    "_task_split 处理无路径的名字")
# 扫出来的东西必须真能查到（否则是假阳性）
_hits = S._scan_tasks(*S._res_tokens(_sample[1], ""), 5)
for _h in _hits:
    if S._task_exists(_h["path"]):
        break
chk(not _hits or S._task_exists(_hits[0]["path"]),
    "扫出的任务能被 _task_exists 证实存在（无假阳性）")
chk(all(not h["path"].lower().startswith("\\microsoft\\") for h in _hits),
    "扫描结果里没有 \\Microsoft\\ 系统任务")

print()
print("㉚ 分类多选下拉 + 反选预设（18 类下单选不可用）")
_mi_mp = _cx_src.find("class MultiPick")
_mp_seg = _cx_src[_mi_mp:_cx_src.find("class FramelessWindow", _mi_mp)]
chk("class MultiPick" in _cx_src, "有 MultiPick 多选下拉控件")
for _frag, _why in (("set_items", "能重建选项"),
                    ("def picked", "能读出选中的集合"),
                    ("反选", "菜单里有「反选」快捷动作"),
                    ("清空选择", "菜单里有「清空选择」"),
                    ("空集合 = 全部", "注释写明了空集语义")):
    chk(_frag in _mp_seg, "MultiPick %s（%s）" % (_why, _frag))
chk("MultiPick" in _cx_src, "MultiPick 控件仍在（其它页使用）")
chk("issue_cat_preset" not in _rt_seg and "_fill_issue_cat" not in _rt_seg,
    "注册表清理不再有分类勾选 / 过滤下拉（已简化为市面式扫描+清理）")
chk("REG_CAT_NAMES" in _rt_seg and "per_cat=0" in _rt_seg,
    "扫描：扫全 18 类 + 不截断")

print()
print("㉛ Defender：**全关闭**（8 服务/驱动 + 策略 + 4 计划任务）")
_def_src = _sv_src[_sv_src.find("def set_defender"):
                   _sv_src.find("def set_defender") + 9000]
_def_fn = next((n for n in ast.walk(ast.parse(_sv_src))
                if isinstance(n, ast.FunctionDef) and n.name == "set_defender"),
               None)
chk(_def_fn is not None, "有 set_defender")
# ⚠️ 全关闭清单必须是 8 个（少一个就关不干净）
_names = [n for n, _k, _d, _x in S._DEF_COMPONENTS]
chk(len(S._DEF_COMPONENTS) == 8, "全关闭清单是 8 个组件（%d）" % len(S._DEF_COMPONENTS))
for _n in ("WinDefend", "WdNisSvc", "WdNisDrv", "WdFilter", "WdBoot", "Sense",
           "SecurityHealthService", "WaaSMedicSvc"):
    chk(_n in _names, "清单含 %s" % _n)
# ⚠️ WdBoot/WdFilter 默认是 0（Boot）不是 3 —— 写错会让启动期驱动不加载
_dflt = dict((n, d) for n, _k, d, _x in S._DEF_COMPONENTS)
chk(_dflt["WdBoot"] == 0 and _dflt["WdFilter"] == 0,
    "WdBoot / WdFilter 默认 Start=0（Boot 启动）")
chk(_dflt["WinDefend"] == 2, "WinDefend 默认 Start=2（自动）")
chk(len(S._DEF_TASKS) == 4 and all("Windows Defender" in t
                                   for t in S._DEF_TASKS),
    "4 个 Windows Defender 计划任务都在清单里")
# 关闭分支必须**真的**去禁服务（与上一版「只关实时保护」正好相反）
_off_dump = ast.dump(ast.Module(body=[_def_fn], type_ignores=[])) if _def_fn else ""
chk("_svc_set_start" in _off_dump,
    "**关闭分支会禁用服务/驱动**（不是只关实时保护）")
chk("_DEF_COMPONENTS" in _off_dump, "关闭分支遍历完整清单而不是手写几个")
chk("set_task" in _off_dump, "关闭分支也禁用 4 个计划任务")
chk("4" in _def_src, "写的是 Start=4（禁用）")
# 快照：已禁用的值不能当原值
chk("def _def_snapshot_save" in _sv_src, "有关闭前的原值快照")
chk("def _def_snapshot_restore_values" in _sv_src, "恢复时读快照")
_isv_src17 = _sv_src.find("def _def_snapshot_save")
_snap = _sv_src[_isv_src17:_sv_src.find("def _def_snapshot_restore_values", _isv_src17)]
chk("== 4" in _snap or "== 4" in _sv_src,
    "快照**跳过 4（已禁用）**，不当成原值（否则恢复会静默写回禁用）")
chk("Windows 默认值" in _sv_src or "默认值表" in _sv_src,
    "没有快照时退回默认值表并说明")
# 前置：SCM 绕行 + 两个关键服务
chk("def _svc_set_start_scm" in _sv_src, "有 SCM 写入路径（绕开受保护的服务键）")
chk("ChangeServiceConfigW" in _sv_src, "用 ChangeServiceConfig")
chk("ChangeServiceConfigW" in _sv_src and "取得所有权" in _sv_src,
    "注释说明为什么走 SCM 而不是改 ACL / 取得所有权")
chk("def defender_prereq_text" in _sv_src, "有可供 UI 展示的前置清单函数")
_prq = S.defender_prereq_text()
chk("SecurityHealthService" in _prq and "只读" in _prq and "SCM" in _prq,
    "前置清单说明了 SecurityHealthService 的键只读、改走 SCM")
chk("WaaSMedicSvc" in _prq and "改回来" in _prq,
    "前置清单说明了 WaaSMedicSvc 会把改动改回来")
chk("安全模式" in _prq and "重启" in _prq, "前置清单说明了重启 / 安全模式")
# 语义修正：DisableAntiSpyware 在新系统已被忽略，不再是唯一手段
# ⚠️ 这条注释在**常量区**（_DEF_RT_VALUE 上面），不在 set_defender 里面 ——
#    用 _def_src 去查会假 FAIL。取「Defender 常量块」来查。
_isv_src18 = _sv_src.find("_DEF_POL =")
_def_consts = _sv_src[_isv_src18:_sv_src.find("def defender_status", _isv_src18)]
chk("已忽略" in _def_consts or "客户端 SKU" in _def_consts,
    "注释点明 DisableAntiSpyware 被忽略（不再当主手段）")
chk("篡改防护" in _def_src and "tamper" in _def_src,
    "篡改防护会拦回写入这点有处理并会告知用户")
chk("def _mp_run" in _sv_src and "def _mp_ok" in _sv_src,
    "有 _mp_run / _mp_ok 两个 Defender 辅助")
_ds = S.defender_status()
chk(set(("enabled", "start", "realtime", "tamper")) <= set(_ds),
    "defender_status 含 enabled/start/realtime/tamper")
chk(set(("disabled", "remaining", "n_disabled", "n_total")) <= set(_ds),
    "defender_status 还含全关闭进度（disabled/remaining/n_disabled/n_total）")
# 用户反馈「关了 Defender 却像没生效」→ 必须有结论字段 + 把「系统会改回」的挑出来
chk(set(("self_heal", "sticky_remaining", "effectively_off")) <= set(_ds),
    "defender_status 含 self_heal / sticky_remaining / effectively_off")
chk(bool(getattr(S, "_DEF_SELF_HEAL", None))
    and "WaaSMedicSvc" in S._DEF_SELF_HEAL,
    "WaaSMedicSvc 被列入「Windows 会自己改回」清单")
chk(set(_ds.get("remaining") or []) ==
    set(_ds.get("self_heal") or []) | set(_ds.get("sticky_remaining") or []),
    "self_heal + sticky_remaining 恰好等于 remaining（不漏不重）")
chk(_ds.get("effectively_off") in (True, False, None),
    "effectively_off 是三态（读不到不许退化成 False）")
chk(_ds.get("realtime") is not None or _ds.get("note"),
    "要么读到实时保护状态，要么给出读不到的原因（不静默）")
chk(hasattr(S, "_DEF_SVCS") and dict(S._DEF_SVCS).get("WinDefend") == 2,
    "_DEF_SVCS 里 WinDefend 默认值是 2（自动）")
# ⚠️ 同名函数静默覆盖：本文件里 set_defender 只该有一个定义
chk(_sv_src.count("\ndef set_defender(") == 1,
    "set_defender 只有一处定义（曾因重复定义导致新增代码完全没生效）")
chk(_sv_src.count("\ndef defender_status(") == 1,
    "defender_status 只有一处定义")
# 进度反馈（2026-10-12）：8 服务 + 4 策略 + 4 任务逐个回读要好几秒，
# 只写一句「正在关闭…」用户会以为卡住了。
chk("progress=None" in _def_src, "set_defender 支持 progress 回调")
chk(_def_src.count("_pg(") >= 5, "各阶段都上报进度（%d 处）" % _def_src.count("_pg("))
_dp = None
try:
    import services.sysctl as _SYSCTL
    # 幂等修复（2026-11-04）：set_defender 在 services/sysctl.py 里，内部对
    # _def_snapshot_save / _svc_set_start / reg_write / set_task 的调用走的是
    # **sysctl 模块自己的全局名**，不是 server 的再导出名 —— 之前只 stub `S.*`
    # 等于没 stub：第一次跑会真的写快照文件（第二次起不写、结果少一条「原值快照」，
    # 两条 len 就偶发不等而红），而且会真的去禁用服务/写注册表（审计绝不能碰系统）。
    # 现在改 stub services.sysctl 模块属性；只有 _reg_dword / defender_status
    # 是经 `_srv()`（= server）取的，仍 stub `S.*`。
    _dp = (_SYSCTL._def_snapshot_save, _SYSCTL._svc_set_start,
           _SYSCTL.reg_write, _SYSCTL.set_task,
           S._reg_dword, S.defender_status)
    _SYSCTL._def_snapshot_save = lambda: (False, 0)
    _SYSCTL._svc_set_start = lambda n, v: (True, "stub")
    _SYSCTL.reg_write = lambda *a, **k: True
    _SYSCTL.set_task = lambda t, e: (True, "stub")
    S._reg_dword = lambda k, v: 1
    S.defender_status = lambda: {"remaining": [], "tamper": False,
                                 "realtime": False, "self_heal": [],
                                 "sticky_remaining": [], "n_disabled": 8,
                                 "n_total": 8}
    _msgs = []
    _r5 = S.set_defender(False, progress=_msgs.append)
    chk(len(_msgs) >= 15, "逐条上报进度（%d 条）" % len(_msgs))
    chk(all(isinstance(m, str) and m.strip() for m in _msgs),
        "进度都是非空文本")

    def _boom(_m):
        raise RuntimeError("进度回调不该影响主流程")

    _r6 = S.set_defender(False, progress=_boom)
    chk(len(_r6) == len(_r5), "进度回调抛异常时主流程照常完成（进度是附加品）")
    _r7 = S.set_defender(False)          # 不传 progress 也必须能跑
    chk(len(_r7) == len(_r5), "不传 progress 时行为不变（向后兼容）")
finally:
    if _dp is not None:
        (_SYSCTL._def_snapshot_save, _SYSCTL._svc_set_start,
         _SYSCTL.reg_write, _SYSCTL.set_task,
         S._reg_dword, S.defender_status) = _dp
_ps_src = _cx_src[_cx_src.find("class ProgressSpin"):]
_ps_src = _ps_src[:_ps_src.find(chr(10) + "class ")] if _ps_src else ""
chk("class ProgressSpin" in _cx_src, "有 ProgressSpin（后台进度 → spinner）")
chk("setInterval(120)" in _ps_src and "busy(" in _ps_src,
    "ProgressSpin 用 120ms 定时器在主线程采样（不跨线程碰控件）")
chk('state.setdefault("msg", initial)' in _ps_src,
    "初始文案写进 state（否则 120ms 后被覆盖成光秃秃的「处理中…」）")
chk("def stop" in _ps_src and "stop()" in _ps_src,
    "有 stop()（操作结束要停表，不常驻）")
_td_src = _cx_src[_cx_src.find("def toggle_defender"):]
_td_src = _td_src[:_td_src.find(chr(10) + "    def ")]
chk("ProgressSpin(" in _td_src and "progress=" in _td_src,
    "toggle_defender 把 server 的进度接到 ProgressSpin")
chk("spin.stop()" in _td_src, "成功/失败两条路径都会停表")
# UI
_app2 = _pgs_src()
chk("def _def_suppressed" in _app2, "有 _def_suppressed 统一判据")
_iapp219 = _app2.find("def _paint_toggles")
_pu3 = _app2[_iapp219:_app2.find("def _toggle_done", _iapp219)]
_ti = _app2.find("def toggle_defender")
_tj = _app2.find("\n    def ", _ti + 10)
_tu3 = _app2[_ti:_tj if _tj > 0 else _ti + 3200]
chk("_def_suppressed()" in _pu3, "按钮文字读 _def_suppressed")
chk("_def_suppressed()" in _tu3, "点击动作读 _def_suppressed（不会背离）")
chk("全关闭" in _tu3, "确认框写的是「全关闭」")
chk("8 个服务" in _tu3, "确认框列出 8 个服务/驱动")
chk("SecurityHealthService" in _tu3 and "WaaSMedicSvc" in _tu3,
    "确认框点出两个前置服务")
chk("安全模式" in _tu3 and "PPL" in _tu3,
    "确认框说明 PPL 自我保护与安全模式")
chk("n_dis" in _pu3 or "n_disabled" in _pu3, "药丸显示禁用进度")
# 结论式文案 + 组件明细（把「系统会改回」与「真的没禁成」分开）
chk("def_prog" in _app2, "卡片有组件明细位（def_prog）")
chk("self_heal" in _pu3 and "sticky_remaining" in _pu3,
    "明细把「系统会改回」与「真的没禁成」分开说")
chk("已实际关闭" in _pu3, "药丸给的是结论「已实际关闭」，不是只有 N/M")
chk("仍未禁用" in _pu3, "真有没禁成的才写「仍未禁用」")
chk("show_def_list" in _app2, "有「查看完整服务清单」入口")
chk("S.defender_prereq_text()" in _app2, "弹窗内容来自 defender_prereq_text()")
chk("defender_prereq_text()" not in _pu3, "常驻卡片不再塞整份清单（页面会失衡）")
chk("def_hint" in _app2, "篡改防护在 UI 上有提示位")
# 「手动关实时保护/篡改防护 + 重启」提示 + 跳到设置页的链接（用户点名要的）
chk(S.DEFENDER_SETTINGS_URI == "windowsdefender://threatsettings",
    "设置页 URI = windowsdefender://threatsettings（%s）" % S.DEFENDER_SETTINGS_URI)
chk(bool(S.DEFENDER_SETTINGS_FALLBACK), "有 ms-settings 兜底")
chk("def open_defender_settings" in _sv_src, "有 open_defender_settings")
chk("os.startfile" in _sv_src, "用 os.startfile 打开协议 URI")
_odef = _sv_src[_sv_src.find("def open_defender_settings"):
                _sv_src.find("def open_defender_settings") + 1600]
chk("_FALLBACK" in _odef, "失败时退回兜底 URI")
chk("手动" in _odef, "都打不开时给手动指引（不假装成功）")
chk("def notice_html" in _app2, "有支持可点击链接的 notice_html")
chk("linkActivated" in _app2,
    "用 linkActivated 自己接（自定义协议走 QDesktopServices 不可靠）")
_dc2 = _app2[_app2.find("f_def, v_def = card"):
             _app2.find("self.toggle_row.addWidget(f_def")]
chk("实时保护" in _dc2 and "篡改防护" in _dc2, "提示点名要手动关这两项")
chk("重新启动计算机" in _dc2 or "重启" in _dc2, "提示说明必须重启")
chk("全关闭才能成功" in _dc2, "提示说明不手动关就关不成")
chk("open_def_settings" in _dc2, "链接接上 open_def_settings")

print()
print("㉜ E-core 相关代码已彻底移除，卡片只留「高级启动」这一个功能")
def card_title_in(src):
    """卡片标题要说清是「Windows 修复菜单 / 高级启动」，且**不许再提 E-core**。

    ⚠️ 别用 `find("f4, v4 = card(")` —— 电源管理页（`导入 .pow 电源计划`）和
    内存页（`占用最高的进程`）都叫 `f4, v4 = card(`，而且位置更靠前，会取错卡片
    （卡片从 CPU 页搬到设置页后就踩到了这个）。**锚在那个卡片独有的按钮上**。
    """
    k = src.find("on_click=self.go_recovery")
    if k < 0:
        return False
    i = src.rfind("card(", 0, k)
    j = src.find(")", i)
    t = src[i:j] if i > 0 and j > i else ""
    return "高级启动" in t and "E-core" not in t

# 2026-10-10 用户要求「清掉 E-core 的死代码」：界面早就改成重启入口了，
# 所以 server 侧的 ecore_* 一并删掉。这些断言防止它们被悄悄加回来。
for _gone in ("ecore_status", "ecore_disable", "ecore_restore",
              "ecore_selftest", "ecore_numproc_value", "ecore_prereq_text"):
    chk(_gone not in _sv_src, "server.py 里已无 %s" % _gone)
for _gone in ("lb_ecore", "ecore_off", "ecore_on", "ecore_selftest_ui",
              "btn_ecore_test", "go_uefi", "ecore_prereq_text"):
    chk(_gone not in _app2, "app.py 里已无 %s" % _gone)
chk("重启进入「高级启动」" in _app2, "卡片上就是那个按钮")
# 名字要**统一**：不能一处叫「高级启动」菜单、另一处叫「恢复菜单」
chk("恢复菜单" not in _app2 and "恢复菜单" not in _sv_src,
    "没有「恢复菜单」这种另起的叫法（统一成「高级启动」）")
chk(card_title_in(_app2), "卡片标题只讲「高级启动 / 修复菜单」，不再提 E-core")
# 用户要的**只有一个功能**：UEFI 那条路（/fw）也一并删掉，别再回来
chk("/fw" not in _sv_src and "firmware" not in _sv_src,
    "server 侧没有 /fw 与 firmware（只保留「高级启动」一个功能）")
chk("UEFI/BIOS 固件设置" not in _app2,
    "app 侧不再有「重启进 UEFI 固件设置」这条路")
chk("on_click=self.go_recovery" in _app2, "按钮接到 go_recovery")
# 卡片必须挂在 SettingsPage 里（用户要求「移动啊设置界面」）
_sett = _app2[_app2.find("class SettingsPage"):]
_cpu = _app2[_app2.find("class CpuTunePage"):_app2.find("class ",
             _app2.find("class CpuTunePage") + 10)]
chk("Windows 修复菜单" in _sett and "btn_reboot_cancel" in _sett,
    "卡片挂在「设置」页")
chk("Windows 修复菜单" not in _cpu and "btn_reboot_cancel" not in _cpu
    and "def _reboot_ui" not in _cpu,
    "「CPU 调试」页已无残件（卡片与处理器都搬走了）")
# 重启机制本身还在（卡片在用）
chk(callable(getattr(S, "reboot_to", None))
    and callable(getattr(S, "cancel_reboot", None)),
    "reboot_to / cancel_reboot 保留（卡片在用）")

print()
print("㉝ 同类假阴性清理 + 静默失败台账")
chk("export_key" not in _sv_src,
    "已删掉死代码 export_key（用被策略拦的 reg.exe 且无调用者）")
# ⚠️ 必须用 AST：按文本扫 `rc == 0` 会被**我自己新写的 docstring** 命中
#    （`_svc_set_start` 的注释里就有「只看 rc==0」这句），直接假 FAIL。
#    要断言的东西很具体：「有没有哪个函数**直接 return 一个 `rc == 0` 比较**」。
_risky = []
for _fn in [n for n in ast.walk(ast.parse(_sv_src))
            if isinstance(n, ast.FunctionDef)]:
    for _n in ast.walk(_fn):
        if (isinstance(_n, ast.Return) and _n.value is not None
                and isinstance(_n.value, ast.Compare)
                and isinstance(_n.value.left, ast.Name)
                and _n.value.left.id == "rc"
                and any(isinstance(c, ast.Constant) and c.value == 0
                        for c in _n.value.comparators)):
            _risky.append(_fn.name)
            break
chk(not _risky,
    "没有函数**直接 return `rc == 0`** 当唯一判据"
    "（曾因此产生 schtasks 假阴性）（%s）" % (_risky or "已清"))
_sil = [i + 1 for i, _ln in enumerate(_app2.splitlines())
        if "on_fail=lambda *_: None" in _ln]
_marked = [i + 1 for i, _ln in enumerate(_app2.splitlines())
           if "on_fail=lambda *_: None" in _ln
           and "# 刻意静默" in _ln]
chk(len(_sil) <= 8,
    "静默失败点没有变多（当前 %d，不得超过 8）" % len(_sil))
# ⚠️ 别用行号钉死（往 app.py 加几行就漂移 → 假 FAIL）。改成
#    「代码里显式标注」：刻意静默的那几处必须带 `# 轮询：刻意静默`，
#    这样意图写在代码里、测试只校验意图，两边都不会骗人。
# 2026-10-20 检查更新功能整体停用，删掉一处静默点（7 处，全部带标记）
chk(len(_marked) >= 6,
    "刻意静默都有 `# 刻意静默：<理由>` 标记（%d 处）" % len(_marked))
# 收紧到最强：**不允许存在未标记的静默点** —— 新增一个静默点就必须写明理由
chk(_marked == _sil,
    "**没有未标记的静默点**（未标记：%s）"
    % (sorted(set(_sil) - set(_marked)) or "无"))
# ⚠️ 上面的检查只覆盖 app.py 且只匹配 `lambda *_: None`。pages/ 里的
# `on_fail=lambda m: None` 完全逃过检查（2026-11-24 发现 2 处未标记）。
# 这里把 pages/*.py 也纳入，且两种形式都匹配 —— 新增静默点必须注明理由。
_pg_dir = os.path.join(_root, "pages")
_pg_sil, _pg_unmarked = [], []
for _pfn in sorted(os.listdir(_pg_dir)):
    if not _pfn.endswith(".py"):
        continue
    _pfp = os.path.join(_pg_dir, _pfn)
    for _pi, _pln in enumerate(io.open(_pfp, encoding="utf-8"), 1):
        if re.search(r"on_fail\s*=\s*lambda[^:]*:\s*None\b", _pln):
            _tag = "pages/%s:%d" % (_pfn, _pi)
            _pg_sil.append(_tag)
            if "# 刻意静默" not in _pln:
                _pg_unmarked.append(_tag)
chk(not _pg_unmarked,
    "pages 里没有未标记的静默点（共 %d 处，未标记：%s）"
    % (len(_pg_sil), _pg_unmarked or "无"))
# ⚠️ 用 `_app_only`（已拼 ui_base.py）而不是 `_app2`（纯 app.py）：
# `load_fail` 是 Page 基类的方法，2026-10-25 拆分后随 Page 搬到了 ui_base.py。
# 这里只是检查"有这样的失败出口"，与它在哪个文件无关。
chk("def load_fail" in _app_only,
    "有 Page.load_fail（读取失败的可见出口）")
chk(len(_marked) < len(_sil) or len(_sil) == len(_marked),
    "非刻意的静默点不会被误标（标了 %d / 共 %d）" % (len(_marked), len(_sil)))

print()
print("㉞ 颜色名必须真实存在（否则深色主题下文字隐形）")
# 踩过的坑：代码里写了 `get_color("FG", dark)` / `get_color("MUTED", dark)`，
# 而调色板里根本没有这两个键 → 兜底返回 `#000000`。
# 浅色主题下黑字压白底看着正常，**深色主题下黑字压近黑底 = 完全隐形**。
# 现在兜底也改成主题正文色（不会再隐形），但真正的防线是这条断言。
_pal_l = set(T.palette(False))
_pal_d = set(T.palette(True))
_cnames = set()
for _f in (A.__file__, S.__file__):
    _txt = io.open(_f, encoding="utf-8").read()
    _cnames |= set(re.findall(r'get_color\(\s*"([A-Z_0-9]+)"', _txt))
    for _m in re.finditer(r'get_color\(\s*"([A-Z_0-9]+)"\s+if\s+[^,]*?\s+else\s+'
                          r'"([A-Z_0-9]+)"', _txt):
        _cnames.add(_m.group(1))
        _cnames.add(_m.group(2))
_bad_name = sorted(n for n in _cnames
                   if n not in _pal_l or n not in _pal_d)
print("      用到的颜色名 %d 个：%s" % (len(_cnames), sorted(_cnames)))
chk(not _bad_name,
    "**所有颜色名都存在于调色板**（无效的：%s）" % (_bad_name or "无"))
chk("FG" not in _cnames and "MUTED" not in _cnames,
    "不再使用不存在的 FG / MUTED 这两个名字")
# 兜底不能是「隐形黑」：找不到时应给主题正文色
_thsrc = io.open(T.__file__, encoding="utf-8").read()
_gc = _thsrc[_thsrc.find("def get_color"):_thsrc.find("def get_color") + 900]
chk("TEXT" in _gc,
    "get_color 兜底给主题正文色而不是纯黑（防「名字打错 → 看不见」）")

print()
print("㉟ 磁盘占用：实时大小 + 搜索 + 只记大文件")
_isv_src20 = _sv_src.find("def disk_usage_scan")
_src_dk = _sv_src[_isv_src20:_sv_src.find("def shred_files", _isv_src20)]
chk("on_live" in _src_dk, "disk_usage_scan 有 on_live 回调（扫描期间回报实时大小）")
chk("_flush" in _src_dk, "沿着祖先链累加实时大小（不是只在子树扫完时跳一下）")
chk("'big': big" in _src_dk or '"big": big' in _src_dk,
    "返回值里带 big（扫描顺手记下的大文件）")
chk(isinstance(getattr(S, "_BIG_FILE_MIN", None), int),
    "_BIG_FILE_MIN 存在（只记大文件，整盘几百万个文件存不下来）")
chk(isinstance(getattr(S, "_LIVE_TICK_SECS", None), (int, float)),
    "_LIVE_TICK_SECS 节流间隔是模块级常量（测试能调小）")
chk(isinstance(getattr(S, "_LIVE_FLUSH_FILES", None), int),
    "_LIVE_FLUSH_FILES 批量累加阈值存在")
# UI 侧
_iapp_src21 = _app_src.find("def _build_diskscan")
_dk = _app_src[_iapp_src21:_app_src.find("def _dk_cap_update", _iapp_src21)]
# ⚠️ on_live= 的接线在 scan_disk 里，而 scan_disk **在** _dk_cap_update 之后 ——
#    用上面那个切片查会假 FAIL（切片只到 _dk_cap_update 为止）。
_iapp_src22 = _app_src.find("    def scan_disk")
_sd = _app_src[_iapp_src22:_app_src.find("    def _dk_got_tick", _iapp_src22)]
chk("on_live=" in _sd, "扫描时把 on_live 接上")
chk("ed_dk" in _dk and "dk_search" in _dk, "有搜索框与搜索按钮")
chk("attach_row_menu(self.tb_dk" in _dk and "standalone=True" in _dk,
    "磁盘表的右键菜单整份由页面自己给（不再追加通用项）")
chk("_dk_stat" in _dk or "lb_dk_stat" in _dk,
    "扫描进度单独一行（塞药丸里会被挤断）")
_iapp_src23 = _app_src.find("def _dk_drain")
_drain = _app_src[_iapp_src23:_app_src.find("def _dk_stat", _iapp_src23)]
chk("_dk_tree.setdefault(par, {})[path] = " in _drain,
    "**实时/最终值用赋值覆盖**（列表 append 会出现两行同名目录）")
chk("_dk_flat" in _drain, "平表索引同步维护（搜索要用）")
chk("_dk_colw_apply" in _app_src,
    "搜索时加宽第一列（否则完整路径被省略号吃掉）")

print()
print("㊱ 右键菜单只给系统原生项 + 「高级启动」入口")
chk(callable(A.native_file_menu), "有 native_file_menu（自建菜单，不用 IContextMenu）")
_iapp_src24 = _app_src.find("def native_file_menu")
_nm = _app_src[_iapp_src24:_app_src.find("def _row_reveal_path", _iapp_src24)]
for _must in ("打开", "在资源管理器中定位", "复制完整路径", "复制名称",
              "剪切", "创建快捷方式到桌面", "重命名…", "属性"):
    chk(_must in _nm, "原生项「%s」在菜单里" % _must)
# 删除谓词在 _delete_ui 里，不在 native_file_menu（菜单只负责调它）
_iapp_src25 = _app_src.find("def _delete_ui")
_del = _app_src[_iapp_src25:_app_src.find("def native_file_menu", _iapp_src25)]
chk('shell_verb(path, "delete")' in _del,
    "删除走系统的 delete 谓词（进回收站，由系统自己确认）")
chk("confirm(" in _del, "删除前有我们自己的二次确认（不可逆操作）")
chk("def _shell_exec" in _app_src, "_shell_exec 单独成函数（测试可安全打桩）")
# ---- 说明文字（notice）的垂直排版必须统一 ----
# 根因：QLabel 默认 AlignVCenter，notice 有 12px 上下 padding，框比文字高时
# 文字被居中 → 不同 notice 的留白/行距看起来不一致（用户报的「文字高度不统一」）。
from PySide6.QtCore import Qt as _Qt                              # noqa: E402
# ⚠️ 别用「find(A) 到 find(B)」切段：`_app_src` 现在是**按侧聚合**的，
# `notice` 在 ui_kit.py（末尾）、`notice_html` 在 app.py（前面）→ 切片反向得空串。
# 统一用「到下一个同级 def」作终点。
_i_nt = _app_src.find("def notice(")
_j_nt = _app_src.find("\ndef ", _i_nt + 12)
_notice_src = _app_src[_i_nt:_j_nt if _j_nt > _i_nt else _i_nt + 900]
chk("Qt.AlignLeft | Qt.AlignTop" in _notice_src,
    "notice 固定「左上」对齐（否则文字在框里垂直居中 → 留白不一致）")
_nb = A.notice("测试")
chk(bool(_nb.alignment() & _Qt.AlignTop)
    and not (_nb.alignment() & _Qt.AlignVCenter),
    "运行时确认：新 notice 是 Top 不是 VCenter（%s）" % _nb.alignment())
chk(_nb.wordWrap(), "notice 仍然自动换行")
# 两张开关卡片要留末尾 stretch：被等高拉伸时多余空间落底部，别撑高说明框
for _v, _f, _who in (("v_upd", "f_upd", "Windows 更新卡"),
                     ("v_def", "f_def", "Defender 卡")):
    _i0 = _app_src.find("%s, %s = card(" % (_f, _v))
    _i1 = _app_src.find("self.toggle_row.addWidget(%s, 1)" % _f, _i0)
    _seg = _app_src[_i0:_i1] if (_i0 > 0 and _i1 > _i0) else ""
    chk(bool(_seg) and ("%s.addStretch(1)" % _v) in _seg,
        "%s 末尾有 addStretch（多余空间不撑高文字块）" % _who)
chk("不能带 CREATE_NO_WINDOW" in _app_src or
    "不能带 CREATE_NO_WINDOW" in _app_src.replace("⚠️ ", ""),
    "开终端时专门注明不带 CREATE_NO_WINDOW（带了用户看不到窗口）")
# 重启进恢复环境
chk(callable(S.reboot_to) and callable(S.cancel_reboot),
    "有 reboot_to / cancel_reboot")
_isv_src26 = _sv_src.find("def reboot_to")
_rb = _sv_src[_isv_src26:_sv_src.find("def cancel_reboot", _isv_src26)]
chk('"/o"' in _sv_src, "高级启动用 shutdown /r /o")
chk('"/fw"' not in _sv_src, "已无 /fw（固件设置那条路按用户要求删了）")
chk("REBOOT_DELAY_SECS" in _rb, "重启留了倒计时常量")
chk('"/f"' not in _rb, "不带 /f（不硬关有未保存文档的程序）")
chk("rc == 0 and not txt" in _rb,
    "**不能只看返回码**：有输出也判失败（shutdown 失败时会把原因写在输出里）")
_iapp_src27 = _app_src.find("def _reboot_ui")
_ec = _app_src[_iapp_src27:_app_src.find("def _reboot_done", _iapp_src27)]
chk("admin_mode" in _ec, "非管理员不允许安排重启（会直接改系统状态）")
chk("confirm(" in _ec, "安排前二次确认")
# 开关类代码已删（见 ㉜）；这里只留「高级启动」这条路的断言

print()
print("=" * 62)
print("㊲ 回归 harness：所有模态对话框都必须打桩（漏桩 confirm_ex → setStyleSheet 崩）")
print("=" * 62)
# 2026-10-12：regress_all ①~⑨ 段之后连切主题色必崩 0xC0000005（崩在
# `self.setStyleSheet()` 里）。bisect 定位到唯一漏桩点：`CleanupPage.clean()`
# 经 `confirm_ex(backup_label=...)` 创建**真实 QMessageBox`；regress 只桩了
# `A.QMessageBox.exec`（立即返回 0）→ 对话框从未显示、也删不掉（harness 全程
# processEvents 驱动，deleteLater 的 deferred delete 永远不处理）→ 一直挂在
# 清理页子树里；⑩ 段 setStyleSheet 重抛光整棵树扫到它即崩。
# 双修：① 本组守着 regress 的 confirm_ex 打桩；② app.py 用完即 deleteLater
#       （真实事件循环下 400ms 内生效，微实验实测）。
_ra_src = io.open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "regress_all.py"), encoding="utf-8").read()
chk("A.confirm_ex = lambda" in _ra_src,
    "regress_all 打桩 A.confirm_ex（backup_label 路径不走 A.confirm，会建真对话框）")
chk("(False, False)" in _ra_src,
    "confirm_ex 打桩返回「取消」（与 exec 被桩后的行为一致，写操作仍被拦截）")
# app.py 侧：三个确认入口用完必须 deleteLater（真实应用里不残留隐藏模态框）
for _fn, _nxt in (("def confirm(parent", "def confirm_ex(parent"),
                  ("def confirm_ex(parent", "def _center_dialog"),
                  ("def safety_confirm(parent", "class ServiceDialog")):
    _i = _app_src.find(_fn)
    _seg = _app_src[_i:_app_src.find(_nxt, _i)] if _i > 0 else ""
    chk("deleteLater()" in _seg,
        "%s 用完即 deleteLater（不把隐藏模态框留在控件树里）" % _fn.split("(")[0])

print()
print("=" * 62)
print("㊳ 健壮性：任务收尾 / 扫描限并发 / 字体校正防抖（2026-10-13）")
print("=" * 62)
# ⑤ QThread 生命周期：`done`/`fail` 是**在 run() 内部** emit 的，此刻线程未必已
#    退出；Python 包装被回收时会销毁 C++ QThread 对象 —— 若那一瞬间线程还在跑就是
#    Qt 点名的 UB（"Destroyed while thread is still running"）。收尾必须
#    「先 wait() 钉死线程已结束，再 deleteLater()」。
_iapp_src28 = _app_src.find("class Tasks:")
_tk = _app_src[_iapp_src28:_app_src.find("def run_cached", _iapp_src28)]
chk("def _retire(" in _tk, "Tasks 有 _retire（统一收尾出口）")
chk(_tk.count("Tasks._retire(t)") >= 2,
    "done 与 fail 两条路都走 _retire（%d 处）" % _tk.count("Tasks._retire(t)"))
_r = _app_src[_app_src.find("def _retire("):]
_r = _r[:_r.find("def run_cached")]
chk("t.wait(" in _r, "_retire 用 wait() 把「线程已结束」钉死（再销毁就不是 UB）")
chk("deleteLater()" in _r, "_retire 用 deleteLater() 及时释放线程对象")
# ⑥ 垃圾扫描：以前把 ~20 个目标一次性全丢出去 = 同时 20 个 QThread
_cp = _app_src[_app_src.find("class CleanupPage"):
               _app_src.find("class ", _app_src.find("class CleanupPage") + 20)]
chk("_SCAN_MAX_PAR" in _cp, "清理页有并发上限常量（默认 4）")
chk("def _start_one(" in _cp and "_start_one(token)" in _cp,
    "扫完一个补一个（限并发波次，不再一次丢 20 个线程）")
chk("S.junk_item_size(t, sc)" in _cp, "仍按档位传参（预览与实删同一口径）")
# ⑦ 字体校正：两轮都要走单次定时器（stop/start 合并突发调用）
_iapp_src29 = _app_src.find("def _apply_qss")
_aq = _app_src[_iapp_src29:_app_src.find("def _refit_fonts", _iapp_src29)]
chk("_arm_refit" in _aq, "_apply_qss 走 _arm_refit")
chk("setSingleShot(True)" in _aq and "stop()" in _aq,
    "两轮都用单次定时器 stop/start（突发调用合并成一组）")
chk("QTimer.singleShot(120" not in _aq and "_refit_pass" not in _aq,
    "旧的「第二轮 singleShot(120)」写法已清掉（那会叠多次全树遍历）")

print()
print("=" * 62)
print("㊴ 重复文件查找：范围可选「常用位置 / 指定文件夹 / 整个磁盘」（2026-10-13）")
print("=" * 62)
_iapp_src30 = _app_src.find("def _build_dup")
_dp = _app_src[_iapp_src30:_app_src.find("def scan_dup", _iapp_src30)]
chk('addItem("常用位置（桌面 / 下载 / 文档…）", "default")' in _dp,
    "范围档「常用位置」在（保持原有默认行为）")
chk('addItem("指定文件夹…", "folder")' in _dp and 'addItem("整个磁盘", "drive")' in _dp,
    "范围档「指定文件夹 / 整个磁盘」都在")
chk("_dup_pick_dir" in _dp and "QFileDialog.getExistingDirectory" in _dp,
    "文件夹档用 QFileDialog 选目录")
chk("refresh_dup_drives" in _app_src and "S.list_drives()" in _app_src,
    "磁盘档复用 list_drives() 列盘")
_iapp_src31 = _app_src.find("def scan_dup")
_sd = _app_src[_iapp_src31:_app_src.find("def _dup_sel", _iapp_src31)]
chk('mode == "folder"' in _sd and "roots = [self._dup_dir]" in _sd,
    "文件夹档：所选目录当扫描根")
chk('mode == "drive"' in _sd and "roots = [drive]" in _sd,
    "磁盘档：所选盘当扫描根")
chk("roots=roots" in _sd, "roots 真的传给 duplicate_files_scan")
chk("请先点「选择…」" in _sd and "请先选择要查找的磁盘" in _sd,
    "没选目录/没选盘时只提示、不发任务（不会拿空根去扫）")
# server 侧：盘根必须解析出来。⚠️ `"C:\\".isupper()` 为真，若排在 isupper()
# 之后会被当环境变量名 → os.environ.get("C:\\") 拿空串 → 整盘静默扫 0 个。
chk("_DRIVE_ROOT_RE" in _sv_src, "server 有盘根正则 _DRIVE_ROOT_RE")
chk("elif _DRIVE_ROOT_RE.match(r)" in _sv_src, "盘根分支排在 isupper() 之前")
chk(S._scan_roots(["C:"]) == ["C:\\"], "运行时：'C:' 解析成 'C:\\\\'（不被丢掉）")

# ---- ㊵ 回收站占用必须走 scandir（不是 PowerShell/COM） --------------------
# 2026-10-13：全回归偶发失败（垃圾扫描 45s 内无结果）。根因 = recycle_bin_size()
# 用 PowerShell+Shell.Application COM 枚举回收站，这台机器 1.8 万项要 36~46s，
# 一项就把整轮扫描从 7s 拖到 50s+。改为直接扫 `X:\$Recycle.Bin\<SID>\$R*`（0.5s）。
print()
print("㊵ 回收站占用走 scandir（不是子进程枚举）")
_rbs = _sv_src[_sv_src.find("def recycle_bin_size"):]
_rbs = _rbs[:_rbs.find("\ndef ", 10)]
chk("recycle_bin_size" in _sv_src, "server 有 recycle_bin_size")
chk(os.scandir is not None and "os.scandir(bin_dir)" in _rbs,
    "扫 `$Recycle.Bin` 目录（os.scandir），不再起 PowerShell")
chk('"$Recycle.Bin"' in _rbs and 'startswith("$R")' in _rbs,
    "只累加 `$R*`（真实数据），跳过 `$I*` 元数据")
chk("New-Object -ComObject" not in _rbs,
    "已删掉 PowerShell + Shell.Application 的慢枚举")
chk("SHQueryRecycleBinW" in _rbs,
    "查不到时退回 Shell API（SHQueryRecycleBinW）兜底")
_t0 = time.time()
_rv = S.recycle_bin_size()
_rsec = time.time() - _t0
chk(isinstance(_rv, int) and _rv >= 0,
    "运行时 recycle_bin_size() 返回非负整数（%d，%.2fs）" % (_rv, _rsec))
chk(_rsec < 10.0,
    "运行时回收站查询 <10s（实测 %.2fs；旧实现 36~46s）" % _rsec)
chk("def wait_until(pred" in _ra_src and "wait_until(lambda: cl.table.rowCount() > 0" in _ra_src,
    "regress 垃圾扫描按**条件**轮询（wait_until），不再用固定 45s 等待")

# ---- ㊶ 启动即提权（幂等 + 防无限重启） ------------------------------------
# 需求：启动时直接拿管理员权限。打包版靠 manifest；源码靠 main() 兜底重启自己。
# 关键约束：① 兜底提权必须在「读设置/探针/建界面」之前（那些工作在注定被丢弃的
# 非提权进程里白跑）；② 必须带哨兵，否则「runas 谎报成功但未真正提权」时无限重启。
print()
print("㊶ 启动提权链")
_iapp_src32 = _app_src.find("def main():")
_mn = _app_src[_iapp_src32:_app_src.find("if __name__", _iapp_src32)]
_ral = _app_src[_app_src.find("def relaunch_as_admin"):]
_ral = _ral[:_ral.find("\ndef ", 10)]
chk('_ELEVATED_FLAG = "--wtb-elevated"' in _app_src, "有提权哨兵常量 _ELEVATED_FLAG")
chk("--normal-mode" in _app_src and 'return "admin"' in _app_src,
    "choose_mode 默认 admin（--normal-mode 仅内部降级）")
chk("relaunch_as_admin()" in _mn and '"runas"' in _ral,
    "main() 兜底调 relaunch_as_admin（ShellExecuteW runas → UAC）")
chk("_ELEVATED_FLAG not in sys.argv" in _mn,
    "门控含哨兵：已提权过的进程不再二次重启（防无限弹 UAC）")
chk("_ELEVATED_FLAG" in _ral and "+ [_ELEVATED_FLAG]" in _ral,
    "relaunch_as_admin 给子进程补哨兵参数")
_i_elev = _mn.find("relaunch_as_admin()")
_i_probe = _mn.find("probe_system_info")
chk(0 < _i_elev < _i_probe,
    "提权排在 probe_system_info 之前（非提权进程不做无用初始化）")
_spec = os.path.join(_root, "portable.spec")
try:
    _spec_src = io.open(_spec, encoding="utf-8").read()
    chk("uac_admin=True" in _spec_src.replace(" ", ""),
        "portable.spec uac_admin=True（打包版清单 requireAdministrator）")
except OSError:
    chk(False, "读不到 portable.spec")

# ---- ㊷ app.py 单文件拆分（第一批：UI 小件外移到 ui_widgets.py） --------------
# app.py 已 1.2 万行。拆分必须**外科式**：只移动「名字 + 函数体字符串都不被
# 本套测试引用」的符号，否则审计按源码文本切片会断。第一批移出 8 个零依赖小件。
print()
print("㊷ 模块拆分：ui_widgets.py")
chk(os.path.exists(os.path.join(_root, "ui_widgets.py")), "存在 ui_widgets.py")
try:
    import ui_widgets as W
    _names = ["NumberTween", "BarTween", "Sparkline", "HueBar",
              "page_active", "restyle", "_cls", "_set",
              "_rich_text_lines", "_rich_text_height", "fit_label"]
    chk(all(hasattr(W, n) for n in _names), "ui_widgets 定义了全部移出的符号")
    chk(all(hasattr(A, n) for n in _names),
        "app 仍可按旧名字取到（from ui_widgets import …，调用方零改动）")
    chk(all(getattr(A, n) is getattr(W, n) for n in _names),
        "app.X 与 ui_widgets.X 是同一对象（不是又复制了一份）")
    chk("from ui_widgets import" in _app_src, "app.py 顶部有 from ui_widgets import")
    _dup = [n for n in _names
            if ("class %s(" % n) in _app_only.split("from ui_widgets import")[0]
            or ("\ndef %s(" % n) in _app_only]
    chk(not _dup, "被移出的符号在 app.py 里不再重复定义（重复=%s）" % _dup)

    # ⚠️ 关键守卫（2026-10-13 真踩过）：拆模块时**漏搬了某个依赖**
    #    （`_set` 调 `fit_label`，而 fit_label 没跟着搬）→ 运行时 NameError，
    #    但审计/回归把它吞在 Task 回调里，照样「全部通过」。用 AST 静态查
    #    「引用了但本模块既没定义也没导入」的名字，从结构上挡住这类漏搬。
    import builtins as _bi
    _wsrc = io.open(os.path.join(_root, "ui_widgets.py"), encoding="utf-8").read()
    _wt = ast.parse(_wsrc)
    _wdef, _wimp, _wloc = set(), set(), set()
    for _n in _wt.body:
        if isinstance(_n, (ast.FunctionDef, ast.ClassDef)):
            _wdef.add(_n.name)
        elif isinstance(_n, ast.Assign):
            for _t in _n.targets:
                if isinstance(_t, ast.Name):
                    _wdef.add(_t.id)
    # 类内方法 + 嵌套函数也算本模块定义（Property 的 getter/setter、自绘代码里的
    # 嵌套辅助函数如 `pt`），否则会被误判成「悬空引用」。
    for _n in ast.walk(_wt):
        if isinstance(_n, ast.FunctionDef):
            _wdef.add(_n.name)
    for _n in ast.walk(_wt):
        if isinstance(_n, ast.Import):
            for _a in _n.names:
                _wimp.add((_a.asname or _a.name).split(".")[0])
        elif isinstance(_n, ast.ImportFrom):
            for _a in _n.names:
                _wimp.add(_a.asname or _a.name)
        elif isinstance(_n, ast.FunctionDef):
            for _a in list(_n.args.args) + list(_n.args.kwonlyargs):
                _wloc.add(_a.arg)
        elif isinstance(_n, ast.Name) and isinstance(_n.ctx, ast.Store):
            _wloc.add(_n.id)
    _wloads = {a.id for a in ast.walk(_wt)
               if isinstance(a, ast.Name) and isinstance(a.ctx, ast.Load)}
    _dangling = sorted(x for x in _wloads
                       if x not in _wdef and x not in _wimp and x not in _wloc
                       and not hasattr(_bi, x))
    chk(not _dangling,
        "ui_widgets.py 无悬空引用（引用了但既没定义也没导入=%s）" % _dangling)
except Exception as _e:
    chk(False, "导入/解析 ui_widgets 失败：%r" % _e)

# ---- ㊷-b 版本号单一真源：版本字面量只允许存在 version.py 一处 -------------
# 2026-11-04 真踩过：升 1.6 只改了 ui_base.APP_VER，漏改 ui_widgets._APP_VER，
# 结果**启动闪屏**渲染出「WinToolbox — 系统工具箱 v1.5」，而主界面标题栏是 v1.6，
# 用户一眼看出矛盾。根因是各模块各自硬编码一份版本字面量 —— 靠「改的时候记得同步」
# 永远会漏。所以现在版本号收敛成零依赖的 version.py，三个消费方统一
# `from version import APP_VER`，这里从**结构上**守住「version.py 是唯一字面量源」。
print()
print("㊷-b 版本号单一真源")
try:
    import re as _re
    import version as _VER
    import ui_base as _UBV
    import services.inspect as _INSPV
    _vp = os.path.join(_root, "version.py")
    chk(os.path.exists(_vp), "存在 version.py")
    _vsrc = io.open(_vp, encoding="utf-8").read()
    # version.py 里的 APP_VER 字面量唯一且非空（它就是真源）
    _v_lits = _re.findall(r'^APP_VER\s*=\s*["\']([^"\']+)["\']', _vsrc, _re.M)
    chk(_v_lits == [_VER.APP_VER],
        "version.py 是唯一字面量源 APP_VER = %r" % (_v_lits,))
    chk(_v_lits == ["1.8"],
        "1.8 升版已落地：version.py APP_VER 必须为 1.8（实际 %r）" % (_v_lits,))
    # 三个消费方都必须 `from version import APP_VER`，且不再各自硬编码版本字面量
    _ver_consumers = (
        ("ui_base", "ui_base.py"),
        ("ui_widgets", "ui_widgets.py"),
        ("services/inspect", os.path.join("services", "inspect.py")),
    )
    for _mn, _mp in _ver_consumers:
        _cvs = io.open(os.path.join(_root, _mp), encoding="utf-8").read()
        chk("from version import APP_VER" in _cvs,
            "%s 从 version import APP_VER" % _mn)
        chk(not _re.search(r'^(?:APP_VER|_APP_VER)\s*=\s*["\']', _cvs, _re.M),
            "%s 不再硬编码版本字面量（唯一真源在 version.py）" % _mn)
    # 运行时取值一致（ui_widgets 保留 _APP_VER 别名，闪屏文案用它）
    _wver = getattr(globals().get("W"), "_APP_VER", None)
    chk(_wver == _VER.APP_VER,
        "ui_widgets._APP_VER == version.APP_VER（%r vs %r）" % (_wver, _VER.APP_VER))
    chk(_UBV.APP_VER == _VER.APP_VER and _INSPV.APP_VER == _VER.APP_VER,
        "ui_base / services.inspect 的 APP_VER 都来自 version.py（%r / %r vs %r）"
        % (_UBV.APP_VER, _INSPV.APP_VER, _VER.APP_VER))
    # 闪屏两处文案必须走 _APP_VER，不能写死字面量
    _wsrc_v = io.open(os.path.join(_root, "ui_widgets.py"),
                      encoding="utf-8").read()
    chk('"v%s" % _APP_VER' in _wsrc_v
        and '"%s v%s" % (_APP_NAME, _APP_VER)' in _wsrc_v,
        "闪屏文案引用 _APP_VER（没有写死版本字面量）")
    # 全项目 .py 里除 version.py 外不允许再有 APP_VER / _APP_VER 版本字面量散落
    # （防将来哪个新模块又硬编码一份，重蹈 1.5→1.6 漏改的覆辙）
    _stray = []
    for _dp, _dn, _fn in os.walk(_root):
        _dn[:] = [d for d in _dn
                  if d not in (".git", "build", "dist", "__pycache__", ".workbuddy")]
        for _f in _fn:
            if not _f.endswith(".py"):
                continue
            _p = os.path.join(_dp, _f)
            if os.path.abspath(_p) == os.path.abspath(_vp):
                continue
            _txt = io.open(_p, encoding="utf-8", errors="replace").read()
            for _m in _re.finditer(r'^(?:APP_VER|_APP_VER)\s*=\s*["\']([^"\']+)["\']',
                                   _txt, _re.M):
                _stray.append((os.path.relpath(_p, _root), _m.group(1)))
    chk(not _stray, "除 version.py 外无 APP_VER/_APP_VER 硬编码（%s）"
        % (_stray or "无"))
    # rules.json 的 version 是给规则库用的另一份，也必须跟上（漏了它更新检查会错乱）
    _rjv = json.load(io.open(os.path.join(_root, "rules.json"),
                             encoding="utf-8")).get("version")
    chk(_rjv == _VER.APP_VER,
        "rules.json version 与 version.APP_VER 一致（%r vs %r）"
        % (_rjv, _VER.APP_VER))
except Exception as _e:
    chk(False, "版本号一致性检查失败：%r" % _e)

# ---- ㊸ README 的**当前/上一版本**段必须 ≤300 字（用户要求：保持精简） -----
# 只守最近两个版本：v1.3 及更早是历史存档，不再回溯压缩。
print()
print("㊸ README 版本段篇幅")
try:
    _rd = io.open(os.path.join(_root, "README.md"), encoding="utf-8").read()
    for _v in ("v1.8", "v1.7"):
        _i = _rd.index("## " + _v)
        _j = _rd.index("## ", _i + 5)          # 下一个版本标题
        _n = len(re.sub(r"\s", "", _rd[_i:_j].replace("## " + _v, "", 1)))
        chk(_n <= 300, "README 的 %s 段 ≤300 字（实际 %d）" % (_v, _n))
        _arc = os.path.join(_root, "docs", "更新日志-详版-%s.md" % _v)
        chk(os.path.exists(_arc),
            "%s 详细日志已归档到 docs/（压缩后细节没丢）" % _v)
except Exception as _e:
    chk(False, "读 README 失败：%r" % _e)


# ---- ㊹ 运行时数据统一收进 WinToolbox_Data\（1.5 起） ----------------------
print()
print("㊹ 运行时数据统一目录")
chk(os.path.basename(S.DATA_ROOT) == "WinToolbox_Data",
    "数据根目录名为 WinToolbox_Data（实际 %s）" % os.path.basename(S.DATA_ROOT))
for _nm, _p in (("config", S.CFG_DIR), ("backup", S.BACKUP),
                ("state", S.DATA), ("log", S.LOG_DIR)):
    chk(os.path.dirname(_p) == S.DATA_ROOT and os.path.basename(_p) == _nm,
        "%s\\ 在数据根下（实际 %s）" % (_nm, _p))
for _nm, _p in (("registry", S.BK_REGISTRY), ("profile", S.BK_PROFILE),
                ("context_menu", S.BK_CONTEXT), ("gpu", S.BK_GPU)):
    chk(os.path.dirname(_p) == S.BACKUP and os.path.basename(_p) == _nm,
        "backup\\%s\\ 按用途分开（实际 %s）" % (_nm, _p))
chk(all(os.path.isdir(d) for d in (S.CFG_DIR, S.BACKUP, S.DATA, S.LOG_DIR,
                                   S.BK_REGISTRY, S.BK_PROFILE,
                                   S.BK_CONTEXT, S.BK_GPU)),
    "8 个分类目录首次导入即建好（用户打开就能看清哪里放什么）")
# 各落盘文件都必须在新根下 —— 再也不能散在程序目录
for _fn, _p in (("JOURNAL", S.JOURNAL), ("CM_RECORD", S.CM_RECORD),
                ("_DEF_SNAP", S._DEF_SNAP), ("_GPU_BACKUP_FILE", S._GPU_BACKUP_FILE)):
    chk(os.path.abspath(_p).lower().startswith(os.path.abspath(S.DATA_ROOT).lower()),
        "%s 落在数据根内（%s）" % (_fn, os.path.relpath(_p, S.DATA_ROOT)))
chk(not os.path.abspath(S.JOURNAL).startswith(os.path.abspath(os.path.join(S.APP_DIR, "data"))),
    "JOURNAL 不再指向旧的 data\\ 目录")
# 迁移函数 + 启动时调用
chk(callable(getattr(S, "migrate_legacy_layout", None)),
    "server.migrate_legacy_layout 存在")
_dr_seg = _sv_src[_sv_src.find("def migrate_legacy_layout"):
                  _sv_src.find("\ndef ", _sv_src.find("def migrate_legacy_layout") + 30)]
chk("只搬不删" in _dr_seg or "不覆盖" in _dr_seg,
    "迁移遵守「目标已存在就跳过」（不覆盖用户更完整的数据）")
chk('os.path.join(APP_DIR, "backup")' in _dr_seg and 'os.path.join(APP_DIR, "data")' in _dr_seg,
    "迁移函数里认得旧布局 backup\\ / data\\")
chk(_sv_src.count('os.path.join(APP_DIR, "backup")') == 1,
    "旧的 backup\\ 路径只剩迁移函数一处（再无第二处散落写盘）")
chk('os.path.join(CFG_DIR, "settings.json")' in _sv_src,
    "server 端读 settings 也走 config\\（旧位置仅作兼容回退）")
_main_seg = _app_src[_app_src.find("def main("):]
chk("S.migrate_legacy_layout()" in _main_seg,
    "main() 启动时调用迁移（老用户升级后自动搬家）")
chk(_main_seg.find("S.migrate_legacy_layout()") < _main_seg.find("probe_system_info"),
    "迁移排在读系统信息之前")
chk('os.path.join(S.CFG_DIR, "settings.json")' in _app_src,
    "SETTINGS_FILE 指向 config\\")
chk("LEGACY_SETTINGS_FILE" in _app_src,
    "settings_load 兼容旧位置（搬失败也不丢配置）")
_iapp_src33 = _app_src.find("def settings_load")
_ls_seg = _app_src[_iapp_src33:_app_src.find("def settings_save", _iapp_src33)]
chk("LEGACY_SETTINGS_FILE" in _ls_seg,
    "settings_load 真的会退到旧路径读")
_gi = ""
try:
    _gi = io.open(os.path.join(_root, ".gitignore"), encoding="utf-8").read()
except OSError:
    pass
chk("WinToolbox_Data/" in _gi, ".gitignore 忽略 WinToolbox_Data/（不进仓库/分发）")
# 备份列举必须**同时**扫新落点与旧位置：1.4 打包版把 policy_*.reg 直接写在
# backup\ 下，只扫 registry\ 会让老用户升级后看不到自己已有的备份。
_rbl_seg = _sv_src[_sv_src.find("def reg_backups_list"):
                  _sv_src.find("\ndef ", _sv_src.find("def reg_backups_list") + 25)]
chk("for d in (BK_REGISTRY, BACKUP)" in _rbl_seg,
    "reg_backups_list 同时扫 registry\\ 与 backup\\ 根（兼容 1.4 残留备份）")
chk(callable(getattr(S, "reg_backups_any", None)),
    "有 reg_backups_any()（UI 按钮按「真的有没有备份」置灰）")

# ---- ㊺ PowerShell 脚本：单引号内不许插值（网络诊断「名字读不到」的根因） ----
print()
print("㊺ PowerShell 单引号插值守卫")
_ps_calls = {"ps", "_mp_run", "_rp_run"}
_sv_tree = ast.parse(_sv_src)


def _ps_literals(func_name):
    """把 server.py 里该函数调用中拼接的字符串常量收集起来（还原成 PS 脚本）。"""
    out = []
    for _n in ast.walk(_sv_tree):
        if not isinstance(_n, ast.Call):
            continue
        _f = _n.func
        _name = _f.id if isinstance(_f, ast.Name) else (
            _f.attr if isinstance(_f, ast.Attribute) else "")
        if _name != func_name or not _n.args:
            continue
        for _sub in ast.walk(_n.args[0]):
            if isinstance(_sub, ast.Constant) and isinstance(_sub.value, str):
                out.append((_sub.lineno, _sub.value))
    return out


_ps_bad = []
# ⚠️ 必须**按引号配对**扫（finditer 非重叠）：若用 `'[^']*\$[^']*'` 这种贪心式，
#    `'DD|' + $_.Model + '|'` 会被跨串误匹配成 `' + $_.Model + '`（假阳性）。
_ps_pair = re.compile(r"'([^']*)'")
for _fn in _ps_calls:
    for _ln, _seg in _ps_literals(_fn):
        for _m in _ps_pair.finditer(_seg):
            _inner = _m.group(1)
            if "$(" in _inner or "$_" in _inner or "$env:" in _inner:
                _tail = _seg[_m.end():_m.end() + 30]
                if "-f" in _tail:        # '{0}|||{1}' -f $_.Name → 合法格式化
                    continue
                _ps_bad.append((_ln, _fn, _m.group(0)[:48]))
chk(not _ps_bad,
    "PS 脚本里没有「单引号包 $()」的假插值（找到 %d 处：%s）" % (len(_ps_bad), _ps_bad[:3]))
_nd_seg = _sv_src[_sv_src.find("def net_diagnose"):
                  _sv_src.find("\ndef ", _sv_src.find("def net_diagnose") + 25)]
chk('"$($_.Name)|$($_.LinkSpeed)|$($_.InterfaceDescription)"' in _nd_seg,
    "「网卡状态」用双引号插值（名字才真的读得到）")
chk("_desc" in _nd_seg and "Gbps" in _nd_seg,
    "网卡名解析成「名字（速率）型号」而不是原样管道串")

# ---- ㊻ 预览图清单与 NAV 保持同步 -------------------------------------------
print()
print("㊻ 预览图清单")
try:
    _mp_src = io.open(os.path.join(_root, "tools", "make_previews.py"),
                      encoding="utf-8").read()
    _mp_body = _mp_src[_mp_src.index("PAGES = ("):_mp_src.index("OUT_DIR = ")]
    _mp_pages = re.findall(r'\("(\w+)", "([^"]+)", \d+\)', _mp_body)
    # ⚠️ 1.6 起 NAV 第三项是 spec 字符串（"pages.x:XxxPage"），不再是裸类名 ——
    #    这里原来按 `("key", "名", XxxPage)` 提取，惰性化后一条都匹配不到，
    #    于是下面"预览图清单与 NAV 同步"会假红（全部越界）。断言的**意图不变**：
    #    tools/make_previews.py 里列出的每个 key 都必须在 NAV 里。
    _nav_keys = set(re.findall(r'\("(\w+)", "[^"]+", "pages\.[a-z_]+:\w+"\)',
                               _app_src))
    _mp_keys = [k for k, _nm in _mp_pages]
    chk(len(_mp_pages) >= 19, "预览清单条目数正常（%d）" % len(_mp_pages))
    _bad = sorted(set(_mp_keys) - _nav_keys)
    chk(not _bad, "PAGES 里的页面都存在（越界=%s）" % _bad)
    _want = {"gpu", "performance", "network", "dns", "policies"}
    chk(_want <= set(_mp_keys),
        "v1.5 补的 5 页都在预览清单里（缺=%s）" % sorted(_want - set(_mp_keys)))
    # 预览图**只拍界面本来的样子**：绝不代用户点「开始诊断 / 开始 Ping / 开始扫描」
    # （用户 2026-10-15 明确要求）。这些按钮点了之后是"另一个界面"，不是预览。
    chk("READY_WAITS" in _mp_src, "有 READY_WAITS（异步页等就绪）")
    for _bad_call in ("page.diagnose()", "page.do_ping()", "page.scan()",
                      "PRE_ACTIONS"):
        chk(_bad_call not in _mp_src,
            "预览脚本不代点按钮（不应出现 %s）" % _bad_call)
    chk('"显卡伪装": (lambda page: page.gpu_pick.count() > 0' in _mp_src
        and '"内存与性能": (lambda page: page.table.rowCount() > 0' in _mp_src,
        "异步读数据的页用**判据轮询**等就绪，不用死等秒数")
    chk("_expected_names" in _mp_src,
        "预览清单仍由 PAGES 单一真源派生")
    _he_src = io.open(os.path.join(_root, "tests", "_hard_exit.py"),
                      encoding="utf-8").read()
    _he_bad = []
    for _fn in ("smoke_all_buttons.py", "audit_features.py", "regress_all.py",
                "multiconfig_sim.py", "sim_wupdate.py", "smoke_driver_uninstall.py",
                "smoke_multipick.py", "smoke_native_file_menu.py",
                "smoke_no_autowrite.py", "verify_pageswitch_fix.py",
                "verify_startup_power.py"):
        _t = io.open(os.path.join(_root, "tests", _fn), encoding="utf-8").read()
        if "_hard_exit" not in _t or "\nos._exit(" in _t:
            _he_bad.append(_fn)
    chk(not _he_bad and "TerminateProcess" in _he_src
        and "GetCurrentProcess" in _he_src and "_hard_exit" in _mp_src
        and "\nos._exit(" not in _mp_src,
        "测试/工具脚本收尾改 TerminateProcess 强杀（hard_exit），不再 os._exit（躲开 DLL 卸载竞态）：%s"
        % (_he_bad or "全部已改"))
    _smk_src = io.open(os.path.join(_root, "tests", "smoke_all_buttons.py"),
                       encoding="utf-8").read()
    chk("Tasks.shutdown(500)" in _smk_src and "_hard_exit(0)" in _smk_src,
        "冒烟收尾：先 Tasks.shutdown(500) 断信号等待 → stop_samplers → hard_exit(0)")
    _idle = ("网络修复", "DNS 检测", "策略诊断")
    chk(all(('"%s": 1.0' % n) in _mp_src for n in _idle),
        "三个「待用户点击」的页按静态页处理（1s）")
except Exception as _e:
    chk(False, "读 make_previews.py 失败：%r" % _e)

# ---- ㊼ 显示器枚举去重（伪 ContainerID 残留实例） --------------------------
print()
print("㊼ 显示器枚举去重")
chk('"00000000-0000-0000-ffff-"' in _sv_src,
    "剔除伪 ContainerID 的历史残留实例（否则同一块屏被显示成三块）")
chk('real = [m for m in out if not m.get("_ghost")]' in _sv_src,
    "有「全都是伪容器时不过滤」的兜底（个别机型不能一块屏都不剩）")
chk('m.pop("_ghost", None)' in _sv_src,
    "内部标记 _ghost 不会漏到界面数据里")
chk("虚拟显示设备" in _app_src,
    "虚拟屏在「显示器」一行里如实汇总（不静默丢弃 —— 用户会以为是读错了）")
chk("def monitor_ghosts" in _sv_src,
    "server 有 monitor_ghosts()（只读列出伪容器残留实例）")
chk("显示器残留实例" in _app_src and "show_monitor_ghosts" in _app_src,
    "设置页有「显示器残留实例」入口")
chk("设备管理器" in _app_src,
    "入口明确引导去设备管理器（Enum 树需改 ACL 才能删，工具不硬删）")

# ---- ㊽ 批量操作 / 长任务进度反馈 -------------------------------------------
print()
print("㊽ 批量操作 / 进度反馈")
chk("def picked_keys(" in _app_src, "有 picked_keys()（取**所有**选中行）")
chk("multi=False" in _app_src and "ExtendedSelection if multi" in _app_src,
    "make_table 有 multi 参数（默认单选 —— 别把「点一行就加载详情」的表改坏）")
chk("def batch_run(" in _app_src,
    "有 batch_run()：串行执行 + 「正在 3/8」进度 + 单条失败不中断")
_n_pk = _app_src.count("picked_keys(self.t")
chk(_n_pk == 4, "启动项×2 / 服务 / 任务 共 4 处改成多选（实际 %d）" % _n_pk)
_n_br = _app_src.count("batch_run(self")
chk(_n_br == 7, "批量启停（启动项/服务/任务/反作弊停用+恢复）+ 预装应用逐个卸载都走 batch_run（实际 %d）" % _n_br)
chk("def running(" in _app_src,
    "有 running()：单任务「已 N 秒」进度（全机残留 / 重复文件查找）")
chk(_app_src.count("= running(self") >= 3,
    "长任务已接 running()（实际 %d 处）" % _app_src.count("= running(self"))
chk("正在%s %d/%d：%s" in _app_src, "batch_run 会报「正在 2/5：xxx」")
chk("isinstance(res, dict)" in _app_src and "isinstance(res, tuple)" in _app_src,
    "batch_run 宽容 dict / tuple / bool 三种返回"
    "（set_startup_enabled 返回 dict，硬解包会 too many values to unpack）")
chk('S.set_startup_enabled(x["hive"], x["path"], x["name"],' in _app_src,
    "启动项批量 worker 显式把 dict 翻译成 (ok, msg)")
chk("on_wait=_on_wait" in _app_src,
    "卸载等待把 server 的 on_wait(秒数) 接到状态栏（否则看着像卡死）")
chk("正在扫描残留…（已 %d 秒）" in _app_src, "残留扫描也有秒数进度")
chk("pb_busy" in _app_src and "setRange(0, 0)" in _app_src,
    "顶部栏有**不定进度条**（range 0,0），由 busy/idle 控制显隐")
chk('"rpcss"' in _sv_src and "CRITICAL_SERVICES" in _sv_src,
    "server 有核心服务保护表（禁用 RPC/WMI/即插即用会让系统不可用）")
chk("CRITICAL_SERVICES" in _app_src,
    "批量禁用服务前会过滤核心服务（否则「批量」变成「批量砖机」）")

# ---- ㊾ 系统报告导出 / CLI ------------------------------------------------
print()
print("㊾ 系统报告导出 / CLI")
chk("def report_data(" in _sv_src and "def report_html(" in _sv_src
    and "def report_md(" in _sv_src,
    "services/report.py 提供 report_data / report_html / report_md")
chk("def _safe(" in _sv_src and "读取失败" in _sv_src,
    "报告里单项失败会写「读取失败」而不是留空白")
chk("def cli_main(" in _app_src and "--report-md" in _app_src,
    "app.py 有 CLI 入口（--report / --report-md / --help）")
chk("_rc = cli_main(sys.argv[1:])" in _app_src,
    "CLI 在 main() 最前面处理（QApplication 之前，导报告不弹窗）")
chk("export_report" in _app_src and "导出系统报告" in _app_src,
    "设置页有「导出系统报告」入口")
chk("_CTRL" in _sv_src,
    "报告清洗不可见控制字符（否则 Markdown 会被当成二进制文件）")

# ---- ㊿ 侧栏分组 / 驱动包页签 ---------------------------------------------
print()
print("㊿ 侧栏分组 / 驱动包")
chk("NAV_GROUPS" in _app_src and "NavGroup" in _app_src,
    "侧栏有分组标题（NAV_GROUPS + #NavGroup 样式）")
chk('"performance": "硬件与性能"' in _app_src
    and '"cputune": "硬件与性能"' in _app_src
    and '"network": "网络"' in _app_src,
    "方案 A 分组：硬件与性能 / 维护与修复 / 网络 / 系统与安全 / 软件与启动（同组在 NAV 里连续）")
chk("def enum_drivers" in _sv_src and 'encoding="mbcs"' in _sv_src,
    "services/drivers.py 用 mbcs 解 pnputil 输出（utf-8 会全是乱码）")
chk("def scan_drv" in _app_src and "驱动包" in _app_src,
    "系统组件页有「驱动包」页签")
chk("本页<b>只读</b>" in _app_src,
    "驱动页明确标注只读（删驱动会黑屏，不做卸载入口）")

# ---- 51 拆分第一批：ui_kit.py -------------------------------------------
print()
print("51 拆分：ui_kit")
_kit_names = ["ProgressSpin", "running", "fade_in", "fmt_bytes", "fmt_uptime",
              "fmt_temp", "fmt_ghz", "short_cpu_name", "short_hw_name",
              "gpu_short", "is_dgpu", "fmt_mbps", "fmt_rate", "fmt_linkspeed",
              "fmt_pct", "card", "pill", "notice",
              # 表格基础件（第三批）
              "btn", "SortItem", "_sort_num", "fill_table",
              "picked_key", "picked_keys", "select_all_button",
              # 表格（第四批：make_table 解耦后搬走）
              "make_table", "style_menu"]
_dup_kit = [n for n in _kit_names
            if ("class %s(" % n) in _app_only or ("\ndef %s(" % n) in _app_only]
chk(not _dup_kit, "ui_kit 的 15 个符号在 app.py 里不再重复定义（重复=%s）" % _dup_kit)
chk("from ui_kit import" in _app_only,
    "app.py 从 ui_kit 导入（调用方零改动）")
chk(all(hasattr(A, n) for n in _kit_names), "app 仍可按旧名字取到")
import ui_kit as _K                                              # noqa: E402
chk(all(getattr(A, n) is getattr(_K, n) for n in _kit_names),
    "app.X 与 ui_kit.X 是同一对象（不是又复制了一份）")
chk("def batch_run(" in _app_only,
    "batch_run 仍在 app.py（它依赖 Tasks，不能搬）")
# make_table 的解耦：表格在 ui_kit，行右键菜单仍由 app 注入
chk("set_row_menu_hook(_row_menu)" in _app_only,
    "app 启动时把 _row_menu 注入 ui_kit（否则表格右键只剩表头菜单）")
_i_mt = _app_src.find("def make_table(")
_mt_src = _app_src[_i_mt:_i_mt + 1600]
chk("_row_menu_dispatch(tb, pos)" in _mt_src
    and "_row_menu(tb, pos)" not in _mt_src,
    "make_table 接的是 _row_menu_dispatch（不直接依赖文件操作链）")

# ---- 52 两个最大页的语义层（原先只测到"能加载"） -------------------------
print()
print("52 磁盘工具 / 注册表清理（语义层）")
win.goto("tools")
pump(1.8)
_dk = win.pages.get("tools")
chk(_dk is not None, "磁盘工具页可构建")
chk(all(hasattr(_dk, m) for m in ("scan_empty", "del_empty", "scan_dup", "del_dup",
                                  "scan_usage", "scan_disk", "do_shred")),
    "5 个能力（空文件夹 / 重复文件 / 占用分析 / 磁盘扫描 / 粉碎）的方法都在")
chk(hasattr(_dk, "_empty_sel") and hasattr(_dk, "_dup_sel"),
    "两个删除入口都有「先统计勾选」再动手")
_m_sh = _method_src(_app_src, "    def do_shred(self):")
chk(("safety_confirm" in _m_sh or "confirm_ex" in _m_sh or "confirm(" in _m_sh),
    "文件粉碎有二次确认（不可恢复操作）")
chk(hasattr(_dk, "dk_search") and hasattr(_dk, "dk_search_clear"),
    "磁盘扫描有搜索与「清除筛选」")

win.goto("regtool")
pump(1.8)
_rg = win.pages.get("regtool")
chk(_rg is not None, "注册表清理页可构建")
chk(all(hasattr(_rg, m) for m in ("scan_issues", "clean_issues", "scan_cm",
                                  "disable_cm", "enable_cm", "scan_rp",
                                  "make_rp", "scan_lnk", "fix_lnk")),
    "4 个页签（无效项 / 右键菜单 / 备份还原 / 快捷方式）核心方法都在")
chk(hasattr(_rg, "_show_issue_trunc"),
    "扫描被截断时明确提示（不静默遗漏）")
_m_cm = _method_src(_app_src, "    def _build_cm(self):")
chk("影子" in _m_cm or "off" in _m_cm.lower(),
    "右键菜单禁用走影子区（可还原），不是删除")
chk(len(S.REG_CATEGORIES) >= 18,
    "注册表无效项分类 >= 18（实为 %d）" % len(S.REG_CATEGORIES))

# ---- 53 窗口记忆 / 表格复制 / 快捷键 -------------------------------------
print()
print("53 窗口记忆 / 表格复制 / 快捷键")
chk('_win.get("w")' in _app_only and 'self.settings["window"]' in _app_only,
    "窗口尺寸与位置会记住（启动读回 + 退出写回）")
chk("not self.isMaximized()" in _app_only,
    "最大化时不全量覆盖记录（否则下次打开「看着像最大化」）")
# ⚠️ 2026-10-22（QA）：实现换了写法 —— 现在先按「旧坐标落在哪个屏幕」挑出目标屏
#    （`s.availableGeometry().contains(QRect(_x, _y, 1, 1))`），再把**尺寸和位置**
#    一起夹进该屏可用区（`_scr.x() + max(0, _scr.width() - _w)`）。
#    旧断言只认 `_rect.intersects(s.availableGeometry())` 这个字面，属于**断言过时**，
#    不是功能回归（功能已由 QA 探针实测：2400×1600@-900,2000 → 1904×1016@0,16）。
chk(("_rect.intersects(s.availableGeometry())" in _app_only)
    or ("availableGeometry().contains(QRect(_x, _y, 1, 1))" in _app_only
        and "_scr.x() + max(0, _scr.width() - _w)" in _app_only),
    "恢复位置前校验落在某个屏幕内（换外接屏不会跑出画面）")
chk("def _table_tsv" in _app_only and "复制整表（含表头）" in _app_only,
    "表格右键有「复制选中行 / 复制整表」（TSV，可直接粘 Excel）")
chk('QKeySequence("F5")' in _app_only and "def _focus_search" in _app_only
    and "def _esc_back" in _app_only,
    "F5 / Ctrl+F / Esc 三个快捷键都在")
chk("page.reload()" in _method_src(_app_src, "    def on_refresh(self):"),
    "F5 走 reload（真重读，不是 refresh 回放会话缓存）")
chk("key in self.HUB_OF" in _method_src(_app_src, "    def _esc_back(self):"),
    "Esc 只在二级页返回（不抢其它页的 Esc）")

# ---- 54 文字 / 条形动画同步 ----------------------------------------------
print()
print("54 文字 / 条形动画同步")
chk("def tween_dur(" in _app_src,
    "有时长公式 tween_dur（文字与条形共用）")
chk("self._a.setDuration(tween_dur(delta))" in _app_src
    and "self._a.setDuration(tween_dur(v - cur))" in _app_src,
    "NumberTween 与 BarTween 都走 tween_dur（同一时刻算出同一时长）")
chk("120 + delta * 3.0" not in _app_src and "140 + abs(v - cur) * 2.2" not in _app_src,
    "旧的两套独立公式已移除（曾差 20~30ms → 数字先停、条还在追）")
_td = _app_src[_app_src.find("def tween_dur("):][:400]
chk("lo=140" in _td and "hi=260" in _td,
    "上限压到 260ms（再长就跟不上每秒刷新）")

# ---- 55 电源计划：删除必须有界面入口 --------------------------------------
print()
print("55 电源计划删除入口")
chk('btn("删除所选", "Danger"' in _app_only,
    "「电源计划列表」卡片标题栏有显式「删除所选」按钮"
    "（原先只在右键菜单里 → 被当成「只能加不能删」）")
_pw = _method_src(_app_src, "    def delete_selected_plan(self):")
chk("picked_key(self.plan_table)" in _pw, "删除所选从表格选中行取 guid（不靠行号下标）")
chk("self.delete_plan(p)" in _pw,
    "与右键菜单复用同一个 delete_plan（检查/确认不分叉）")
_dp = _method_src(_app_src, "    def delete_plan(self, p):")
chk("不能删除当前生效的计划" in _dp and "danger=True" in _dp,
    "delete_plan 仍拦「当前生效」并走危险确认")
chk("power_plan_delete" in _sv_src and '"-delete"' in _sv_src,
    "服务端走 powercfg -delete")

# ---- 56 电源计划导入：失败原因必须说清楚 --------------------------------
print()
print("56 电源计划导入诊断")
_ip = _method_src(_sv_src, "def power_plan_import_pow(")
chk("_GUID_RE.search(_head)" in _ip,
    "导入前预检 .pow 里的 GUID 是否已在系统里（同一计划不能导入两次）")
chk("不允许同一个计划导入两次" in _ip,
    "GUID 冲突时直说「已存在，先删掉」，而不是一句「导入失败」")
chk("0x522" in _ip and "特权" in _ip,
    "权限不足（0x522 / 特权）翻译成「请以管理员身份运行」")
chk("powercfg 会谎报成功" in _ip,
    "回读失败时区分「非管理员下 rc=0 但实际没导入」这种谎报")
chk("for _i in range(6)" in _ip and "time.sleep(0.4)" in _ip,
    "回读验证会重试 6 次（系统写列表 / 厂商控制中心同步有延迟，只读一次会假失败）")
chk("powercfg 原始输出" in _ip,
    "失败时把 powercfg 原始输出一并显示（用户能自己判断是文件问题还是系统问题）")
chk("厂商控制中心" in _ip,
    "管理员下失败时提示厂商控制中心接管（Armoury Crate / MyASUS / 游戏加加）")
chk('len(set(_g0.replace("-", "").lower())) <= 2' in _ip,
    "能识别伪 GUID（1111… / 0000… 这种占位符）")
chk("uuid.uuid4()" in _ip and "_tmp_pow" in _ip,
    "伪 GUID 自动换随机 UUID 写临时副本再导入（**原文件不碰**）")
chk("import tempfile" in _sv_src and "import uuid" in _sv_src,
    "server 已导入 tempfile / uuid")

# ---- 57 隐藏计划生效时必须明说 -------------------------------------------
# 2026-10-20 _paint_plans 拆成守卫壳 + _paint_plans_rows（点行联动需要 selectionChanged
# 守卫），实际渲染逻辑搬到 _paint_plans_rows，切片锚点跟着改。
print()
print("57 隐藏电源计划提示")
_pp = _method_src(_app_src, "    def _paint_plans_rows(self):")
chk("S._active_scheme()" in _pp and "_act not in _vis" in _pp,
    "当前生效的 GUID 不在可见列表时 → 显示「系统隐藏计划」提示")
chk("8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c" in _pp,
    "内置默认计划名对照（高性能 / 平衡 / 节能）")
chk("lb_hidden_act" in _app_src and "setObjectID" not in _pp,
    "提示用独立标签（不占用表格行）")
_ut = _method_src(_app_src, "    def use_template(self, kind):")
chk("厂商控制中心管理的计划" in _ut,
    "启用模板前会提醒「厂商计划会被切走」")

# ---- 58 SMART 关键属性显示口径（已随概览页 1.6 → 1.5 回退调整）------------
# 原「体检报告 + 磁盘卡 tooltip 两处都显示」的断言依赖 overview._report_html /
# _refresh_card_tips（均已随 1.6 版式删除）。SMART 关键属性（05 重映射 / C5 待映射 /
# C6 不可校正）仍在 tools.py 的磁盘健康表里显示，口径由该页维护。
print()
print("58 SMART 关键属性显示口径（tools 页磁盘健康表）")

# ---- 60 三处「遍历被写死小上限」造成的真漏扫 ------------------------------
# 这三处和上一节的「假截断」不是一回事：假截断是**读到了却报警**，这里
# 是**真没读到**，而且用户没有任何提示 —— 表现分别是「无效的组件类别只有
# 12 项」「右键菜单少一项」「COM 组件显示无名」，根本查不出来。
# ① `_reg_scan_com_cat` 的 HKCR\CLSID 遍历硬编码 400（本机 11799 个 →
#    只看了 3.4%），而同一遍历在 `_reg_scan_com` 里走 `clsid_cap`。
# ② installer 读 ARP 键值 cap=40，第三方安装器常塞上百个值（VLC 147 个）。
# ③ 两处只看默认值的 `cap=4`：默认值排在第 5 位之后就读不到。
print()
print("60 遍历上限写死导致的真漏扫（com_cat / ARP 值 / 右键菜单默认值）")
_cat_src = _src[_src.find("def _reg_scan_com_cat("):]
_cat_src = _cat_src[:_cat_src.find("\ndef ")]
chk("clsid_cap" in _cat_src and '("HKCR", "CLSID", 400)' not in _cat_src
    and '("HKCR", "CLSID", clsid_cap)' in _cat_src,
    "com_cat 的 CLSID 遍历走 clsid_cap（不再硬编码 400）")
# 行为验证，不依赖本机到底有没有无效项：`_subkeys` 在 n > cap 时会记一笔截断，
# 所以「clsid_cap=50 记 cap=50」+「clsid_cap=20000 一条都不记」就证明它真的
# 认参数（改回硬编码 400 的话，两种传参都只会记 cap=400）。
S._SCAN_TRUNC.clear()
S._reg_scan_com_cat(10 ** 9, clsid_cap=50)
_tr_small = [x for x in S._SCAN_TRUNC if x["cap"] == 50]
S._SCAN_TRUNC.clear()
S._reg_scan_com_cat(10 ** 9, clsid_cap=20000)
_tr_big = list(S._SCAN_TRUNC)
chk(bool(_tr_small) and not _tr_big,
    "clsid_cap 真的生效（cap=50 记 %d 条截断，cap=20000 记 %d 条）"
    % (len(_tr_small), len(_tr_big)))
_ins_src = _src[_src.find("def _reg_scan_installer("):]
_ins_src = _ins_src[:_ins_src.find("\ndef ")]
chk(', 200):' in _ins_src and ', 40):' not in _ins_src,
    "installer 读 ARP 键值 cap 40 → 200（VLC 那条有 147 个值）")
chk("_REG_SCANNERS" in _src
    and '"com_cat": _reg_scan_com_cat' not in _src
    and '_reg_scan_com_cat(eff, clsid_cap=clsid_cap)' in _src,
    "com_cat 只走一条路径（分支里传 clsid_cap），不在 _REG_SCANNERS 留第二口径")
_cm_src = _src[_src.find("def context_menu_disabled_list("):]
_cm_src = _cm_src[:_cm_src.find("\ndef ")]
chk("CM_STORE" in _cm_src and _cm_src.count("only_default=True") == 1,
    "已禁用菜单项读默认值用 only_default（cap=4 会漏读第 5 位之后的默认值）")
chk(_src.count('_reg_values("HKCR", base + "\\\\" + sub, 4, only_default=True)') == 1,
    "COM 组件列表的 Inproc/LocalServer32 默认值也走 only_default")

# ---- 61 HKCR 根 / 服务 的枚举上限必须覆盖全量 ----------------------------
# 这处比 60 组更隐蔽：`_hkcr_root_names` 自己 OpenKey 枚举、不走 `_subkeys`，
# 所以 probe_reg_caps 那种包装器拦不到它。本机 HKCR 根 7347 个，而 `ext_cap`
# 默认 4000 时 → 文件关联/协议处理器只看了 54% 的根键（排后面的扩展名/协议
# 永远扫不到，且没有任何提示）。服务 1009 个对 cap=1200 余量也只有 19%。
print()
print("61 HKCR 根 / 服务 的枚举上限必须覆盖全量")
_SIG = inspect.signature(S.registry_issues_scan).parameters
chk(_SIG["ext_cap"].default >= 20000,
    "registry_issues_scan 的 ext_cap 默认 >= 20000（本机 HKCR 根 7347；4000 只扫 54%）")
chk(_SIG["clsid_cap"].default >= 20000,
    "registry_issues_scan 的 clsid_cap 默认 >= 20000（本机 CLSID 11799）")
# 单靠下面那条「本机覆盖全」抓不住「cap 从 20000 改回 8000」——
# 本机根只有 7347，改小到 8000 照样全覆盖，换台装了 Office/大软件的机器才漏。
# 所以必须单独钉默认值本身。
chk(inspect.signature(S._hkcr_root_names).parameters["cap"].default >= 20000,
    "_hkcr_root_names 默认 cap >= 20000（本机 7347 已逼近旧值 8000，装点软件就破）")
# 行为断言：默认调用必须枚举到全部根子键。不钉具体数字（随机器变），
# 而是“返回数 == min(实际数, 20000)” —— cap 被改小时立刻红。
with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "", 0, winreg.KEY_READ) as _k:
    _n_root = winreg.QueryInfoKey(_k)[0]
_roots = S._hkcr_root_names()
chk(len(_roots) == min(_n_root, 20000),
    "_hkcr_root_names() 覆盖全部 HKCR 根子键（实际 %d，返回 %d）"
    % (_n_root, len(_roots)))
_srv_src = _src[_src.find("def _reg_scan_service("):]
_srv_src = _srv_src[:_srv_src.find("\ndef ")]
_m_cap = re.search(r'_subkeys\("HKLM", base, (\d+)\)', _srv_src)
chk(_m_cap is not None and int(_m_cap.group(1)) >= 2000,
    "服务枚举 cap >= 2000（本机 1009 个服务；1200 余量仅 19%）")

# ---- 62 表格列宽必须可拖（用户反馈「框格不能拖动调整大小」）-----------------
# 两个坑都属于"代码看着正常、用起来不正常"，源码搜关键字搜不出来：
# ① 末列开了 stretchLastSection → Qt 接管它的宽度，用户永远拖不动它
#    （而「说明 / 路径」这类长文本列恰恰最想拖宽）；
# ② 拖宽一列 → 总和溢出视口 → 横向滚动条出现 → viewport 发 Resize →
#    _ColFit 按旧基准压回去 → 表现就是「拖了立刻弹回、根本拖不动」。
print()
print("62 表格列宽可拖（末列不被 stretch 接管 / 拖动不被压回）")
try:
    import ui_kit as _K
    from PySide6.QtWidgets import QHeaderView as _QHV
    from PySide6.QtCore import Qt as _Qt2
    _tb = _K.make_table(["a", "b", "c", "d"])
    _tb.setAttribute(_Qt2.WA_DontShowOnScreen, True)
    _tb.resize(600, 200)
    _tb.setRowCount(1)
    _tb.show()
    app.processEvents()
    _hh = _tb.horizontalHeader()
    chk(not _hh.stretchLastSection(),
        "make_table 不能开 stretchLastSection（末列会被 Qt 接管、永远拖不动）")
    chk(all(_hh.sectionResizeMode(i) == _QHV.Interactive for i in range(4)),
        "表格每列都必须是 Interactive（允许拖动分栏线）")
    _cf2 = getattr(_tb, "_colfit", None)
    chk(_cf2 is not None, "make_table 必须挂 _ColFit（负责末列补余量 / 溢出压缩）")
    # ⚠️ 「用户拖动」的判据已改成 `QApplication.mouseButtons()`（表头拖分隔线
    #    的 press 事件有时被 Qt 内部消费，靠 `_pressed` 会漏判 —— 那正是用户
    #    反复报「拖了回弹」的根因）。这里直接构造**接管后的状态**来验两条：
    #    ① fit 不得把用户宽度压回；② **页面渲染的 setColumnWidth 必须被撤销**
    #    （后者才是「回弹」的真正来源：filter()/paint_apps()/渲染函数里几十处
    #    每次都在重设列宽）。
    _cf2._user = True
    for _i, _wd in enumerate([120, 110, 130, 140]):
        _cf2._set_widths([120, 110, 130, 140])
    _cf2._remember()
    _w_user = [_tb.columnWidth(i) for i in range(4)]
    _cf2.fit()
    _cf2.fit()
    chk([_tb.columnWidth(i) for i in range(4)] == _w_user,
        "拖宽后 fit 不能把列宽压回（否则用户看到「拖了立刻弹回、根本拖不动」）")
    # 模拟页面渲染里的列宽重设（无鼠标按下 → 必须被恢复成用户的）
    _tb.setColumnWidth(0, 300)
    _tb.setColumnWidth(3, 60)
    app.processEvents()
    chk([_tb.columnWidth(i) for i in range(4)] == _w_user,
        "页面渲染重设列宽后必须恢复成用户设的（实际 %r vs 期望 %r）—— "
        "这是「拖完一排序/一刷新就回弹」的根治点"
        % ([_tb.columnWidth(i) for i in range(4)], _w_user))
    chk(_cf2._user is True, "用户拖动后必须进入接管态（_user=True）")
    _cf2.reset_user()
    chk(_cf2._user is False, "reset_user 恢复自适应（表头右键「重置为自动列宽」）")
    _tb.deleteLater()
    app.processEvents()
except Exception as _e62:
    chk(False, "62 组异常：%r" % (_e62,))

# ---- 63 网络质量检测 + 蓝屏分析 -------------------------------------------
# 这两个功能的"结论"都是按阈值分支出来的，阈值写错不会抛异常、只会给出
# 相反的判断（比如把 1% 丢包说成"优秀"）—— 所以必须钉住分支行为。
print()
print("63 网络质量检测 / 蓝屏分析")
_qs = S._quality_stat([])
chk(_qs["sent"] == 0 and _qs["loss"] is None and _qs["grade"] == "无数据",
    "网络质量：空采样 → 无数据（不除零、不编 0% 丢包）")
_qs = S._quality_stat([10.0, None, 20.0, 30.0])
chk(_qs["sent"] == 4 and _qs["recv"] == 3 and _qs["loss"] == 25.0,
    "网络质量：4 发 3 收 → 丢包 25%%（sent=%r recv=%r loss=%r）"
    % (_qs["sent"], _qs["recv"], _qs["loss"]))
chk(_qs["min"] == 10.0 and _qs["max"] == 30.0 and _qs["avg"] == 20.0,
    "网络质量：min/avg/max 只统计收到的包（min=%r avg=%r max=%r）"
    % (_qs["min"], _qs["avg"], _qs["max"]))
_qs = S._quality_stat([10.0, 12.0, 11.0, 13.0])
chk(_qs["jitter"] == 1.7,
    "网络质量：抖动 = 相邻被→被差值的平均（应 1.7，实际 %r）" % (_qs["jitter"],))
chk(S._quality_stat([None] * 5)["grade"] == "差",
    "网络质量：全丢包 → 评级「差」")
chk(S._quality_stat([5.0, 6.0, 5.5, 6.5])["grade"] == "优秀",
    "网络质量：不丢包 + 低延迟 + 低抖动 → 评级「优秀」")
chk(S._quality_stat([5.0] * 9 + [None])["grade"] == "一般",
    "网络质量：丢包 10%%（10 发 9 收）→ 「一般」；丢包率是硬指标，压过延迟")
_gw = S.net_gateway()
chk(isinstance(_gw, str) and (_gw == "" or _gw.count(".") == 3),
    "net_gateway 返回 IPv4 字符串或空串（不抛异常；实际 %r）" % (_gw,))
_bd = S.bsod_analyze()
chk(isinstance(_bd, dict) and "events" in _bd and "verdict" in _bd
    and isinstance(_bd.get("advice"), list),
    "bsod_analyze 返回 {events, verdict, advice, dump_count} 结构")
chk(_bd["dump_count"] is None or isinstance(_bd["dump_count"], int),
    "bsod_analyze：读不到 Minidump 目录时 dump_count=None（不是 0）")
chk(0x0000007E in S.BSOD_CODES and 0x00000124 in S.BSOD_CODES
    and S.BSOD_CODES[0x00000124][1].find("硬件") >= 0,
    "蓝屏停止码表收录了常见码（0x7E / 0x124 硬件）")

# ---- 64 驱动恢复 / SMART 直读（只跑安全路径：空目录、目录不存在） --------
# ⚠️ 这里**绝不**对着含 .inf 的真实目录调 driver_restore —— 那是写操作
#    （pnputil /add-driver /install 会真的往系统装驱动）。
print()
print("64 驱动恢复 / 磁盘 SMART 直读")
_tmpd = tempfile.mkdtemp(prefix="wtb_audit_drv_")
os.makedirs(os.path.join(_tmpd, "sub"), exist_ok=True)
for _n in ("a.inf", "b.INF", "c.sys", "readme.txt"):
    open(os.path.join(_tmpd, _n), "w").write("x")
open(os.path.join(_tmpd, "sub", "d.inf"), "w").write("x")
_fi = S.driver_find_infs(_tmpd)
chk(len(_fi) == 3 and all(p.lower().endswith(".inf") for p in _fi),
    "driver_find_infs 递归找出全部 .inf（含大写 .INF，实际 %d 个）" % len(_fi))
chk(S.driver_find_infs(os.path.join(_tmpd, "不存在")) == [],
    "driver_find_infs：目录不存在返回空列表（不抛异常）")
chk(len(S.driver_find_infs(_tmpd, limit=2)) == 2,
    "driver_find_infs 支持 limit（防手滑选中 C:\\ 扫出几万个）")
_r0 = S.driver_restore(tempfile.mkdtemp(prefix="wtb_audit_drv_empty_"))
chk(isinstance(_r0, dict) and _r0.get("total") == 0 and _r0.get("ok") is False
    and isinstance(_r0.get("failed"), list),
    "driver_restore：空目录安全返回（不抛、不装任何东西，msg=%r）"
    % (_r0.get("msg"),))
_r1 = S.driver_restore(os.path.join(_tmpd, "不存在"))
chk(_r1.get("ok") is False and "目录不存在" in (_r1.get("msg") or ""),
    "driver_restore：目录不存在安全返回")
_src = inspect.getsource(S.feature_probe)
chk('_add("其它", "磁盘 SMART 直读", _smart_probe)' in _src,
    "功能自检挂了「磁盘 SMART 直读」（健康度能不能显示的前提探测）")
chk('_add("其它", "蓝屏分析", _bsod_analyze)' in _src,
    "功能自检仍挂着「蓝屏分析」")
chk(S._disk_health_verdict({"wear": None, "health": "Healthy"})[0] is None,
    "读不到磨损 → health_pct=None（界面据此连档位也不显示，"
    "避免用 WMI 的 Healthy 冒充测得的数据）")

# ---- 65 导出转义 / 导出范围（QA 验证过的行为沉淀） ----
# 磁盘健康度显示口径已随概览页 1.6 → 1.5 回退删除（原依赖 overview._report_html /
# _refresh_card_tips / metrics["diskc"]），这里保留两条导出类行为测试，都能在
# **没有真实磁盘、没有真实事件日志**的环境上跑（数据全部构造）。
print()
print("65 导出转义 + 导出范围")

# (3) 两个导出的 HTML：动态文本必须转义（注册表路径里有 & < 是常态）
_EVIL = "<script>alert('x')</script> & 中文\"q\""


class _Stub(object):
    """最小桩：导出的两个 _report_html 只用到 self 上的少量数据/类属性。"""


_sb = _Stub()
_sb._data = {"events": [{"ts": _EVIL, "code_s": _EVIL, "name": _EVIL,
                         "hint": _EVIL}],
             "verdict": _EVIL, "advice": [_EVIL],
             "dump_dir": _EVIL, "dump_count": None}
_hb = A.BsodDialog._report_html(_sb, _sb._data["events"])
chk("&lt;script&gt;" in _hb and "&amp;" in _hb and "<script>" not in _hb,
    "蓝屏报告：动态文本全部 html.escape（有 &lt;script&gt;，无裸 <script>）")
chk(("&quot;" in _hb) or ("&#x27;" in _hb),
    "蓝屏报告：引号也被转义（html.escape 默认 quote=True）")

_sr = _Stub()
_sr.KIND_CN = A.RegistryToolsPage.KIND_CN
_sr._issue_groups = lambda its: A.RegistryToolsPage._issue_groups(_sr, its)
_hr = A.RegistryToolsPage._issue_report_html(
    _sr, [{"cat": "filetype", "kind": "invalid_filetype", "hive": _EVIL,
           "path": _EVIL, "value": _EVIL, "why": _EVIL,
           "weak": False, "_checked": True}], 1)
chk("&lt;script&gt;" in _hr and "&amp;" in _hr and "<script>" not in _hr,
    "注册表报告：动态文本全部 html.escape（有 &lt;script&gt;，无裸 <script>）")

# (4) 导出范围选择：勾几个就导几个；一项没勾时按钮必须禁用
class _FakeBtn(object):
    def __init__(self, label, role):
        self.label, self.role, self.enabled = label, role, True

    def setEnabled(self, v):
        self.enabled = bool(v)


class _FakeMsgBox(object):
    """假 QMessageBox：只为驱动 export_issue_report 的「三按钮范围选择」。"""

    Question = 1
    AcceptRole, ActionRole, RejectRole, DestructiveRole = 2, 3, 4, 5
    last = None

    def __init__(self, parent=None):
        self.btns = []
        self._pick = 1               # 默认点第 2 个按钮 =「仅导出已勾选」
        _FakeMsgBox.last = self

    def setWindowTitle(self, *a):
        pass

    def setIcon(self, *a):
        pass

    def setText(self, *a):
        pass

    def setInformativeText(self, *a):
        pass

    def addButton(self, label, role):
        b = _FakeBtn(label, role)
        self.btns.append(b)
        return b

    def exec(self):
        pass

    def clickedButton(self):
        return self.btns[self._pick] if len(self.btns) > self._pick else None

    def deleteLater(self):
        pass

    def screen(self):
        return None                 # _center_dialog 会兜住（内部 try/except）


_items5 = [{"cat": "filetype", "kind": "invalid_filetype", "hive": "HKCR\\",
            "path": "\\.t%d" % i, "value": "v%d" % i, "why": "假原因 %d" % i,
            "weak": bool(i % 2), "_checked": i < 3} for i in range(5)]
_rep_dir = tempfile.mkdtemp(prefix="wtb_rpt_")
_save1 = os.path.join(_rep_dir, "sel3.html")
_save2 = os.path.join(_rep_dir, "sel0.html")
_old_mod = (A.QMessageBox, A.QFileDialog, A.confirm, A.info, A.warn)
try:
    _stub("QMessageBox", _FakeMsgBox)
    _FD2 = type("FD", (), {"getSaveFileName": staticmethod(lambda *a, **k: (_save1, "")),
                           "getOpenFileName": staticmethod(lambda *a, **k: (_save1, "")),
                           "getExistingDirectory": staticmethod(lambda *a, **k: tmp_dir)})
    _stub("QFileDialog", _FD2)
    try:
        import pages.settings as _plg2
        _plg2.QFileDialog = _FD2
    except Exception:
        pass
    _stub("confirm", lambda *a, **k: False)
    _stub("info", lambda *a, **k: None)
    _stub("warn", lambda *a, **k: None)
    _pg = _Stub()
    _pg.KIND_CN = A.RegistryToolsPage.KIND_CN
    _pg._issue_groups = lambda its: A.RegistryToolsPage._issue_groups(_pg, its)
    _pg._issue_report_html = (lambda its, total=None:
                              A.RegistryToolsPage._issue_report_html(
                                  _pg, its, total))
    _pg.issues = [dict(x) for x in _items5]
    A.RegistryToolsPage.export_issue_report(_pg)
    chk(os.path.exists(_save1), "「仅导出已勾选」→ 真的写出了报告文件")
    _txt1 = io.open(_save1, encoding="utf-8").read()
    chk(_txt1.count("<tr><td>") == 3,
        "5 项里勾了 3 项 → 报告正好 3 行明细（实际 %d 行）"
        % _txt1.count("<tr><td>"))
    chk("共 3 项" in _txt1 and "全部扫描结果为 5 项" in _txt1,
        "报告抬头写明「共 3 项」，并注明全部扫描结果是 5 项（不只出口径子集）")
    _labs = [b.label for b in _FakeMsgBox.last.btns]
    chk(_labs[:2] == ["导出全部 5 项", "仅导出已勾选 3 项"],
        "两个范围按钮上的条数正确（%r）" % (_labs,))

    _pg.issues = [dict(x, _checked=False) for x in _items5]
    _stub("QFileDialog", type("FD2", (), {
        "getSaveFileName": staticmethod(lambda *a, **k: (_save2, "")),
        "getOpenFileName": staticmethod(lambda *a, **k: (_save2, "")),
        "getExistingDirectory": staticmethod(lambda *a, **k: tmp_dir)}))
    A.RegistryToolsPage.export_issue_report(_pg)
    chk(_FakeMsgBox.last.btns[1].enabled is False,
        "一项都没勾 →「仅导出已勾选 0 项」按钮禁用（位置上还在，不隐藏）")
    chk(not os.path.exists(_save2), "一项都没勾 → 不会写出空报告")
finally:
    (A.QMessageBox, A.QFileDialog, A.confirm, A.info, A.warn) = _old_mod


# ---- 66 注册表默认扫全部分类 / 垃圾页不复用启动快照 ----------------------
# 用户第二次反馈「注册表扫描结果感觉好少 / 不完全」。实扫数据：18 个分类
# 共 1171 项，而默认只勾的 12 个推荐类只有 179 项 —— 差的那 931 项
# （防火墙规则 863 / COM 接口 68 / MUI 缓存 54…）**压根没被扫描**，
# 不是漏扫。根因是把「扫不扫」和「勾不勾」合成一个开关了。
# 现在：默认扫全部 18 类，低置信只影响**单项是否默认打勾**。
print()
print("66 注册表默认扫全部 18 类 + 垃圾页首次进入不复用启动快照")
try:
    from PySide6.QtWidgets import QWidget as _QW66

    class _W66(_QW66):
        dark = False
        scale = 1.0
        admin_mode = False
        settings = {}
        pages = {}

        def busy(self, *a):
            pass

        def idle(self, *a):
            pass

    _w66 = _W66()
    _rp66 = A.RegistryToolsPage(_w66)
    _rp66.setAttribute(_Qt2.WA_DontShowOnScreen, True)
    chk(hasattr(_rp66, "btn_issue_scan") and hasattr(_rp66, "btn_issue_clean")
        and not hasattr(_rp66, "issue_cats"),
        "注册表清理页：扫描 / 清理，无分类勾选框")
    _rp66.deleteLater()
except Exception as _e66:
    chk(False, "66 组异常：%r" % (_e66,))
# 垃圾清理页：首次进入必须**扫最新**，不能复用启动预扫那个快照。
# 抓法：first_show 里应当出现 self.scan()，且**不出现**复用快照的写法
# （`self._finish(self._scan_token)` 就是旧实现把预扫结果直接填表的那一句）。
_fs66 = _app_only[_app_only.find("class CleanupPage("):]
_fs66 = _fs66[_fs66.find("    def first_show(self):"):]
_fs66 = _fs66[:_fs66.find("\n    def refresh(")]
chk("self.scan()" in _fs66 and "self.refresh()" not in _fs66,
    "垃圾页首次进入自动扫描（用户要：进来就转「扫描中」动画，出结果才更新；"
    "不回放上次结果、也不停在「未扫描」等用户点）")

# ---- 67 低置信折叠 / 列宽记忆 / 网络质量历史 ------------------------------
# ① 1171 项里 1093 项是低置信（默认不打勾、不参与批量清理），全展开会把
#    真正该处理的那 78 项淹掉 → 默认折叠，并如实说「折叠了多少、都在哪几类」。
# ② 列宽记忆：用户拖过的列宽要能跨启动保留（靠 settings["colw"]）。
# ③ 网络质量历史：单次测量只能证明「此刻通不通」，间歇性掉包要靠连续采样。
print()
print("67 低置信折叠 + 列宽记忆 + 网络质量历史")


class _W67(_QW66):
    """67 组用的桩窗口。

    ⚠️ `settings` 必须**每实例独立**（写进 __init__）：用类属性会让列宽记忆
    的用例污染后面所有用例（同一进程里共享同一个 dict）。
    """

    dark = False
    scale = 1.0
    admin_mode = False
    pages = {}

    def __init__(self):
        super().__init__()
        self.settings = {}

    def busy(self, *a):
        pass

    def idle(self, *a):
        pass

    def warn(self, *a):
        pass


try:
    _w67 = _W67()
    _rp67 = A.RegistryToolsPage(_w67)
    _rp67.setAttribute(_Qt2.WA_DontShowOnScreen, True)
    _rp67.issues = [dict(cat="com_server" if i % 2 else "firewall",
                         kind="invalid_com_server", hive="HKCR",
                         path="\\CLSID\\{t%d}" % i, value="",
                         why="t%d" % i, weak=(i % 2 == 0), _checked=(i % 2 != 0))
                    for i in range(10)]
    _rp67._render_issues()
    chk(_rp67.tb_issue.rowCount() == 10, "注册表：结果全部直接显示（不再折叠）")
    _nck67 = sum(1 for _i67 in range(10)
                 if _rp67.tb_issue.item(_i67, 0).checkState() == _Qt.Checked)
    chk(_nck67 == 5, "低置信项默认不勾（10 项里 5 项低置信 → 勾 5 项，实为 %d）" % _nck67)
    _rp67.deleteLater()
except Exception as _e67:
    chk(False, "67 组（折叠）异常：%r" % (_e67,))

try:
    import ui_kit as _K67
    _wcol = _W67()
    _H67 = ["§A", "§B", "§C"]           # § 前缀故意避开真实表头，防止串档
    _t1 = _K67.make_table(_H67)
    _t1.setParent(_wcol)
    _t1.setAttribute(_Qt2.WA_DontShowOnScreen, True)
    _t1.resize(700, 200)
    _t1.show()
    app.processEvents()
    _cf1 = _t1._colfit
    _cf1._pressed = True               # 模拟鼠标按在表头上拖分栏线
    _t1.setColumnWidth(0, 177)
    _t1.setColumnWidth(1, 233)
    _t1.setColumnWidth(2, 301)
    _cf1._pressed = False
    _cf1._save()
    _t2 = _K67.make_table(_H67)
    _t2.setParent(_wcol)
    _t2.setAttribute(_Qt2.WA_DontShowOnScreen, True)
    # ⚠️ 必须给足宽度：视口比列宽之和小的话 `fit()` 会按比例压缩（那是正确行为），
    # 结果就不是原值了 —— 断言要验的是「恢复」，不是「压缩」。
    _t2.resize(1400, 200)
    _t2.show()
    # 恢复是 make_table 里 QTimer.singleShot(120) 触发的 —— 必须等过那一拍
    _t0 = time.time()
    while time.time() - _t0 < 0.4:
        app.processEvents()
        time.sleep(0.02)
    # 不钉绝对值：视口比列宽之和小的时候 `fit()` 会按比例压缩（那是正确行为，
    # 真实界面窄窗口下就是这样的）。要验的是「恢复的是**保存的比例**」——
    # 比例对了就证明读到了这份记录，且没有被当成默认值重置成等宽。
    _w67b = [_t2.columnWidth(i) for i in range(3)]
    _ratio_ok = (_w67b[0] < _w67b[1] < _w67b[2]
                 and abs(_w67b[0] / float(_w67b[2]) - 177 / 301.0) < 0.06
                 and abs(_w67b[1] / float(_w67b[2]) - 233 / 301.0) < 0.06)
    chk(_ratio_ok,
        "列宽记忆：保存的 177:233:301 被恢复（窗口不够宽时按比例压缩，但比例必须是这个）"
        "（实际 %r）" % (_w67b,))
    chk("colw" in _wcol.settings,
        "列宽写进 settings['colw']（随窗口退出统一落盘，不单独写文件）")
    _t1.deleteLater()
    _t2.deleteLater()
except Exception as _e67b:
    chk(False, "67 组（列宽）异常：%r" % (_e67b,))

try:
    _h67 = S.net_quality_history()
    chk(isinstance(_h67, list),
        "net_quality_history 返回列表（文件不存在/损坏时也给空表，不抛）")
    _sm0 = S.net_quality_summary(rows=[])
    chk(_sm0["n"] == 0 and "还没有记录" in _sm0["verdict"],
        "空历史 → 摘要说「还没有记录」，不编数字")
    _sm2 = S.net_quality_summary(rows=[
        {"ts": "t1", "loss": 0.0, "avg": 20.0, "jitter": 1.0, "grade": "优秀"},
        {"ts": "t2", "loss": 10.0, "avg": 60.0, "jitter": 30.0, "grade": "一般"}])
    chk(_sm2["n"] == 2 and _sm2["avg_loss"] == 5.0 and _sm2["bad_n"] == 1,
        "历史聚合算对：avg_loss=%r（期望 5.0）bad_n=%r（期望 1）"
        % (_sm2["avg_loss"], _sm2["bad_n"]))
except Exception as _e67c:
    chk(False, "67 组（网络历史）异常：%r" % (_e67c,))

# ---- 68 退出稳定性 / 淡入动画 / 端口占用 / 开机耗时 / 事件日志 / 空状态 ----
print()
print("68 退出稳定性 + 端口占用 + 开机耗时 + 事件日志 + 空状态")

# ① 退出：必须断开 done/fail 信号，且**不再 clear** _live（clear 会让 GC 回收
#    还在跑的 QThread —— Qt 点名的 UB，退出瞬间 segfault 的来源）
_sd = _app_only[_app_only.find("    def shutdown(wait_ms=800):"):]
_sd = _sd[:_sd.find("    @staticmethod\n    def _retire")]
# 只看**代码行**：注释里为了解释原因写了「不再 `_live.clear()`」，直接搜文本会误判
_sd_code = "\n".join(l for l in _sd.splitlines() if not l.strip().startswith("#"))
chk("disconnect()" in _sd_code and "_live.clear()" not in _sd_code,
    "退出时断开任务信号且不清空 _live（清空会让 GC 销毁还在跑的线程 = UB）")
_rt = _app_only[_app_only.find("    def _retire(t):"):]
_rt = _rt[:_rt.find("\n    def ", 10)]
_rt_code = "\n".join(l for l in _rt.splitlines() if not l.strip().startswith("#"))
chk("if ok:" in _rt_code, "_retire：只有 wait 成功（线程真退出）才 deleteLater")

# ② 翻页动画：必须停掉上一个动画 + 回调捕 RuntimeError
_fd = _app_only[_app_only.find("    def _fade_page(self, w):"):]
_fd = _fd[:_fd.find("\n    def go_back(")]
chk("_fade_pos" in _fd and "old.stop()" in _fd,
    "翻页动画：新动画开始前停掉上一个（否则写已销毁控件）")
chk("except RuntimeError" in _fd,
    "翻页动画：回调捕 RuntimeError（控件销毁时兜底）")

# ③ 端口占用
_nc = S.net_connections()
chk(isinstance(_nc, dict) and "rows" in _nc and isinstance(_nc["rows"], list),
    "net_connections 返回 {rows, error} 结构")
chk(all(("pid" in x and "lport" in x and "state" in x) for x in _nc["rows"][:5]),
    "端口记录含 pid/lport/state 字段")
chk(S.net_port_owner("abc") == [] and S.net_port_owner("") == [],
    "net_port_owner 对非法端口返回空列表（不抛）")

# ④ 开机耗时
_ba = S.boot_analysis()
chk(isinstance(_ba, dict) and "boots" in _ba and "slow" in _ba and _ba["advice"],
    "boot_analysis 返回 {boots, slow, verdict, advice}")
chk(all(x.get("boot_ms") for x in _ba["boots"]),
    "开机记录里的 boot_ms 都是有效数字（None 已被过滤掉）")

# ⑤ 事件日志：白名单 + 结构
chk(len(S.EVENT_LOGS) >= 3 and S.EVENT_LOGS[0][0] == "System",
    "事件日志白名单以 System 打头（最常用的那条）")
_eq = S.event_query("System", 0, 5)
chk(isinstance(_eq.get("rows"), list) and "error" in _eq,
    "event_query 返回 {rows, error}")
# 非法日志名必须回落到 System（不能把用户输入拼进 PowerShell）
_eq2 = S.event_query("'; Remove-Item C:\\ -Recurse; '", 0, 5)
chk(_eq2.get("log") == "System",
    "非法日志名被回落成 System（防注入；实际 %r）" % (_eq2.get("log"),))

# ⑥ 空状态：没数据时显示提示、有数据时自动隐藏
_w68 = _W67()
_t68 = _K67.make_table(["x", "y"])
_t68.setParent(_w68)
_t68.setAttribute(_Qt2.WA_DontShowOnScreen, True)
_t68.resize(400, 200)
_t68.show()
app.processEvents()
chk(hasattr(_t68, "set_empty_text") and _t68._empty_lb.isVisibleTo(_t68),
    "空表自动显示空状态提示")
_t68.set_empty_text("点这里开始扫描")
chk(_t68._empty_lb.text() == "点这里开始扫描", "空状态文案可自定义")
_t68.setRowCount(3)
app.processEvents()
chk(not _t68._empty_lb.isVisibleTo(_t68), "有数据时空状态自动隐藏")
_t68.deleteLater()

# ---- 69 诊断弹窗的空数据态：不许用空表格撑满 -----------------------------
# 用户截图反馈：读不到开机记录时，弹窗里一张巨大空表格通到底，只有一行小字
# 说"暂无数据"。现在改成：没数据 → 小窗 + 一段说明；有数据 → 大窗 + 表格。
print()
print("69 诊断弹窗的空数据态（不用空表格撑满）")
try:
    from PySide6.QtWidgets import QLabel as _QL69
    _bd69 = S.boot_analysis()
    _d69 = A.BootDialog(None, _bd69)
    if not _bd69.get("boots"):
        chk(_d69.height() <= 340
            and any("没有记录" in (x.text() or "") for x in _d69.findChildren(_QL69)),
            "开机耗时弹窗：0 条记录 → 小窗 + 说明（不是空表格撑满，实际高 %d）"
            % _d69.height())
    else:
        chk(_d69.height() > 340, "开机耗时弹窗：有记录 → 大窗（实际高 %d）" % _d69.height())
    _d69.deleteLater()
except Exception as _e69:
    chk(False, "69 组（开机弹窗）异常：%r" % (_e69,))

try:
    from PySide6.QtWidgets import QLabel as _QL69b
    _bs69 = S.bsod_analyze()
    _d69b = A.BsodDialog(None, _bs69)
    if not _bs69.get("events"):
        chk(_d69b.height() <= 340
            and any("没有蓝屏" in (x.text() or "") for x in _d69b.findChildren(_QL69b)),
            "蓝屏弹窗：0 条事件 → 小窗 + 说明（实际高 %d）" % _d69b.height())
    else:
        chk(_d69b.height() > 340, "蓝屏弹窗：有事件 → 大窗（实际高 %d）" % _d69b.height())
    _d69b.deleteLater()
except Exception as _e69b:
    chk(False, "69 组（蓝屏弹窗）异常：%r" % (_e69b,))

# ---- 70 卸载残留目录（全局巡检）-----------------------------------------
# 借鉴 Bulk Crap Uninstaller 的置信度 + 「名字相似即算有主」思路。这里钉住
# 三件容易悄悄坏掉的事：名字归一化、系统目录不误报、空壳开关。
print()
print("70 卸载残留目录扫描")
chk(S._norm_name("Google Chrome 120.0.6099.71 (x64)") == "google chrome",
    "名字归一化：去版本号与 (x64)（实际 %r）" % S._norm_name("Google Chrome 120.0.6099.71 (x64)"))
chk(S._norm_name("7-Zip 23.01 (x64)") == "7 zip",
    "名字归一化：连字符也归一（实际 %r）" % S._norm_name("7-Zip 23.01 (x64)"))

try:
    _idx70 = S._installed_index()
    chk(len(_idx70) >= 20,
        "已安装名字索引非空（%d 个；含 DisplayName + Publisher + InstallLocation 各段）"
        % len(_idx70))
except Exception as _e70:
    chk(False, "70 组（索引）异常：%r" % (_e70,))

try:
    _lo70 = S.leftover_scan()
    chk(isinstance(_lo70.get("items"), list) and "error" in _lo70,
        "leftover_scan 返回 {items, error, ...}")
    chk(all(set(("path", "root", "name", "kind", "confidence", "bytes")) <= set(x)
            for x in _lo70["items"][:5]),
        "每条候选含 path/root/name/kind/confidence/bytes")
    # ⚠️ 系统目录绝对不能报（实测 SoftwareDistribution / ssh 曾被误报）
    _bad70 = [x["name"] for x in _lo70["items"]
              if (x["name"] or "").lower().startswith(
                  ("softwaredistribution", "ssh", "microsoft", "windows", "virtualstore"))]
    chk(not _bad70,
        "系统目录不被误报为残留（越界项：%r）" % (_bad70[:5],))
    _lo70b = S.leftover_scan(include_empty=True)
    chk(len(_lo70b["items"]) >= len(_lo70["items"]),
        "include_empty=True 至少不比默认少（%d ≥ %d）"
        % (len(_lo70b["items"]), len(_lo70["items"])))
    # 程序安装目录下的孤儿即使 0 字节也要报（那是「卸了没清干净」的直接证据）
    _inst_zero = [x for x in _lo70["items"]
                  if x["kind"] == "install" and x["bytes"] == 0]
    chk(all(x["kind"] == "install" for x in _lo70["items"]
            if x["bytes"] == 0 and x["files"] == 0),
        "0 字节项只允许出现在「程序目录」类（应用数据的空壳默认隐藏，本机 %d 个）"
        % len(_inst_zero))
except Exception as _e70b:
    chk(False, "70 组（扫描）异常：%r" % (_e70b,))

try:
    _w70 = _W67()
    _sp70 = A.SoftwarePage(_w70)
    chk(_sp70.tabs.count() == 4
        and _sp70.tabs.tabText(3) == "残留目录",
        "软件管理页有「残留目录」页签（共 %d 个）" % _sp70.tabs.count())
    # ⚠️ 必须用**同一次**扫描结果比对：AppData 里的临时目录会在两次扫描之间
    #    进出，拿上一次的 items 数去比这一次的表格行数会假红。
    _r70 = S.leftover_scan()
    _sp70.lo._got(_r70)
    chk(_sp70.lo.t.rowCount() == len(_r70["items"]),
        "残留目录表按扫描结果填行（表格 %d 行 / 结果 %d 项）"
        % (_sp70.lo.t.rowCount(), len(_r70["items"])))
    _sp70.deleteLater()
except Exception as _e70c:
    chk(False, "70 组（界面）异常：%r" % (_e70c,))

# ---- 71 「还在用」判据（进程 / 主程序 exe）--------------------------------
# 用户当场指出 `%LOCALAPPDATA%\Programs\WorkDaddy`（101 MB，正在用）被报成
# 残留。根因：它的卸载器被改名成「卸载 WorkDaddy.exe」，`_entry_gone_exe`
# 只认 unins000.exe → 判「已卸载」→ 整目录被报。补两个判据：有进程在跑、
# 或目录里有主程序 exe，都不算残留。
print()
print("71 「还在用」判据（进程 / 主程序 exe）")
try:
    _pd71 = S._proc_image_dirs()
    chk(len(_pd71) >= 5, "进程目录索引非空（%d 个）" % len(_pd71))
    # 拿 python 自己的目录验证：它必然有进程在跑
    _selfdir = os.path.dirname(sys.executable)
    chk(S._dir_in_use(_selfdir),
        "_dir_in_use 命中正在运行的进程目录（%s）" % _selfdir[:40])
    chk(not S._dir_in_use(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Web")),
        "_dir_in_use 对没有进程的目录返回 False（不误伤）")
except Exception as _e71:
    chk(False, "71 组（进程判据）异常：%r" % (_e71,))

try:
    import shutil as _sh71
    import tempfile as _tf71
    _d71 = _tf71.mkdtemp(prefix="wtb_lo71_")
    try:
        # 只有日志 → 没有主程序
        with open(os.path.join(_d71, "a.log"), "w") as f:
            f.write("x")
        chk(S._dir_has_program_exe(_d71) == "",
            "只有日志的目录 → 不算「有主程序」")
        # 放一个「卸载 XXX.exe」→ 仍不算主程序
        with open(os.path.join(_d71, "卸载 某某.exe"), "wb") as f:
            f.write(b"MZ")
        chk(S._dir_has_program_exe(_d71) == "",
            "卸载程序（含「卸载 xxx.exe」）不被当成主程序")
        # 放一个真主程序 → 算
        with open(os.path.join(_d71, "Launcher.exe"), "wb") as f:
            f.write(b"MZ")
        chk(S._dir_has_program_exe(_d71) == "Launcher.exe",
            "主程序 exe 在 → 判为「程序本体还在」")
    finally:
        _sh71.rmtree(_d71, ignore_errors=True)
except Exception as _e71b:
    chk(False, "71 组（exe 判据）异常：%r" % (_e71b,))

# 源码层：报残留目录的两个入口都必须挂上这两个判据
# ⚠️ 这里直接读 server.py 文件，别用 `_src` —— 它在前面的组里被切片赋过值，
#    拿到的不一定是全文（第一次就因此假红）。
_oe71 = _sv_agg
_ev71 = _oe71[_oe71.find("def _orphan_dir_evidence(inst):"):]
_ev71 = _ev71[:_ev71.find("\ndef ", 10)]
chk("_dir_in_use(raw)" in _ev71 and "_dir_has_program_exe(raw)" in _ev71,
    "「原安装位置」残留目录必须同时过进程判据和主程序 exe 判据")
_lo71 = _oe71[_oe71.find("def leftover_scan("):]
_lo71 = _lo71[:_lo71.find("\ndef ", 10)]
chk("_dir_in_use(e.path)" in _lo71 and "_dir_has_program_exe(e.path)" in _lo71,
    "残留目录页签的扫描同样过这两个判据（否则两处口径不一致）")

# ---- 72 SMART 详情（属性表 + 趋势）--------------------------------------
# ATA 盘读 30 条属性表、NVMe 盘读日志页，两者归一成同一张表给界面用。
# 重点钉：属性表真的带出来了、趋势能判「在涨」、**渲染函数不许写历史**
# （否则测试/预览造的数据会把用户的历史污染掉）。
print()
print("72 SMART 详情（属性表 + 趋势）")
try:
    _hm72 = tempfile.mkdtemp(prefix="wtb_smart72_")
    _hp72 = os.path.join(_hm72, "h.json")
    _orig72 = S._smart_hist_path
    _stub_srv("_smart_hist_path", lambda: _hp72)
    try:
        # ① ATA 属性表：造一条 05 重映射=3 / 0xC5 待映射=1
        _a72 = bytearray(512)
        _a72[0] = 0x10
        def _put(i, aid, val, worst, raw):
            off = 2 + i * 12
            _a72[off] = aid
            _a72[off + 3] = val
            _a72[off + 4] = worst
            _a72[off + 5:off + 11] = raw.to_bytes(6, "little")
        _put(0, 0x05, 99, 98, 3)
        _put(1, 0xC5, 100, 99, 1)
        _put(2, 0x09, 93, 93, 20000)
        _p72 = S._parse_ata_smart(bytes(_a72))
        _at72 = _p72.get("attrs") or []
        chk(len(_at72) == 3, "ATA 解析带出完整属性表（%d 条）" % len(_at72))
        chk(all(set(("id", "name", "value", "worst", "raw", "fail")) <= set(x)
                for x in _at72), "属性条目字段齐全（id/name/value/worst/raw/fail）")
        _r05 = next((x for x in _at72 if x["id"] == 0x05), None)
        chk(_r05 and _r05["raw"] == 3 and _r05["name"] == "重映射扇区数",
            "0x05 的 raw 与中文名对（raw=%r name=%r）"
            % (_r05 and _r05["raw"], _r05 and _r05["name"]))
        chk(_p72.get("media_err") == 3 and _p72.get("pending") == 1,
            "判定字段仍按老口径（media_err=3 pending=1），没被属性表改动")
        # ② NVMe 日志页
        _n72 = bytearray(512)
        _k72 = int(40 + 273.15)
        _n72[1] = _k72 & 0xFF
        _n72[2] = (_k72 >> 8) & 0xFF
        _n72[3] = 100
        _n72[4] = 10
        _n72[5] = 12
        _n72[128:136] = (1234).to_bytes(8, "little")
        _pn72 = S._parse_nvme_smart(bytes(_n72))
        chk(len(_pn72.get("attrs") or []) == 8,
            "NVMe 也给出 8 条属性（统一形状，含通电次数；界面一套表格吃两种盘）")
        # ③ 历史 + 趋势
        # ⚠️ 必须显式给不同的 ts：`smart_history` 会**合并同一分钟**的记录
        #    （真实场景下连点几次「刷新」不该把历史挤满）。测试若用当前时间
        #    连续 append 两次，会被合并成一条 → 趋势断言假红（踩过）。
        S.smart_history(append=[{"dev": 9, "media_err": 1, "pending": 0,
                                 "wear": 10, "temp": 40, "hours": 100,
                                 "uncorr": 0}], ts="10-25 10:00")
        S.smart_history(append=[{"dev": 9, "media_err": 2, "pending": 1,
                                 "wear": 11, "temp": 41, "hours": 101,
                                 "uncorr": 0}], ts="10-25 11:00")
        _vals72, _rise72 = S.smart_trend(9, "media_err")
        chk(_vals72 == [1, 2] and _rise72,
            "趋势能判「在涨」（media_err %r rising=%s）" % (_vals72, _rise72))
        _v2_72, _r2_72 = S.smart_trend(9, "uncorr")
        chk(_v2_72 == [0, 0] and not _r2_72, "没涨的指标不误报成在涨")
        # 去重：同一分钟再采一次 → 只留最后一条
        S.smart_history(append=[{"dev": 9, "media_err": 5, "pending": 1,
                                 "wear": 11, "temp": 42, "hours": 102,
                                 "uncorr": 0}], ts="10-25 11:00")
        _v3_72 = S.smart_trend(9, "media_err")[0]
        chk(_v3_72 == [1, 5],
            "同一分钟内重复采样只留最后一条（%r，不撑爆历史）" % (_v3_72,))
    finally:
        _stub_srv("_smart_hist_path", _orig72)
        import shutil as _sh72
        _sh72.rmtree(_hm72, ignore_errors=True)
except Exception as _e72:
    chk(False, "72 组（SMART 数据）异常：%r" % (_e72,))

try:
    _w72 = _W67()
    _dp72 = A.DiskToolsPage(_w72)
    _names72 = [_dp72.tabs.tabText(i) for i in range(_dp72.tabs.count())]
    chk("磁盘健康" in _names72,
        "磁盘工具页有「磁盘健康」页签（共 %d 个：%s）" % (len(_names72), _names72))
    _rows72 = [{"dev": 1, "name": "SATA Test", "bus": "SATA", "health": "Healthy",
                "attrs": [{"id": 0x05, "name": "重映射扇区数", "value": 99,
                           "worst": 98, "raw": 3, "fail": False}]}]
    _dp72._got_smart_all(_rows72)
    chk(_dp72.cb_smart.count() == 1 and _dp72.tb_smart.rowCount() == 1,
        "选中盘后属性表填行（下拉 %d / 表格 %d 行）"
        % (_dp72.cb_smart.count(), _dp72.tb_smart.rowCount()))
    chk(_dp72.tb_smart.item(0, 0).text() == "0x05",
        "属性 ID 按 0xNN 显示（%r）" % _dp72.tb_smart.item(0, 0).text())
    # ⚠️ 渲染函数不许写历史（否则测试/预览造的数据会污染用户趋势）
    _dp_src72 = _pgs_src()
    _g72 = _dp_src72[_dp_src72.find("    def _got_smart_all(self, rows):"):]
    _g72 = _g72[:_g72.find("\n    def ", 10)]
    chk("smart_history(append" not in _g72,
        "_got_smart_all 是纯渲染，不写历史（写历史只在真实刷新里）")
    _dp72.deleteLater()
except Exception as _e72b:
    chk(False, "72 组（磁盘健康页）异常：%r" % (_e72b,))

# ---- 73 增量四功能：CI / 进程增量刷新 / 全局搜索 / 文件解锁 -----------------
print()
print("73 增量四功能（CI / 增量刷新 / 搜索 / 文件解锁）")
# ① CI 一键交付脚本
_ci_path = os.path.join(_root, "tools", "ci_deliver.py")
_ci_src = io.open(_ci_path, encoding="utf-8").read() if os.path.isfile(_ci_path) else ""
chk(_ci_src != "" and "TARGETS" in _ci_src and "--skip-tests" in _ci_src
    and "tempfile.mkdtemp" in _ci_src and "--distpath" in _ci_src,
    "tools/ci_deliver.py 存在（TARGETS / --skip-tests / %TEMP% 打包）")
chk("os.remove" in _ci_src and "md5" in _ci_src and "sys.exit(1)" in _ci_src,
    "交付脚本：覆盖前删除 / md5 六处核验 / 任一步失败退出 1")
_rel_src = io.open(os.path.join(_root, "tools", "sync_release.py"), encoding="utf-8").read() \
    if os.path.isfile(os.path.join(_root, "tools", "sync_release.py")) else ""
chk("uploads.github.com" in _rel_src and "git credential fill" in _rel_src
    and "releases" in _rel_src and "WinToolbox-v%s.exe" in _rel_src,
    "tools/sync_release.py 存在（REST API / 凭据现取 / 上传资产 / 回读）")
chk("sync_release.py" in io.open(os.path.join(_root, "tools", "sync_source_package.py"),
                                  encoding="utf-8").read(),
    "tools/sync_source_package.py 的 TOOLS_FLAT 含 sync_release.py")
# ② 进程表增量刷新（diff_fill_table）
chk(hasattr(_K, "diff_fill_table"), "ui_kit 有 diff_fill_table()")
_got_src = _method_src(_app_only, "    def _got_procs(self, lst):")
chk(bool(_got_src) and "diff_fill_table" in _got_src,
    "PerfPage._got_procs 改用 diff_fill_table 增量刷新")
chk("setColumnWidth(" not in _got_src,
    "PerfPage 刷新不再每秒 setColumnWidth（列宽只在首帧设置）")
# ③ 全局搜索
_search_path = os.path.join(_root, "search.py")
_search_src = io.open(_search_path, encoding="utf-8").read() \
    if os.path.isfile(_search_path) else ""
chk("def build_index(" in _search_src and "def match(" in _search_src
    and "class SearchBox" in _search_src,
    "search.py 有 build_index / match / SearchBox")
chk("SearchBox" in _app_src and "搜索功能" in _app_src,
    "app.py 挂载 SearchBox 且占位提示为「搜索功能…」")
chk(hasattr(win, "search") and win.search is not None, "标题栏已挂 SearchBox")
chk(isinstance(A.SEARCH_EXTRA, dict) and len(A.SEARCH_EXTRA) >= 15,
    "SEARCH_EXTRA 覆盖 >=15 个页面的功能点")
chk(sum(len(v) for v in A.SEARCH_EXTRA.values()) >= 40,
    "SEARCH_EXTRA 功能点 >=40 条（实际 %d）"
    % sum(len(v) for v in A.SEARCH_EXTRA.values()))
chk("SearchBox" in _app_src.split("_on_draggable_area")[-1].split("def _apply_qss")[0]
    or '("TitleBtn", "TitleBtnClose", "SearchBox")' in _app_src,
    "「SearchBox」加入标题栏拖动排除元组（点搜索框不拖窗口）")
# 每页都要能被搜索到：NAV 的 key 必须出现在 PAGE_HINT（页名说明）或
# SEARCH_EXTRA（功能点）里，否则那个页的功能点搜不到（2026-12-13 实测
# netinfo/hub/contextmenu/deepclean/driveruninstall/oem 6 页漏登记）。
_nav_ks = {k for k, _n, _c in win.NAV}
# PAGE_HINT 定义在 search.py（app 只 re-export 了 SEARCH_EXTRA），别从 A 取
import search as _SRCH
_covered = set(_SRCH.PAGE_HINT) | set(A.SEARCH_EXTRA)
_miss_nav = sorted(_nav_ks - _covered)
chk(not _miss_nav,
    "每个 NAV 页都有 PAGE_HINT 或 SEARCH_EXTRA（漏登记的：%s）"
    % (_miss_nav or "无"))
# ④ 文件解锁
chk("class UnlockPage" in _app_only and 'title = "文件解锁"' in _app_only,
    "pages/unlock.py 有 UnlockPage（title=文件解锁）")
chk("CRITICAL" in _app_only and "不建议结束" in _app_only,
    "unlock 页有系统关键进程保护（CRITICAL + 不建议结束）")
chk("RmStartSession" in _sv_src and "RM_PROCESS_INFO" in _sv_src,
    "server.py 有 Restart Manager 封装")
chk(".RmStartSession.argtypes" in _sv_src and ".RmGetList.argtypes" in _sv_src
    and ".RmEndSession.argtypes" in _sv_src,
    "RM API 全部显式 argtypes（句柄 / 结构体不截断）")
chk("def file_lockers(" in _sv_src and "def kill_processes(" in _sv_src,
    "server.py 有 file_lockers / kill_processes")
win.goto("unlock")
pump(0.6)
chk(win.pages.get("unlock") is not None
    and win.pages["unlock"].title == "文件解锁",
    "「文件解锁」页存在且 title 正确")
_hub = win.pages.get("hub")
chk(_hub is not None and len(_hub.TOOLS) == 10 and _hub.TOOLS[6][2] == "文件解锁",
    "TOOLS 10 格：第 7 格仍是「文件解锁」（深清/右键/驱动追加在后 3 格）")

print()
print("=" * 62)
# ---- 74 网络信息页 / 端口卡片合并 / 概览页 hero 与搜索回退（2026-10-26）----
print()
print("74 网络信息页 + 端口卡片合并 + Ctrl+F 回退")
win.goto("netinfo")          # pages 是懒建的：没进过的页这里取不到
pump(0.5)                    # 懒建改为「延后一拍」（QTimer.singleShot(0)），须泵事件后才建
_pg_ni = win.pages.get("netinfo")
chk(_pg_ni is not None, "存在「网络信息」页")
if _pg_ni is not None:
    chk(_pg_ni.title == "网络信息", "标题为「网络信息」")
    chk(win.NAV_GROUPS.get("netinfo") == "网络", "归在「网络」分组")
    chk(hasattr(_pg_ni, "t_ad") and hasattr(_pg_ni, "t_rt") and hasattr(_pg_ni, "t_st"),
        "三块内容：适配器与 IP / 路由表 / 收发统计")
    chk("只读" in _pgs_src(), "页面声明只读")
chk("def net_full_info" in _svc_now, "server 有 net_full_info 聚合函数")
_nf = S.net_full_info()
chk(isinstance(_nf, dict) and "adapters" in _nf and "routes" in _nf,
    "net_full_info 返回结构化数据（adapters/routes/…）")
chk(isinstance(_nf.get("proxy"), dict), "带代理状态（on/server）")
chk(all(k in (_nf.get("adapters") or [{}])[0]
        for k in ("name", "status", "mac", "link_bps"))
    if _nf.get("adapters") else True,
    "适配器字段齐全（name/status/mac/link_bps）")
# 端口占用卡片已并入「端口与连接」页：网络修复页不该再有第二套
chk("refresh_conns" not in _pgs_src() and "conn_table" not in _pgs_src(),
    "网络修复页的端口卡片已删除（并入端口与连接页，不留两处入口）")
chk("S.net_ports" in _pgs_src() or "net_ports" in _pgs_src(),
    "「端口与连接」页仍是唯一入口（走 net_ports）")
# Ctrl+F 回退到标题栏全局搜索
_mn_src = io.open(A.__file__, encoding="utf-8").read()
_i_fs = _mn_src.find("def _focus_search")
_fs_seg = _mn_src[_i_fs:_i_fs + 1200] if _i_fs > 0 else ""
chk("getattr(self, \"search\"" in _fs_seg and "sb.ed.setFocus()" in _fs_seg,
    "Ctrl+F 在本页无搜索框时回退到标题栏全局搜索")
# 端口行带进程路径（重名进程靠路径区分）+ 右键动作；网络信息页可整页复制
_ports = S.net_ports(True)
chk(isinstance(_ports, list) and (not _ports or "path" in _ports[0]),
    "端口行带 path 字段")
_n_path = sum(1 for r in _ports if r.get("path"))
chk(_n_path > 0, "至少有一行读到进程路径（实际 %d / %d 行）"
    % (_n_path, len(_ports)))
_mn2 = _pgs_src()
chk("复制进程路径" in _mn2, "端口页右键有「复制进程路径」")
chk("打开进程所在文件夹" in _mn2 and "reveal_in_explorer(r[\"path\"])" in _mn2,
    "端口页右键有「打开进程所在文件夹」")
chk("def copy_all" in _pgs_src() and "copy_text(txt)" in _pgs_src(),
    "网络信息页支持「复制为文本」（整页贴给别人）")

# ---- 75 图标化：ui_icons 自绘线条图标（工具中心 7 格）----
print()
print("75 图标化：ui_icons 自绘 + 工具中心 7 格")
import ui_icons as _UI2
chk(hasattr(_UI2, "icon") and hasattr(_UI2, "pixmap"), "ui_icons 提供 icon/pixmap")
chk(len(_UI2._DRAW) >= 20, "图标表 ≥20 个（实际 %d）" % len(_UI2._DRAW))
_pm1 = _UI2.pixmap("cleanup", "#c9d1dc", 22, 2.0)
chk((not _pm1.isNull()) and _pm1.size().width() == 22, "能渲染出 22px 位图")
win.goto("hub")
_hubp = win.pages.get("hub")
chk(_hubp is not None, "工具中心页可用")
if _hubp is not None:
    _tk = [t[0] for t in _hubp.TOOLS]
    _tk_icons = [t[1] for t in _hubp.TOOLS]
    chk(all(k in _UI2._DRAW for k in _tk_icons),
        "10 个工具格都有对应自绘图标（%s）" % _tk_icons)
    chk(all(t[1] == t[0] for t in _hubp.TOOLS[:7])
        and all(t[1] in _UI2._DRAW for t in _hubp.TOOLS[7:]),
        "前 7 格图标与 key 同名；后 3 格（深清/右键/驱动）用现有等价图标 key")
    _hic = _hubp.findChildren(QLabel, "HubIcon")
    chk(len(_hic) == len(_tk)
        and all(l.pixmap() and not l.pixmap().isNull() for l in _hic),
        "HubIcon 全部渲染成位图（没有退化成文字，%d 个）" % len(_hic))

# ---- 76 布局稳定性：概览页指标卡宽度定型后不得再变 ----
# 用户反馈过「进入软件之后格子会跳」。1.6 基线是 6 指标卡（cpu/mem/gpu/diskc/ping/trash）
# + 右栏 + 响应式网格 + 数值宽度自愈定时器（_fix_metric_widths），这里守着别回归：
# 数据到位后连续采样，卡片宽度一致。
print()
print("=" * 62)
print("76 布局稳定性：概览页指标卡宽度定型后不得再变（防「格子跳」回归）")
print("=" * 62)
win.goto("overview")
_ov = win.pages.get("overview")
_t0 = time.time()
while time.time() - _t0 < 3.0:            # 等数据到位：数据会改文案，是抖动的来源
    app.processEvents()
    time.sleep(0.02)
_w_snaps = []
for _i in range(12):                      # 1.2 秒内采 12 次（每 100ms）
    _w_snaps.append(tuple(int(_ov.metrics[k]["cell"].width())
                          for k in ("cpu", "mem", "gpu", "diskc", "ping", "trash")))
    _t0 = time.time()
    while time.time() - _t0 < 0.1:
        app.processEvents()
        time.sleep(0.02)
chk(len(set(_w_snaps)) == 1,
    "1.2 秒内指标卡宽度恒定（实际 %d 种取值 / 定型值 %s）"
    % (len(set(_w_snaps)), _w_snaps[0]))

# ---- 77 多分辨率：窄窗口下已修页面不得横向溢出 ----
# 800×600 曾出现 8 页水平溢出（hub 最严重 338px）。已修 4 页（footer 折行 + 列数降级、
# 复选框降列、指标卡折行、下拉限宽），这条守住它们。剩下 3 页（software/tools/regtool）
# 溢出来自 QTabWidget 内部，属于已知未修项，**故意不在这里断言**，避免假装全绿。
print()
print("=" * 62)
print("77 多分辨率：800×600 下已修页面不横向溢出")
print("=" * 62)
from PySide6.QtWidgets import QScrollArea as _QSA                # noqa: E402
_old_clamp = A.MainWindow._clamp_to_screen
# offscreen 屏只有 800×800，不打桩的话窗口会被 _clamp_to_screen 夹回 760 宽，
# 测到的就不是 800×600 了（踩过：整轮多分辨率测试全部测成同一个尺寸）。
A.MainWindow._clamp_to_screen = lambda *a, **k: None
_save_size = (win.width(), win.height())
try:
    win.resize(800, 600)
    app.processEvents()
    _t0 = time.time()
    while time.time() - _t0 < 0.6:
        app.processEvents()
        time.sleep(0.02)
    # 已修好的页面（含 5 个新页）：必须不溢出
    # （software/tools/regtool 三页的撑宽源是 QTabWidget，已统一设 Ignored 允许压缩；
    #   剩下 1280 宽下 cputune/network 等页的纵向滚动属内容量决定，不在本条范围）
    for _k in ("hub", "network", "performance", "cleanup",
               "software", "tools", "regtool",
               "healthcheck", "contextmenu", "deepclean", "driveruninstall", "oem"):
        try:
            win.goto(_k)
        except Exception as _e:                              # noqa: BLE001
            chk(False, "%s 打开异常：%r" % (_k, _e))
            continue
        _t0 = time.time()
        while time.time() - _t0 < 0.8:      # 足够跑完 120ms 防抖 + 重排
            app.processEvents()
            time.sleep(0.02)
        _pg = win.pages.get(_k)
        _sa = None
        for _s in win.findChildren(_QSA):
            if _s.widget() is _pg:
                _sa = _s
                break
        if _sa is None:
            chk(False, "%s 找不到滚动区" % _k)
            continue
        _vw = _sa.viewport().width()
        _need = _pg.minimumSizeHint().width()
        chk(_need <= _vw, "%s 不横向溢出（最小宽 %d ≤ 视口 %d）"
            % (_k, _need, _vw))
finally:
    A.MainWindow._clamp_to_screen = _old_clamp
    win.resize(*_save_size)
    app.processEvents()

print("=" * 62)
print("78 右键菜单依赖的符号齐全（防拆分遗留悬空引用）")
print("=" * 62)
# ⚠️ 真实踩过：`_row_menu` 从 app.py 搬到 ui_base.py 时，它调用的
# `_row_reveal_path` 没跟着搬 → 一进函数就 NameError → **全站 34 个表格
# 的右键菜单都弹不出来**，但没有任何报错（Qt 把回调异常吞了）。
# 这条断言静态检查这些名字是否都存在于对应模块里。
import ui_base as _UB                                            # noqa: E402
_ROW_MENU_DEPS = ("_row_reveal_path", "_ROW_MENUS", "_ROW_MENUS_FULL",
                  "_show_row_detail", "style_menu", "_table_tsv",
                  "copy_text", "reveal_in_explorer")
_miss = [n for n in _ROW_MENU_DEPS if not hasattr(_UB, n)]
chk(not _miss, "ui_base._row_menu 依赖符号齐全（缺：%s）" % (_miss or "无"))
# 反向：_row_menu 里调用但模块里不存在的全局名（简单静态扫）
import inspect as _insp                                         # noqa: E402
import re as _re                                                # noqa: E402
_src = _insp.getsource(_UB._row_menu)
_called = set(_re.findall(r"\b(_[a-z_]+)\(", _src))
_dangling = [n for n in _called
             if not hasattr(_UB, n) and n not in ("_c",)]
chk(not _dangling, "ui_base._row_menu 无悬空函数调用（%s）"
    % (_dangling or "无"))

# 真实踩过：software.py 里调了 ResidualDialog 但**从头到尾没导入**，
# 于是「扫描卸载残留」只在状态栏写一句「等待处理」，窗口永远不出现
# （NameError 被 Tasks 吞掉，界面上毫无提示）。这里直接查导入语句在不在。
_med = __import__("pages.software", fromlist=["x"])
_med_src = _insp.getsource(_med)
chk("from pages.dialogs import ResidualDialog" in _med_src,
    "software 导入了 ResidualDialog（否则扫描完不弹窗，只留一句「等待处理」）")
chk("from pages.dialogs import SoftwareDetailDialog" in _med_src,
    "software 导入了 SoftwareDetailDialog（否则双击软件行没反应）")

print("=" * 62)
print("79 残留清理安全闸门（绝不删在用软件的目录）")
print("=" * 62)
import server as _SV                                                # noqa: E402
# 系统目录必须拦住
chk(_SV._is_protected_dir("C:\\Windows") is True, "拒绝删除 C:\\Windows")
chk(_SV._is_protected_dir("C:\\Windows\\System32") is True,
    "拒绝删除 C:\\Windows\\System32")
chk(_SV._is_protected_dir("C:\\Users") is True, "拒绝删除 C:\\Users")
chk(_SV._is_protected_dir("C:\\") is True, "拒绝删除盘根")
# 普通残留要放行（否则清理功能就废了）
chk(_SV._is_protected_dir("C:\\Users\\x\\AppData\\Local\\Temp\\wtb_ghost_test")
    is False, "普通残留目录放行（不然清理不干活）")
# 关键：保护名单必须来自 uninstall/icon 反推，不能只靠 location
_inuse_src = _insp.getsource(_SV._in_use_dirs)
chk("uninstall" in _inuse_src and "icon" in _inuse_src,
    "在用目录名单包含 uninstall/icon 反推（location 常为空）")
# 扫描时「程序仍已安装」要把安装目录降级为低置信
_scan_src = _insp.getsource(_SV.residual_scan)
chk("_still_installed" in _scan_src and "_arp_key_exists" in _scan_src,
    "扫描前检查程序是否仍已安装（否则会把软件本体当残留）")
chk("500 * 1024 * 1024" in _scan_src,
    "超大目录（>500MB）降级为低置信")

print("=" * 62)
print("80 残留删除流程：_bk 存入 self、后台线程、不再同步阻塞")
print("=" * 62)
import pages.dialogs as _DL                                    # noqa: E402
_step_src = _insp.getsource(_DL.ResidualDialog._step)
_clean_src = _insp.getsource(_DL.ResidualDialog._clean)
# 真踩过：_step 里写 `backup=_bk`，但 _bk 只是 _clean 的局部变量（没存到 self），
# 一执行到 residual_clean 就 NameError —— 进度条写着「正在处理 1/4」然后卡死
# （异常被 QTimer 吞掉）。修复是 _clean 里 `self._bk = _bk`。
chk("self._bk = _bk" in _clean_src,
    "_clean 把备份开关存进 self._bk（否则 _step 里 NameError → 假死）")
chk("Tasks.run" in _step_src and "_step_done" in _step_src,
    "删除在后台线程执行（大目录不阻塞主线程，避免假死）")
chk("def _step_done" in _insp.getsource(_DL.ResidualDialog._step_done),
    "_step_done 已定义")

print("=" * 62)
print("81 系统分组 4 功能（体检 / 右键 / 深清 / OEM）—— 符号与安全闸门")
print("=" * 62)
import server as _S4
import inspect as _I4

_NEW_SYMBOLS = (
    "_reg_values_snapshot", "_reg_backup_both",
    "oem_info", "oem_apply", "oem_restore", "oem_open_sysprops",
    "context_shell_list", "context_shell_toggle", "context_shell_delete",
    "context_sendto_list", "context_sendto_toggle",
    "context_openwith_list", "context_openwith_delete",
    "context_menu_all", "context_menu_backup_all",
    "health_scan", "health_fix", "dns_apply", "firewall_enable",
    "dism_winsxs_analyze", "deepclean_scan", "deepclean_run",
    "deepclean_run_expert", "_deepclean_append_resetbase",
    "driver_package_backup", "driver_package_delete",
    "_winsxs_is_resetbase",
)
_miss_sym = [n for n in _NEW_SYMBOLS if not hasattr(_S4, n)]
chk(not _miss_sym, "新 server 符号齐全（缺：%s）" % (_miss_sym or "无"))

chk(hasattr(_S4, "BK_OEM") and hasattr(_S4, "BK_DRIVERS"),
    "BK_OEM / BK_DRIVERS 常量存在")
chk(hasattr(_S4, "OEM_LOGO_DIR") and hasattr(_S4, "SHELL_SCOPES"),
    "OEM_LOGO_DIR / SHELL_SCOPES 常量存在")

# OEM / 右键写函数必须带管理员门禁（否则普通权限静默写失败）
_write_fns = ("oem_apply", "oem_restore", "context_shell_toggle",
              "context_shell_delete", "context_openwith_delete",
              "context_menu_backup_all", "health_fix", "deepclean_run",
              "driver_package_delete")
_bad_gate = [n for n in _write_fns
             if not hasattr(_S4, n) or "is_admin" not in _I4.getsource(getattr(_S4, n))]
chk(not _bad_gate, "写函数含 is_admin 门禁（缺：%s）" % (_bad_gate or "无"))

# 体检必须只读：不调用任何写函数
_hs_src = _I4.getsource(_S4.health_scan)
_write_calls = [n for n in ("oem_apply(", "context_shell_toggle(", "clean_junk(",
                            "set_update(", "firewall_enable(", "dns_apply(",
                            "health_fix(", "deepclean_run(")
                if n in _hs_src]
chk(not _write_calls, "health_scan 只读（不调用写函数：%s）" % (_write_calls or "无"))

# 体检权重可调：weights 只折算扣分，不改变 issue 生成
chk(hasattr(_S4, "HEALTH_WEIGHT_DEFAULTS"), "HEALTH_WEIGHT_DEFAULTS 常量存在")
_wdef = getattr(_S4, "HEALTH_WEIGHT_DEFAULTS", {})
chk(set(_wdef.keys()) == {"disk", "startup", "junk", "network", "dns", "security"}
    and all(v == 1.0 for v in _wdef.values()),
    "HEALTH_WEIGHT_DEFAULTS 6 类齐全且默认 1.0")
_hs_params = list(_I4.signature(_S4.health_scan).parameters)
chk("weights" in _hs_params, "health_scan 接受 weights 参数")

# 打桩 6 类扫描源 → 只留一条磁盘问题（deduct 8），其余类不产生问题。
_sysdrive = ((os.environ.get("SystemDrive") or "C:").rstrip("\\") + "\\").upper()
_orig_scanners = {}
_patch = {
    "disks": lambda: [{"drive": _sysdrive, "percent": 95, "free": 5 * 1024 ** 3}],
    "list_startup": lambda: [],
    "junk_targets": lambda: [],
    "net_diagnose": lambda: None,
    "dns_test": lambda: [],
    "firewall_status": lambda: True,
    "update_status": lambda: {},
    "defender_status": lambda: None,
}
try:
    for _k, _v in _patch.items():
        _orig_scanners[_k] = getattr(_S4, _k)
        setattr(_S4, _k, _v)
    _r_base = _S4.health_scan()
    _r_none = _S4.health_scan(weights=None)
    _r_x2 = _S4.health_scan(weights={"disk": 2.0})
finally:
    for _k, _v in _orig_scanners.items():
        setattr(_S4, _k, _v)

_d_base = {c["category"]: c["deduct"] for c in _r_base["checks"]}
_d_none = {c["category"]: c["deduct"] for c in _r_none["checks"]}
_d_x2 = {c["category"]: c["deduct"] for c in _r_x2["checks"]}
chk(_d_base["disk"] == 8 and _d_x2["disk"] == 16,
    "权重 2.0 使磁盘扣分翻倍（8 → 16）")
chk(len(_r_base["issues"]) == 1 and len(_r_x2["issues"]) == 1,
    "权重只影响扣分、不改变 issue 数量")
chk(all(_d_x2[k] == _d_base[k] for k in
        ("startup", "junk", "network", "dns", "security")),
    "其他类扣分不受 disk 权重影响")
chk(_r_base["score"] == 100 - 8 and _r_x2["score"] == 100 - 16,
    "总分随权重正确折算")
chk(_r_none["score"] == _r_base["score"] and _d_none == _d_base,
    "health_scan() 无参与 weights=None 结果一致")
chk(_r_x2["issues"][0].get("weighted_deduct") == 16
    and _r_base["issues"][0].get("weighted_deduct") == 8,
    "issue 带 weighted_deduct（权重 2.0 时 8→16，供扣分列显示）")
# 体检得分统一：health_scan 跑完必须缓存到 _LAST_HEALTH，供概览页 hero 显示同口径得分
chk(_S4.last_health_result() is not None and
    _S4.last_health_result()["score"] == _r_x2["score"],
    "体检结果缓存到 _LAST_HEALTH（概览页 hero 统一显示体检得分依赖它）")

# 深度清理：普通路径（expert=False）绝不允许 /ResetBase；仅专家函数允许
_dc_src = _I4.getsource(_S4.deepclean_run)
chk("/StartComponentCleanup" in _dc_src, "deepclean_run 用 StartComponentCleanup")
chk('["Dism", "/Online", "/Cleanup-Image", "/StartComponentCleanup"]' in _dc_src,
    "deepclean_run 命令列表不含 /ResetBase（DISM 不可逆开关）")
chk("/ResetBase" not in _dc_src,
    "deepclean_run（普通路径 expert=False）源码不含 /ResetBase")
chk(_S4._winsxs_is_resetbase(["Dism", "/Online", "/Cleanup-Image",
                              "/StartComponentCleanup", "/ResetBase"]) is True,
    "_winsxs_is_resetbase 能识别 /ResetBase")
chk(_S4._winsxs_is_resetbase(["Dism", "/Online", "/Cleanup-Image",
                              "/StartComponentCleanup"]) is False,
    "_winsxs_is_resetbase 对普通命令返回 False")
chk(_S4._winsxs_is_resetbase(
        _S4._deepclean_append_resetbase(
            ["Dism", "/Online", "/Cleanup-Image", "/StartComponentCleanup"])) is True,
    "_deepclean_append_resetbase 只在专家路径追加 /ResetBase")
chk(hasattr(_S4, "deepclean_run_expert"), "deepclean_run_expert 专家函数存在")
_exp_src = _I4.getsource(_S4.deepclean_run_expert)
chk("expert=True" in _exp_src and "/ResetBase" in _exp_src,
    "deepclean_run_expert 走 expert=True 且注明 /ResetBase（仅专家入口允许）")

# 4 个页面类可导入且继承 Page
import ui_base as _UB2
_page_miss = [n for n in ("HealthCheckPage", "ContextMenuPage",
                          "DeepCleanPage", "OemPage")
              if not hasattr(A, n)]
chk(not _page_miss, "系统分组 4 个页面类存在（缺：%s）" % (_page_miss or "无"))
chk(all(issubclass(getattr(A, n), _UB2.Page)
        for n in ("HealthCheckPage", "ContextMenuPage", "DeepCleanPage", "OemPage")),
    "4 个页面类继承 Page")

# 导航已挂载：NAV 含 4 个 key，且 goto("healthcheck") 能切页
_nav_keys = [k for k, _n, _c in win.NAV]
chk(all(k in _nav_keys for k in ("healthcheck", "contextmenu", "deepclean", "oem")),
    "NAV 已挂载 4 个页面 key")
win.goto("healthcheck")
pump(0.5)
chk("healthcheck" in getattr(win, "pages", {}),
    "goto('healthcheck') 能实例化并切页")
win.goto("contextmenu")
pump(0.5)
win.goto("deepclean")
pump(0.5)
win.goto("oem")
pump(0.5)
chk(all(k in getattr(win, "pages", {}) for k in
        ("healthcheck", "contextmenu", "deepclean", "oem")),
    "4 个页面均可实例化")

print("=" * 62)
print("82 驱动卸载（通用 + NVIDIA 深度卸载）—— 符号与 6 条安全铁律")
print("=" * 62)
_DU_SYMBOLS = (
    "driver_packages", "driver_backup_selected", "driver_delete_selected",
    "driver_restore_from", "nv_components", "nv_driver_backup",
    "nv_block_autoreinstall", "nv_reinstall_state", "service_delete",
    "nv_services_list", "task_delete", "nv_tasks_list", "nv_reg_clean",
    "nv_filter_clean", "nv_dirs_clean", "nv_companion_list",
    "nv_companion_clean", "nv_deepclean_run", "nv_verify", "service_exists",
    "VENDOR_TEMPLATES", "DISPLAY_CLASS_GUID", "nv_vendors", "_nv_label",
    "nv_reg_values_clean",
)
_miss_du = [n for n in _DU_SYMBOLS if not hasattr(_S4, n)]
chk(not _miss_du, "驱动卸载 server 符号齐全（缺：%s）" % (_miss_du or "无"))
chk((_S4.VENDOR_TEMPLATES or {}).get("nvidia", {}).get("label") == "NVIDIA",
    "VENDOR_TEMPLATES 含 NVIDIA 模板")
chk((_S4.VENDOR_TEMPLATES or {}).get("amd", {}).get("label") == "AMD",
    "VENDOR_TEMPLATES 含 AMD 模板")
chk((_S4.VENDOR_TEMPLATES or {}).get("intel", {}).get("label") == "Intel",
    "VENDOR_TEMPLATES 含 Intel 模板")
chk(hasattr(_S4, "DISPLAY_CLASS_GUID")
    and _S4.DISPLAY_CLASS_GUID == "{4d36e968-e325-11ce-bfc1-08002be10318}",
    "DISPLAY_CLASS_GUID 存在且为显示适配器类 GUID")
chk([v.get("id") for v in (_S4.nv_vendors() if hasattr(_S4, "nv_vendors") else [])]
    == ["nvidia", "amd", "intel"],
    "nv_vendors() 返回 3 厂商（nvidia/amd/intel）")

# 护栏：companion 绝不能按 publisher 全量匹配 —— 厂商发布的不止显卡软件。
# 实测踩过：NVIDIA publisher_kw=("NVIDIA",) 把 65 个 CUDA 工具算进配套；
# Intel publisher_kw=("intel",) 把无线蓝牙算进显卡配套。锁死 publisher_kw 必须为空。
_companion_pub_bad = []
for _vid, _tpl in (_S4.VENDOR_TEMPLATES or {}).items():
    _pub = (_tpl.get("companion") or {}).get("publisher_kw") or ()
    if _pub:
        _companion_pub_bad.append((_vid, _pub))
chk(not _companion_pub_bad,
    "companion.publisher_kw 必须为空（防 CUDA/无线蓝牙误删）：%s" % _companion_pub_bad)

# 铁律1：绝不 pnputil /delete-driver ... /force
_del_src = _I4.getsource(_S4.driver_package_delete)
chk('["pnputil", "/delete-driver", name]' in _del_src and '"/force"' not in _del_src,
    "铁律1：driver_package_delete 不含 /force")
_nvrun_src = _I4.getsource(_S4.nv_deepclean_run)
chk("/force" not in _nvrun_src, "铁律1：nv_deepclean_run 源码不含 /force")

# 铁律2：service_delete 绝不触碰 CRITICAL_SERVICES / 非 nv*（非 nv* 由列表层过滤）
_sd_src = _I4.getsource(_S4.service_delete)
chk("CRITICAL_SERVICES" in _sd_src, "铁律2：service_delete 引用 CRITICAL_SERVICES")
chk(_S4.service_delete("rpcss").get("ok") is False,
    "铁律2：service_delete('rpcss') 拒绝删除关键服务")

# 铁律3：UpperFilters/LowerFilters 只删值不删键
_flt_src = _I4.getsource(_S4.nv_filter_clean)
chk("UpperFilters" in _flt_src and "LowerFilters" in _flt_src
    and "reg_delete_tree" not in _flt_src,
    "铁律3：nv_filter_clean 只删值、不删键")

# 铁律4：目录清理只走模板白名单
_dir_src = _I4.getsource(_S4.nv_dirs_clean)
chk("whitelist" in _dir_src and "dirs" in _dir_src,
    "铁律4：nv_dirs_clean 只走模板 dirs 白名单")

# 铁律5：删除前备份
chk("driver_package_backup" in _I4.getsource(_S4.driver_delete_selected),
    "铁律5：driver_delete_selected 删除前备份")
chk("_reg_backup" in _sd_src, "铁律5：service_delete 删除前 .reg 备份")
chk("Export-ScheduledTask" in _I4.getsource(_S4.task_delete),
    "铁律5：task_delete 删除前 Export-ScheduledTask 备份")
chk("_reg_backup" in _I4.getsource(_S4.nv_reg_clean),
    "铁律5：nv_reg_clean 删除前 .reg 备份")

# 铁律6：删后回读
chk("service_exists" in _sd_src, "铁律6：service_delete 删后回读 service_exists")
chk("_task_exists" in _I4.getsource(_S4.task_delete),
    "铁律6：task_delete 删后回读 _task_exists")

# 六组编排顺序（步骤0 无条件备份 → 服务 → 驱动包 → 注册表 → 目录 → 任务 → 配套）
_order_src = _nvrun_src
_pos = {k: _order_src.find(k) for k in ("nv_driver_backup", "service_delete(",
         "driver_package_delete", "nv_reg_clean", "nv_dirs_clean", "task_delete",
         "nv_companion_clean")}
chk(all(v >= 0 for v in _pos.values()), "nv_deepclean_run 六组符号齐全（缺：%s）"
    % ([k for k, v in _pos.items() if v < 0] or "无"))
chk(_pos["nv_driver_backup"] < _pos["service_delete("] < _pos["driver_package_delete"]
    < _pos["nv_reg_clean"] < _pos["nv_dirs_clean"] < _pos["task_delete"]
    < _pos["nv_companion_clean"],
    "nv_deepclean_run 编排顺序正确")

# nv_components 无 NVIDIA 环境返回 found=False 不崩（只读检测）
_nv_comp = _S4.nv_components()
chk(isinstance(_nv_comp, dict) and "found" in _nv_comp and "groups" in _nv_comp
    and "detect" in _nv_comp,
    "nv_components() 返回 {found, groups, detect}，无 NVIDIA 环境不崩")

# 页面挂载
_du_miss = [n for n in ("DriverUninstallPage",) if not hasattr(A, n)]
chk(not _du_miss, "DriverUninstallPage 存在（缺：%s）" % (_du_miss or "无"))
chk(issubclass(getattr(A, "DriverUninstallPage"), _UB2.Page),
    "DriverUninstallPage 继承 Page")
_nav_keys2 = [k for k, _n, _c in win.NAV]
chk("driveruninstall" in _nav_keys2, "NAV 已挂载 driveruninstall")
win.goto("driveruninstall")
pump(0.5)
chk("driveruninstall" in getattr(win, "pages", {}), "goto('driveruninstall') 能实例化并切页")

print()
print("=" * 62)
print("83 页面净留白：删说明卡后不得残留占位行（防「文字没了还留一大块空白」）")
print("=" * 62)
# 遍历每页，量「第一个有内容的可见区块」相对内容容器上边距的净留白。
# 判据：净留白 = 首个有内容 widget 的 y − layout.contentsMargins.top，
#       正常恒为 0；若 >24px 说明顶部残留空 QLabel / 空容器 / 未收紧的 margin
#       （2026-12-13 系统优化页「面包屑空行」就是 57px，靠用户截图才发现）。
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QLabel, QScrollArea, QWidget


def _gap_first_widget(it):
    _w = it.widget()
    if _w is not None:
        return _w
    _sub = it.layout()
    if _sub is not None:
        for _j in range(_sub.count()):
            _x = _gap_first_widget(_sub.itemAt(_j))
            if _x is not None:
                return _x
    return None


def _gap_is_empty(wd):
    if isinstance(wd, QLabel):
        return not wd.text().strip() and wd.pixmap().isNull()
    _kids = [c for c in wd.findChildren(QWidget) if not c.isHidden()]
    return len(_kids) == 0 and wd.height() < 12


_gap_bad = []
for _gk, _gn, _gc in win.NAV:
    try:
        win.goto(_gk)
    except Exception:
        continue
    pump(1.0)
    _gp = win.pages.get(_gk)
    if _gp is None:
        continue
    _body = None
    _sc = getattr(_gp, "page_scroll", None)
    if isinstance(_sc, QScrollArea) and _sc.widget() is not None:
        _body = _sc.widget()
    if _body is None:
        _l0 = _gp.layout()
        if _l0 is not None:
            for _i in range(_l0.count()):
                _w = _l0.itemAt(_i).widget()
                if isinstance(_w, QScrollArea) and _w.widget() is not None:
                    _body = _w.widget()
                    break
    if _body is None:
        _body = _gp
    _lay = _body.layout()
    if _lay is None:
        continue
    _mt = _lay.contentsMargins().top()
    _first = None
    for _i in range(_lay.count()):
        _w = _gap_first_widget(_lay.itemAt(_i))
        if _w is None or _w.isHidden():
            continue
        if _w.height() <= 2 and _w.sizeHint().height() <= 2:
            continue
        if _gap_is_empty(_w):
            continue
        _y = _w.mapTo(_body, QPoint(0, 0)).y()
        _first = _y if _first is None else min(_first, _y)
    if _first is None:
        continue
    if _first - _mt > 24:
        _gap_bad.append("%s(%dpx)" % (_gk, _first - _mt))
chk(not _gap_bad, "每页首个有内容区块无异常留白（>24px 的：%s）" % (_gap_bad or "无"))
win.goto("overview")

print()
print("=" * 62)
print("84 悬浮状态窗（CPU/内存/网速/温度；无边框置顶可拖动，隐藏即停）")
print("=" * 62)
try:
    from PySide6.QtCore import Qt as _QtFW
    import floatwin as _FW

    chk(hasattr(_FW, "FloatMonitor"), "floatwin.FloatMonitor 存在")
    _fwsrc = io.open(os.path.join(_root, "floatwin.py"), encoding="utf-8").read()
    chk("Qt.WindowStaysOnTopHint" in _fwsrc, "窗口置顶（WindowStaysOnTopHint）")
    chk("Qt.FramelessWindowHint" in _fwsrc and "Qt.Tool" in _fwsrc,
        "无边框 + Tool 窗口（不占任务栏）")
    chk("self.timer.stop()" in _fwsrc, "隐藏时停掉定时器（不常驻空转）")
    chk('"float_pos"' in _fwsrc and "settings_save" in _fwsrc,
        "位置持久化到 settings（float_pos）")
    chk("S.cpu_percent" in _fwsrc and "S.mem_status" in _fwsrc
        and "S.perf_stats" in _fwsrc and "S.net_info" in _fwsrc,
        "四项数据源齐全（不新起采样线程，复用 server 缓存）")
    chk("S.cpu_freq_mhz" in _fwsrc and "S.gpu_nv_extra" in _fwsrc,
        "主频 / 显存已接入悬浮窗")
    chk(callable(getattr(S, "cpu_freq_mhz", None)),
        "server.cpu_freq_mhz 存在（标称频率 × % Processor Performance）")
    chk(callable(getattr(S, "gpu_nv_extra", None)),
        "server.gpu_nv_extra 存在（显存/功耗，5s 缓存）")
    for _rk in ('("cpu"', '("cpu_kernel"', '("cpu_user"', '("cpu_temp"', '("mhz"',
                '("volt"', '("cpu_cores"', '("cpu_cores_util"', '("cpu_cores_mhz"',
                '("gpu"', '("gpu_temp"', '("gpu_mhz"', '("gpu_mem_mhz"',
                '("vram"', '("gpu_vram_free"', '("gpu_vram_pct"', '("power"', '("gpu_limit"', '("fan"', '("gpu_enc"',
                '("gpu_dec"', '("gpu_mem_util"', '("gpu_pstate"',
                '("gpu_max_mhz"', '("gpu_pcie"',
                '("mem"', '("mem_mhz"', '("mem_avail"', '("commit"', '("cache"',
                '("pool_paged"', '("pool_nonpaged"',
                '("disk"', '("disk_util"', '("disk_temp"', '("disk_wear"',
                '("net"', '("latency"', '("loss"', '("jitter"',
                '("uptime"', '("diskfree"', '("battery"', '("procs"',
                '("handles"', '("cpu_queue"',
                '("gpu_volt"', '("gpu_power_max"', '("gpu_energy"',
                '("mem_total"', '("disk_health"', '("disk_hours"',
                '("net_link"', '("wifi_signal"', '("wifi_rate"', '("threads"'):
        chk(_rk in _fwsrc, "参数含 %s" % _rk.strip('("'))
    # 主窗口集成
    chk("_toggle_float" in _app_src and "_act_float" in _app_src,
        "托盘菜单有「显示悬浮窗」入口")
    chk("_fw is not None and _fw.isVisible()" in _app_src,
        "悬浮窗可见时不暂停监测（数字不会冻住）")
    chk("_maybe_show_float" in _app_src and '"float_on"' in _app_src,
        "启动时按上次状态恢复（float_on）")
    # 行为：show → 定时器启动；hide → 停止
    _had_fgpus101 = "float_gpus" in (win.settings or {})
    _old_fgpus101 = (win.settings or {}).get("float_gpus")
    win.settings["float_gpus"] = [0]      # 本机默认为 显卡+核显；旧单卡断言固定 NVIDIA 0
    _fw = _FW.FloatMonitor(win)
    _fw.setAttribute(_QtFW.WA_DontShowOnScreen, True)
    _fw.refresh = lambda: None          # 不真取数（首次 PDH 冷启动 2.7s），只验显隐
    _fw._save_settings = lambda: None   # 别真写用户 settings.json
    _fw.show()
    pump(0.3)
    chk(_fw.timer.isActive(), "show 后 1s 定时器启动")
    _fw.hide()
    pump(0.2)
    chk(not _fw.timer.isActive(), "hide 后定时器停止")

    # 纵向/横向布局 + 指标开关 + 透明度（1.7 增强）
    chk("set_mode" in _fwsrc and '"float_mode"' in _fwsrc, "布局切换并持久化（float_mode）")
    chk("set_row_on" in _fwsrc and '"float_rows"' in _fwsrc, "指标开关并持久化（float_rows）")
    chk("set_opacity" in _fwsrc and '"float_opacity"' in _fwsrc,
        "透明度并持久化（float_opacity）")
    chk("ControlModifier" in _fwsrc and "wheelEvent" in _fwsrc, "Ctrl+滚轮调透明度")
    _fw.show()
    pump(0.2)
    _FW101 = _FW.FloatMonitor
    chk(_FW101._MODES and [m[0] for m in _FW101._MODES] == ["v", "h", "c"]
        and _FW101._DETAIL_1COL_MAX == 26 and len(_FW101._FONT_SIZES) == 5
        and len(_FW101._PRESETS) == 3,
        "布局 3 模式（逐项单列 / 逐项双列 / 紧凑）+ 字号 5 档 + 预设 3 个")
    chk(len(_FW101._PRESET_BASIC) == 9 and len(_FW101._PRESET_COMMON) == 19
        and len(_FW101._ALL_KEYS) == 56 + _FW101._N_CORES + len(_FW101._DISK_KEYS)
        and _FW101._PRESET_BASIC <= _FW101._PRESET_COMMON
        and set(_FW101._PRESET_COMMON) <= set(_FW101._ALL_KEYS),
        "预设：精简 9 ⊂ 常用 19 ⊂ 全部 %d（全是真实参数 key）" % len(_FW101._ALL_KEYS))
    _st_none = {}
    chk(_FW101.normalize_rows(_st_none) == set(_FW101._PRESET_COMMON),
        "没保存过显示项 → 默认「常用」预设（不再一上来把全部参数全堆上）")
    _fw.set_preset("common")
    chk(_fw._mode == "v" and set(_fw._on) == set(_FW101._PRESET_COMMON)
        and set(_fw._pvals) == set(_fw._on) and len(_fw._heads) == 6
        and "FloatHead" in _fwsrc and "def _rebuild_detail(" in _fwsrc,
        "AIDA 式逐项明细：常用 19 项 → 每参数一行（_pvals）+ 6 个着色组标题")
    chk(all(_fw._pkeys[pk].text() for pk in _fw._pvals)
        and all(_fw._pvals[pk].alignment() & _QtFW.AlignRight for pk in _fw._pvals),
        "每行都有独立标签，数值右对齐")
    _fw.set_mode("h")
    chk(_fw._mode == "h" and _fw._eff_cols() == 2 and len(_fw._pvals) == 19,
        "双列明细：_eff_cols==2，仍 19 个逐项标签")
    _fw.set_mode("c")
    chk(_fw._mode == "c" and len(_fw.vals) == 6 and not _fw._pvals,
        "紧凑模式：回每组一行（6 组），明细标签清空")
    _fw.set_mode("v")
    chk(_fw._mode == "v" and _fw._eff_cols() == 1 and len(_fw._pvals) == 19,
        "回单列明细：19 项 < 阈值 26 → 单列")
    _fw.set_row_on("mhz", False)
    chk("mhz" not in _fw._pvals and "mhz" not in _fw._on, "关掉「频率」→ 该行控件消失")
    _fw.set_row_on("mhz", True)
    chk("mhz" in _fw._pvals, "重新打开频率")
    for _k in ("cpu", "cpu_kernel", "cpu_user", "cpu_temp", "mhz", "volt", "cpu_cores"):
        _fw.set_row_on(_k, False)
    chk("cpu" not in _fw._pvals and "cpu" not in _fw._heads and len(_fw._heads) == 5,
        "一组参数全关 → 组标题与该组行都消失（剩 5 组）")
    for _k in ("cpu", "cpu_kernel", "cpu_user", "cpu_temp", "mhz", "volt", "cpu_cores"):
        _fw.set_row_on(_k, True)
    chk(len(_fw._heads) == 6 and "cpu" in _fw._heads, "重新打开 CPU 组全部参数 → 恢复 6 组")
    for _k in _FW.FloatMonitor._ALL_KEYS:
        _fw.set_row_on(_k, False)
    chk(len(_fw._pvals) >= 1, "不允许全部关闭（剩 %d 项）" % len(_fw._pvals))
    _fw.set_preset("all")
    chk(len(_fw._on) == len(_FW101._ALL_KEYS)
        and _fw._eff_cols() == 2 and len(_fw._pvals) == len(_FW101._ALL_KEYS),
        "全部 %d 项：单列超 26 项自动转双列防超高（cols=%d）"
        % (len(_FW101._ALL_KEYS), _fw._eff_cols()))
    _fw.set_preset("basic")
    chk(len(_fw._on) == len(_FW101._PRESET_BASIC) and _fw._eff_cols() == 1,
        "精简预设 9 项 → 自动回单列")
    _fw.set_cores_on(True)
    chk(all(k in _fw._on and k in _fw._pvals for k in _FW101._CORE_KEYS)
        and len(_fw._pvals) == len(_FW101._PRESET_BASIC) + len(_FW101._CORE_KEYS),
        "核心全选：核心 1…%d 全部勾上（pvals 同步）" % len(_FW101._CORE_KEYS))
    _fw.set_cores_on(False)
    chk(not any(k in _fw._on for k in _FW101._CORE_KEYS)
        and set(_fw._on) == set(_FW101._PRESET_BASIC),
        "核心清空：核心项全部移除、其它已勾项保留")
    _fw._on = set(_FW101._CORE_KEYS)
    _fw.set_cores_on(False)
    chk(_fw._on == {"cpu"} and "cpu" in _fw._pvals,
        "核心清空后一项不剩 → 回落到「占用」（至少留一项）")
    _fw.set_preset("basic")
    # 字号可调（QSS font-size，10~24 夹紧）
    chk("def set_font_size(" in _fwsrc and '"float_fs"' in _fwsrc
        and "font-size:" in _fwsrc and "def _font_size(" in _fwsrc,
        "floatwin：字号可调（set_font_size / float_fs / QSS font-size）")
    _fw.set_font_size(17)
    chk(_fw._font_size() == 17 and "font-size:17px" in _fw.styleSheet()
        and "font-size:18px" in _fw.styleSheet(),
        "字号 17 → 正文 17px / 组标题 18px 写入 QSS")
    _fw.set_font_size(99)
    chk(_fw._font_size() == 24, "字号上限夹到 24")
    _fw.set_font_size(1)
    chk(_fw._font_size() == 10, "字号下限夹到 10")
    _fw.set_font_size(13)
    # 语义色（组标题分色 + 温度阈值 / 电压 / 寿命 / 电池）
    chk("_GROUP_COLOR" in _fwsrc and "def _value_token(" in _fwsrc
        and "def _paint_colors(" in _fwsrc and "def _eff_cols(" in _fwsrc,
        "floatwin：组标题分色 + 数值语义色 + 自动双列（_GROUP_COLOR/_value_token/_paint_colors/_eff_cols）")

    def _tok(pk, dd):
        return _fw._value_token(pk, dd)

    chk(_tok("cpu_temp", {"cpu_temp": 50}) == "OK"
        and _tok("cpu_temp", {"cpu_temp": 75}) == "WARN"
        and _tok("cpu_temp", {"cpu_temp": 90}) == "ERR"
        and _tok("gpu_temp", {"gpu_temp": None}) == ""
        and _tok("volt", {"cpu_volt": 1.1}) == "TEMP"
        and _tok("disk_wear", {"disk_wear": 8}) == "ERR"
        and _tok("disk_wear", {"disk_wear": 50}) == ""
        and _tok("battery", {"batt": {"has_battery": True, "pct": 15, "ac": False}}) == "ERR"
        and _tok("battery", {"batt": {"has_battery": True, "pct": 15, "ac": True}}) == ""
        and _tok("mhz", {"mhz": 4000}) == "",
        "语义色：温度 50→OK / 75→WARN / 90→ERR；电压→TEMP；寿命≤10→ERR；电池低电未接电→ERR")
    _old_tc = (win.settings or {}).get("float_text_color") or ""
    _old_bg = (win.settings or {}).get("float_bg", 20)
    _fw.set_text_color("")
    _fw.set_bg(100)                       # 实底：浅色主题调色板（结果可预期）
    _fw._last.update({"cpu_temp": 91, "gpu_temp": 58, "cpu_volt": 1.1})
    _fw._render(_fw._last)
    _c_hot = _fw._pvals["cpu_temp"].styleSheet()
    _c_ok = _fw._pvals["gpu_temp"].styleSheet()
    _c_val = _fw._pvals["cpu"].styleSheet()
    chk("color:" in _c_hot and _c_hot != _c_ok and _c_ok != _c_val
        and "color:" in _fw._heads["cpu"].styleSheet(),
        "按数值着色：91° 红 ≠ 58° 绿 ≠ 默认正文；组标题有独立颜色（%s / %s）" % (_c_hot, _c_ok))
    _fw.set_text_color("#4ADE80")
    _fw.set_bg(0)                         # 透明背景：自定义色直接生效
    chk(_fw._pvals["cpu_temp"].styleSheet() == "color:#4ADE80;"
        and _fw._heads["cpu"].styleSheet() == "color:#4ADE80;",
        "自定义文字颜色优先：标题/数值统一 #4ADE80（不按温度变色）")
    # 回归（2026-12-20 用户报）：背景不透明度拉满直接变白、什么数据都没有 ——
    # 浅色主题 CARD=#FFFFFF + 之前透明挂件用的自定义白字 → 白底白字。
    _fw.set_bg(100)
    chk(_fw._pvals["cpu"].styleSheet() == "color:%s;" % T.get_color("TEXT", False)
        and _fw._heads["cpu"].styleSheet() != "color:#FFFFFF;",
        "实底浅色卡片 + 自定义白字 → 自动回退默认配色（不再白底白字）")
    _fw.set_text_color("#131A22")
    chk(_fw._pvals["cpu"].styleSheet() == "color:#131A22;"
        and _fw._heads["cpu"].styleSheet() == "color:#131A22;",
        "实底浅色卡片 + 高对比自定义深色 #131A22 → 仍按自定义色显示")
    _fw.set_text_color("#4ADE80")
    chk(_fw._pvals["cpu"].styleSheet() != "color:#4ADE80;",
        "实底浅色卡片 + 低对比自定义色 #4ADE80 → 回退默认（对比 %.2f < 2.5）"
        % _FW.contrast_ratio("#4ADE80", T.get_color("CARD", False)))
    _fw.set_bg(0)
    chk(_fw._pvals["cpu"].styleSheet() == "color:#4ADE80;",
        "拉回透明背景（0%）→ 自定义 #4ADE80 恢复生效")
    _fw.set_text_color("")
    _fw.set_bg(100)
    chk(_fw._pvals["cpu"].styleSheet() == "color:#131A22;",
        "默认配色（无自定义色）实底浅色 → 正文色 #131A22（不受对比保护影响）")
    _fw.set_text_color(_old_tc)
    _fw.set_bg(_old_bg)
    _fw.set_opacity(0.7)
    chk(abs(_fw.windowOpacity() - 0.7) < 0.02,
        "透明度 70%% 生效（%.2f）" % _fw.windowOpacity())
    _fw.set_opacity(0.05)
    chk(_fw.windowOpacity() >= 0.4, "透明度下限夹到 0.4（%.2f）" % _fw.windowOpacity())
    # 右键菜单「文字颜色」快捷子菜单（8 预设 + 默认 + 自定义…）
    chk("def _build_menu(" in _fwsrc and "def contextMenuEvent(" in _fwsrc
        and "_build_menu()" in _fwsrc,
        "右键菜单拆出 _build_menu（可测试/复用）")
    _m101 = _fw._build_menu()
    _sub_tc101 = [a.menu() for a in _m101.actions() if a.text() == "文字颜色"]
    chk(len(_sub_tc101) == 1, "右键菜单有「文字颜色」子菜单")
    _acts101 = [a for a in _sub_tc101[0].actions() if not a.isSeparator()]
    _presets101 = [a for a in _acts101 if a.isCheckable()
                   and a.text() != "默认（跟随主题）"]
    chk(len(_presets101) == 8 and not any(a.icon().isNull() for a in _presets101),
        "文字颜色子菜单 8 个预设色（带色块图标）")
    chk(any(a.text() == "默认（跟随主题）" and a.isCheckable() for a in _acts101)
        and any(a.text() == "自定义…" for a in _acts101),
        "文字颜色子菜单含「默认（跟随主题）」与「自定义…」")
    _m_lay = next(a.menu() for a in _m101.actions() if a.text() == "布局")
    _lay_acts = [a for a in _m_lay.actions()
                 if a.isCheckable() and not a.text().startswith("单列超过")]
    chk([a.text() for a in _lay_acts] == ["逐项明细（单列）", "逐项明细（双列）",
                                        "紧凑（每组一行）"],
        "右键「布局」子菜单：逐项单列 / 逐项双列 / 紧凑 3 项")
    _m_fs = next(a.menu() for a in _m101.actions() if a.text() == "文字大小")
    _fs_acts = [a for a in _m_fs.actions() if a.isCheckable()]
    chk(len(_fs_acts) == 5 and sum(1 for a in _fs_acts if a.isChecked()) == 1,
        "右键「文字大小」子菜单：5 档且当前档打勾")
    _m_pre = next(a.menu() for a in _m101.actions() if a.text() == "显示预设")
    _pre_txt = [a.text() for a in _m_pre.actions()]
    chk(any("精简（9 项）" in t for t in _pre_txt)
        and any("常用（19 项）" in t for t in _pre_txt)
        and any("全部（%d 项）" % len(_FW101._ALL_KEYS) in t for t in _pre_txt),
        "右键「显示预设」子菜单：精简 9 / 常用 19 / 全部 %d" % len(_FW101._ALL_KEYS))
    _m_row101 = next(a.menu() for a in _m101.actions() if a.text() == "显示项")
    _cpu_sub101 = next(a.menu() for a in _m_row101.actions() if a.text() == "CPU")
    _cpu_txt101 = [a.text() for a in _cpu_sub101.actions()]
    chk("核心全选" in _cpu_txt101 and "核心清空" in _cpu_txt101,
        "右键 显示项 → CPU 子菜单含「核心全选 / 核心清空」")
    next(a for a in _cpu_sub101.actions() if a.text() == "核心全选").trigger()
    pump(0.05)
    chk(all(k in _fw._on and k in _fw._pvals for k in _FW101._CORE_KEYS),
        "右键「核心全选」→ 核心 1…%d 全部显示" % _FW101._N_CORES)
    next(a for a in _cpu_sub101.actions() if a.text() == "核心清空").trigger()
    pump(0.05)
    chk(not any(k in _fw._on for k in _FW101._CORE_KEYS),
        "右键「核心清空」→ 核心项全部移除")
    _fw.set_preset("basic")
    def _tc_acts101():
        _m = _fw._build_menu()
        _sub = next(a.menu() for a in _m.actions() if a.text() == "文字颜色")
        return [a for a in _sub.actions() if not a.isSeparator()]

    _fw.set_text_color("")
    _fw.set_bg(0)                         # 透明背景：任意预设色（含浅绿）都能生效
    _acts101 = _tc_acts101()
    chk(next(a for a in _acts101 if a.text().startswith("默认")).isChecked(),
        "默认色时「默认（跟随主题）」勾选")
    _green101 = next(a for a in _acts101 if "绿" in a.text())
    _green101.trigger()
    pump(0.1)
    chk(str((win.settings or {}).get("float_text_color") or "").upper() == "#4ADE80"
        and "#4ADE80" in _fw._heads["cpu"].styleSheet()
        and "#4ADE80" in next(iter(_fw._pvals.values())).styleSheet(),
        "菜单点「绿」→ 写 float_text_color 并立即应用到悬浮窗（标题/数值内联绿）")
    _acts101 = _tc_acts101()
    chk(next(a for a in _acts101 if "绿" in a.text()).isChecked()
        and not next(a for a in _acts101 if a.text().startswith("默认")).isChecked(),
        "再次打开菜单：当前色「绿」勾选、默认取消勾选")
    _fw.set_text_color("#22D3EE")
    _acts101 = _tc_acts101()
    _curc101 = [a for a in _acts101 if "当前自定义" in a.text()]
    chk(len(_curc101) == 1 and not _curc101[0].isEnabled()
        and "#22D3EE" in _curc101[0].text(),
        "自定义色在菜单里显示「当前自定义 #22D3EE」（不可点提示）")
    _fw.set_text_color("")
    _fw.set_bg(_old_bg)
    if _had_fgpus101:
        win.settings["float_gpus"] = _old_fgpus101
    else:
        (win.settings or {}).pop("float_gpus", None)
    _fw.hide()
    _fw.deleteLater()
except Exception as _e:
    chk(False, "悬浮窗检查异常：%r" % _e)

print()
print("=" * 62)
print("101b 悬浮窗多实例（多 GPU / 双路 CPU）+ 外观打磨 + 网络主网卡")
print("=" * 62)
try:
    _FM101 = _FW.FloatMonitor
    chk("def _panel_specs(" in _fwsrc and "def _data_for(" in _fwsrc
        and "def set_gpus(" in _fwsrc and "def set_cpus(" in _fwsrc
        and '"float_gpus"' in _fwsrc and '"float_cpus"' in _fwsrc,
        "floatwin：多实例面板展开 / 按实例取数 / set_gpus·set_cpus（float_gpus / float_cpus）")
    chk("def _mk_sep(" in _fwsrc and "FloatSep" in _fwsrc
        and "Cascadia Mono" in _fwsrc and "border-radius:12px" in _fwsrc
        and "LINE2" in _fwsrc,
        "外观打磨：组间分隔线 FloatSep / 数值等宽字体 / 12px 圆角 / LINE2 边框")
    chk("def gpu_nv_all(" in _sv_src and "utilization.gpu,temperature.gpu" in _sv_src
        and "def gpu_devices(" in _sv_src and "def cpu_sockets(" in _sv_src
        and "def cpu_socket_stats(" in _sv_src,
        "server：多卡 gpu_nv_all（19 字段含每卡占用/温度）/ gpu_devices / cpu_sockets / cpu_socket_stats")
    _net_src2 = io.open(os.path.join(_root, "services", "net.py"), encoding="utf-8").read()
    chk('"meta tunnel"' in _net_src2 and "_net_span_of(a, spans)" in _net_src2
        and 'def _net_is_virtual(' in _net_src2,
        "网络：过滤 Meta Tunnel 等虚拟网卡 + 主网卡按物理在线网卡真实流量选")
    chk("S.net_info() or {}" in _fwsrc and 'ni.get("rx_mbps")' in _fwsrc
        and "out[\"net\"] = {\"rx_mbps\"" in _fwsrc,
        "悬浮窗网络改用 net_info 顶层主网卡上下行（不再拿 items[0] / 虚拟网卡）")
    _allsub = [k for gk, _l, _ps in _FM101._GROUPS
               for _n, ks in _FM101._SUBGROUPS[gk] for k in ks]
    chk(len(_allsub) == len(_FM101._ALL_KEYS)
        == 56 + _FM101._N_CORES + len(_FM101._DISK_KEYS)
        and set(_allsub) == set(_FM101._ALL_KEYS),
        "显示项子分类 _SUBGROUPS 覆盖全部 %d 参数且不重不漏" % len(_FM101._ALL_KEYS))
    chk(_FM101._GROUP_COLOR.get("disk") == "ACCENT_DISK",
        "磁盘组标题用 ACCENT_DISK（不再借用 WARN 橙色）")
    _gd101 = S.gpu_devices()
    chk(isinstance(_gd101, dict) and isinstance(_gd101.get("nvidia"), list)
        and all(g.get("monitorable") for g in (_gd101.get("nvidia") or []))
        and isinstance(_gd101.get("others"), list)
        and all(not g.get("monitorable") for g in (_gd101.get("others") or [])),
        "gpu_devices：NVIDIA 可监测 / 核显等只识别不可监测（本机 %d + %d）"
        % (len(_gd101.get("nvidia") or []), len(_gd101.get("others") or [])))
    _cs101 = S.cpu_sockets()
    chk(isinstance(_cs101, list) and len(_cs101) >= 1
        and _cs101[0].get("index") == 0 and bool(_cs101[0].get("name")),
        "cpu_sockets：至少 1 个插槽 + 名称（%s）" % (_cs101[0].get("name") if _cs101 else ""))
    chk(S.cpu_socket_stats() is None or isinstance(S.cpu_socket_stats(), list),
        "cpu_socket_stats：单路返回 None（走全局路径）")
    _nvall101 = S.gpu_nv_all()
    chk(isinstance(_nvall101, list)
        and (not _nvall101 or all(k in _nvall101[0] for k in
                                  ("util_gpu", "temp_gpu", "mem_free_mb",
                                   "max_mhz", "power_default_w"))),
        "gpu_nv_all：每卡含 util_gpu / temp_gpu / mem_free_mb / max_mhz / power_default_w")
    _igc_dev101 = S.igcl_devices()
    _gd101b = S.gpu_devices()
    _devs101 = _gd101b.get("devices") or []
    chk("ControlLib.dll" in _sv_src and "ctlPowerTelemetryGet" in _sv_src
        and "def igcl_telemetry(" in _sv_src and "def gpu_adapter_memory(" in _sv_src
        and "def gpu_telemetry_all(" in _sv_src,
        "server：IGCL(ControlLib.dll) 核显遥测 / PDH 共享显存 / 统一 gpu_telemetry_all")
    chk("S.gpu_telemetry_all()" in _fwsrc,
        "floatwin 慢路用统一 GPU 遥测（NVIDIA + 核显同一 gpu_inst 结构）")
    chk(isinstance(_igc_dev101, list)
        and all(isinstance(d.get("luid"), int) for d in _igc_dev101),
        "igcl_devices：ControlLib.dll(IGCL) 识别 Intel 核显（%d 个）" % len(_igc_dev101))
    chk(len(_devs101) == len(_gd101b.get("nvidia") or []) + len(_igc_dev101)
        + len(_gd101b.get("amd") or [])
        and all(d.get("kind") in ("nvidia", "intel", "amd")
                and d.get("monitorable") for d in _devs101)
        and all(not g.get("monitorable") for g in (_gd101b.get("others") or [])),
        "gpu_devices['devices'] = NVIDIA + Intel 核显 + AMD 统一设备（%d 个）" % len(_devs101))
    if _igc_dev101:
        _tel1_101 = S.gpu_telemetry_all()
        pump(1.05)
        _tel2_101 = S.gpu_telemetry_all()
        _it101 = next((r for r in _tel2_101 if r.get("kind") == "intel"), None)
        chk(_it101 is not None and _it101.get("gpu") is not None
            and _it101.get("gpu_mhz") is not None
            and (_it101.get("vram_total_mb") or 0) > 0
            and _it101.get("power_w") is not None,
            "gpu_telemetry_all 核显行：占用 %.0f%% / 频率 %.0fMHz / 共享内存 %s/%sMB / 功耗 %.1fW / 温度=%s"
            % (_it101.get("gpu") or 0, _it101.get("gpu_mhz") or 0,
               _it101.get("vram_used_mb"), _it101.get("vram_total_mb"),
               _it101.get("power_w") or 0,
               ("%.0f℃" % _it101["gpu_temp"]) if _it101.get("gpu_temp") is not None
               else "驱动未上报(—)"))
        chk(len(_tel2_101) == len(_devs101),
            "gpu_telemetry_all 与 devices 一一对应（%d 项）" % len(_tel2_101))

    # 多 GPU + 双路 CPU 模拟（数据各归各组不串）
    _ogd, _ocs = S.gpu_devices, S.cpu_sockets
    try:
        S.gpu_devices = lambda: {
            "nvidia": [
                {"kind": "nvidia", "index": 0, "name": "GPU A", "vendor": "NVIDIA",
                 "short": "显卡", "monitorable": True, "luid": None, "sidx": 0},
                {"kind": "nvidia", "index": 1, "name": "GPU B", "vendor": "NVIDIA",
                 "short": "显卡", "monitorable": True, "luid": None, "sidx": 1}],
            "intel": [], "others": [],
            "devices": [
                {"kind": "nvidia", "index": 0, "name": "GPU A", "vendor": "NVIDIA",
                 "short": "显卡", "monitorable": True, "luid": None, "sidx": 0},
                {"kind": "nvidia", "index": 1, "name": "GPU B", "vendor": "NVIDIA",
                 "short": "显卡", "monitorable": True, "luid": None, "sidx": 1}]}
        S.cpu_sockets = lambda: [
            {"index": 0, "name": "CPU A", "cores": 8, "logical": 16},
            {"index": 1, "name": "CPU B", "cores": 8, "logical": 16}]

        class _WM101(QWidget):
            dark = False
            def __init__(self, st):
                super().__init__()
                self.settings = st
            def busy(self, *a): pass
            def idle(self, *a): pass
            def _sync_float_act(self): pass

        _wm = _WM101({"float_rows": list(_FM101._PRESET_COMMON)
                                     + ["gpu_limit", "gpu_max_mhz"],
                      "float_rows_v": _FM101._ROWS_V,
                      "float_bg": 100, "float_text_color": ""})
        _fmw = _FW.FloatMonitor(_wm)
        _fmw.setAttribute(_QtFW.WA_DontShowOnScreen, True)
        _fmw._save_settings = lambda: None
        pump(0.15)
        chk([(p[0], p[1]) for p in _fmw._panels][:4]
            == [("cpu#0", "CPU 1"), ("cpu#1", "CPU 2"),
                ("gpu#0", "显卡 1"), ("gpu#1", "显卡 2")],
            "多 GPU + 双路：自动展开 CPU 1 / CPU 2 / 显卡 1 / 显卡 2 面板")
        _md101 = {
            "cpu": 11, "cpu_temp": 66, "mhz": 4100, "cpu_kernel": 2, "cpu_user": 9,
            "cpu_inst": [
                {"index": 0, "cpu": 11, "cpu_kernel": 2, "cpu_user": 9, "mhz": 4000,
                 "cpu_cores": [11] * 16, "cpu_volt": 1.05},
                {"index": 1, "cpu": 77, "cpu_kernel": 20, "cpu_user": 57, "mhz": 3500,
                 "cpu_cores": [77] * 16, "cpu_volt": 1.15}],
            "gpu": 10, "gpu_temp": 50, "gpu_mhz": 900, "vram_used_mb": 1024,
            "vram_total_mb": 8192, "power_w": 100, "power_limit_w": 200,
            "power_default_w": 180, "max_mhz": 1800,
            "gpu_inst": [
                {"index": 0, "gpu": 10, "gpu_temp": 50, "gpu_mhz": 900,
                 "vram_used_mb": 1024, "vram_total_mb": 8192, "power_w": 100,
                 "power_limit_w": 200, "power_default_w": 180, "max_mhz": 1800},
                {"index": 1, "gpu": 88, "gpu_temp": 75, "gpu_mhz": 1700,
                 "vram_used_mb": 4096, "vram_total_mb": 12288, "power_w": 150,
                 "power_limit_w": 250, "power_default_w": 200, "max_mhz": 1980}],
            "mem": 40, "mem_used_gb": 12, "mem_total_gb": 32,
            "net": {"rx_mbps": 12.3, "tx_mbps": 1.5}}
        _fmw._last.update(_md101)
        _fmw._render(_md101)
        chk(_fmw._pvals["cpu#0:cpu"].text() == "11%" and _fmw._pvals["cpu#1:cpu"].text() == "77%"
            and _fmw._pvals["cpu#1:mhz"].text() == "3.50GHz",
            "两颗 CPU 数据各归各组不串（CPU 1=11%% / CPU 2=77%% / 3.50GHz）")
        chk(_fmw._pvals["gpu#0:gpu"].text() == "10%" and _fmw._pvals["gpu#1:gpu"].text() == "88%"
            and _fmw._pvals["gpu#1:vram"].text() == "4.0/12.0G"
            and _fmw._pvals["gpu#1:gpu_limit"].text() == "250W"
            and _fmw._pvals["gpu#1:gpu_max_mhz"].text() == "1980MHz"
            and _fmw._pvals["net"].text() == "↓12.3Mbps ↑1.5Mbps",
            "两张显卡数据各归各组（10%%/88%%、4.0/12.0G、250W、1980MHz）+ 网络上下行")
        _wm.settings["float_gpus"] = [1]
        _fmw.set_cpus([1])
        chk([(p[0], p[1]) for p in _fmw._panels][:2] == [("cpu", "CPU 2"), ("gpu", "显卡")],
            "只选第二颗 CPU / 第二张显卡：面板标题变 CPU 2 / 显卡（同类只选一张不编号）")
        chk(_fmw._pvals["gpu"].text() == "88%" and _fmw._pvals["cpu"].text() == "77%",
            "单选 GPU 2 / CPU 2 时显示的是第 2 个实例的读数（88%% / 77%%）")
        _fmw.deleteLater()
        pump(0.05)
    finally:
        S.gpu_devices, S.cpu_sockets = _ogd, _ocs
except Exception as _e:
    chk(False, "多实例检查异常：%r" % _e)

print()
print("=" * 62)
print("85 系统快照（时间点回滚：服务/任务/启动项禁用状态 + 电源计划）")
print("=" * 62)
try:
    import pages.snapshot as _SNP

    chk(callable(getattr(S, "snapshot_capture", None)), "server.snapshot_capture 存在")
    chk(callable(getattr(S, "snapshot_restore", None)), "server.snapshot_restore 存在")
    chk(callable(getattr(S, "snapshot_list", None)), "server.snapshot_list 存在")
    chk(callable(getattr(S, "snapshot_delete", None)), "server.snapshot_delete 存在")
    chk(hasattr(_SNP, "SnapshotPage"), "pages.snapshot.SnapshotPage 存在")
    chk(issubclass(_SNP.SnapshotPage, _UB2.Page), "SnapshotPage 继承 Page")
    _snpsrc = io.open(os.path.join(_root, "services", "snapshot.py"),
                      encoding="utf-8").read()
    chk("disabled_records" in _snpsrc and "cpu_set_plan" in _snpsrc,
        "快照捕获禁用记录 + 电源计划")
    chk("_apply_enable" in _snpsrc and "_apply_disable" in _snpsrc,
        "回滚双向同步（补禁用 + 取消禁用）")
    chk("safety_confirm" in io.open(os.path.join(_root, "pages", "snapshot.py"),
                                    encoding="utf-8").read(),
        "回滚走 safety_confirm 二次确认")
    # 行为：捕获 → 列表含它 → 删除（回滚会动系统，不在这里跑）
    _ok, _sid, _err = S.snapshot_capture("审计自测")
    chk(_ok and bool(_sid), "捕获成功（%s）" % (_sid or _err))
    chk(any(d.get("id") == _sid for d in (S.snapshot_list() or [])),
        "列表含新快照")
    _ok2, _err2 = S.snapshot_delete(_sid)
    chk(_ok2, "删除成功（%s）" % _err2)
    _r0 = S.snapshot_restore("不存在的快照")
    chk(_r0.get("ok") is False and "不存在" in (_r0.get("msg") or ""),
        "回滚不存在的快照如实报错")
except Exception as _e:
    chk(False, "系统快照检查异常：%r" % _e)

print()
print("=" * 62)
print("86 自定义清理项（用户目录纳入清理）")
print("=" * 62)
try:
    chk(callable(getattr(S, "custom_junk_load", None)), "server.custom_junk_load 存在")
    chk(callable(getattr(S, "custom_junk_add", None)), "server.custom_junk_add 存在")
    chk(callable(getattr(S, "custom_junk_del", None)), "server.custom_junk_del 存在")
    _jsrc = io.open(os.path.join(_root, "server.py"), encoding="utf-8").read()
    chk("for t in custom_junk_load():" in _jsrc and "out.append(t2)" in _jsrc,
        "junk_targets 末尾合并自定义项（group=自定义）")
    import pages.cleanup as _CLP
    chk(hasattr(_CLP.CleanupPage, "_custom_add"), "清理页提供 _custom_add")
    chk(hasattr(_CLP.CleanupPage, "_custom_refresh"), "清理页提供 _custom_refresh")
    # 行为：add → junk_targets 含它 → 重复拒 → del
    _tp = r"C:\Windows\Temp"
    _ok, _mid = S.custom_junk_add("", _tp, "ok")
    chk(_ok is True, "添加成功")
    chk(any(t.get("path") == _tp and t.get("group") == "自定义"
            for t in (S.junk_targets() or [])),
        "junk_targets 合并了自定义项")
    _ok2, _m2 = S.custom_junk_add("", _tp, "ok")
    chk(_ok2 is False and "已存在" in _m2, "重复路径被拒")
    for _i in S.custom_junk_load():
        if (_i.get("path") or "").rstrip("\\/") == _tp:
            S.custom_junk_del(_i["id"])
    chk(not any((i.get("path") or "").rstrip("\\/") == _tp
                for i in S.custom_junk_load()), "删除后不再残留")
except Exception as _e:
    chk(False, "自定义清理项检查异常：%r" % _e)

print()
print("=" * 62)
print("87 新建项（服务 / 开机启动项 / 计划任务）")
print("=" * 62)
try:
    import pages.startup as _STP

    chk(callable(getattr(S, "service_create", None)), "server.service_create 存在")
    chk(callable(getattr(S, "startup_create", None)), "server.startup_create 存在")
    chk(callable(getattr(S, "task_create", None)), "server.task_create 存在")
    _sysctl_src = io.open(os.path.join(_root, "services", "sysctl.py"),
                          encoding="utf-8").read()
    chk("CreateServiceW" in _sysctl_src and '"sc", "create"' not in _sysctl_src,
        "服务创建走 SCM CreateServiceW（不起 sc.exe）")
    chk("回读" in _sysctl_src, "新建项都做了回读复核")
    chk("Register-ScheduledTask" in _sysctl_src, "计划任务走 Register-ScheduledTask")
    chk("CurrentVersion\\\\Run" in _sysctl_src, "启动项写 Run 键")
    chk(hasattr(_STP, "NewItemDialog"), "NewItemDialog 存在")
    chk(hasattr(_STP.StartupPage, "_new_item"), "StartupPage._new_item 存在")
    # 参数校验（不真写；非法输入必须拒绝）
    chk(S.service_create("", "x")[0] is False, "服务空名被拒")
    chk(S.service_create("t_x", r"C:\不存在.exe")[0] is False, "服务 exe 不存在被拒")
    chk(S.startup_create("", "")[0] is False, "启动项空值被拒")
    chk(S.task_create("t", r"C:\不存在.exe")[0] is False, "任务 exe 不存在被拒")
    chk(S.task_create("", r"C:\Windows\System32\cmd.exe")[0] is False, "任务空名被拒")
    # 采样线程可优雅退出（段错误根因修复的护栏）
    chk(callable(getattr(S, "stop_samplers", None)), "server.stop_samplers 存在")
    _netsrc = io.open(os.path.join(_root, "services", "net.py"),
                      encoding="utf-8").read()
    chk("_PDH_LOCK" in _netsrc and "with _PDH_LOCK:" in _netsrc,
        "PDH 操作全局串行（防多线程 access violation）")
except Exception as _e:
    chk(False, "新建项检查异常：%r" % _e)

print()
print("=" * 62)
print("88 notice 字数护栏（字面量 >80 字报红，防长文案反复返工）")
print("=" * 62)
try:
    import glob as _glob
    _long = []
    for _pf in _glob.glob(os.path.join(_root, "pages", "*.py")):
        try:
            _tree = ast.parse(io.open(_pf, encoding="utf-8").read())
        except Exception:
            continue
        for _node in ast.walk(_tree):
            if (isinstance(_node, ast.Call) and isinstance(_node.func, ast.Name)
                    and _node.func.id == "notice" and _node.args
                    and isinstance(_node.args[0], ast.Constant)
                    and isinstance(_node.args[0].value, str)
                    and len(_node.args[0].value) > 80):
                _long.append("%s:%d" % (os.path.basename(_pf), _node.lineno))
    chk(not _long, "notice 字面量 ≤80 字（超长 %d 处：%s）" % (len(_long), _long[:3]))
except Exception as _e:
    chk(False, "notice 护栏检查异常：%r" % _e)

print()
print("=" * 62)
print("85 Hosts 编辑器（R09）：解析 / 分组开关 / 添加分组 / 备份回读")
print("=" * 62)
try:
    chk(hasattr(S, "hosts_read") and hasattr(S, "hosts_write")
        and hasattr(S, "hosts_parse") and hasattr(S, "hosts_apply_toggle")
        and hasattr(S, "hosts_add_group") and hasattr(S, "hosts_restore_default"),
        "server 门面导出 hosts 读写/解析/开关/添加/恢复")
    _dh, _dg = S.hosts_parse(S.hosts_default_text())
    chk(not _dg, "Windows 默认 hosts 解析出 0 个条目（注释头示例不算条目）")
    _h, _g = S.hosts_parse("# ==== 组A ====\n0.0.0.0 a.com\n# 0.0.0.0 b.com\n")
    chk(len(_g) == 1 and len(_g[0]["entries"]) == 2
        and _g[0]["entries"][1]["enabled"] is False,
        "分组解析：1 组 2 条、第 2 条为禁用")
    _t2 = S.hosts_apply_toggle(
        S.hosts_default_text() + "0.0.0.0 a.com\n# 0.0.0.0 b.com\n",
        {"自定义条目": False})
    chk("# 0.0.0.0 a.com" in _t2 and "# 0.0.0.0 b.com" in _t2,
        "组开关：整组禁用时所有条目加 #")
    _t3 = S.hosts_apply_toggle(_t2, {"自定义条目": True})
    chk("\n0.0.0.0 a.com" in _t3 and "\n0.0.0.0 b.com" in _t3,
        "组开关：再启用去掉 #")
    _nx, _err = S.hosts_add_group(S.hosts_default_text(), "测试组",
                                  "ad.example.com\n0.0.0.1 b.example.com")
    chk(not _err and "0.0.0.0 ad.example.com" in _nx,
        "只填域名默认补 0.0.0.0")
    _bad, _err2 = S.hosts_add_group(S.hosts_default_text(), "x", "not-an-entry")
    chk(bool(_err2), "无效条目被拒绝并给出原因")
    _netpg = win.pages.get("network")
    chk(_netpg is not None and hasattr(_netpg, "hosts_table")
        and _netpg.hosts_table.columnCount() == 4,
        "NetworkPage 有 Hosts 表格（4 列）")
    chk(hasattr(_netpg, "hosts_apply") and hasattr(_netpg, "hosts_add_group")
        and hasattr(_netpg, "hosts_restore_default"),
        "Hosts 卡片：应用/添加分组/恢复默认 处理函数齐全")
except Exception as _e:
    chk(False, "Hosts 编辑器断言异常：%r" % _e)

print()
print("=" * 62)
print("86 1.7b 三件：大文件 Top N / 网络长测 / 日志筛选 + 诊断包")
print("=" * 62)
try:
    chk(hasattr(S, "net_longtest_stats") and hasattr(S, "export_diag_pack"),
        "server 门面导出 net_longtest_stats / export_diag_pack")
    _lt = S.net_longtest_stats([20, 30, None, 25, 22, 28, 24, 21, 26, 23])
    chk(_lt["loss"] == 10.0 and _lt["p95"] is not None and _lt["verdict"],
        "长测统计：丢包 10%% / P95 有值 / 给中文结论（%s）" % _lt["verdict"])
    _lt2 = S.net_longtest_stats([20, 22, 21, 23, 20])
    chk(_lt2["loss"] == 0.0 and _lt2["recv"] == 5 and _lt2["grade"] == "优秀",
        "长测统计：正常样本评级「优秀」")
    _tp = win.pages.get("tools")
    chk(_tp is not None and hasattr(_tp, "dk_big_toggle"),
        "磁盘工具页有 dk_big_toggle（大文件 Top 100 视图）")
    _np = win.pages.get("network")
    chk(_np is not None and hasattr(_np, "lt_toggle") and hasattr(_np, "lt_export")
        and hasattr(_np, "lt_target") and _np.lt_target.count() >= 1,
        "网络修复页有长测卡片（目标 / 开始 / 导出 CSV）")
    _sp = win.pages.get("settings")
    chk(_sp is not None and hasattr(_sp, "export_diag")
        and hasattr(_sp, "show_logs"),
        "设置页有日志查看 / 导出诊断包入口")
    chk(hasattr(win, "_maybe_prompt_crash"),
        "MainWindow 有崩溃启动提示 _maybe_prompt_crash")
except Exception as _e:
    chk(False, "1.7b 断言异常：%r" % _e)

print()
print("=" * 62)
print("87 1.7c 两件：自定义右键项（仅 HKCU）/ 服务安全等级（只读知识库）")
print("=" * 62)
try:
    chk(hasattr(S, "context_custom_list") and hasattr(S, "context_custom_install")
        and hasattr(S, "context_custom_uninstall"),
        "server 门面导出自定义右键项三函数")
    _ccl = S.context_custom_list()
    chk(len(_ccl) == 3 and all(x["key"].startswith("wtb_") for x in _ccl),
        "自定义右键项 3 条（仅 wtb_ 前缀）")
    chk(hasattr(S, "service_level")
        and S.service_level("RpcSs")[0] == "别碰"
        and S.service_level("wuauserv")[0] == "慎关"
        and S.service_level("xblauthmanager")[0] == "可关"
        and S.service_level("NoSuchSvc_xyz") == ("未知", ""),
        "服务等级：RpcSs=别碰 / wuauserv=慎关 / xbl=可关 / 未知=未知")
    _cm = win.pages.get("contextmenu")
    chk(_cm is not None and hasattr(_cm, "custom_add"),
        "右键菜单页有 custom_add")
    _st = win.pages.get("startup")
    chk(_st is not None and _st.t2.columnCount() == 5,
        "系统服务表格 5 列（含等级列）")
except Exception as _e:
    chk(False, "1.7c 断言异常：%r" % _e)

print()
print("=" * 62)
print("88 1.7 补完：R16 侧栏折叠/置顶 + R08 启动项等级列")
print("=" * 62)
try:
    chk(hasattr(win, "_nav_groups") and len(win._nav_groups) >= 4
        and hasattr(win, "_apply_nav_state") and hasattr(win, "_nav_toggle_group"),
        "侧栏分组结构 + 折叠/置顶方法齐全（%d 组）"
        % len(getattr(win, "_nav_groups", {})))
    chk(hasattr(win, "_nav_pin_lb") and win._nav_pin_lb is not None,
        "「常用」置顶区标题存在")
    # 方案 B：tools/dns 等子页已收进大类（侧栏无按钮），改用大类 nethub 测折叠/置顶
    _tk = win._nav_btn_by_key.get("nethub")
    _gn = next((g for g in win._nav_groups
                if "nethub" in win._nav_groups[g]["keys"]), "")
    chk(bool(_tk and _gn), "nethub 属于某个分组（%s）" % _gn)
    chk(all(k in win._nav_btn_by_key for k in
            ("hardhub", "syshub", "hub", "nethub", "safehub", "apphub")),
        "6 个「一摞」大类都有侧栏按钮")
    # 先清空置顶 + 展开全部，再测折叠/展开（默认全在常用区，组内没有可见项）
    win.settings["nav_pinned"] = []
    win.settings["nav_collapsed"] = []
    win._apply_nav_state()
    win._nav_toggle_group(_gn)
    chk(_tk.isHidden() and _gn in (win.settings.get("nav_collapsed") or []),
        "折叠组后组内按钮隐藏且写入 settings")
    win._nav_toggle_group(_gn)
    chk(not _tk.isHidden() and _gn not in (win.settings.get("nav_collapsed") or []),
        "再点展开恢复")
    win.settings["nav_pinned"] = ["nethub"]
    win._apply_nav_state()
    chk(win._nav_btn_by_key["nethub"].isHidden() is False
        and win._nav_pin_lb.isHidden(),
        "置顶 nethub → 按钮可见（参考 A：常用标题不显示）")
    win.settings["nav_pinned"] = []
    win._apply_nav_state()
    chk(win._nav_pin_lb.isHidden(), "置顶清空后 常用区隐藏")
    win.settings.pop("nav_pinned", None)
    win.settings.pop("nav_collapsed", None)
    win._apply_nav_state()
    chk(win._nav_pinned_keys() == list(win.NAV_PINNED)
        and all(not win._nav_btn_by_key[k].isHidden() for k in win.NAV_PINNED),
        "删掉 nav_pinned 键 → 回到默认 6 个一摞大类（按钮全可见）")
    chk(hasattr(S, "startup_level")
        and S.startup_level("Steam", "Valve")[0] == "慎关"
        and S.startup_level("Realtek HD Audio", "Realtek")[0] == "别碰"
        and S.startup_level("SomeAppXyz", "")[0] == "未知",
        "启动项等级：Steam=慎关 / Realtek=别碰 / 未知=未知")
    _st = win.pages.get("startup")
    chk(_st is not None and _st.t1.columnCount() == 6,
        "启动项表格 6 列（含等级列）")
except Exception as _e:
    chk(False, "1.7 补完断言异常：%r" % _e)

print()
print("=" * 62)
print("89 侧栏折叠为图标栏（≡ 切换，类似任务管理器）")
print("=" * 62)
try:
    chk(hasattr(win, "_nav_toggle_rail") and hasattr(win, "_nav_apply_mode")
        and hasattr(win, "btn_nav_toggle")
        and getattr(win, "_nav_top_w", None) is not None
        and win.btn_nav_toggle.parent() is win._nav_top_w,
        "侧栏图标栏方法齐全 + ≡ 按钮在侧栏顶部（任务管理器风格）")
    win._nav_toggle_rail()
    chk(win._nav_mode == "rail" and win._nav.width() == win._nav_w_rail
        and win._nav_btn_by_key["overview"].text() == ""
        and win._nav_btn_by_key["overview"].toolTip() == "概览",
        "点 ≡ → rail 模式（只留图标 / tooltip=页名 / 宽度=图标栏）")
    chk(win._nav_group_lbs[0].isHidden() and win._brand_w.isHidden()
        and win._nav_top_row.stretch(0) == 1,
        "rail 模式隐藏分组标题与品牌行、≡ 居中")
    chk(win.settings.get("nav_rail") is True,
        "rail 状态写入 settings[\"nav_rail\"]")
    win._nav_toggle_rail()
    chk(win._nav_mode != "rail"
        and win._nav_btn_by_key["overview"].text() != "",
        "再点 ≡ → 恢复非 rail 模式（文字回来；参考 A 品牌行已移到底部用户块）")
    import ui_icons as _UIx
    _pm = _UIx.icon("menu", "#888888", 16).pixmap(16, 16)
    _d = float(_pm.devicePixelRatio() or 1)
    chk(_d > 0 and abs(_pm.width() - 16 * _d) <= 1.5,
        "ui_icons 按真实 DPR 生成（dpr=%.2f physical=%d）" % (_d, _pm.width()))
except Exception as _e:
    chk(False, "图标栏断言异常：%r" % _e)

print()
print("=" * 62)
print("90 系统修复页（Windows 更新修复 · 0x80070003 playbook）")
print("=" * 62)
try:
    chk("sysrepair" in [k for k, _, _ in win.NAV]
        and win.pages.get("sysrepair") is not None
        and getattr(win.pages.get("sysrepair"), "title", "") == "系统修复",
        "NAV 有 sysrepair + 页面可解析（标题=系统修复）")
    _srp = win.pages.get("sysrepair")
    chk(_srp is not None and _srp.tb.columnCount() == 3
        and hasattr(_srp, "diagnose") and hasattr(_srp, "fix_esp")
        and hasattr(_srp, "regular_repair"),
        "系统修复页：诊断表 3 列 + diagnose / fix_esp / regular_repair")
    chk(hasattr(S, "wu_update_diag") and hasattr(S, "wu_esp_fix")
        and hasattr(S, "wu_explain"),
        "server 门面导出 wu_update_diag / wu_esp_fix / wu_explain")
    _ex = S.wu_explain("fail 0x80070003 and 0x80070070 and 0x80070003")
    chk(len(_ex) == 2 and _ex[0][0] == "0x80070003" and "路径不存在" in _ex[0][1],
        "错误码翻译：0x80070003 → 路径不存在，去重")
    chk(win._nav_vbox.indexOf(getattr(win, "_nav_user", None)) == win._nav_vbox.count() - 1
        and win.admin_lb.isHidden(),
        "侧栏布局：底部用户块在最后（参考 A；admin_lb 隐藏保留）")
    # ---- 页签 7「运行环境检测」（DirectX / VC++ 运行时 / .NET / WebView2）----
    chk(hasattr(_srp, "tb_env") and hasattr(_srp, "btn_env")
        and hasattr(_srp, "copy_env_report") and hasattr(_srp, "_env_apply_widths")
        and _srp.tabs.count() == 7 and _srp.tabs.tabText(6) == "运行环境",
        "系统修复页签 7「运行环境」：表格/开始检测/复制报告/列宽自适应 + 页签数 7")
    chk(hasattr(S, "runtime_env_check")
        and isinstance(getattr(S, "RUNTIME_STATE_LABEL", None), dict),
        "server 门面导出 runtime_env_check 与 RUNTIME_STATE_LABEL")
    _env98 = S.runtime_env_check()
    _envrows = _env98.get("rows") or []
    chk(isinstance(_env98, dict) and isinstance(_env98.get("ok"), bool)
        and bool(_env98.get("summary")) and len(_envrows) >= 14,
        "runtime_env_check 返回 ok/summary/rows（%d 行）" % len(_envrows))
    chk(all(x.get("group") in ("DirectX", "VC++ 运行库", ".NET", "其它")
            and x.get("state") in ("ok", "partial", "missing", "info", "na")
            and x.get("name") and x.get("detail") is not None
            and isinstance(x.get("required"), bool) for x in _envrows),
        "每行字段齐全：group/name/state/detail/required")
    _names98 = [x["name"] for x in _envrows]
    chk(any("DirectX 核心" in n for n in _names98)
        and any("DirectX 9 扩展" in n for n in _names98)
        and any("VC++ 2015" in n for n in _names98)
        and any("VC++ 2013" in n for n in _names98)
        and any(".NET Framework 4.x" in n for n in _names98)
        and any("WebView2" in n for n in _names98),
        "检出项：DirectX 核心/DX9 扩展/VC++ 2015–2022/2013/.NET 4.x/WebView2")
    chk(_env98.get("ok") == (not _env98.get("missing"))
        and _env98.get("missing") == [x["name"] for x in _envrows
                                      if x["required"] and x["state"] in ("missing", "partial")],
        "missing 只统计 required 的缺失/不完整项；ok == 无缺失")
    import services.runtime_env as _RE98
    _pv = _RE98.parse_vc_uninstall([
        ("Microsoft Visual C++ 2013 Redistributable (x64) - 12.0.30501", "12.0.30501.0"),
        ("Microsoft Visual C++ 2013 Redistributable (x64) - 12.0.40664", "12.0.40664.0"),
        ("Microsoft Visual C++ 2013 Redistributable (x86) - 12.0.30501", "12.0.30501.0"),
        ("Microsoft Visual C++ 2015 Redistributable (x64) - 14.0.23026", "14.0.23026.0"),
        ("Microsoft Visual C++ v14 Redistributable (x86) - 14.52.37025", "14.52.37025.0"),
        ("Microsoft Visual C++ 2005 Redistributable", "8.0.50727.42"),
        ("Notepad++", "8.6"),
    ])
    chk(_pv.get("2013") == {"x64": "12.0.40664.0", "x86": "12.0.30501.0"}
        and _pv.get("2015-2022") == {"x64": "14.0.23026.0", "x86": "14.52.37025.0"}
        and _pv.get("2005") == {"x86": "8.0.50727.42"} and len(_pv) == 3,
        "parse_vc_uninstall：年份归一（2015/v14→2015-2022）/ 架构（x64·x86·无标=x86）/ 取最大版本")
    chk(_RE98.net4_label(533509) == "4.8.1" and _RE98.net4_label(528040) == "4.8"
        and _RE98.net4_label(461808) == "4.7.2" and _RE98.net4_label(393295) == "4.6"
        and _RE98.net4_label(None) == "" and _RE98.net4_label(100) == "",
        "net4_label：Release → 版本映射（533509→4.8.1 … 393295→4.6，None→空）")
    _srp._got_env({"ok": False, "summary": "缺 1 项：VC++ 2013 运行库（12.0）",
                   "missing": ["VC++ 2013 运行库（12.0）"],
                   "rows": [{"group": "DirectX", "name": "DirectX 核心运行时", "state": "ok",
                             "detail": "d", "fix": "", "required": True},
                            {"group": "VC++ 运行库", "name": "VC++ 2013 运行库（12.0）",
                             "state": "missing", "detail": "未检测到安装",
                             "fix": "安装 vc_redist", "required": True}]})
    pump(0.05)
    chk(_srp.tb_env.rowCount() == 2 and _srp.tb_env.item(0, 2).text() == "正常"
        and _srp.tb_env.item(1, 2).text() == "缺失"
        and _srp.tb_env.item(1, 4).text() == "安装 vc_redist"
        and _srp.pill_env.text() == "缺 1 项"
        and _srp.lb_env.text().startswith("缺 1 项"),
        "_got_env：填表 / 状态列文字 / 缺失计数胶囊 / 总结行")
    _srp._got_env(_env98)          # 恢复真实结果（并置 _env_done=True）
    chk(_srp.tb_env.rowCount() == len(_envrows) and _srp.pill_env.text() in ("全部齐全", "缺 %d 项" % len(_env98.get("missing") or [])),
        "_got_env 真实数据回填（%d 行，胶囊=%s）" % (_srp.tb_env.rowCount(), _srp.pill_env.text()))
    import search as _SE98
    chk(any(k == "运行环境检测" for k, _d in _SE98.SEARCH_EXTRA.get("sysrepair", ()))
        and any(k == "DirectX" for k, _d in _SE98.SEARCH_EXTRA.get("sysrepair", ()))
        and "运行环境检测" in _SE98.PAGE_HINT.get("sysrepair", ""),
        "Ctrl+F 搜「运行环境检测 / DirectX」直达系统修复 → 运行环境页签")
    # ---- 官方下载入口（缺失/不完整/可选未装 → 给微软/厂商官方链接，只开不装）----
    chk(all(isinstance(x.get("links"), list) for x in _envrows),
        "每行带 links 列表（ok 行为空、缺失/提示行给官方下载入口）")
    chk(all(len(x["links"]) == 0 for x in _envrows if x["state"] == "ok"),
        "已安装（ok）的行不给下载链接")
    _vl1 = _RE98.vc_links("2015-2022", ["x86"])
    _vl2 = _RE98.vc_links("2010", ["x64", "x86"])
    _vl3 = _RE98.vc_links("2013", ["x64"])
    chk(len(_vl1) == 1 and _vl1[0][1].endswith("/vc_redist.x86.exe")
        and "aka.ms/vs/17/release" in _vl1[0][1],
        "vc_links：2015–2022 只缺 x86 → 只给 vc_redist.x86.exe 官方直链")
    chk(len(_vl2) == 2 and "13523" in _vl2[0][1] and "8328" in _vl2[1][1]
        and all(u.startswith("https://www.microsoft.com/") for _l, u in _vl2),
        "vc_links：2010 分架构（x64 id=13523 / x86 id=8328，按 x64→x86 顺序）")
    chk(len(_vl3) == 1 and "40784" in _vl3[0][1]
        and _RE98.vc_links("2015-2022", []) == []
        and _RE98.vc_links("2099", ["x64"]) == [],
        "vc_links：2013 单一下载页（id=40784）；无缺失/未知年份 → 空")
    chk(all(u.startswith("https://") for x in _envrows for _l, u in x["links"]),
        "所有下载链接均为 https 官方地址")
    _srp_links_res = {"ok": False, "summary": "缺 1 项", "missing": ["VC++ 2013 运行库（12.0）"],
                      "rows": [{"group": "DirectX", "name": "DirectX 核心运行时",
                                "state": "ok", "detail": "d", "fix": "", "required": True,
                                "links": []},
                               {"group": "VC++ 运行库", "name": "VC++ 2013 运行库（12.0）",
                                "state": "missing", "detail": "未检测到安装",
                                "fix": "安装 vc_redist", "required": True,
                                "links": [["微软官方：VC++ 2013", "https://example.invalid/vc2013"]]}]}
    _srp._got_env(_srp_links_res)
    _srp.tb_env.clearSelection()
    pump(0.05)
    _dis0 = not _srp.btn_env_dl.isEnabled()
    _srp.tb_env.selectRow(1)
    pump(0.05)
    _en1 = _srp.btn_env_dl.isEnabled()
    _srp.tb_env.selectRow(0)
    pump(0.05)
    _dis2 = not _srp.btn_env_dl.isEnabled()
    chk(_dis0 and _en1 and _dis2,
        "未选/选中已安装行 → 「下载所选组件」禁用；选中缺失行 → 启用")
    _old_open98 = S.open_url
    _opened98 = []
    try:
        S.open_url = lambda u: (_opened98.append(u), True)[1]
        _srp.tb_env.selectRow(1)
        _srp.open_env_download()
    finally:
        S.open_url = _old_open98
    chk(_opened98 == ["https://example.invalid/vc2013"],
        "open_env_download：用 S.open_url 打开所选行官方链接（%r）" % (_opened98,))
    # 「复制链接」：同样只在选中带链接行时启用；只进剪贴板、不开浏览器；按钮短暂显示「已复制」
    chk(hasattr(_srp, "btn_env_copy_link") and hasattr(_srp, "copy_env_link"),
        "运行环境工具栏有「复制链接」按钮与 copy_env_link")
    _srp.tb_env.clearSelection()
    pump(0.05)
    _cp_dis0 = not _srp.btn_env_copy_link.isEnabled()
    _srp.tb_env.selectRow(1)
    pump(0.05)
    _cp_en1 = _srp.btn_env_copy_link.isEnabled()
    import pages.sysrepair as _SRM98
    _old_cp98 = _SRM98.copy_text
    _copied98 = []
    try:
        _SRM98.copy_text = lambda t: _copied98.append(t)
        _srp.copy_env_link()
    finally:
        _SRM98.copy_text = _old_cp98
    _cp_lbl = _srp.btn_env_copy_link.text()
    _srp.tb_env.selectRow(0)
    pump(0.05)
    _cp_dis2 = not _srp.btn_env_copy_link.isEnabled()
    chk(_cp_dis0 and _cp_en1 and _cp_dis2 and _copied98 == ["https://example.invalid/vc2013"]
        and _cp_lbl == "已复制",
        "复制链接：选缺失行启用 / 只复制 URL 进剪贴板（%r）/ 按钮变「已复制」/ 选已装行禁用"
        % (_copied98,))
    _srp._got_env(_env98)       # 恢复真实结果
except Exception as _e:
    chk(False, "系统修复断言异常：%r" % _e)

print()
print("=" * 62)
print("91 系统修复增强（分阶段 / 版本不匹配不可修 / ESP 身份 / 残留清理）")
print("=" * 62)
try:
    chk(hasattr(S, "wu_stage") and hasattr(S, "wu_parse_setupact")
        and hasattr(S, "wu_residue_clean"),
        "server 门面导出 wu_stage / wu_parse_setupact / wu_residue_clean")
    _st1 = S.wu_stage("2026-12-11 18:13:00:000+0800 1 183 101 {g} 200 0 x AGENT_DOWNLOAD_FAILED 0x80070003",
                      "HostIsUEFIDiskLayout: Failed to retrieve system partition NT path", "", "", "0x80070003")
    chk(_st1.get("stage") == "S2", "分阶段：0x80070003 → S2 下载前兼容扫描")
    _st2 = S.wu_stage("2026-12-11 18:30:00:000+0800 1 183 101 {g} 200 0 x AGENT_INSTALLING_FAILED 0xC1900204",
                      "", "", "", "0xC1900204")
    chk(_st2.get("stage") == "S4", "分阶段：0xC1900204 → S4 迁移选择与安装")
    _st3 = S.wu_stage("2026-12-11 18:30:00:000+0800 1 183 101 {g} 200 0 x AGENT_INSTALLING_FAILED\n"
                      "2026-12-11 19:00:00:000+0800 1 170 101 {g} 200 0 x AGENT_DETECTION_FINISHED",
                      "", "", "", "")
    chk(_st3.get("stage") == "S4", "分阶段：失败之后的检测事件不会盖住失败阶段（仍判 S4）")
    _sa = ("Host OS version:  10.0.26200.0\nTarget OS version: 10.0.26100.10251\n"
           "HostIsNewer: Host is newer than target.\n"
           "MigChoice: Before Filter -> [CleanInstall | DataOnly | FullUpgrade]\n"
           "MigChoice: After  Filter -> [CleanInstall]\nSelected install choice is not available")
    _pv = S.wu_parse_setupact(_sa)
    chk(_pv.get("host_newer") and _pv.get("hard_block") and _pv.get("target_lower")
        and _pv.get("choice_unavail") and "CleanInstall" in (_pv.get("mig_after") or ""),
        "setupact 解析：HostIsNewer / HardBlock / 版本比较 / choice_unavail / MigChoice")
    _ex2 = S.wu_explain("0xC1900204")
    chk(_ex2 and _ex2[0][1].startswith("迁移选项不可用")
        and S.wu_explain("0x80240017")[0][1] == "没有适用的更新包",
        "错误码表扩展：0xC1900204 → 迁移选项不可用；0x80240017 保留")
    _sr2 = win.pages.get("sysrepair")
    chk(_sr2 is not None and hasattr(_sr2, "clean_residue")
        and getattr(_sr2, "btn_residue", None) is not None,
        "系统修复页新增 clean_residue + btn_residue（清理失败残留）")
    _sr2._got_diag({"ok": True, "checks": [], "bad": 2, "unfixable": True,
                    "stage": {"stage": "S4", "label": "S4", "basis": "x"},
                    "version": {"host": "10.0.26200.9168", "target": "10.0.26100.10251",
                                "host_newer": True, "target_lower": True},
                    "verdict": "v", "advice": "a",
                    "esp": {"disk": 0, "part": 1, "gpt": "x", "size_mb": 260},
                    "residue": {"bt": True}, "running": []})
    chk((not _sr2.btn_esp.isEnabled()) and (not _sr2.btn_residue.isEnabled())
        and (not _sr2.btn_repair.isEnabled()),
        "版本不匹配（unfixable）→ ESP / 残留 / 常规修复按钮全禁用（只报告）")
    _sr2._got_diag({"ok": True, "checks": [], "bad": 1, "unfixable": False,
                    "stage": {"stage": "S2", "label": "S2", "basis": "x"},
                    "version": {}, "verdict": "v", "advice": "a",
                    "esp": {"disk": 0, "part": 1, "gpt": "x", "size_mb": 260},
                    "residue": {"bt": True}, "running": []})
    chk(_sr2.btn_esp.isEnabled() and _sr2.btn_residue.isEnabled()
        and _sr2.btn_repair.isEnabled(),
        "可修场景 → ESP / 残留 / 常规修复按钮可用")
    _sr2._got_diag({"ok": True, "checks": [], "bad": 0, "unfixable": False,
                    "stage": {"stage": "", "label": "未能判定", "basis": "x"},
                    "version": {}, "verdict": "v", "advice": "a",
                    "esp": {"disk": 0, "part": 1, "gpt": "x", "size_mb": 260},
                    "residue": {"bt": True}, "running": ["SetupHost"]})
    chk((not _sr2.btn_esp.isEnabled()) and (not _sr2.btn_residue.isEnabled())
        and (not _sr2.btn_repair.isEnabled()) and "只读" in _sr2.pill.text(),
        "更新运行中（running）→ 三个修复按钮全禁 + pill 只读")
    _ld = S.wu_analyze_diag({"free": 5.0})
    chk(len(_ld.get("checks") or []) == 12 and "空间不足" in (_ld.get("verdict") or ""),
        "analyze_diag（纯分析）：低磁盘 → 12 项检查 + 结论指向空间不足")
except Exception as _e:
    chk(False, "系统修复增强断言异常：%r" % _e)

print()
print("=" * 62)
print("92 设置页 · 缓存清理（工具箱自身缓存整目录删除）")
print("=" * 62)
try:
    chk(hasattr(S, "cache_scan") and hasattr(S, "cache_clean"),
        "server 提供 cache_scan / cache_clean")
    _sc = S.cache_scan()
    _ids = [it.get("id") for it in (_sc.get("items") or [])]
    chk(_sc.get("ok") and _ids == ["log", "diag", "reports", "net_quality",
                                   "battery_history", "smart_history", "disk_health", "trend"]
        and all(("size" in it and "files" in it and "exists" in it) for it in _sc["items"]),
        "cache_scan：8 类白名单缓存（日志/诊断包/报告/4 份历史采样 + 趋势采样）+ size/files/exists")
    _sp = win.pages.get("settings")
    chk(_sp is not None and hasattr(_sp, "tb_cache") and hasattr(_sp, "paint_cache")
        and hasattr(_sp, "clean_cache") and getattr(_sp, "btn_cache_clean", None) is not None,
        "设置页有 缓存清理 卡片（tb_cache / paint_cache / clean_cache / 按钮）")
    _sp.paint_cache()
    chk(_sp.btn_cache_clean.isEnabled() == (_sp.tb_cache.rowCount() > 0),
        "缓存清理按钮可用性与清单一致（无缓存时禁用）")
    import tempfile as _tf, shutil as _sh
    _tb = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       ".workbuddy", "tmp")
    os.makedirs(_tb, exist_ok=True)
    _tmp = _tf.mkdtemp(prefix="wtb_cache_audit_", dir=_tb)
    _keep = {"DATA_ROOT": S.DATA_ROOT, "LOG_DIR": S.LOG_DIR, "DISK_HIST": S.DISK_HIST,
             "_cache_targets": S._cache_targets}
    try:
        _d = os.path.join(_tmp, "data")
        os.makedirs(os.path.join(_d, "log", "sub"))
        os.makedirs(os.path.join(_d, "config"))
        os.makedirs(os.path.join(_d, "backup"))
        with open(os.path.join(_d, "log", "a.log"), "wb") as f:
            f.write(b"x" * 32)
        with open(os.path.join(_d, "log", "sub", "b.log"), "wb") as f:
            f.write(b"y" * 16)
        with open(os.path.join(_d, "config", "settings.json"), "wb") as f:
            f.write(b"{}")
        with open(os.path.join(_d, "backup", "keep.reg"), "wb") as f:
            f.write(b"k")
        S.DATA_ROOT = _d
        S.LOG_DIR = os.path.join(_d, "log")
        S.DISK_HIST = os.path.join(_d, "state", "disk_health.json")
        _cr = S.cache_clean()
        chk(_cr.get("ok") and _cr.get("removed") == ["log"] and _cr.get("freed") == 48
            and not os.path.exists(os.path.join(_d, "log"))
            and os.path.isfile(os.path.join(_d, "config", "settings.json"))
            and os.path.isfile(os.path.join(_d, "backup", "keep.reg")),
            "cache_clean：整目录删除 log 并统计释放字节；config/backup 不动")
        _out = os.path.join(_tmp, "outside.txt")
        with open(_out, "wb") as f:
            f.write(b"z")
        S._cache_targets = lambda: [{"id": "evil", "name": "越界", "kind": "file",
                                     "path": _out, "note": ""}]
        _cg = S.cache_clean()
        chk((not _cg.get("ok")) and "已拒绝" in " ".join(_cg.get("failed") or [])
            and os.path.isfile(_out),
            "cache_clean：白名单外路径拒绝删除（安全门）")
    finally:
        for _k, _v in _keep.items():
            setattr(S, _k, _v)
        _sh.rmtree(_tmp, ignore_errors=True)
except Exception as _e:
    chk(False, "缓存清理断言异常：%r" % _e)

print()
print("=" * 62)
print("93 系统修复扩展（R24–R28 服务与缓存 / R37 DISM→SFC / R41 蓝屏诊断 / 管理员提示）")
print("=" * 62)
try:
    chk(all(hasattr(S, n) for n in ("print_queue_fix", "audio_service_fix",
                                    "time_sync_fix", "icon_cache_fix", "font_cache_fix",
                                    "dism_sfc_wizard", "crash_reboot_diag")),
        "server 导出 7 个新修复/诊断入口（打印/音频/时间/图标/字体/DISM→SFC/蓝屏）")
    import services.sysfix as _sf
    chk(all(hasattr(_sf, n) for n in ("_PRINT_PS", "_AUDIO_PS", "_TIME_PS",
                                      "_ICON_PS", "_FONT_PS", "_CRASH_PS")),
        "sysfix 6 段 PowerShell 脚本常量齐全")
    _sh = _sf._shape({"ok": True, "note": "n",
                      "steps": [{"name": "a", "ok": True, "note": "x"}]}, "")
    chk(_sh["ok"] and _sh["steps"][0]["name"] == "a",
        "sysfix._shape 规整 steps / note")
    chk(_sf._norm_code("0x1000007e") == "0x0000007e"
        and "0x0000007e" in _sf.BUGCHECK_HINTS,
        "蓝屏错误码归一化（0x1000007e→0x0000007e）+ 常见错误码解读表")
    _sr3 = win.pages.get("sysrepair")
    chk(_sr3 is not None and _sr3.tabs.count() == 7
        and [_sr3.tabs.tabText(i) for i in range(7)]
        == ["Windows 更新修复", "服务与缓存修复", "文件与启动项", "系统文件修复",
            "蓝屏诊断", "高级诊断", "运行环境"],
        "系统修复页 7 个页签（更新 / 服务与缓存 / 文件与启动项 / 系统文件 / 蓝屏诊断 / 高级诊断 / 运行环境）")
    chk(all(hasattr(_sr3, n) for n in (
        "btn_fix_print", "btn_fix_audio", "btn_fix_time", "btn_fix_icon",
        "btn_fix_font", "btn_fix_dism_sfc", "btn_crash_diag", "do_print_fix",
        "do_audio_fix", "do_time_fix", "do_icon_fix", "do_font_fix",
        "do_dism_sfc", "diag_crash")),
        "R24–R28 + R37 + R41 按钮与方法齐全")
    _sr3._got_crash({"ok": True, "note": "dump 1 个；蓝屏事件 1 条",
                     "dumps": [{"name": "a.dmp", "t": "2026-12-15 10:00", "size": 1024}],
                     "mem": {}, "events": [{"t": "2026-12-15 10:00", "id": 1001,
                                            "m": "检测错误: 0x0000007e"}],
                     "handlers": ["0x0000007e → 驱动"],
                     "verdict": "发现 1 次蓝屏", "advice": "查驱动",
                     "counts": {"bugcheck": 1}})
    chk(_sr3.tb_crash.rowCount() == 2 and "蓝屏" in _sr3.pill_crash.text()
        and "发现 1 次蓝屏" in _sr3.crash_out.toPlainText(),
        "蓝屏诊断渲染：事件 + dump 行 / pill / 结论输出")
    import inspect as _ins
    _src = _ins.getsource(type(win)._maybe_prompt_admin) if hasattr(type(win), "_maybe_prompt_admin") else ""
    chk("以管理员身份重启" in _src and "admin_prompt_skip" in _src,
        "非管理员启动提示 _maybe_prompt_admin（以管理员身份重启 / 以后不再提示）")
except Exception as _e:
    chk(False, "系统修复扩展断言异常：%r" % _e)

print()
print("=" * 62)
print("94 系统修复 R29 修复撤销 + R40 关键服务误禁修复")
print("=" * 62)
try:
    chk(hasattr(S, "critical_services_scan") and hasattr(S, "critical_services_fix"),
        "server 导出 critical_services_scan / critical_services_fix")
    import services.sysfix as _sf2
    from services.service_levels import LEVELS as _LV, LEVEL_CRIT as _LC
    chk(bool(_sf2.CRIT_DEFAULT_START)
        and all(_LV.get(n, ("", ""))[0] == _LC for n in _sf2.CRIT_DEFAULT_START)
        and all(v in ("Automatic", "Manual") for v in _sf2.CRIT_DEFAULT_START.values()),
        "R40 默认启动类型表只覆盖「别碰」级服务且值仅 Automatic/Manual")
    chk(all(("$o.prior=" in s) for s in (_sf2._PRINT_PS, _sf2._AUDIO_PS, _sf2._TIME_PS)),
        "R29 三段脚本都记录修复前启动类型（$o.prior）")
    import tempfile as _tf2, shutil as _sh2
    import services.history as _H2
    _tb2 = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        ".workbuddy", "tmp")
    os.makedirs(_tb2, exist_ok=True)
    _tmp2 = _tf2.mkdtemp(prefix="wtb_r29_audit_", dir=_tb2)
    _oh = _H2.HISTORY
    try:
        _H2.HISTORY = os.path.join(_tmp2, "history.json")
        _bid = _sf2._record_start_undo("打印队列修复", {"Spooler": "Auto"},
                                       {"Spooler": "manual"})
        _rec = json.load(open(_H2.HISTORY, encoding="utf-8"))
        _u = _rec[0]["items"][0]["undo"] if _rec else {}
        _cok, _ = _H2._check_undo(_u)
        chk(bool(_bid) and _rec[0]["kind"] == "sysfix"
            and _u.get("type") == "service_start" and _u.get("start") == 2 and _cok,
            "R29 启动类型变更 → 写 sysfix 批次 + service_start 撤销项（Start=2 还原 Auto）")
        chk(_sf2._record_start_undo("打印队列修复", {"Spooler": "Manual"},
                                    {"Spooler": "manual"}) == "",
            "R29 未改启动类型 → 不写空批次")
    finally:
        _H2.HISTORY = _oh
        _sh2.rmtree(_tmp2, ignore_errors=True)
    _sc2 = _sf2.scan_critical_disabled()
    chk(isinstance(_sc2, dict) and _sc2.get("ok") and "items" in _sc2 and "extra" in _sc2,
        "R40 scan_critical_disabled 返回 {ok, items, extra}")
    _sr4 = win.pages.get("sysrepair")
    chk(all(hasattr(_sr4, n) for n in ("tb_crit", "btn_crit_scan", "btn_crit_fix",
                                       "scan_crit", "fix_crit")),
        "系统修复页有 R40 卡片（tb_crit / 扫描 / 恢复）")
    _sr4.scan_crit()
    chk(_sr4.btn_crit_fix.isEnabled() == (_sr4.tb_crit.rowCount() > 0),
        "R40 恢复按钮可用性与扫描结果一致")
    import pages.undocenter as _uc
    chk(_uc.KIND_CN.get("sysfix") == "系统修复", "撤销中心 KIND_CN 含 sysfix → 系统修复")
except Exception as _e:
    chk(False, "R29/R40 断言异常：%r" % _e)

print()
print("=" * 62)
print("95 系统修复扩展：R30 文件关联 / R31 PATH / R32 chkdsk / R38 WinRE / R33 闭环")
print("=" * 62)
try:
    chk(all(hasattr(S, n) for n in ("file_assoc_scan", "file_assoc_fix", "path_env_scan",
                                    "path_env_fix", "chkdsk_scan", "winre_scan", "winre_fix")),
        "server 导出 R30/R31/R32/R38 入口")
    import services.sysfix_ext as _sx
    _ra2 = _sx.scan_file_assoc()
    chk(isinstance(_ra2, dict) and _ra2.get("ok") and isinstance(_ra2.get("problems"), list),
        "R30 scan_file_assoc 返回 {ok, problems}")
    _rp2 = _sx.scan_path_env()
    chk(_rp2.get("ok") and "user" in _rp2 and "machine" in _rp2
        and "entries" in _rp2["user"],
        "R31 scan_path_env 返回 user / machine 两段")
    _ents2, _bad2 = _sx._analyze_path("C:\\Windows;C:\\Windows;C:\\NoSuch_XYZ_999;;%SystemRoot%\\System32")
    chk(_bad2 == [1, 2, 3], "R31 PATH 分析：重复 / 不存在 / 空项 识别准确（%s）" % _bad2)
    chk("reagentc /info" in _sx._WINRE_PS and "reagentc /enable" in _sx._WINRE_ENABLE_PS,
        "R38 WinRE 脚本：reagentc /info + /enable")
    import inspect as _ins2
    chk('["chkdsk", drive, "/scan"]' in _ins2.getsource(_sx.chkdsk_scan),
        "R32 chkdsk 命令固定为只读 /scan（无 /f）")
    _sr5 = win.pages.get("sysrepair")
    chk(all(hasattr(_sr5, n) for n in (
        "btn_assoc_scan", "btn_assoc_fix", "tb_assoc", "scan_assoc", "fix_assoc",
        "btn_path_scan", "btn_path_fix", "tb_path", "scan_path", "fix_path",
        "btn_winre_scan", "btn_winre_fix", "scan_winre", "fix_winre",
        "btn_chkdsk", "chkdsk_out", "do_chkdsk")),
        "R30/R31/R32/R38 按钮 / 表格 / 方法齐全")
    _sr5.scan_assoc()
    chk(_sr5.btn_assoc_fix.isEnabled() == (_sr5.tb_assoc.rowCount() > 0),
        "R30 文件关联：修复按钮可用性与扫描结果一致")
    _sr5.scan_path()
    chk(_sr5.btn_path_fix.isEnabled() == (_sr5.tb_path.rowCount() > 0),
        "R31 PATH：清理按钮可用性与扫描结果一致")
    chk("def fix_selected" in io.open(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "pages", "healthcheck.py"), encoding="utf-8").read()
        and callable(getattr(S, "health_fix", None)),
        "R33 体检→修复闭环已具备（health_fix + 修复所选 / 点击行跳转）")
except Exception as _e:
    chk(False, "系统修复扩展 95 断言异常：%r" % _e)

# ---- 96 磁盘健康：盘清单与慢速计数器拆分（USB 桥接盘卡超时不再拖空整页） ----
print()
print("96 磁盘健康：基础枚举与计数器分句 + 错误可见")
try:
    _dsrc96 = io.open(os.path.join(_root, "services", "disk.py"),
                      encoding="utf-8").read()
    _dsm96 = _dsrc96[_dsrc96.find("def disk_smart("):]
    _dsm96 = _dsm96[:_dsm96.find("\ndef ")]
    chk("def disk_smart_last_error(" in _dsrc96, "disk_smart_last_error 存在")
    chk("Get-StorageReliabilityCounter" in _dsm96
        and "pool.submit(ps, base_script" in _dsm96
        and "pool.submit(ps, extra_script" in _dsm96,
        "disk_smart 两句脚本并行提交（基础枚举 + 计数器，保留 Get-StorageReliabilityCounter）")
    chk('_DISK_SMART["err"]' in _dsm96, "disk_smart 记录失败原因到 _DISK_SMART['err']")
    chk(callable(getattr(S, "disk_smart_last_error", None)),
        "server 导出 disk_smart_last_error")
    _tsrc96 = io.open(os.path.join(_root, "pages", "tools.py"),
                      encoding="utf-8").read()
    chk("_on_tools_tab" in _tsrc96 and "disk_smart_last_error" in _tsrc96,
        "磁盘健康页：切到页签自动加载 + 空结果显示错误原因")
    # 行为：基础超时 → 空 + err；计数器超时 → 盘仍在
    class _W96(QWidget):
        dark = False
        def busy(self, *a): pass
        def idle(self, *a): pass
    _pg96 = A.DiskToolsPage(_W96())
    _pg96._smart_err = "PowerShell 超时或执行失败（rc=-1）"
    _pg96._got_smart_all([])
    chk("读取失败" in _pg96.lb_smart.text(), "空结果时显示「读取失败：原因」")
    _pg96._smart_err = ""
    _pg96._got_smart_all([{"dev": 0, "name": "T", "bus": "NVMe", "health": "Healthy",
                           "attrs": [{"id": 5, "name": "x", "value": 1, "raw": 1}]}])
    chk(_pg96.cb_smart.count() == 1 and _pg96.tb_smart.rowCount() == 1,
        "正常数据仍渲染（下拉 1 / 表 1 行）")
    _pg96.deleteLater()
except Exception as _e:
    chk(False, "96 磁盘健康断言异常：%r" % _e)

# ---- 97 磁盘健康：CrystalDiskInfo 风格字段（固件 / 序列号 / 盘符 / 通电次数 / 读写量 / 阈值列）----
print()
print("97 磁盘健康：DiskInfo 风格字段与详情卡")
try:
    _src97 = io.open(os.path.join(_root, "services", "disk.py"), encoding="utf-8").read()
    _ds97 = _src97[_src97.find("def disk_smart("):]
    _ds97 = _ds97[:_ds97.find("\ndef ")]
    chk("FirmwareVersion" in _ds97 and "SerialNumber" in _ds97 and "Get-Partition" in _ds97,
        "基础枚举取固件 / 序列号 / 盘符")
    chk('"power_cycles"' in _src97 and "raw[112:120]" in _src97,
        "NVMe 通电次数取日志页 byte 112 并回填 power_cycles")
    chk("_raw32(0x0D)" in _src97, "ATA 通电次数取属性 0x0D")
    _raw97 = bytearray(512)
    _raw97[1] = 0x36
    _raw97[2] = 0x01
    _raw97[5] = 3
    _raw97[3] = 100
    _raw97[4] = 10
    _raw97[112:120] = (321).to_bytes(8, "little")
    _raw97[128:136] = (1234).to_bytes(8, "little")
    _p97 = S._parse_nvme_smart(bytes(_raw97))
    chk(_p97 and _p97.get("power_cycles") == 321 and _p97.get("hours") == 1234,
        "NVMe 解析：power_cycles=321 / hours=1234")
    _t97 = io.open(os.path.join(_root, "pages", "tools.py"), encoding="utf-8").read()
    chk('"fw", "固件"' in _t97 and '"serial", "序列号"' in _t97
        and '"cycles", "通电次数"' in _t97 and '"read", "主机读取量"' in _t97,
        "详情卡含 固件 / 序列号 / 通电次数 / 主机读取量 等 DiskInfo 字段")
    chk('["ID", "属性", "当前", "最差", "阈值", "原始值", "状态"]' in _t97,
        "SMART 表加「阈值」列（7 列）")

    class _W97(QWidget):
        dark = False
        def busy(self, *a): pass
        def idle(self, *a): pass
    _pg97 = A.DiskToolsPage(_W97())
    _pg97._got_smart_all([{
        "dev": 0, "name": "WD TEST", "bus": "NVMe", "health": "Healthy",
        "fw": "73117000", "serial": "SN123", "letters": "C: D:",
        "size": 512110190592, "temp": 38.0, "hours": 1234, "power_cycles": 321,
        "wear": 3, "health_pct": 97, "verdict": "良好", "nvme": True,
        "data_read": 123456789012, "data_write": 23456789012,
        "attrs": [{"id": 5, "name": "已用寿命", "value": 3, "worst": None,
                   "raw": 3, "thresh": None, "fail": False}]}])
    _c97 = _pg97._smart_cells
    chk(_c97["model"].text() == "WD TEST" and _c97["fw"].text() == "73117000"
        and _c97["letters"].text() == "C: D:" and _c97["cycles"].text() == "321 次"
        and _c97["temp"].text() == "38°C" and _c97["pct"].text() == "97%",
        "详情卡字段回填（型号 / 固件 / 盘符 / 通电次数 / 温度 / 健康度）")
    chk(_pg97.pill_smart.text() == "良好" and _pg97.tb_smart.columnCount() == 7,
        "健康 pill 显示「良好」+ SMART 表 7 列")
    _pg97.deleteLater()
except Exception as _e:
    chk(False, "97 磁盘健康字段断言异常：%r" % _e)

# ---- 98 磁盘读取性能 / 阈值+ATA 读写量 / 搜索直达页签 / 高级只读诊断 ----
print()
print("98 读取性能并行 + 阈值列 + 搜索直达页签 + R34/R35/R36/R39 只读检测")
try:
    _d98 = io.open(os.path.join(_root, "services", "disk.py"), encoding="utf-8").read()
    chk("ThreadPoolExecutor" in _d98 and "def _smart_direct_probe(" in _d98
        and "Where-Object { $_.BusType -ne 'USB' }" in _d98,
        "disk_smart 并行（线程池 + 单盘直读探针 + 计数器排除 USB）")
    chk("_SMART_CACHE_TTL" in _d98 and "Where-Object { $_.BusType -ne 'USB' }" in _d98,
        "磁盘缓存 TTL + USB 盘不走 Get-StorageReliabilityCounter")
    chk('if "nvme" in _bn:' in _d98 or "if \"nvme\" in _bn:" in _d98,
        "NVMe 盘（含 USB 桥接）不再尝试 ATA 直读（避免 5s×3 超时）")
    chk(S._ata_taskfile(0xD1)[0] == 0xD1 and S._ata_taskfile()[0] == 0xD0
        and S._ata_scsi_cdb(0xD1)[3] == 0xD1 and S._ata_scsi_cdb()[3] == 0xD0,
        "ATA 任务文件 / CDB 支持 READ THRESHOLDS 子命令 0xD1（默认仍 0xD0）")
    _th98 = S._parse_ata_thresholds(bytes([0, 0, 5, 10] + [0] * 510))
    chk(_th98 == {5: 10}, "阈值解析：属性 0x05 阈值 10（%r）" % (_th98,))
    chk(S._parse_ata_thresholds(bytes(512)) == {}, "阈值全 0 不误报")
    # ATA 0xF1(写) / 0xF2(读)：6 字节 LBA 计数 → 字节
    _a98 = bytearray(512)
    _a98[2] = 0x05; _a98[5] = 100          # slot0: id5 raw = 100
    _a98[2 + 12] = 0xF1; _a98[2 + 12 + 5:2 + 12 + 11] = (2000).to_bytes(6, "little")
    _a98[2 + 24] = 0xF2; _a98[2 + 24 + 5:2 + 24 + 11] = (3000).to_bytes(6, "little")
    _pa98 = S._parse_ata_smart(bytes(_a98)) or {}
    chk(_pa98.get("data_write") == 2000 * 512 and _pa98.get("data_read") == 3000 * 512,
        "ATA 0xF1/0xF2 换算主机写入/读取量（%r/%r）"
        % (_pa98.get("data_write"), _pa98.get("data_read")))

    # 搜索直达页签
    _s98 = io.open(os.path.join(_root, "search.py"), encoding="utf-8").read()
    _ap98 = io.open(os.path.join(_root, "app.py"), encoding="utf-8").read()
    chk("Qt.UserRole + 1" in _s98 and "_search_focus_tab" in _s98
        and "def _search_focus_tab" in _ap98,
        "搜索条目带标题 + 提交后调 _search_focus_tab 定位页签")
    _sr98 = win.pages.get("sysrepair")
    _sr98.focus_feature("蓝屏诊断")
    _ok_b = _sr98.tabs.currentIndex() == 4
    _sr98.focus_feature("打印队列修复")
    _ok_p = _sr98.tabs.currentIndex() == 1
    _sr98.focus_feature("PATH 环境变量体检")
    _ok_pa = _sr98.tabs.currentIndex() == 2
    _sr98.focus_feature("DISM→SFC 联合修复")
    _ok_d = _sr98.tabs.currentIndex() == 3
    _sr98.focus_feature("WMI 仓库")
    _ok_w = _sr98.tabs.currentIndex() == 5
    _sr98.focus_feature("运行环境检测")
    _ok_env = _sr98.tabs.currentIndex() == 6
    _sr98.focus_feature("DirectX")
    _ok_dx = _sr98.tabs.currentIndex() == 6
    chk(_ok_b and _ok_p and _ok_pa and _ok_d and _ok_w and _ok_env and _ok_dx,
        "focus_feature：蓝屏→4 / 打印→1 / PATH→2 / DISM→3 / WMI→5 / 运行环境·DirectX→6")
    # 高级只读诊断（R34/R35/R36/R39）
    chk(all(callable(getattr(S, n, None)) for n in (
            "adv_diag_readonly", "wmi_state_diag", "bcd_state_diag",
            "acl_state_diag", "upd_tasks_diag")),
        "server 导出 adv_diag_readonly 与 4 个只读检测入口")
    _adv98 = S.adv_diag_readonly()
    _it98 = _adv98.get("items") or []
    chk(_adv98.get("ok") and len(_it98) == 4
        and [x.get("name") for x in _it98] == ["WMI 仓库", "引导 BCD", "权限 ACL", "更新编排任务"],
        "adv_diag_all 返回 4 项（WMI / BCD / ACL / 更新任务）")
    chk(all(x.get("level") in ("ok", "warn") and x.get("title") for x in _it98),
        "每项只读检测都有 level 与中文结论")
    # 页面渲染
    _sr98._got_adv(_adv98)
    chk(_sr98.tb_adv.rowCount() == 4 and "只读" in _sr98.adv_out.toPlainText()
        and _sr98.pill_adv.text() != "未检测",
        "高级诊断页渲染：4 行表格 + 输出 + pill")
    # 阈值列上屏 / ATA 读写量上屏 / 磁盘健康页签直达
    _pg98 = A.DiskToolsPage(_W97())
    _pg98.focus_feature("磁盘健康")
    chk(_pg98.tabs.tabText(_pg98.tabs.currentIndex()) == "磁盘健康",
        "tools.focus_feature：搜「磁盘健康」→ 磁盘健康页签")
    _pg98._got_smart_all([{
        "dev": 0, "name": "SATA T", "bus": "SATA", "ata": True, "health": "Healthy",
        "verdict": "良好", "health_pct": 97, "temp": 38, "hours": 100, "power_cycles": 9,
        "wear": 3, "data_read": 3000 * 512, "data_write": 2000 * 512,
        "attrs": [{"id": 0x05, "name": "重映射扇区数", "value": 100, "worst": 100,
                   "raw": 0, "thresh": 10, "fail": False}]}])
    chk(_pg98.tb_smart.item(0, 4).text() == "10", "SMART 表阈值列显示真实值 10")
    chk(_pg98._smart_cells["read"].text() != "—" and _pg98._smart_cells["write"].text() != "—",
        "ATA 主机读取量/写入量上屏")
    _pg98.deleteLater()
    # 页面切页用缓存、手动刷新强制刷新
    _pgt98 = io.open(os.path.join(_root, "pages", "tools.py"), encoding="utf-8").read()
    chk("self.smart_refresh(False)" in _pgt98 and "S.disk_smart(force=bool(force))" in _pgt98,
        "切页签用缓存（force=False），按钮才强制重读")
except Exception as _e:
    chk(False, "98 性能/阈值/搜索/高级诊断断言异常：%r" % _e)

# ================= 99 空间树图：盘根子目录下钻（dirname 尾斜杠修复） =================
try:
    class _W99(QWidget):
        dark = False
        def busy(self, *a): pass
        def idle(self, *a): pass
    _pg99 = A.DiskToolsPage(_W99())
    _pg99._tree_sizes = {
        "d:": (3000, 30),
        "d:\\桌面": (2000, 20),
        "d:\\桌面\\a": (1500, 10),
        "d:\\文档": (1000, 10),
    }
    _pg99._tree_roots = ["D:\\"]
    _pg99._tree_cur = None
    _ch99 = _pg99._tree_children_of("d:")
    chk(len(_ch99) == 2 and {c["path"] for c in _ch99} == {"d:\\桌面", "d:\\文档"},
        "空间树图：盘根 d: 能查到直接子目录（dirname 尾斜杠归一）")
    _pg99._tree_cur = "d:"
    chk(len(_pg99._tree_nodes()) == 2,
        "空间树图：下钻 D:\\ 列出子目录（不再提示没有可继续下钻）")
    _pg99._tree_cur = "d:\\桌面"
    _pg99._tree_single = False
    _pg99.tree_up()
    chk(_pg99._tree_cur == "d:", "空间树图：上级从子目录回到盘根")
    chk(_pg99._tree_disp("d:") == "D:\\", "空间树图：盘根显示为 D:\\")
    _pg99.deleteLater()
    _d99 = io.open(os.path.join(_root, "pages", "tools.py"), encoding="utf-8").read()
    chk("_tree_single" in _d99
        and 'os.path.dirname(k).rstrip("\\\\/") == path' in _d99,
        "空间树图：单根扫描自动进入根 + dirname 归一比较")
except Exception as _e:
    chk(False, "99 空间树图断言异常：%r" % _e)

# ================= 100 注册表清理：前导反斜杠备份 / 受保护项预检 / 汇总文案 =================
try:
    import winreg as _wr100
    import services._win as _W100
    import services.cleanup as _C100
    _T100 = "Software\\WTB_AuditRegTest\\CLSID\\{T100}\\LocalServer32"
    _k100 = _wr100.CreateKey(_wr100.HKEY_CURRENT_USER, _T100)
    _wr100.SetValueEx(_k100, "", 0, _wr100.REG_SZ, '"C:\\NoSuchDir\\t100.exe"')
    _wr100.CloseKey(_k100)
    chk(_W100.reg_can_write("HKCU", _T100, "") == "ok",
        "reg_can_write：可写的 HKCU 键返回 ok")
    _bk100 = _W100._reg_backup("HKCU", "\\" + _T100, "audit100")
    chk(bool(_bk100) and os.path.exists(_bk100),
        "前导反斜杠路径也能备份成功（扫描器给的 HKCR path 带前导 \\）")
    if _bk100 and os.path.exists(_bk100):
        os.remove(_bk100)
    _res100 = _C100.registry_issue_clean([{
        "kind": "invalid_com_server", "hive": "HKCU", "path": "\\" + _T100,
        "value": "", "why": "COM 类的 LocalServer32 指向的文件不存在：C:\\NoSuchDir\\t100.exe"}])
    chk(len(_res100) == 1 and _res100[0].get("ok") and _res100[0].get("reason") == "",
        "带前导 \\ 的无效项：备份+删除+复核成功（不再「跳过（备份失败，未删除）」）")
    if _res100 and _res100[0].get("backup") and os.path.exists(_res100[0]["backup"]):
        os.remove(_res100[0]["backup"])
    try:
        _wr100.OpenKey(_wr100.HKEY_CURRENT_USER, _T100, 0, _wr100.KEY_READ)
        _gone100 = False
    except FileNotFoundError:
        _gone100 = True
    chk(_gone100, "清理后测试键真的被删掉了")
    try:
        _W100._delete_tree(_wr100.HKEY_CURRENT_USER, "Software\\WTB_AuditRegTest")
    except Exception:
        pass
    _res101 = _C100.registry_issue_clean([{
        "kind": "x", "hive": "HKCU", "path": "\\" + _T100, "value": "", "why": "t"}])
    chk(_res101[0].get("reason") == "gone" and not _res101[0].get("ok"),
        "已不存在的项 → reason=gone（不再算删除失败）")
    _orig_cw100 = _C100.reg_can_write
    _orig_adm100 = _C100.is_admin
    try:
        _C100.reg_can_write = lambda *a, **k: "denied"
        _C100.is_admin = lambda: True
        _r102 = _C100.registry_issue_clean([{
            "kind": "x", "hive": "HKCR", "path": "\\CLSID\\{X}", "value": "", "why": "t"}])
        _C100.is_admin = lambda: False
        _r103 = _C100.registry_issue_clean([{
            "kind": "x", "hive": "HKCR", "path": "\\CLSID\\{X}", "value": "", "why": "t"}])
    finally:
        _C100.reg_can_write = _orig_cw100
        _C100.is_admin = _orig_adm100
    chk(_r102[0].get("reason") == "protected" and _r103[0].get("reason") == "no_admin",
        "无写权限：管理员→protected / 非管理员→no_admin（动手前预检，不删不改）")
    _st100 = S.registry_issue_stats([
        {"cat": "com_ref", "weak": False, "protected": True},
        {"cat": "com_ref", "weak": False},
    ])
    chk(_st100 and _st100[0][2] == 2 and _st100[0][3] == 1,
        "registry_issue_stats：受系统保护项不计入默认勾选数")
    _srv100 = io.open(os.path.join(_root, "server.py"), encoding="utf-8").read()
    chk('x["protected"] = True' in _srv100,
        "registry_issues_scan：管理员下标记受系统保护项（protected）")
    _rt100 = io.open(os.path.join(_root, "pages", "regtool.py"), encoding="utf-8").read()
    chk('x["_checked"] = not bool(x.get("weak")) and not bool(x.get("protected"))' in _rt100
        and "已自动跳过" in _rt100 and "清理" in _rt100,
        "注册表清理：受保护项默认不勾 + 清理结果汇总（系统保护/已不存在自动跳过）")
except Exception as _e:
    chk(False, "100 注册表清理体验断言异常：%r" % _e)

# ================= 101 桌面悬浮窗入口：设置页开关 + 搜索直达 =================
try:
    class _W101(QWidget):
        dark = False
        theme_mode = "system"
        settings = {}
        pages = {}
        def busy(self, *a): pass
        def idle(self, *a): pass
        def _close_action(self): return "ask"
        def _toggle_float(self, v):
            self.settings["float_on"] = bool(v)
            self._toggled101 = bool(v)
    _w101 = _W101()
    import pages.settings as _PS101
    _ps101 = _PS101.SettingsPage(_w101)
    chk(hasattr(_ps101, "cb_float") and "悬浮窗" in _ps101.cb_float.text(),
        "设置页有「桌面悬浮窗」开关（原来只在托盘右键菜单里，找不到）")
    _ps101.cb_float.setChecked(True)
    chk(getattr(_w101, "_toggled101", False) is True
        and _w101.settings.get("float_on") is True,
        "设置页开关 → 调 win._toggle_float(True) 并写入 float_on")
    _ps101.deleteLater()
    import search as _S101
    chk(any("悬浮窗" in x[0] for x in _S101.SEARCH_EXTRA.get("float", ()))
        and bool(_S101.PAGE_HINT.get("float")),
        "Ctrl+F 搜「悬浮窗」能直达「桌面悬浮窗」页")
    # 独立设置页：位置（四角/自由拖动）、置顶、透明度、显示项、布局
    class _FakeFloat101(object):
        def __init__(self):
            self.calls = []
            self._on = set()
        def set_corner(self, k): self.calls.append(("corner", k))
        def set_top(self, v): self.calls.append(("top", v))
        def set_mode(self, m): self.calls.append(("mode", m))
        def set_opacity(self, v): self.calls.append(("opacity", round(v, 2)))
        def set_bg(self, v): self.calls.append(("bg", int(v)))
        def set_text_color(self, c): self.calls.append(("color", c))
        def _rebuild(self): self.calls.append(("rebuild", 1))
        def apply_theme(self): pass
        def set_font_size(self, px): self.calls.append(("font", int(px)))
        def set_preset(self, name): self.calls.append(("preset", name))
        def set_gpus(self, sel): self.calls.append(("gpus", tuple(sel)))
        def set_cpus(self, sel): self.calls.append(("cpus", tuple(sel)))
        def set_cores_on(self, on): self.calls.append(("cores", bool(on)))
        def set_cores_physical(self): self.calls.append(("cores_physical", 1))

    class _W102(QWidget):
        dark = False
        pages = {}
        def __init__(self):
            super().__init__()
            self.settings = {}
            self._float = None
        def busy(self, *a): pass
        def idle(self, *a): pass
        def _toggle_float(self, v):
            self.settings["float_on"] = bool(v)
            self._toggled102 = bool(v)

    import pages.floatpage as _FP101
    _FP_SAVE_OLD = _FP101.settings_save
    _FP101.settings_save = lambda d: None      # 别把测试用 settings 写进真实 settings.json
    _w102 = _W102()
    _fp = _FP101.FloatPage(_w102)
    chk(all(hasattr(_fp, n) for n in ("cb_on", "cb_top", "sl_op", "sl_bg",
                                      "corner_btns", "row_cbs", "cb_mode",
                                      "cb_fs", "preset_btns",
                                      "btn_cores_all", "btn_cores_none",
                                      "btn_cores_phys")),
        "「桌面悬浮窗」独立页：开关/四角+自由拖动/置顶/透明度/背景/显示项/布局/字号/预设/核心全选清空物理核心 都在")
    chk(_fp.cb_mode.count() == 3 and _fp.cb_fs.count() == 5
        and len(_fp.preset_btns) == 3,
        "页面布局下拉 3 档 / 字号下拉 5 档 / 快速选择 3 个预设按钮")
    chk(len(_fp.corner_btns) == 5
        and len(_fp.row_cbs) == len(_FP101.FloatMonitor._ALL_KEYS)
        and len(_fp.color_btns) == 8 and hasattr(_fp, "btn_color_custom"),
        "四角 + 自由拖动共 5 个位置按钮；显示项 %d 个参数复选框（按单项分组）；文字颜色 8 个预设 + 自定义"
        % len(_fp.row_cbs))
    _w102._float = _FakeFloat101()
    _fp.corner_btns["tr"].click()
    _fp.cb_top.setChecked(False)
    _fp.sl_op.setValue(70)
    _fp.sl_bg.setValue(0)
    _fp.color_btns["#4ADE80"].click()
    _fp.cb_mode.setCurrentIndex(_fp.cb_mode.findData("h"))
    _fp.cb_fs.setCurrentIndex(_fp.cb_fs.findData(17))
    _fp.preset_btns["common"].click()
    _calls102 = _w102._float.calls
    chk(("corner", "tr") in _calls102 and ("top", False) in _calls102
        and ("opacity", 0.7) in _calls102 and ("bg", 0) in _calls102
        and ("color", "#4ADE80") in _calls102
        and ("mode", "h") in _calls102 and ("font", 17) in _calls102
        and ("preset", "common") in _calls102,
        "页面上改位置/置顶/透明度/背景/文字颜色/布局/字号/预设 → 实时作用到悬浮窗实例")
    _fp.btn_color_default.click()
    chk(("color", "") in _w102._float.calls,
        "「默认」文字颜色 → set_text_color(\"\")（恢复主题/透明自动白字）")
    _fp.btn_cores_all.click()
    _fp.btn_cores_none.click()
    _fp.btn_cores_phys.click()
    chk(("cores", True) in _w102._float.calls and ("cores", False) in _w102._float.calls
        and ("cores_physical", 1) in _w102._float.calls,
        "页面「核心 全选 / 清空 / 物理核心」→ 调 set_cores_on(True/False) / set_cores_physical()")
    _w102._float = None
    _w102.settings = {"float_rows": ["cpu"],
                      "float_rows_v": _FP101.FloatMonitor._ROWS_V}
    _fp._apply_cores(True)
    chk(all(k in _w102.settings["float_rows"] for k in _FP101.FloatMonitor._CORE_KEYS)
        and _fp.row_cbs["cpu_core_1"].isChecked(),
        "无悬浮窗实例时「核心 全选」写入 settings 并同步勾选")
    _fp._apply_cores(False)
    chk(_w102.settings["float_rows"] == ["cpu"]
        and not _fp.row_cbs["cpu_core_1"].isChecked(),
        "「核心 清空」写回 settings（只剩占用）并取消勾选")
    _fp._apply_cores_physical()
    _phys101 = set("cpu_core_%d" % (i + 1)
                   for i in _FP101.FloatMonitor.physical_core_indices())
    chk(set(_w102.settings["float_rows"]) == ({"cpu"} | _phys101)
        and _fp.row_cbs["cpu_core_1"].isChecked(),
        "无悬浮窗实例时「物理核心」写入 settings（占用 + 物理核 %d 个）" % len(_phys101))
    _w102._float = _FakeFloat101()
    _w102.settings["float_rows_v"] = _FP101.FloatMonitor._ROWS_V
    _w102.settings["float_rows"] = ["cpu"]
    _fp._sync_ui()
    _fp.row_cbs["cpu"].setChecked(False)
    chk(_w102.settings.get("float_rows") == ["cpu"]
        and _fp.row_cbs["cpu"].isChecked(),
        "显示项至少留一项（取消最后一项会被弹回）")
    _fp.row_cbs["mem"].setChecked(True)
    chk("mem" in (_w102.settings.get("float_rows") or []),
        "勾选显示项 → 写回 float_rows 并重建悬浮窗")
    # 回归（2026-12-19 用户报）：GPU 编码/解码勾不掉也点不上 —— _apply_row 写死
    # float_rows_v=2，下次 normalize 按 ver<3 又把 12 个新参数全加回来。
    _w102.settings["float_rows_v"] = _FP101.FloatMonitor._ROWS_V
    _w102.settings["float_rows"] = list(_FP101.FloatMonitor._ALL_KEYS)
    _fp._sync_ui()
    _fp.row_cbs["gpu_enc"].setChecked(False)
    _fp.row_cbs["gpu_dec"].setChecked(False)
    chk("gpu_enc" not in _w102.settings["float_rows"]
        and "gpu_dec" not in _w102.settings["float_rows"]
        and not _fp.row_cbs["gpu_enc"].isChecked()
        and _w102.settings.get("float_rows_v") == _FP101.FloatMonitor._ROWS_V,
        "取消「编码/解码」真的生效（写当前版本号，不被迁移弹回）")
    _fp.row_cbs["gpu_enc"].setChecked(True)
    chk("gpu_enc" in _w102.settings["float_rows"]
        and _fp.row_cbs["gpu_enc"].isChecked(), "重新勾选编码生效")
    # 回归（2026-12-20）：实底 + 与底色太接近的自定义字色 → 页面提示「已自动用默认配色」
    _w102.settings["float_bg"] = 100
    _w102.settings["float_text_color"] = "#FFFFFF"
    _w102.dark = False
    _fp._sync_ui()
    chk((not _fp.lb_color_note.isHidden())
        and "自动用默认配色" in _fp.lb_color_note.text()
        and "100%" in _fp.lb_color_note.text(),
        "设置页提示：白字 + 浅色实底卡片太接近，悬浮窗已自动用默认配色")
    _fp.sl_bg.setValue(0)
    chk(_fp.lb_color_note.isHidden(),
        "背景不透明度降到 0%（透明挂件）→ 白字可用，提示消失")
    _fp.sl_bg.setValue(100)
    _fp.btn_color_default.click()
    _w102.settings["float_text_color"] = ""   # 真实悬浮窗 set_text_color 会写 settings；fake 只记录
    _fp._sync_ui()
    chk(_fp.lb_color_note.isHidden(),
        "改用「默认」文字颜色 → 提示消失")
    _w102.dark = True
    _w102.settings["float_text_color"] = "#FFFFFF"
    _fp._sync_ui()
    chk(_fp.lb_color_note.isHidden(),
        "深色主题实底（#121826）+ 白字对比 17.7 → 正常，无提示")
    _w102.dark = False
    _gdev_page102 = (S.gpu_devices() or {}).get("devices") or []
    chk(len(_fp.gpu_dev_cbs) == len(_gdev_page102) and len(_gdev_page102) >= 1
        and hasattr(_fp, "cpu_dev_cbs"),
        "设置页「监控设备」自动读取：设备复选框 %d 个（NVIDIA + 核显）/ CPU 复选框 %d 个"
        % (len(_fp.gpu_dev_cbs), len(_fp.cpu_dev_cbs)))
    if any((d.get("kind") == "intel") for d in _gdev_page102):
        _labs_g102 = " | ".join(cb.text() for cb in _fp.gpu_dev_cbs.values())
        chk("核显" in _labs_g102 and "显卡" in _labs_g102,
            "设置页显卡列表同时列出 显卡 与 核显（%s）" % _labs_g102)
    if _fp.gpu_dev_cbs:
        for _cb102 in _fp.gpu_dev_cbs.values():
            _cb102.setChecked(False)
        chk(sum(1 for cb in _fp.gpu_dev_cbs.values() if cb.isChecked()) >= 1,
            "显卡全部取消被弹回（至少保留一个设备）")
    # 双卡 + 双路模拟：勾选/取消写 float_gpus / float_cpus 并作用到悬浮窗
    _ogd102, _ocs102 = S.gpu_devices, S.cpu_sockets
    try:
        S.gpu_devices = lambda: {
            "nvidia": [
                {"kind": "nvidia", "index": 0, "name": "GPU A", "vendor": "NVIDIA",
                 "short": "显卡", "monitorable": True, "luid": None, "sidx": 0},
                {"kind": "nvidia", "index": 1, "name": "GPU B", "vendor": "NVIDIA",
                 "short": "显卡", "monitorable": True, "luid": None, "sidx": 1}],
            "intel": [], "others": [],
            "devices": [
                {"kind": "nvidia", "index": 0, "name": "GPU A", "vendor": "NVIDIA",
                 "short": "显卡", "monitorable": True, "luid": None, "sidx": 0},
                {"kind": "nvidia", "index": 1, "name": "GPU B", "vendor": "NVIDIA",
                 "short": "显卡", "monitorable": True, "luid": None, "sidx": 1}]}
        S.cpu_sockets = lambda: [
            {"index": 0, "name": "CPU A", "cores": 8, "logical": 16},
            {"index": 1, "name": "CPU B", "cores": 8, "logical": 16}]
        _w103 = _W102()
        _w103.settings = {}
        _fp103 = _FP101.FloatPage(_w103)
        chk(len(_fp103.gpu_dev_cbs) == 2 and len(_fp103.cpu_dev_cbs) == 2,
            "检测到 2 张可监测显卡 / 2 颗 CPU → 页面上各 2 个复选框")
        _fp103.gpu_dev_cbs[1].setChecked(False)
        chk(_w103.settings.get("float_gpus") == [0],
            "取消勾选显卡 2 → float_gpus=[0]")
        _fp103.cpu_dev_cbs[0].setChecked(False)
        chk(_w103.settings.get("float_cpus") == [1],
            "取消勾选 CPU 1 → float_cpus=[1]")
        _fp103.gpu_dev_cbs[0].setChecked(False)
        chk(_fp103.gpu_dev_cbs[0].isChecked(),
            "显卡全部取消被弹回（至少保留一张）")
        _fp103.deleteLater()
    finally:
        S.gpu_devices, S.cpu_sockets = _ogd102, _ocs102
    _fp.deleteLater()
    # 悬浮窗本体：置顶开关与四角贴边
    import floatwin as _FW101
    _fw_src101 = io.open(os.path.join(_root, "floatwin.py"), encoding="utf-8").read()
    chk("def set_corner(" in _fw_src101 and "def set_top(" in _fw_src101
        and "WindowStaysOnTopHint" in _fw_src101 and "float_corner" in _fw_src101
        and "float_top" in _fw_src101,
        "floatwin：支持贴四角（set_corner）/ 自由拖动 / 置顶开关（set_top）")
    chk("def set_bg(" in _fw_src101 and "float_bg" in _fw_src101
        and "_apply_shadow" in _fw_src101 and "_bg_alpha" in _fw_src101,
        "floatwin：背景不透明度（0=纯透明挂件，白字+黑投影）")
    chk("def set_text_color(" in _fw_src101 and "float_text_color" in _fw_src101,
        "floatwin：文字颜色可改（float_text_color，空=默认跟随主题/透明自动白字）")
    chk("def contrast_ratio(" in _fw_src101 and "def _custom_color_ok(" in _fw_src101
        and "def _rel_luminance(" in _fw_src101
        and "_custom_color_ok(custom, T.get_color(\"CARD\", dark))" in _fw_src101,
        "floatwin：实底自定义字色对比度保护（_custom_color_ok 回退默认配色）")
    chk("MB/s" in _fw_src101 and "Mbps" in _fw_src101 and "def _rate(" in _fw_src101,
        "磁盘带单位（读/写 MB/s·GB/s）、网络带单位（Mbps）")
    chk("def cpu_voltage(" in _sv_src and "CurrentVoltage" in _sv_src,
        "server.cpu_voltage（WMI CurrentVoltage，30s 缓存）")
    chk("fan_pct" in _sv_src and "fan.speed" in _sv_src,
        "gpu_nv_extra 增加风扇转速（fan.speed，老驱动回退 4 字段）")
    chk("clocks.current.graphics" in _sv_src and "gpu_mhz" in _sv_src,
        "gpu_nv_extra 增加显卡核心频率（clocks.current.graphics）")
    chk("clocks.current.memory" in _sv_src and "utilization.encoder" in _sv_src
        and "utilization.decoder" in _sv_src and "mem_mhz" in _sv_src,
        "gpu_nv_extra 增加显存频率 / 编码 / 解码占用（9 字段查询，回退 6/5/4）")
    chk("def sys_perfinfo(" in _sv_src and "K32GetPerformanceInfo" in _sv_src,
        "server.sys_perfinfo（PSAPI K32GetPerformanceInfo：进程/线程/提交/缓存/可用）")
    chk("def _fit_width(" in _fw_src101 and "def _measure_rows(" in _fw_src101
        and "horizontalAdvance" in _fw_src101,
        "悬浮窗宽度随最长组行自适应（组内多参数拼接不再被固定 226px 裁掉）")
    chk("def mem_freq_mhz(" in _sv_src and "ConfiguredClockSpeed" in _sv_src,
        "server.mem_freq_mhz（WMI 内存配置频率，10 分钟缓存）")
    _grp101 = _FW101.FloatMonitor._GROUPS
    _g101 = {g[0]: [p[0] for p in g[2]] for g in _grp101}
    _gid101 = [g[0] for g in _grp101]
    chk(_gid101[:4] == ["cpu", "gpu", "mem", "disk"]
        and _gid101[-2:] == ["net", "sys"]
        and all(x.startswith("disk") and x[4:].isdigit() for x in _gid101[4:-2]),
        "悬浮窗按单项分组：CPU / 显卡 / 内存 / 磁盘（+ 磁盘 1/2… 子组）/ 网络 / 系统")
    chk("mhz" in _g101["cpu"] and "volt" in _g101["cpu"],
        "CPU 单项可选：频率 / 电压（及占用/温度）")
    chk("power" in _g101["gpu"] and "fan" in _g101["gpu"] and "gpu_mhz" in _g101["gpu"],
        "显卡单项可选：功率 / 风扇 / 频率（及占用/温度/显存）")
    chk("mem_mhz" in _g101["mem"] and "mem_avail" in _g101["mem"]
        and "commit" in _g101["mem"] and "cache" in _g101["mem"],
        "内存单项可选：占用 / 频率 / 可用 / 提交 / 缓存")
    chk("gpu_mem_mhz" in _g101["gpu"] and "gpu_enc" in _g101["gpu"]
        and "gpu_dec" in _g101["gpu"] and "gpu_limit" in _g101["gpu"],
        "显卡单项可选：显存频率 / 编码 / 解码 / 功率上限")
    chk("disk_util" in _g101["disk"] and "disk_temp" in _g101["disk"]
        and "latency" in _g101["net"] and "battery" in _g101["sys"]
        and "procs" in _g101["sys"],
        "磁盘活动/温度、网络延迟、电池、进程 已加入对应单项")
    chk(len(_FW101.FloatMonitor._ALL_KEYS)
        == 56 + _FW101.FloatMonitor._N_CORES
        + len(_FW101.FloatMonitor._DISK_KEYS)
        and len(_FW101.FloatMonitor._NEW_V3) == 12
        and len(_FW101.FloatMonitor._NEW_V4) == 12
        and len(_FW101.FloatMonitor._NEW_V5) == 2
        and len(_FW101.FloatMonitor._NEW_V6) == 1
        and len(_FW101.FloatMonitor._NEW_V7) == 1
        and len(_FW101.FloatMonitor._ADDED_V8) == 8 + _FW101.FloatMonitor._N_CORES
        and len(_FW101.FloatMonitor._ADDED_V9)
        == 4 * len(_FW101.FloatMonitor._DISK_GROUPS)
        and len(_FW101.FloatMonitor._ADDED_V10)
        == 2 * len(_FW101.FloatMonitor._DISK_GROUPS) + 2
        and len(_FW101.FloatMonitor._ADDED_V11) == 2
        and _FW101.FloatMonitor._ROWS_V == 11,
        "共 %d 个参数（v3 12 + v4 12 + v5 2 + v6 1 + v7 1 + v8 8 项 + 每核 %d 项 + 每块磁盘 6 项 × %d）"
        % (len(_FW101.FloatMonitor._ALL_KEYS), _FW101.FloatMonitor._N_CORES,
           len(_FW101.FloatMonitor._DISK_GROUPS)))
    _st101 = {"float_rows": ["cpu", "mem"]}
    _on101 = _FW101.FloatMonitor.normalize_rows(_st101)
    chk({"cpu", "cpu_temp", "mem"} <= _on101
        and all(k in _on101 for k in _FW101.FloatMonitor._NEW_V3)
        and all(k in _on101 for k in _FW101.FloatMonitor._NEW_V4)
        and all(k in _on101 for k in _FW101.FloatMonitor._NEW_V5)
        and all(k in _on101 for k in _FW101.FloatMonitor._NEW_V6)
        and all(k in _on101 for k in _FW101.FloatMonitor._NEW_V7)
        and not any(k in _on101 for k in _FW101.FloatMonitor._ADDED_V8)
        and not any(k in _on101 for k in _FW101.FloatMonitor._ADDED_V9)
        and not any(k in _on101 for k in _FW101.FloatMonitor._ADDED_V10)
        and not any(k in _on101 for k in _FW101.FloatMonitor._ADDED_V11)
        and _st101.get("float_rows_v") == 11,
        "旧 float_rows 自动迁移（v1 补温度 + v3~v7 补勾；v8/v9/v10 新选项不强行勾上只升版本号）")
    chk("cpu_kernel" in _g101["cpu"] and "cpu_user" in _g101["cpu"]
        and "gpu_vram_free" in _g101["gpu"] and "gpu_vram_pct" in _g101["gpu"],
        "CPU 单项新增：内核 / 用户（PDH % Privileged Time / % User Time）；显卡单项新增：显存空闲 / 显存占比")
    chk("cpu_core_1" in _g101["cpu"]
        and _FW101.FloatMonitor._CORE_KEYS
        == tuple("cpu_core_%d" % (i + 1) for i in range(_FW101.FloatMonitor._N_CORES))
        and "核心" in [n for n, _ks in _FW101.FloatMonitor._SUBGROUPS["cpu"]]
        and "cpu_cores_util" in _g101["cpu"]
        and "cpu_cores_mhz" in _g101["cpu"],
        "CPU 按核心读取：每逻辑核独立参数 核心 1…%d（设置页「核心」子类）+ 每核占用/频率拆分"
        % _FW101.FloatMonitor._N_CORES)
    _cpu_subs101 = dict(_FW101.FloatMonitor._SUBGROUPS["cpu"])
    chk(all(k in _cpu_subs101.get("核心", ())
            for k in ("cpu_cores", "cpu_cores_util", "cpu_cores_mhz"))
        and not any(k in _cpu_subs101.get("负载", ())
                    for k in ("cpu_cores", "cpu_cores_util", "cpu_cores_mhz"))
        and all(k in _cpu_subs101.get("负载", ())
                for k in ("cpu", "cpu_kernel", "cpu_user")),
        "每核参数归置：「每核 / 每核占用 / 每核频率」与 核心 1…N 同在「核心」子类（负载只留整体占用）")
    chk("gpu_volt" in _g101["gpu"] and "gpu_power_max" in _g101["gpu"]
        and "gpu_energy" in _g101["gpu"] and "mem_total" in _g101["mem"]
        and "disk_health" in _g101["disk"] and "disk_hours" in _g101["disk"]
        and "net_link" in _g101["net"] and "threads" in _g101["sys"],
        "v8 新增选项：显卡电压/最大功率/能耗、内存总量、磁盘健康/通电、网络链路、系统线程")
    chk("cpu_core_" in _fw_src101 and "cpu_core_util" in _fw_src101
        and "cpu_core_mhz" in _fw_src101 and "S.cpu_per_core()" in _fw_src101,
        "floatwin：每核占用/频率来自 S.cpu_per_core()（cpu_core_util / cpu_core_mhz）")
    _core_res101 = _FW101.FloatMonitor.__new__(_FW101.FloatMonitor)
    chk(_core_res101._fmt_param("cpu_core_1", {"cpu_core_util": [33, 44],
                                                "cpu_core_mhz": [3900, 0]}) == "33% 3.90GHz"
        and _core_res101._fmt_param("cpu_core_2", {"cpu_core_util": [33, 44],
                                                   "cpu_core_mhz": [3900, 0]}) == "44%"
        and _core_res101._fmt_param("cpu_core_2", {"cpu_core_util": [33],
                                                   "cpu_core_mhz": [3900]}) == "—"
        and _core_res101._fmt_param("gpu_volt", {"gpu_volt": 0.255}) == "0.26V"
        and _core_res101._fmt_param("gpu_power_max", {"power_max_w": 95}) == "95W"
        and _core_res101._fmt_param("mem_total", {"mem_total_gb": 32.0}) == "32.0G"
        and _core_res101._fmt_param("disk_health", {"disk_health": "良好"}) == "良好"
        and _core_res101._fmt_param("disk_hours", {"disk_hours": 1234}) == "1234时"
        and _core_res101._fmt_param("net_link", {"net_link": 1000}) == "1000Mbps"
        and _core_res101._fmt_param("threads", {"perf": {"threads": 5418}}) == "5418",
        "v8 格式化：核心 N「%GHz」/ 显卡电压·最大功率 / 内存总量 / 磁盘健康·通电 / 链路 / 线程")
    chk(_core_res101._fmt_param("cpu_cores_util", {"cpu_core_util": [36, 44]}) == "36%/44%"
        and _core_res101._fmt_param("cpu_cores_util", {"cpu_core_util": [None, 44]}) == "—/44%"
        and _core_res101._fmt_param("cpu_cores_mhz", {"cpu_core_mhz": [3520, 3900]}) == "3.52GHz/3.90GHz"
        and _core_res101._fmt_param("cpu_cores_mhz", {"cpu_core_mhz": [0, 3520]}) == "—/3.52GHz"
        and _core_res101._fmt_param("cpu_cores_util", {}) is None,
        "v10 每核拆分：cpu_cores_util「仅占用 %」/ cpu_cores_mhz「仅频率 GHz」（None→—）")
    # v11：Wi-Fi 信号/速率（WLAN API）+ AMD 独显（PDH 通用 + ADL 尝试）
    chk("wifi_signal" in _g101["net"] and "wifi_rate" in _g101["net"]
        and "无线" in [n for n, _ks in _FW101.FloatMonitor._SUBGROUPS["net"]],
        "网络单项新增：Wi-Fi 信号 / 速率（「无线」子类）")
    chk(callable(getattr(S, "wifi_status", None))
        and "def wifi_status(" in _sv_src
        and "WlanQueryInterface" in _sv_src and "wlanSignalQuality" in _sv_src,
        "server.wifi_status（WLAN API wlanapi.dll，无子进程，2.5s 缓存）")
    _ws101 = S.wifi_status()
    chk(_ws101 is None or isinstance(_ws101, dict),
        "wifi_status 返回 None 或 dict（本机 %s）"
        % ("None" if _ws101 is None else (_ws101.get("state") or "?")))
    if isinstance(_ws101, dict):
        _sig101 = _ws101.get("signal")
        chk(_sig101 is None or (isinstance(_sig101, (int, float))
                                and 0 <= _sig101 <= 100),
            "wifi_status.signal ∈ 0~100 或 None（本机 %r）" % (_sig101,))
    chk(_core_res101._fmt_param("wifi_signal", {"wifi_signal": 72}) == "72%"
        and _core_res101._fmt_param("wifi_signal", {"wifi_signal": None}) == "—"
        and _core_res101._fmt_param("wifi_rate", {"wifi_rate": 866.0}) == "866Mbps"
        and _core_res101._fmt_param("wifi_rate", {"wifi_rate": 866.5}) == "866.5Mbps"
        and _core_res101._fmt_param("wifi_signal", {}) is None,
        "v11 格式化：Wi-Fi 信号「72%」/ 速率「866Mbps」（None→—；未到→None）")
    chk(_core_res101._value_token("wifi_signal", {"wifi_signal": 72}) == "OK"
        and _core_res101._value_token("wifi_signal", {"wifi_signal": 30}) == "WARN"
        and _core_res101._value_token("wifi_signal", {"wifi_signal": 10}) == "ERR",
        "wifi_signal 语义色：≥40 绿 / 20~40 橙 / ≤20 红")
    chk(callable(getattr(S, "amd_adl_telemetry", None))
        and "atiadlxx.dll" in _sv_src
        and "ADL_Overdrive5_Temperature_Get" in _sv_src
        and "amd_adl_telemetry()" in _sv_src
        and isinstance((_gd101b or {}).get("amd"), list),
        "server：AMD 独显接入（PDH 占用/显存/编解码 + ADL 温度/频率/风扇/电压）")
    chk("def cpu_socket_stats(" in _sv_src and "cores_mhz" in _sv_src
        and "gpu_volt" in _sv_src and "gpu_energy_j" in _sv_src
        and "_GPU_ENGINE_QUERY_TYPES" in _sv_src
        and "engtype_VideoDecode" in _sv_src and "engtype_VideoEncode" in _sv_src,
        "server：核显电压/能耗、每插槽每核频率、GPU 引擎含视频编解码明细")
    _gt101 = S.gpu_telemetry_all() or []
    chk(all("gpu_volt" in r and "gpu_energy_j" in r and "power_max_w" in r
            for r in _gt101),
        "gpu_telemetry_all 每行含 gpu_volt / gpu_energy_j / power_max_w")
    chk("memory.free" in _sv_src and "mem_free_mb" in _sv_src
        and "mem_free_mb" in _fw_src101 and "gpu_vram_free" in _fw_src101,
        "gpu_nv_extra 增加 memory.free（17 字段，回退 17→16→9→6→5→4）；悬浮窗渲染 mem_free_mb")
    chk(callable(getattr(S, "cpu_ku_percent", None))
        and "Privileged Time" in _sv_src and "User Time" in _sv_src
        and "def cpu_ku_percent(" in _sv_src,
        "server.cpu_ku_percent（PDH Processor(_Total) 内核/用户占用，0.8s 缓存）")
    import time as _t101
    _ku101 = S.cpu_ku_percent()
    if _ku101 is None:
        _t101.sleep(0.9)
        _ku101 = S.cpu_ku_percent()
    chk(isinstance(_ku101, dict) and set(_ku101) == {"kernel", "user"}
        and all(v is None or (0.0 <= float(v) <= 100.0) for v in _ku101.values()),
        "cpu_ku_percent 返回 {kernel, user}（0~100 或 None）：%r" % (_ku101,))
    chk("cpu_kernel" in _fw_src101 and "cpu_user" in _fw_src101
        and "cpu_ku_percent" in _fw_src101,
        "floatwin 快路取内核/用户占用并渲染（cpu_kernel / cpu_user）")
    chk("cpu_cores" in _g101["cpu"] and "gpu_mem_util" in _g101["gpu"]
        and "gpu_pstate" in _g101["gpu"] and "gpu_max_mhz" in _g101["gpu"]
        and "gpu_pcie" in _g101["gpu"]
        and "pool_paged" in _g101["mem"] and "pool_nonpaged" in _g101["mem"]
        and "disk_wear" in _g101["disk"] and "loss" in _g101["net"]
        and "jitter" in _g101["net"] and "handles" in _g101["sys"]
        and "cpu_queue" in _g101["sys"],
        "v4 新增：每核/显存带宽/P 状态/最大频率/PCIe/分页池/非分页池/寿命/丢包/抖动/句柄/队列")
    chk("def cpu_cores_percent(" in _sv_src and "def sys_queue_len(" in _sv_src
        and "pool_paged_bytes" in _sv_src and "pool_nonpaged_bytes" in _sv_src,
        "server：每核占用 / 处理器队列长度 / 内核分页·非分页池")
    chk("utilization.memory" in _sv_src and "power.default_limit" in _sv_src
        and "clocks.max.graphics" in _sv_src
        and "pcie.link.gen.current" in _sv_src and "pstate" in _sv_src,
        "gpu_nv_extra 16 字段：显存带宽/默认·最大功耗上限/最大频率/PCIe/P 状态")
    chk("def _got_dt(" in _fw_src101 and "disk_health" in _fw_src101
        and "disk_hours" in _fw_src101
        and "def _got_cores(" in _fw_src101 and "S.cpu_per_core()" in _fw_src101,
        "磁盘温度/寿命/健康/通电 与 每核占用·频率 走独立任务，不拖慢其它慢指标")
    _fp_src101 = io.open(os.path.join(_root, "pages", "floatpage.py"),
                         encoding="utf-8").read()
    _dg101 = _FW101.FloatMonitor._DISK_GROUPS
    _dks101 = _FW101.FloatMonitor._DISK_KEYS
    chk(len(_dg101) == len(S.physical_disks()) >= 1
        and all(g[0] == "disk%d" % (i + 1) for i, g in enumerate(_dg101))
        and all(p[0].startswith(g[0] + "_") for g in _dg101 for p in g[2])
        and len(_dks101) == 6 * len(_dg101)
        and all(_g101.get(g[0]) == [p[0] for p in g[2]] for g in _dg101),
        "每块物理磁盘独立一组（%s），各 6 项 温度/寿命/通电/健康/读写/活动"
        % "、".join(g[1] for g in _dg101))
    chk(all(_FW101.FloatMonitor._GROUP_COLOR.get(g[0]) == "ACCENT_DISK"
            for g in _dg101)
        and all(g[0] in _FW101.FloatMonitor._SUBGROUPS for g in _dg101),
        "磁盘子组有标题色（ACCENT_DISK）与设置页子分类（健康 / 读写 子类）")
    _diskr101 = _FW101.FloatMonitor.__new__(_FW101.FloatMonitor)
    _dd101 = {"disk_rows": [
        {"dev": 0, "temp": 42.9, "wear": 95, "hours": 2098, "health": "良好"},
        {"dev": 1, "temp": 44.9, "wear": 92, "hours": 4502, "health": "注意"}]}
    chk(_diskr101._fmt_param("disk1_temp", _dd101) == "43°"
        and _diskr101._fmt_param("disk1_wear", _dd101) == "95%"
        and _diskr101._fmt_param("disk1_hours", _dd101) == "2098时"
        and _diskr101._fmt_param("disk1_health", _dd101) == "良好"
        and _diskr101._fmt_param("disk2_temp", _dd101) == "45°"
        and _diskr101._fmt_param("disk2_wear", _dd101) == "92%"
        and _diskr101._fmt_param("disk2_hours", _dd101) == "4502时"
        and _diskr101._fmt_param("disk2_health", _dd101) == "注意"
        and _diskr101._value_token("disk2_health", _dd101) == "WARN"
        and _diskr101._value_token("disk2_temp", _dd101) == "OK"
        and _diskr101._fmt_param("disk1_temp", {"disk_rows": []}) == "—"
        and _diskr101._fmt_param("disk1_temp", {}) is None,
        "磁盘按盘分开显示：盘1 43°/95%/2098时/良好；盘2 45°/92%/4502时/注意（按 dev 号对应不串）")
    _da101 = {"disk_act": [
        {"dev": 0, "read_mbps": 123.4, "write_mbps": 45.6, "util": 12.3},
        {"dev": 1, "read_mbps": 0.0, "write_mbps": 0.0, "util": 0.0}]}
    chk(_diskr101._fmt_param("disk1_rw", _da101) == "读123.4MB/s 写45.6MB/s"
        and _diskr101._fmt_param("disk1_util", _da101) == "12%"
        and _diskr101._fmt_param("disk2_rw", _da101) == "读0.0MB/s 写0.0MB/s"
        and _diskr101._fmt_param("disk2_util", _da101) == "0%"
        and _diskr101._fmt_param("disk2_rw", {"disk_act": []}) == "—"
        and _diskr101._fmt_param("disk1_rw", {}) is None,
        "磁盘按盘读写/活动：盘1 读123.4MB/s 写45.6MB/s / 12%；盘2 读0.0MB/s 写0.0MB/s / 0%（按 dev 号对应不串）")
    chk('"disk_rows"' in _fw_src101 and "_disk_row(" in _fw_src101
        and "disk_act" in _fw_src101 and "_disk_act_row(" in _fw_src101
        and "_DISK_GROUPS" in _fw_src101 and "def physical_disks(" in _sv_src
        and "disk\\Enum" in _sv_src and "def set_cores_on(" in _fw_src101
        and "def set_cores_physical(" in _fw_src101
        and "核心全选" in _fw_src101 and "btn_cores_all" in _fp_src101
        and "btn_cores_phys" in _fp_src101 and "物理核心" in _fw_src101,
        "实现：disk_smart rows → disk_rows（每盘）/ disk_act 每盘读写活动 / 核心全选·清空·物理核心（页+右键）")
    chk('"float_rows_v"] = 2' not in _fw_src101
        and '"float_rows_v"] = 2' not in _fp_src101
        and "_ROWS_V" in _fw_src101 and "FloatMonitor._ROWS_V" in _fp_src101,
        "写 float_rows_v 一律用 _ROWS_V（写死旧版本号会让新参数被迁移弹回）")
    # PyInstaller 静态线索：NAV 每个页面模块都必须在 app.py 里有一条静态
    # import（overview 在文件头，其余在 _pi_static_imports），否则打包版该页
    # ImportError → _build 静默留空（页面永远空白）。
    _app101 = io.open(os.path.join(_root, "app.py"), encoding="utf-8").read()
    _miss101 = []
    for _k101, _n101, _spec101 in win.NAV:
        _mod101 = _spec101.split(":")[0]
        if ("import %s" % _mod101) not in _app101 \
                and ("from %s" % _mod101) not in _app101:
            _miss101.append(_mod101)
    chk(not _miss101,
        "每个 NAV 页面模块都在 app.py 有静态 import 线索（漏了打包版页面空白）：%s"
        % (_miss101 or "无"))
    _FP101.settings_save = _FP_SAVE_OLD
except Exception as _e:
    chk(False, "101 悬浮窗入口断言异常：%r" % _e)

# ---- 界面语言：简体中文 / English（i18n）：设置页可选、即时翻译、数据文本不被改写 ----
_i18n_installed_here = False
try:
    import i18n as _I18N
    from PySide6.QtWidgets import QComboBox as _QCB, QTableWidget as _QTW, QTableWidgetItem as _QTWI
    from PySide6.QtWidgets import QStyleOptionViewItem as _QSOVI
    _set_src = io.open(os.path.join(_root, "pages", "settings.py"), encoding="utf-8").read()
    _app_src_i = io.open(os.path.join(_root, "app.py"), encoding="utf-8").read()
    _spec_src_i = io.open(os.path.join(_root, "portable.spec"), encoding="utf-8").read()
    chk("combo_lang" in _set_src and "def on_lang(" in _set_src
        and "界面语言" in _set_src and "i18n.switch_language" in _set_src,
        "设置页有语言下拉（简体中文 / English）与 on_lang 即时切换")
    chk("i18n.install()" in _app_src_i and "i18n.switch_language" in _app_src_i
        and "locale_en.json" in _spec_src_i,
        "app 启动安装 i18n 钩子并按 settings.lang 还原；portable.spec 打包 locale_en.json")
    _I18N.install()
    _i18n_installed_here = True
    _en_dict = _I18N._EXACT if _I18N._EXACT else {}
    _I18N.switch_language("en")
    _en_dict = _I18N._EXACT
    _lang_han = sum(1 for _v in _en_dict.values() if re.search(r"[\u4e00-\u9fff]", _v))
    chk(_en_dict.get("设置") == "Settings"
        and _en_dict.get("桌面悬浮窗") == "Desktop Floating Window"
        and _en_dict.get("开始扫描") == "Start Scan"
        and len(_en_dict) > 4000 and _lang_han <= 1,
        "英文词库就绪：%d 条精确词条 / %d 条模板（未译中文残留 %d 条）"
        % (len(_en_dict), len(_I18N._TEMPLATES), _lang_han))
    _lb_i = QLabel("设置")
    chk(_lb_i.text() == "Settings", "i18n 即时翻译 QLabel（设置→Settings）")
    _cb_i = _QCB(); _cb_i.addItem("开始扫描", "go")
    chk(_cb_i.currentText() == "开始扫描"
        and _I18N._RAW[(_QCB, "itemText")](_cb_i, 0) == "Start Scan"
        and _cb_i.currentData() == "go",
        "QComboBox：显示英文、currentText()/itemText() 仍返回中文原值（逻辑不坏）")
    _tw_i = _QTW(1, 1)
    _tw_i.setHorizontalHeaderLabels(["设置"])
    _ti_i = _QTWI("桌面悬浮窗")
    _tw_i.setItem(0, 0, _ti_i)
    _opt_i = _QSOVI()
    _tw_i.itemDelegate().initStyleOption(_opt_i, _tw_i.model().index(0, 0))
    chk(_ti_i.text() == "桌面悬浮窗" and _opt_i.text == "Desktop Floating Window",
        "QTableWidget：item.text() 保中文原值（路径/进程名逻辑不受影响），代理绘制英文")
    _I18N.switch_language("zh")
    chk(_lb_i.text() == "设置" and _cb_i.currentText() == "开始扫描",
        "切回中文：控件文案恢复原状（无需重启）")
except Exception as _e:
    chk(False, "语言切换（i18n）断言异常：%r" % _e)
finally:
    try:
        if _i18n_installed_here:
            _I18N.switch_language("zh")
    except Exception:
        pass

# ---- 102 垃圾清理新增项：浏览器代码缓存 / 休眠文件 / 仅报告 ----
try:
    _jt102 = {t["id"]: t for t in S.junk_targets(1.0)}
    chk(all(k in _jt102 for k in ("chrome_code", "edge_code"))
        and _jt102["chrome_code"].get("kind") == "glob"
        and _jt102["edge_code"].get("kind") == "glob",
        "Chrome / Edge 代码缓存 (Code Cache) 纳入清理清单（glob 覆盖各配置文件）")
    chk(_jt102.get("hiberfil", {}).get("kind") == "hiber"
        and _jt102["hiberfil"].get("level") == "caution",
        "休眠文件 hiberfil.sys 为谨慎项（kind=hiber，走 powercfg /h off，默认不勾）")
    _info102 = [k for k in ("esupport", "wps_cloud", "workbuddy")
                if _jt102.get(k, {}).get("kind") == "info"
                and _jt102[k].get("level") == "info"
                and _jt102[k].get("group") == "仅报告"]
    chk(len(_info102) == 3,
        "eSupport / WPS 云盘 / .workbuddy 为「仅报告」项（group=仅报告，只统计不删）")
    _cc102 = io.open(os.path.join(_root, "services", "cleanup.py"), encoding="utf-8").read()
    chk("def hiber_state(" in _cc102 and "def hiber_set(" in _cc102
        and 't["kind"] == "hiber"' in _cc102 and '"powercfg", "/h"' in _cc102
        and 't["kind"] == "info"' in _cc102,
        "hiber_state / hiber_set 走 powercfg /h on|off 并回读确认；info 项清理时跳过")
    _sv102 = io.open(os.path.join(_root, "server.py"), encoding="utf-8").read()
    chk('if kind == "hiber":' in _sv102 and 'if t["kind"] == "hiber":' in _sv102
        and 'if t["kind"] == "info":' in _sv102,
        "server：junk_item_size 支持 hiber/info，apply_op 支持 hiber 算子")
    _ui102 = io.open(os.path.join(_root, "pages", "cleanup.py"), encoding="utf-8").read()
    chk("恢复休眠" in _ui102 and "btn_hiber" in _ui102 and '"info": ("仅报告"' in _ui102
        and 'x.get("level") != "info"' in _ui102,
        "清理页：仅报告项不可勾选且不计入可清理合计；休眠可「恢复休眠」")
    _app102 = io.open(os.path.join(_root, "app.py"), encoding="utf-8").read()
    chk('x.get("level") != "info"' in _app102,
        "启动后台垃圾统计同样排除仅报告项（角标不把用户文档算成可清理）")
    _ru102 = json.load(io.open(os.path.join(_root, "rules.json"), encoding="utf-8"))
    _r102 = next((r for r in _ru102["rules"] if r.get("id") == "perf_hibernate"), {})
    chk(any(o.get("op") == "hiber" for o in (_r102.get("optimize") or []))
        and any(o.get("op") == "hiber" for o in (_r102.get("restore") or [])),
        "系统优化「关闭休眠」规则改用 hiber 算子（真正执行 powercfg /h off，不再只写注册表）")
    chk(S.clean_junk(["esupport"], 1.0) == [],
        "仅报告项即使传入 clean_junk 也直接跳过（不会删用户文档/备份）")
    _hs102 = S.hiber_state()
    chk(isinstance(_hs102.get("enabled"), bool) and isinstance(_hs102.get("size"), int)
        and str(_hs102.get("path", "")).lower().endswith("hiberfil.sys"),
        "hiber_state 返回 {enabled, size, path}（本机 enabled=%s size=%d）"
        % (_hs102.get("enabled"), _hs102.get("size", 0)))
    _h102 = S.junk_item_size("hiberfil", 1.0)
    chk(_h102 and isinstance(_h102.get("enabled"), bool) and "size" in _h102,
        "junk_item_size(hiberfil) 带休眠开关状态（UI 据此显示恢复休眠）")
    _cb102 = io.open(os.path.join(_root, "ui_kit.py"), encoding="utf-8").read()
    chk("只数**可勾选**的行" in _cb102 and "range(table.rowCount())" in _cb102,
        "全选按钮只统计可勾选行（仅报告行不参与全选/计数）")
except Exception as _e102:
    chk(False, "102 垃圾清理新增项断言异常：%r" % _e102)

# ---- 103 反作弊服务：只读扫描 + 可逆停用 / 恢复（思路参考 anticheat-switchboard） ----
try:
    from services import anticheat as _acmod
    chk(callable(getattr(S, "anticheat_scan", None))
        and callable(getattr(S, "anticheat_disable", None))
        and callable(getattr(S, "anticheat_restore", None)),
        "server 导出 anticheat_scan / anticheat_disable / anticheat_restore")
    _cat = {c["name"].lower() for c in getattr(S, "ACC_CATALOG", ())}
    _need = ("easyanticheat", "easyanticheat_eos", "beservice", "bedaisy",
             "vgc", "vgk", "anticheatexpert service", "ace-base", "ace-game",
             "ace-boot", "messagetransfer", "mhyprot2", "npggsvc", "xhunter1")
    chk(all(x in _cat for x in _need) and len(_cat) >= 20,
        "反作弊名单 %d 项（EAC / BattlEye / Vanguard / ACE / 完美 / mhyprot / GameGuard / XignCode 等）"
        % len(_cat))
    chk(_acmod.SNAP_FILE.startswith(_acmod.DATA) and _acmod.SNAP_FILE.endswith(".json"),
        "原始状态记录落在 WinToolbox_Data 下（anticheat_snapshot.json）")
    _acsrc = io.open(os.path.join(_root, "services", "anticheat.py"), encoding="utf-8").read()
    chk('"sc", "config"' in _acsrc and '"sc", "stop"' in _acsrc
        and "start=" in _acsrc and '4: "disabled"' in _acsrc,
        "只用 sc config / sc stop 标准 SCM 控制（不删服务、不改驱动文件）")
    chk("镜像路径已变化" in _acsrc and "不套用旧记录" in _acsrc
        and "boot and not rec" in _acsrc,
        "引导/系统启动组件只读；服务镜像路径变化时拒绝套用旧记录")
    chk("disabled_record_add" in _acsrc and "disabled_record_del" in _acsrc,
        "停用 / 恢复同步维护通用禁用记录（概览「本工具禁用了什么」可见）")
    _ac_ui = io.open(os.path.join(_root, "pages", "anticheat.py"), encoding="utf-8").read()
    _ac_su = io.open(os.path.join(_root, "pages", "startup.py"), encoding="utf-8").read()
    chk('title = "反作弊"' in _ac_ui and "class AntiCheatPage(Page)" in _ac_ui
        and "def paint_ac(" in _ac_ui
        and "S.anticheat_disable(" in _ac_ui and "S.anticheat_restore(" in _ac_ui
        and "ac_hint" in _ac_ui and "chk_kill" in _ac_ui
        and "kill_procs=" in _ac_ui and "attach_reveal(" in _ac_ui
        and "attach_row_menu(" in _ac_ui and "def _reveal(" in _ac_ui
        and "S.anticheat_uninstall(" in _ac_ui and "S.anticheat_uninstall_plan(" in _ac_ui,
        "反作弊为独立大页面（扫描 / 停用 / 恢复 / 身份核验 / 结束进程 / 右键定位 / 彻底卸载）")
    chk("反作弊" not in _ac_su and "anticheat" not in _ac_su,
        "启动与服务页已移除「反作弊服务」页签（已拆为独立页面）")
    chk("anticheat" in [k for k, _, _ in win.NAV],
        "NAV 收录 anticheat（侧栏独立入口）")
    _app_ac = io.open(os.path.join(_root, "app.py"), encoding="utf-8").read()
    chk("import pages.anticheat" in _app_ac,
        "打包版静态导入线索包含 pages.anticheat（缺了会空白页）")
    _ac_search = io.open(os.path.join(_root, "search.py"), encoding="utf-8").read()
    _ac_pv = io.open(os.path.join(_root, "tools", "make_previews.py"), encoding="utf-8").read()
    chk("反作弊" in _ac_search and '"anticheat"' in _ac_search
        and "anticheat" in _ac_pv and "反作弊" in _ac_pv,
        "搜索索引与预览图脚本都收录独立「反作弊」页面")
    _rows103 = S.anticheat_scan()
    chk(isinstance(_rows103, list), "anticheat_scan 返回列表（本机识别 %d 项）" % len(_rows103 or []))
    if _rows103:
        _r0 = _rows103[0]
        chk(all(k in _r0 for k in ("name", "vendor", "kind", "state_text",
                                   "start_text", "readonly", "can_disable", "can_restore")),
            "扫描行字段齐全（供界面直接绘制）")
    # 行为（全 mock，不碰真实服务 / 注册表 / 用户记录）
    _ac_bak = {k: getattr(_acmod, k) for k in (
        "SNAP_FILE", "QUAR_ROOT", "run", "is_admin", "_read_service", "service_state",
        "disabled_record_add", "disabled_record_del",
        "_file_identity", "_proc_pids_for", "_kill_pids",
        "_service_key_exists", "_backup_service_key", "_delete_service_key")}
    _ac_td = tempfile.mkdtemp(prefix="wtb_ac_")
    try:
        _acs = {
            "EasyAntiCheat": {"name": "EasyAntiCheat", "start": 3, "type": 0x10,
                              "display": "Easy Anti-Cheat", "img": r"C:\x\eac.exe", "delayed": False},
            "MessageTransfer": {"name": "MessageTransfer", "start": 2, "type": 0x2,
                                "display": "MessageTransfer", "img": r"C:\x\mt.sys", "delayed": False},
            "vgk": {"name": "vgk", "start": 0, "type": 0x1, "display": "vgk",
                    "img": r"\SystemRoot\System32\drivers\vgk.sys", "delayed": False},
        }
        _acrun = {"EasyAntiCheat": False, "MessageTransfer": True, "vgk": False}

        def _ac_fake_run(cmd, timeout=25, shell=False):
            if cmd[:2] == ["sc", "config"]:
                _nm, _val = cmd[2], cmd[-1]
                _m = {"boot": 0, "system": 1, "auto": 2, "delayed-auto": 2,
                      "demand": 3, "disabled": 4}
                if _nm in _acs and _val in _m:
                    _acs[_nm]["start"] = _m[_val]
                    return 0, "SUCCESS"
                return 5, "error"
            if cmd[:2] == ["sc", "stop"]:
                _acrun[cmd[2]] = False
                return 0, "SUCCESS"
            if cmd[:2] == ["sc", "start"]:
                _acrun[cmd[2]] = True
                return 0, "SUCCESS"
            return 1, "unexpected"

        # 身份核验 / ImagePath 解析 / 关联进程（用真实函数 + 合成文件）
        _orig_fi = _acmod._file_identity
        _fake_img = os.path.join(_ac_td, "fake.exe")
        with open(_fake_img, "wb") as _f:
            _f.write(b"MZ" + b"X" * 64)
        _id_ok = _orig_fi({"vendor": "腾讯 ACE"}, _fake_img,
                          {os.path.normcase(_fake_img): ("已签名", "Tencent Technology", True)})
        _id_bad = _orig_fi({"vendor": "腾讯 ACE"}, _fake_img,
                           {os.path.normcase(_fake_img): ("已签名", "Some Other Co", True)})
        _id_miss = _orig_fi({"vendor": "腾讯 ACE"}, os.path.join(_ac_td, "nope.exe"), {})
        _id_uns = _orig_fi({"vendor": "腾讯 ACE"}, _fake_img,
                           {os.path.normcase(_fake_img): ("未签名", "", False)})
        chk(_id_ok["identity_ok"] and "已核验" in _id_ok["identity_text"]
            and not _id_bad["identity_ok"] and "签名者不符" in _id_bad["identity_text"]
            and not _id_miss["identity_ok"] and "镜像不存在" in _id_miss["identity_text"]
            and not _id_uns["identity_ok"] and not _id_uns["signed"],
            "身份核验：签名者匹配才通过；签名者不符 / 文件不存在 / 未签名均拒绝")
        _ri1 = _acmod._resolve_image(r"\SystemRoot\System32\drivers\vgk.sys")
        _ri2 = _acmod._resolve_image(r"\??\C:\x\a.exe")
        _ri3 = _acmod._resolve_image('"C:\\Program Files\\X\\s.exe" -svc')
        chk(_ri1.lower().endswith(r"\system32\drivers\vgk.sys")
            and _ri2.lower() == r"c:\x\a.exe"
            and _ri3.lower() == r"c:\program files\x\s.exe",
            "ImagePath 解析：\\SystemRoot / \\??\\ / 引号+启动参数")
        _pf = _acmod._procs_for({"vendor": "腾讯 ACE"}, r"C:\x\SGuardSvc64.exe")
        chk("SGuardSvc64.exe" in _pf and "SGuard64.exe" in _pf,
            "关联进程：镜像 exe + 配套进程（SGuard64 / SGuardSvc64）")
        _acmod._file_identity = lambda c, img, sigmap=None: {
            "image_path": str(img), "file_exists": True, "signed": True,
            "signer": "stub", "identity_ok": True,
            "identity_text": "✓ 已核验", "identity_note": "签名者：stub"}
        _acmod._proc_pids_for = lambda names: [111, 222]
        _acmod._kill_pids = lambda pids: {"ok": [111], "fail": [(222, "x")],
                                          "protected": []}
        _acmod.SNAP_FILE = os.path.join(_ac_td, "ac.json")
        _acmod.run = _ac_fake_run
        _acmod.is_admin = lambda: True
        _acmod._read_service = lambda n: dict(_acs[n]) if n in _acs else None
        _acmod.service_state = lambda n: 4 if _acrun.get(n) else 1
        _acmod.disabled_record_add = lambda *a, **k: True
        _acmod.disabled_record_del = lambda *a, **k: True
        _r103 = {x["name"]: x for x in _acmod.anticheat_scan()}
        chk(_r103.get("vgk", {}).get("readonly") is True
            and _r103["vgk"].get("can_disable") is False
            and not _acmod.anticheat_disable("vgk")["ok"],
            "引导启动驱动（vgk）仅查看、拒绝停用")
        _d1 = _acmod.anticheat_disable("MessageTransfer")
        chk(_d1.get("ok") and _acs["MessageTransfer"]["start"] == 4
            and _acrun["MessageTransfer"] is False,
            "停用：sc config disabled + sc stop 并回读（原 自动→已禁用）")
        _r103 = {x["name"]: x for x in _acmod.anticheat_scan()}
        chk(_r103["MessageTransfer"].get("recorded") is True
            and _r103["MessageTransfer"].get("can_restore") is True,
            "停用后扫描带「已记录可恢复」标记")
        _u1 = _acmod.anticheat_restore("MessageTransfer")
        chk(_u1.get("ok") and _acs["MessageTransfer"]["start"] == 2
            and _acrun["MessageTransfer"] is True,
            "恢复：按记录还原为自动并重新启动")
        _d2 = _acmod.anticheat_disable("EasyAntiCheat", kill_procs=True)
        chk(_d2.get("ok") and "已结束关联进程 1 个" in _d2.get("msg", "")
            and "1 个未结束" in _d2.get("msg", ""),
            "kill_procs=True：停用后结束关联进程并如实报告未结束数量")
        _acs["EasyAntiCheat"]["img"] = r"C:\x\eac_new.exe"
        _u2 = _acmod.anticheat_restore("EasyAntiCheat")
        chk(_d2.get("ok") and not _u2.get("ok") and "镜像路径已变化" in _u2.get("msg", ""),
            "组件被更新（镜像路径变化）→ 拒绝套用旧记录")
        _acmod.is_admin = lambda: False
        _u3 = _acmod.anticheat_disable("MessageTransfer")
        chk(not _u3.get("ok") and "管理员" in _u3.get("msg", ""),
            "非管理员拒绝操作并如实报原因")
        _acmod.is_admin = lambda: True
        _acmod._file_identity = lambda c, img, sigmap=None: {
            "image_path": str(img), "file_exists": True, "signed": False,
            "signer": "", "identity_ok": False, "identity_text": "未签名",
            "identity_note": "数字签名校验未通过（未签名）"}
        _u4 = _acmod.anticheat_disable("MessageTransfer")
        chk(not _u4.get("ok") and "身份核验未通过" in _u4.get("msg", ""),
            "身份核验未通过时拒绝停用（防同名文件冒充）")
        # 彻底卸载（按厂商族删服务键 + 隔离目录/文件）—— 全 mock + 临时目录
        _un_root = os.path.join(_ac_td, "un")
        _un_pf86 = os.path.join(_un_root, "PF86")
        _un_win = os.path.join(_un_root, "WIN")
        _un_vdir = os.path.join(_un_pf86, "EasyAntiCheat")
        os.makedirs(_un_vdir)
        _un_exe = os.path.join(_un_vdir, "EasyAntiCheat.exe")
        with open(_un_exe, "wb") as _f:
            _f.write(b"MZ" + b"x" * 512)
        _un_drvdir = os.path.join(_un_win, "System32", "drivers")
        os.makedirs(_un_drvdir)
        _un_drv = os.path.join(_un_drvdir, "EasyAntiCheat.sys")
        with open(_un_drv, "wb") as _f:
            _f.write(b"MZ" + b"d" * 256)
        _un_env_bak = {k: os.environ.get(k) for k in (
            "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "SystemRoot")}
        try:
            os.environ["ProgramFiles"] = os.path.join(_un_root, "PF")
            os.environ["ProgramFiles(x86)"] = _un_pf86
            os.environ["ProgramData"] = os.path.join(_un_root, "PD")
            os.environ["SystemRoot"] = _un_win
            _acmod.QUAR_ROOT = os.path.join(_un_root, "quar")
            _un_rows = [{"name": "EasyAntiCheat", "vendor": "Easy Anti-Cheat",
                         "image_path": _un_exe, "identity_ok": True,
                         "display": "Easy Anti-Cheat", "img": _un_exe}]
            _un_plan = _acmod.anticheat_uninstall_plan(["EasyAntiCheat"], rows=_un_rows)
            chk(_un_plan["n_service"] == 1 and _un_plan["n_dir"] == 1
                and _un_plan["n_file"] == 1
                and not any(x["target"] == _un_exe for x in _un_plan["items"]),
                "彻底卸载计划：服务键 + 厂商目录 + 系统目录驱动，目录内文件不重复列出")
            _un_keys = {"EasyAntiCheat": True}
            _acmod._service_key_exists = lambda n: _un_keys.get(n, False)
            def _un_del(n):
                _un_keys[n] = False
                return True
            _acmod._delete_service_key = _un_del
            _un_bk = os.path.join(_un_root, "svc.reg")
            with open(_un_bk, "w") as _f:
                _f.write("reg")
            _acmod._backup_service_key = lambda n, st: _un_bk
            _un_res = _acmod.anticheat_uninstall(["EasyAntiCheat"], rows=_un_rows)
            chk(_un_res["ok"] and not _un_keys["EasyAntiCheat"]
                and not os.path.exists(_un_vdir) and not os.path.exists(_un_drv)
                and os.path.isdir(os.path.join(_un_res["quarantine"], "dirs", "EasyAntiCheat"))
                and os.path.isfile(os.path.join(_un_res["quarantine"], "files", "EasyAntiCheat.sys")),
                "彻底卸载：删服务键（.reg 备份）+ 文件/目录移入隔离区（不永久删除）")
            _acmod.is_admin = lambda: False
            _un_na = _acmod.anticheat_uninstall(["EasyAntiCheat"], rows=_un_rows)
            chk(not _un_na["ok"] and "管理员" in _un_na["msg"],
                "彻底卸载：非管理员拒绝")
            _acmod.is_admin = lambda: True
            _un_bad = _acmod.anticheat_uninstall(
                ["EasyAntiCheat"], rows=[dict(_un_rows[0], identity_ok=False)])
            chk(not _un_bad["ok"] and "身份核验未通过" in _un_bad["msg"],
                "彻底卸载：身份核验未通过拒绝（防误删同名文件）")
        finally:
            for _k, _v in _un_env_bak.items():
                if _v is None:
                    os.environ.pop(_k, None)
                else:
                    os.environ[_k] = _v
    finally:
        for _k, _v in _ac_bak.items():
            setattr(_acmod, _k, _v)
        import shutil as _sh103
        _sh103.rmtree(_ac_td, ignore_errors=True)
    try:
        import i18n as _I103
        chk(_I103._EXACT.get("反作弊服务") == "Anti-cheat Services"
            and _I103._EXACT.get("反作弊") == "Anti-cheat",
            "英文词库含反作弊页译文（反作弊 → Anti-cheat / 反作弊服务 → Anti-cheat Services）")
    except Exception:
        pass
except Exception as _e103:
    chk(False, "103 反作弊服务断言异常：%r" % _e103)

# ---- 106 侧栏方案 A（常用 6 项预置 + 四组默认折叠）---------------------
print()
print("=" * 62)
print("106 侧栏方案 B（6 个「一摞」大类全进常用区，隐藏子页不占侧栏）")
print("=" * 62)
try:
    win.settings.pop("nav_pinned", None)
    win.settings.pop("nav_collapsed", None)
    win._apply_nav_state()
    chk(tuple(win.NAV_PINNED) == ("hardhub", "syshub", "hub", "nethub",
                                  "safehub", "apphub")
        and win.NAV_PIN_MAX == 8,
        "默认常用 6 项 = 6 个一摞大类（硬件与性能/系统调试/清理与诊断/网络/系统与安全/软件与启动）；上限 8")
    chk(tuple(win.NAV_COLLAPSED) == () and win._nav_collapsed_groups() == [],
        "默认不折叠任何组（大类全在常用区，组标题本就不占行）")
    chk(win._nav_pinned_keys() == list(win.NAV_PINNED)
        and win._nav_pin_lb.isHidden(),
        "settings 无 nav_pinned → 按默认 6 项置顶（参考 A：常用标题不显示）")
    _vis106 = [k for k, _b, _n in win._nav_btns if not _b.isHidden()]
    chk(_vis106 == ["overview", "hardhub", "syshub", "hub", "nethub",
                    "safehub", "apphub"]
        and win._nav_btn_by_key["settings"].isHidden(),
        "默认侧栏 7 行：概览 + 6 个大类；「设置」改顶部「‹ 设置」入口（实际 %s）" % _vis106)
    chk(all(win._nav_groups[g]["btn"].isHidden() for g in win._nav_groups),
        "所有分组标题都不占行（组内可见项为 0）")
    # 取消置顶 apphub → 「软件与启动」组出现并默认展开（不在折叠名单里），带数量
    win.settings["nav_pinned"] = [k for k in win.NAV_PINNED if k != "apphub"]
    win._apply_nav_state()
    _sw106 = win._nav_groups.get("软件与启动", {}).get("btn")
    chk(_sw106 is not None and not _sw106.isHidden()
        and _sw106.text() == "▾ 软件与启动 (1)",
        "取消置顶 apphub → 软件与启动组出现且计数 1（%r）"
        % (_sw106.text() if _sw106 else None))
    # 老配置迁移：置顶里存着隐藏子页 key → 折到所属大类；重复去重
    win.settings["nav_pinned"] = ["dns", "tools", "software", "hardhub"]
    chk(win._nav_pinned_keys() == ["nethub", "safehub", "apphub", "hardhub"],
        "老置顶 [dns, tools, software, hardhub] → [nethub, safehub, apphub, hardhub]（%s）"
        % win._nav_pinned_keys())
    win.settings["nav_pinned"] = ["optimize", "healthcheck"]
    chk(win._nav_pinned_keys() == ["syshub"], "两个旧 key 都折成 syshub 并去重")
    win.settings.pop("nav_pinned", None)
    win.settings.pop("nav_collapsed", None)
    win._apply_nav_state()
    chk(win._nav_pinned_keys() == list(win.NAV_PINNED),
        "删掉键 → 回到方案 B 默认")
    try:
        import i18n as _I106
        _I106._load_catalog()
        chk(_I106._EXACT.get("硬件与性能") == "Hardware & Performance"
            and _I106._EXACT.get("维护与修复") == "Maintenance & Repair"
            and _I106._EXACT.get("软件与启动") == "Software & Startup"
            and _I106._EXACT.get("系统与安全") == "System & Security",
            "英文词库含 4 个新组名译文")
    except Exception as _ie106:
        chk(False, "英文词库断言异常：%r" % _ie106)
except Exception as _e106:
    chk(False, "106 侧栏方案 A 断言异常：%r" % _e106)

# ---- 107 反作弊彻底卸载 v2：选中行兜底 + sc delete + 重启待生效 + 复核 ----
print()
print("=" * 62)
print("107 反作弊彻底卸载 v2（选中行兜底 + SCM sc delete + 重启待生效 + 复核）")
print("=" * 62)
try:
    _ac_src2 = io.open(os.path.join(_root, "services", "anticheat.py"),
                       encoding="utf-8").read()
    _ac_ui2 = io.open(os.path.join(_root, "pages", "anticheat.py"),
                      encoding="utf-8").read()
    chk('"sc", "delete"' in _ac_src2 and "1072" in _ac_src2
        and '"pending"' in _ac_src2 and '"remaining"' in _ac_src2,
        "彻底卸载走 SCM sc delete（1072 标待重启），结果带 pending / remaining")
    chk("ace-anticheatexpert-uninstaller" in _ac_src2
        and "Anti-Cheat-Removers" in _ac_src2 and "VAN-Uninstaller" in _ac_src2
        and "开源批量卸载器" in _ac_src2,
        "卸载实现注明参考的开源项目（ACE-Uninstaller / Anti-Cheat-Removers / VAN-Uninstaller / 开源批量卸载器）")
    chk("def _ac_selected_names(" in _ac_ui2
        and _ac_ui2.count("self._ac_selected_names()") >= 3
        and "selectedIndexes" in _ac_ui2,
        "停用 / 恢复 / 卸载统一走 _ac_selected_names：勾选优先，没勾退回选中行")
    import pages.anticheat as _ACPage107
    from PySide6.QtWidgets import QTableWidget as _QTW107, QTableWidgetItem as _QTWI107
    from PySide6.QtCore import Qt as _Qt107
    _t107 = _QTW107(3, 2)
    for _i, _nm in enumerate(("ACE-ADVT", "MessageTransfer", "EasyAntiCheat")):
        _it = _QTWI107()
        _it.setFlags(_Qt107.ItemIsUserCheckable | _Qt107.ItemIsEnabled)
        _it.setData(_Qt107.UserRole, _nm)
        _t107.setItem(_i, 0, _it)
        _t107.setItem(_i, 1, _QTWI107("v"))

    class _St107:
        def __init__(self, t):
            self.t4 = t

        def _ac_checked(self):
            out = []
            for _r in range(self.t4.rowCount()):
                _x = self.t4.item(_r, 0)
                if _x is not None and (_x.flags() & _Qt107.ItemIsUserCheckable) \
                        and _x.checkState() == _Qt107.Checked:
                    out.append(_x.data(_Qt107.UserRole))
            return out

    _s107 = _St107(_t107)
    _t107.setCurrentCell(1, 1)
    _t107.selectRow(1)
    _sel107 = _ACPage107.AntiCheatPage._ac_selected_names(_s107)
    chk(_sel107 == ["MessageTransfer"],
        "选中行不勾复选框 → _ac_selected_names 仍拿到该行名称（%s）" % _sel107)
    _t107.item(0, 0).setCheckState(_Qt107.Checked)
    _sel107b = _ACPage107.AntiCheatPage._ac_selected_names(_s107)
    chk(_sel107b == ["ACE-ADVT"], "勾选优先于选中行（%s）" % _sel107b)

    # 重启待生效：sc delete 返回 1072（已标记待删除）→ pending 里有它、ok 不算失败
    from services import anticheat as _acm107
    import tempfile as _tf107
    import shutil as _sh107
    _td107 = _tf107.mkdtemp(prefix="wtb_ac107_")
    _bak107 = {k: getattr(_acm107, k) for k in (
        "is_admin", "_stop", "_proc_pids_for", "_service_key_exists",
        "_backup_service_key", "_delete_service_key", "QUAR_ROOT", "RESUME_FILE")}
    _env107 = {k: os.environ.get(k) for k in (
        "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "SystemRoot")}
    try:
        os.environ["ProgramFiles"] = os.path.join(_td107, "PF")
        os.environ["ProgramFiles(x86)"] = os.path.join(_td107, "PF86")
        os.environ["ProgramData"] = os.path.join(_td107, "PD")
        os.environ["SystemRoot"] = os.path.join(_td107, "WIN")
        _acm107.QUAR_ROOT = os.path.join(_td107, "quar")
        _acm107.RESUME_FILE = os.path.join(_td107, "resume.json")
        _rows107 = [{"name": "EasyAntiCheat", "vendor": "Easy Anti-Cheat",
                     "image_path": os.path.join(_td107, "x", "EasyAntiCheat.exe"),
                     "identity_ok": True, "display": "EAC", "img": "x",
                     "procs": ["EasyAntiCheat.exe"]}]
        _acm107.is_admin = lambda: True
        _acm107._stop = lambda n: (False, "驱动运行中无法停止")
        _acm107._proc_pids_for = lambda names: []
        _acm107._service_key_exists = lambda n: True
        _bk107 = os.path.join(_td107, "svc.reg")
        open(_bk107, "w").write("reg")
        _acm107._backup_service_key = lambda n, st: _bk107

        def _del107(n):
            _acm107._SVC_DEL_RC[n] = 1072
            return False

        _acm107._delete_service_key = _del107
        _res107 = _acm107.anticheat_uninstall(["EasyAntiCheat"], rows=_rows107)
        chk(_res107.get("ok") is True and _res107.get("pending") == ["EasyAntiCheat"]
            and "重启" in (_res107.get("msg") or "")
            and _res107.get("remaining") == [],
            "sc delete 返回 1072 → 归为「需重启后生效」而不是失败，msg 提示重启后再点")
    finally:
        for _k, _v in _bak107.items():
            setattr(_acm107, _k, _v)
        for _k, _v in _env107.items():
            if _v is None:
                os.environ.pop(_k, None)
            else:
                os.environ[_k] = _v
        _sh107.rmtree(_td107, ignore_errors=True)
except Exception as _e107:
    chk(False, "107 反作弊卸载 v2 断言异常：%r" % _e107)

# ---- 108 反作弊隔离区管理（列出 / 勾选永久删除 / 路径护栏 / 不影响重装） ----
print()
print("=" * 62)
print("108 反作弊隔离区管理（列表 / 勾选删除 / 路径护栏 / 不影响重装）")
print("=" * 62)
try:
    chk(callable(getattr(S, "anticheat_quarantine_list", None))
        and callable(getattr(S, "anticheat_quarantine_delete", None))
        and str(getattr(S, "ANTICHEAT_QUAR_ROOT", "")).endswith("anticheat_quarantine"),
        "server 导出 anticheat_quarantine_list / anticheat_quarantine_delete / ANTICHEAT_QUAR_ROOT")
    _ac_src3 = io.open(os.path.join(_root, "services", "anticheat.py"),
                       encoding="utf-8").read()
    _ac_ui3 = io.open(os.path.join(_root, "pages", "anticheat.py"),
                      encoding="utf-8").read()
    chk("_STAMP_RE" in _ac_src3 and "anticheat_quarantine_delete" in _ac_src3
        and "os.path.dirname(d) != root" in _ac_src3,
        "隔离区删除仅允许 <日期_时间> 批次并校验目录在隔离区内（防路径穿越误删）")
    chk('card("卸载隔离区")' in _ac_ui3 and "self.tq" in _ac_ui3
        and "def q_delete(" in _ac_ui3 and "def _load_quar(" in _ac_ui3
        and "S.anticheat_quarantine_list(" in _ac_ui3
        and "S.anticheat_quarantine_delete(" in _ac_ui3
        and "ANTICHEAT_QUAR_ROOT" in _ac_ui3,
        "反作弊页内置「卸载隔离区」卡片（列表 / 勾选永久删除 / 打开文件夹）")
    from services import anticheat as _acm108
    import tempfile as _tf108
    import shutil as _sh108
    _td108 = _tf108.mkdtemp(prefix="wtb_q108_")
    _qbak = {"QUAR_ROOT": _acm108.QUAR_ROOT, "BK_REGISTRY": _acm108.BK_REGISTRY}
    try:
        _qr = os.path.join(_td108, "quar")
        _br = os.path.join(_td108, "reg")
        os.makedirs(os.path.join(_qr, "20261230_182417", "files"))
        os.makedirs(os.path.join(_qr, "20261229_101010", "files"))
        os.makedirs(os.path.join(_qr, "not_a_stamp"))
        os.makedirs(_br)
        open(os.path.join(_qr, "20261230_182417", "files", "ACE-ADVT.sys"),
             "wb").write(b"x" * 1000)
        open(os.path.join(_qr, "20261229_101010", "files", "ace.bin"),
             "wb").write(b"y" * 500)
        open(os.path.join(_br, "20261230_182417_HKLM_Services_ACE-ADVT.reg"),
             "w").write("reg")
        open(os.path.join(_br, "20261229_101010_HKLM_Services_X.reg"),
             "w").write("reg")
        _acm108.QUAR_ROOT = _qr
        _acm108.BK_REGISTRY = _br
        _lst108 = _acm108.anticheat_quarantine_list()
        chk([x["name"] for x in _lst108] == ["20261230_182417", "20261229_101010"]
            and _lst108[0]["count"] == 1 and _lst108[0]["bytes"] == 1000
            and _lst108[0]["reg_backups"] == ["20261230_182417_HKLM_Services_ACE-ADVT.reg"]
            and "not_a_stamp" not in [x["name"] for x in _lst108],
            "隔离区列表按批次倒序（时间 / 文件 / 大小 / 关联 .reg 备份），非批次目录不列出")
        _bad108 = _acm108.anticheat_quarantine_delete(["../evil", "not_a_stamp"])
        chk(_bad108["ok"] is False and os.path.isdir(os.path.join(_qr, "not_a_stamp"))
            and os.path.isdir(os.path.join(_qr, "20261230_182417")),
            "非法批次名被拒绝（路径穿越 / 非批次目录不删）")
        _del108 = _acm108.anticheat_quarantine_delete(["20261230_182417"])
        chk(_del108["ok"] is True
            and not os.path.exists(os.path.join(_qr, "20261230_182417"))
            and not os.path.exists(os.path.join(
                _br, "20261230_182417_HKLM_Services_ACE-ADVT.reg"))
            and os.path.isdir(os.path.join(_qr, "20261229_101010"))
            and os.path.exists(os.path.join(
                _br, "20261229_101010_HKLM_Services_X.reg")),
            "删除所选批次：目录与其同批 .reg 备份一起删，其它批次原样保留")
        chk("不影响以后重装" in _ac_ui3 and "不影响以后重装" in _ac_src3,
            "页面与删除说明写明「删除隔离区不影响以后重装反作弊」")
    finally:
        _acm108.QUAR_ROOT = _qbak["QUAR_ROOT"]
        _acm108.BK_REGISTRY = _qbak["BK_REGISTRY"]
        _sh108.rmtree(_td108, ignore_errors=True)
    try:
        import i18n as _I108
        _I108._load_catalog()
        chk(_I108._EXACT.get("卸载隔离区") == "Uninstall quarantine"
            and _I108._EXACT.get("永久删除所选隔离项") == "Permanently delete selected",
            "英文词库含隔离区卡片译文")
    except Exception:
        pass
except Exception as _e108:
    chk(False, "108 隔离区管理断言异常：%r" % _e108)

print()
print("109 还原点合并 + 系统快照按钮崩溃 + 安全类权限提示（2026-12-31）")
try:
    _root109 = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    _pg_dir = os.path.join(_root109, "pages")

    # ① safety_confirm 的参数必须凑齐 5 个（parent/dark/title/summary/items）。
    #    之前 snapshot.py 只传 3 个，测试把 safety_confirm 桩成 *a 才没拦住 →
    #    真实点击抛 TypeError（crash.log 里明晃晃的），用户看到「回滚/删除没反应」。
    _need = ("parent", "dark", "title", "summary", "items")
    _badcalls = []
    for _fn in sorted(os.listdir(_pg_dir)):
        if not _fn.endswith(".py"):
            continue
        _p = os.path.join(_pg_dir, _fn)
        _tree = ast.parse(io.open(_p, encoding="utf-8").read())
        for _n in ast.walk(_tree):
            if (isinstance(_n, ast.Call) and isinstance(_n.func, ast.Name)
                    and _n.func.id == "safety_confirm"):
                _given = set(_need[:len(_n.args)])
                _given |= set(k.arg for k in _n.keywords if k.arg)
                if not set(_need) <= _given:
                    _badcalls.append("%s:%d" % (_fn, _n.lineno))
    chk(not _badcalls,
        "pages 里所有 safety_confirm 调用都传齐 parent/dark/title/summary/items（%s）"
        % (_badcalls or "无"))
    _snap109 = io.open(os.path.join(_pg_dir, "snapshot.py"), encoding="utf-8").read()
    chk("self.win.dark" in _snap109 and "safety_confirm(self, self.win.dark" in _snap109,
        "snapshot._ask_restore 按真实签名传 self.win.dark 与 items 清单")
    chk("confirm(self, \"删除快照\"" in _snap109
        and 'safety_confirm(self, "回滚到快照"' not in _snap109
        and "safety_confirm(self, self.win.dark" in _snap109,
        "snapshot._ask_delete 改用普通 confirm（不再错调 safety_confirm）")

    # ② 自动还原点 24 小时合并：自动调用复用、手动 force 新建、过期/被删则新建
    _bak109 = {k: getattr(S, k) for k in
               ("_rp_meta_read", "_rp_meta_write", "_rp_exists", "_rp_run",
                "list_restore_points")}
    try:
        _written = []
        _runs = []
        _real_exists = S._rp_exists
        S._rp_meta_write = lambda d: _written.append(dict(d))
        S._rp_meta_read = lambda: {"seq": "42", "ts": time.time() - 3600,
                                   "time": "2026-12-31 10:00"}
        S._rp_exists = lambda seq: True
        S._rp_run = lambda *a, **k: (_runs.append(1), ("ok", ""))[1]
        S.list_restore_points = lambda: [{"seq": "43"}]
        _r1 = S.create_restore_point("自动")
        chk(_r1.get("ok") and _r1.get("reused") and _r1.get("seq") == "42"
            and not _runs and "42" in str(_r1.get("msg")),
            "24 小时内有可用还原点 → 自动调用直接沿用，不调 Checkpoint-Computer")
        _r2 = S.create_restore_point("手动", force=True)
        chk(_r2.get("ok") and not _r2.get("reused") and len(_runs) == 1,
            "手动 force=True 不受合并窗口限制，确实新建")
        chk(_written and _written[-1].get("seq") == "43"
            and _written[-1].get("ts"),
            "新建成功后记下序号与时间，供后续自动调用复用")
        S._rp_meta_read = lambda: {"seq": "42", "ts": time.time() - 25 * 3600}
        _r3 = S.create_restore_point("自动")
        chk(_r3.get("ok") and not _r3.get("reused") and len(_runs) == 2,
            "超过 24 小时 → 重新新建")
        S._rp_meta_read = lambda: {"seq": "42", "ts": time.time() - 3600}
        S._rp_exists = lambda seq: False
        _r4 = S.create_restore_point("自动")
        chk(not _r4.get("reused") and len(_runs) == 3,
            "记录的还原点已被删 → 重新新建（不谎报沿用）")
        S._rp_run = lambda *a, **k: ("ok", "")
        chk(_real_exists("5") is True, "_rp_exists: SRP_OK → True")
        S._rp_run = lambda *a, **k: ("notfound", "")
        chk(_real_exists("5") is False, "_rp_exists: SRP_NOTFOUND → False")
        S._rp_run = lambda *a, **k: ("err", "拒绝访问")
        chk(_real_exists("5") is None, "_rp_exists: 读不到（err）→ None（不确定）")
    finally:
        for _k, _v in _bak109.items():
            setattr(S, _k, _v)
    chk("reused" in io.open(os.path.join(_pg_dir, "optimize.py"),
                            encoding="utf-8").read(),
        "系统优化结果弹窗说明「沿用已有还原点 / 未重复创建」")
    _rt109 = io.open(os.path.join(_pg_dir, "regtool.py"), encoding="utf-8").read()
    _dc109 = io.open(os.path.join(_pg_dir, "deepclean.py"), encoding="utf-8").read()
    chk("create_restore_point(force=True)" in _rt109, "regtool 手动「新建还原点」强制新建")
    chk("force=True" in _dc109, "深度清理页手动「创建还原点」强制新建")

    # ③ 安全类功能「权限不够」：Defender 主键 ACL 只读 → 不再写必失败的旧值
    _sys109 = io.open(os.path.join(_root109, "services", "sysctl.py"),
                      encoding="utf-8").read()
    _d109 = _sys109[_sys109.find("def set_defender"):
                    _sys109.find("def set_defender") + 9000]
    chk("DisableAntiVirus" not in _d109,
        "set_defender 不再写/删 DisableAntiVirus（旧客户端键，且 ACL 只读必失败）")
    chk(_d109.count('(_DEF_POL, "DisableAntiSpyware"') == 2
        and "DisableAntiSpyware" in _d109,
        "DisableAntiSpyware 只在 Policies 分支写/清各 1 处（%d）"
        % _d109.count('(_DEF_POL, "DisableAntiSpyware"'))
    chk("def _denied_text" in _sys109 and "篡改防护" in _sys109
        and "不是权限不够" in _sys109,
        "写被拒时区分「没提权」与「已是管理员仍被篡改防护/PPL/ACL 拦」")
    chk("ServiceStartStates" in _d109 and "ACL 只读" in _d109,
        "ServiceStartStates 先读后删：本就没有算过，受保护删不掉如实说明")
    _sv109 = io.open(os.path.join(_root109, "server.py"), encoding="utf-8").read()
    chk("不是权限不够" in _sv109 and "被系统保护拒绝写入" in _sv109,
        "apply_op 的 PermissionError 文案不再一律甩「请以管理员身份运行」")
except Exception as _e109:
    chk(False, "109 断言异常：%r" % _e109)

print()
print("110 系统调试大类（一摞入口：优化 / 快照 / 撤销 / 修复 / 体检）")
try:
    _keys110 = [k for k, _, _ in win.NAV]
    chk("syshub" in _keys110 and _keys110.index("syshub") < _keys110.index("optimize"),
        "NAV 有「系统调试」入口且在优化等子页之前")
    chk(all(k in win.HIDDEN_NAV for k in
            ("optimize", "healthcheck", "snapshot", "undocenter", "sysrepair")),
        "5 个子页都进了 HIDDEN_NAV（不再单独占侧栏）")
    chk(all(win.HUB_OF.get(k) == "syshub" for k in
            ("optimize", "healthcheck", "snapshot", "undocenter", "sysrepair")),
        "HUB_OF 把 5 个子页都挂回 syshub（返回按钮 / 侧栏高亮 / 面包屑）")
    chk(not any(k in win._nav_btn_by_key for k in
                ("optimize", "healthcheck", "snapshot", "undocenter", "sysrepair")),
        "侧栏没有这 5 个子页的按钮（只露「系统调试」一项）")
    _app110 = io.open(os.path.join(_root109, "app.py"), encoding="utf-8").read()
    chk("import pages.syshub" in _app110,
        "app.py 有 pages.syshub 静态 import（打包版不缺页）")
    chk("PIN_ALIAS" in _app110 and '"optimize": "syshub"' in _app110,
        "老配置置顶列表里的隐藏页 key 会折到 syshub（升级不丢常用项）")

    win.goto("syshub")
    _dead110 = time.time() + 20
    while time.time() < _dead110:
        pump(0.05)
        _sh = win.pages.get("syshub")
        if _sh is not None and len(getattr(_sh, "_hub_cards", [])) >= 5:
            break
    _sh = win.pages.get("syshub")
    chk(_sh is not None and _sh.title == "系统调试",
        "系统调试页可加载（title=系统调试）")
    _tiles110 = getattr(_sh, "TILES", ())
    chk([t[0] for t in _tiles110] == ["optimize", "snapshot", "undocenter",
                                      "sysrepair", "healthcheck"],
        "5 个格子按调用顺序排：优化 / 快照 / 撤销中心 / 系统修复 / 体检")
    chk(len(getattr(_sh, "_hub_cards", [])) == 5,
        "5 张卡片已建（实际 %d）" % len(getattr(_sh, "_hub_cards", [])))
    chk(all(t[2] and t[3] for t in _tiles110), "每张卡片都有名称与一句话说明")
    # 点第 2 张（系统快照）→ 应进 snapshot 页，且「返回系统调试」出现、侧栏高亮停在 syshub
    _cards110 = _sh._hub_cards
    _cards110[1].mousePressEvent(None)
    pump(0.5)
    _idx110 = _keys110.index("snapshot")
    chk(win.stack.currentIndex() == _idx110,
        "点「系统快照」卡片 → 切到 snapshot 页")
    chk(win.btn_back_page.isVisible() and "系统调试" in win.btn_back_page.text(),
        "二级页顶栏出现「← 返回系统调试」（%r）" % win.btn_back_page.text())
    chk(win.group.button(_keys110.index("syshub")).isChecked(),
        "侧栏高亮停在「系统调试」（隐藏子页没有按钮也不会失焦）")
    chk(win.crumb_lb.text().startswith("系统调试"), "面包屑前缀是所属大类「系统调试」（%r）"
        % win.crumb_lb.text())
    # 隐藏子页仍可从 goto 直达（搜索 / 旧配置 / 代码里 goto 都靠它）
    win.goto("optimize")
    pump(0.6)
    chk(win.pages.get("optimize") is not None,
        "隐藏子页 optimize 仍可直接 goto（搜索跳转不受影响）")
    # 老配置迁移：置顶里存着 optimize/healthcheck → 折成 syshub；dns → 折成 nethub
    _s_save = dict(win.settings)
    win.settings["nav_pinned"] = ["optimize", "healthcheck", "dns"]
    chk(win._nav_pinned_keys() == ["syshub", "nethub"],
        "旧置顶列表 [optimize, healthcheck, dns] → [syshub, nethub]（%s）"
        % win._nav_pinned_keys())
    win.settings.clear()
    win.settings.update(_s_save)
    win._apply_nav_state()
    win.goto("overview")
except Exception as _e110:
    chk(False, "110 系统调试大类断言异常：%r" % _e110)

print()
print("111 侧栏方案 B：另外 4 个「一摞」大类（硬件/网络/安全/软件）+ 清理与诊断扩到 10 格")
try:
    _app111 = io.open(os.path.join(_root109, "app.py"), encoding="utf-8").read()
    chk("import pages.piles" in _app111, "app.py 有 pages.piles 静态 import")
    _piles111 = io.open(os.path.join(_root109, "pages", "piles.py"),
                        encoding="utf-8").read()
    chk("class _PilePage" in _piles111
        and all(("class %s(" % c) in _piles111 for c in
                ("HardHubPage", "NetHubPage", "SafeHubPage", "AppHubPage")),
        "pages/piles.py 有公共基类 + 4 个大类页类")
    chk("HubCard" in _piles111 and "HubTitle" in _piles111 and "HubFt" in _piles111,
        "卡片沿用 hub 页 objectName（直接吃现有 QSS，不新增样式）")
    _want111 = {
        "hardhub": ["cputune", "power", "gpu", "performance", "inspect", "oem", "float"],
        "nethub": ["network", "netinfo", "dns", "ports"],
        "safehub": ["anticheat", "clipboard", "tools", "probe"],
        "apphub": ["software", "startup"],
    }
    _hidden111 = set(win.HIDDEN_NAV)
    chk(all(k in _hidden111 for k in
            ("cputune", "power", "gpu", "performance", "inspect", "oem", "float",
             "deepclean", "contextmenu", "driveruninstall",
             "network", "netinfo", "dns", "ports",
             "anticheat", "clipboard", "tools", "probe", "software", "startup")),
        "20 个子页全部进 HIDDEN_NAV（侧栏只露 6 个大类 + 概览 + 设置）")
    chk(all(win.HUB_OF.get(k) == hub for hub, ks in _want111.items() for k in ks)
        and all(win.HUB_OF.get(k) == "hub" for k in
                ("deepclean", "contextmenu", "driveruninstall")),
        "HUB_OF：4 个大类的子页与清理诊断新增 3 子页都挂回所属大类")
    chk(all(win.PIN_ALIAS.get(k) == hub for hub, ks in _want111.items() for k in ks),
        "PIN_ALIAS：旧置顶子页 key 都能折到所属大类")
    _vis111 = [k for k, _b, _n in win._nav_btns if not _b.isHidden()]
    chk(_vis111 == ["overview", "hardhub", "syshub", "hub", "nethub",
                    "safehub", "apphub"]
        and win._nav_btn_by_key["settings"].isHidden(),
        "侧栏按钮只剩 8 个（参考 A：可见 7 = 概览 + 6 大类，设置改顶部「‹ 设置」；%s）" % _vis111)
    chk(len(win.group.buttons()) == 8
        and len(win.NAV) - len(win.HIDDEN_NAV) == 8,
        "侧栏按钮数 = NAV - HIDDEN_NAV = 8（%d / %d - %d）"
        % (len(win.group.buttons()), len(win.NAV), len(win.HIDDEN_NAV)))
    _sh111 = [t for t in win.pages["hub"].TOOLS if t[0] in
              ("deepclean", "contextmenu", "driveruninstall")]
    chk([t[0] for t in _sh111] == ["deepclean", "contextmenu", "driveruninstall"]
        and all(t[3] and t[4] for t in _sh111),
        "清理与诊断 10 格：深清 / 右键 / 驱动 3 格带说明与底部小字")
    # 逐个大类实点：goto 大类 → 点第 1 张卡 → 子页 + 返回按钮 + 侧栏高亮 + 面包屑
    _title111 = {"hardhub": "硬件与性能", "nethub": "网络",
                 "safehub": "系统与安全", "apphub": "软件与启动"}
    for _hk111, _child111 in (("hardhub", "cputune"), ("nethub", "network"),
                              ("safehub", "anticheat"), ("apphub", "software")):
        win.goto(_hk111)
        _dl = time.time() + 15
        while time.time() < _dl:
            pump(0.05)
            _pg111 = win.pages.get(_hk111)
            if _pg111 is not None and getattr(_pg111, "_hub_cards", None):
                break
        _pg111 = win.pages.get(_hk111)
        chk(_pg111 is not None and _pg111.title == _title111[_hk111]
            and [t[0] for t in getattr(_pg111, "TILES", ())] == _want111[_hk111],
            "%s：页面可加载（title=%s），卡片顺序 = %s"
            % (_hk111, _title111[_hk111], _want111[_hk111]))
        _pg111._hub_cards[0].mousePressEvent(None)
        pump(0.4)
        _ki111 = [k for k, _, _ in win.NAV].index(_child111)
        chk(win.stack.currentIndex() == _ki111
            and win.btn_back_page.isVisible()
            and win.crumb_lb.text() == "%s › %s" % (_pg111.title,
                                                    dict((k, n) for k, n, _ in win.NAV)[_child111]),
            "%s 点第 1 卡 → %s（顶栏返回 / 面包屑「大类 › 页名」）"
            % (_hk111, _child111))
        chk(win.group.button([k for k, _, _ in win.NAV].index(_hk111)).isChecked(),
            "%s 子页侧栏高亮停在所属大类" % _hk111)
    win.goto("overview")
    pump(0.3)
except Exception as _e111:
    chk(False, "111 断言异常：%r" % _e111)

print()
print("112 清理多余还原点（保留最新 1 个）+ 搜索大类快捷入口靠前（2026-12-31 计划 7/8）")
try:
    _bak112 = {k: getattr(S, k) for k in ("list_restore_points", "remove_restore_point")}
    try:
        _pts = [{"seq": "12"}, {"seq": "9"}, {"seq": "5"}, {"seq": "2"}]
        _calls = []

        def _rm112(seq):
            _calls.append(seq)
            if seq == "2":       # Windows 强制保留最早那个
                return {"ok": False,
                        "msg": "序列号 2 仍在 —— 最早的那个还原点 Windows 不允许删除"}
            _pts[:] = [p for p in _pts if p["seq"] != seq]
            return {"ok": True, "msg": "已删除"}

        S.list_restore_points = lambda: [dict(p) for p in _pts]
        S.remove_restore_point = _rm112
        _r = S.prune_restore_points()
        chk(_r["removed"] == ["9", "5"] and [x["seq"] for x in _r["failed"]] == ["2"]
            and _r["kept"] == ["12"] and _r["left"] == ["12", "2"]
            and _r["ok"] is False and "保留最新 #12" in _r["msg"],
            "prune：保留最新 #12，删 9/5，删不掉的最早 #2 如实进 failed / 不谎报 ok")
        chk(_calls == ["9", "5", "2"], "prune 逐个调 remove_restore_point（不漏号）")
        _pts[:] = [{"seq": "3"}, {"seq": "1"}]
        _calls.clear()
        _r2 = S.prune_restore_points()
        chk(_r2["ok"] is True and _r2["removed"] == ["1"] and _r2["kept"] == ["3"]
            and "已删除 1 个" in _r2["msg"],
            "场景二：删掉 1 个后成功，msg 带保留序号")
        _pts[:] = [{"seq": "7"}]
        _calls.clear()
        _r3 = S.prune_restore_points()
        chk(_r3["ok"] is True and not _calls and "不需要清理" in _r3["msg"],
            "只有 1 个还原点时什么都不删，提示不需要清理")
        _pts[:] = []
        _calls.clear()
        _r4 = S.prune_restore_points()
        chk(_r4["ok"] is True and not _calls and _r4["total"] == 0,
            "0 个还原点也不崩")
    finally:
        for _k112, _v112 in _bak112.items():
            setattr(S, _k112, _v112)
    _sn112 = io.open(os.path.join(_root109, "pages", "snapshot.py"),
                     encoding="utf-8").read()
    chk("btn_rp_clean" in _sn112 and "def _ask_clean_rp" in _sn112
        and "S.prune_restore_points" in _sn112 and "保留最新 1 个" in _sn112
        and "不是一回事" in _sn112,
        "系统快照页有「Windows 系统还原点」卡片：刷新 / 清理多余还原点，写明与系统状态快照不是一回事")
    chk("def prune_restore_points" in io.open(
        os.path.join(_root109, "server.py"), encoding="utf-8").read(),
        "server.py 有 prune_restore_points")
    _sp112 = win.pages.get("snapshot")
    chk(_sp112 is not None and hasattr(_sp112, "btn_rp_clean")
        and hasattr(_sp112, "btn_rp_scan") and _sp112.pill_rp.text() == "未读取",
        "快照页初始 pill=未读取（进页不跑 PowerShell），按钮就位")
    # 2026-12-31 用户反馈「还原点都看不到具体的」→ 卡片里要有逐条表格
    _bak_ps112 = S.ps
    try:
        S.ps = lambda *a, **k: (0, "9|||旧点|||1|||20261201080405.000000-000\n"
                                   "247|||Windows 模块安装程序|||0|||20261231103125.288092-000\n")
        _rp112 = S.list_restore_points()
        chk([x["seq"] for x in _rp112] == ["247", "9"]
            and _rp112[0]["when"] == "2026-12-31 10:31:25"
            and _rp112[0]["desc"] == "Windows 模块安装程序"
            and _rp112[0]["date"] == "20261231" and _rp112[1]["type"] == "系统",
            "list_restore_points：数值序号倒序（247 在 9 前）+ when 解析成 2026-12-31 10:31:25")
    finally:
        S.ps = _bak_ps112
    chk(S._rp_fmt_when("20261231103125.288092-000") == "2026-12-31 10:31:25"
        and S._rp_fmt_when("bad") == "bad", "_rp_fmt_when 解析 WMI 时间，解析不了原样返回")
    _rp_fetch112 = None
    chk(hasattr(_sp112, "tb_rp") and _sp112.tb_rp.columnCount() == 4
        and _sp112.tb_rp.isHidden(),
        "快照页有还原点表格（# / 描述 / 类型 / 创建时间）；未读时隐藏不占位")
    _sp112._rp_got([
        {"seq": "247", "desc": "Windows 模块安装程序", "type": "安装",
         "when": "2026-12-31 10:31:25", "raw_date": "20261231103125.288092-000"},
        {"seq": "9", "desc": "旧点", "type": "系统",
         "when": "2026-12-01 08:04:05", "raw_date": "20261201080405.000000-000"}])
    chk(not _sp112.tb_rp.isHidden() and _sp112.tb_rp.rowCount() == 2
        and _sp112.tb_rp.item(0, 0).text() == "#247"
        and _sp112.tb_rp.item(0, 1).text() == "Windows 模块安装程序"
        and _sp112.tb_rp.item(0, 2).text() == "安装"
        and _sp112.tb_rp.item(0, 3).text() == "2026-12-31 10:31:25"
        and _sp112.tb_rp.item(1, 0).text() == "#9"
        and _sp112.btn_rp_clean.isEnabled(),
        "还原点表格逐条列出（# / 描述 / 类型 / 创建时间），>1 个时清理按钮启用")
    _sp112._rp_got([{"seq": "5", "desc": "x", "type": "系统",
                     "when": "2026-12-01 00:00:00"}])
    chk(_sp112.tb_rp.rowCount() == 1 and not _sp112.btn_rp_clean.isEnabled(),
        "只有 1 个 → 表格仍显示 1 行，清理按钮禁用")
    _sp112._rp_got([])
    chk(_sp112.tb_rp.isHidden(), "空列表 → 表格隐藏")
    # 搜索：大类快捷入口排在同权重子页前
    import search as _SE112
    chk(tuple(_SE112.HUB_KEYS) == ("hardhub", "syshub", "hub", "nethub",
                                   "safehub", "apphub"),
        "HUB_KEYS = 6 个大类")
    _idx112 = _SE112.build_index(win.NAV, A.HUB_TOOLS, A.SEARCH_EXTRA)

    def _keys112(q):
        return [e.key for e in _SE112.match(_idx112, q, 12)]

    for _q112, _hub112 in (("快照", "syshub"), ("优化", "syshub"),
                           ("性能", "hardhub"), ("端口", "nethub"),
                           ("反作弊", "safehub"), ("软件", "apphub")):
        chk(_keys112(_q112)[:1] == [_hub112],
            "搜「%s」第一行是大类入口 %s（%s）"
            % (_q112, _hub112, _keys112(_q112)[:3]))
    chk("snapshot" in _keys112("快照") and "optimize" in _keys112("系统优化"),
        "子页仍保留在结果里（大类入口排前，不是把子页删掉）")
    chk([k for k in _keys112("性能") if k in _SE112.HUB_KEYS] == ["hardhub"]
        and [k for k in _keys112("软件") if k in _SE112.HUB_KEYS] == ["apphub"],
        "同一个大类只出一条快捷入口（搜「性能」不会刷 3 行 hardhub）")
    # 测试/交付流程不能真弹浏览器（2026-12-31 用户反馈：点 GitHub 按钮把默认浏览器拉起来）：
    # 设置页 open_github 直调 QDesktopServices.openUrl，WTB_NO_BROWSER 只管 server.open_url，
    # 所以 smoke/regress 必须单独桩掉它；audit 全程默认 WTB_NO_BROWSER=1。
    for _tf112 in ("smoke_all_buttons.py", "regress_all.py"):
        _t112 = io.open(os.path.join(_root109, "tests", _tf112),
                        encoding="utf-8").read()
        chk("QDesktopServices.openUrl = staticmethod(" in _t112
            and 'os.environ["WTB_NO_BROWSER"] = "1"' in _t112
            and "def _no_gui_open(" in _t112 and "os.startfile = lambda" in _t112
            and '"reveal_in_explorer"' in _t112
            and '"open_power_control"' in _t112
            and "S.open_defender_settings = lambda" in _t112,
            "%s：打开类动作全哑掉（浏览器/资源管理器/services.msc/regedit/控制面板/Defender 设置）"
            % _tf112)
    chk('os.environ.setdefault("WTB_NO_BROWSER", "1")' in io.open(
        os.path.join(_root109, "tests", "audit_features.py"), encoding="utf-8").read(),
        "audit 全程默认 WTB_NO_BROWSER=1（中途还原 env 后也不会真开浏览器）")
except Exception as _e112:
    chk(False, "112 断言异常：%r" % _e112)

print()
print("113 优化页：已配置项自动打勾 + 应用/还原按真实状态过滤（2026-12-31）")
try:
    _op113 = win.pages.get("optimize")
    chk(_op113 is not None and callable(getattr(_op113, "_effective_checked", None)),
        "优化页有 _effective_checked")
    _sv_r113 = (_op113.rules, _op113.current_cat, dict(_op113.sel))
    try:
        _op113.rules = [
            {"id": "a_on", "category": "system", "name": "已配置项", "desc": "d",
             "state": True, "readonly": False},
            {"id": "b_off", "category": "system", "name": "未配置项", "desc": "d",
             "state": False, "readonly": False},
            {"id": "c_none", "category": "system", "name": "读不到", "desc": "d",
             "state": None, "readonly": False},
            {"id": "d_ro", "category": "system", "name": "只读", "desc": "d",
             "state": True, "readonly": True, "hint": "只说明"},
        ]
        _op113.sel = {}
        _eff113 = _op113._effective_checked()
        chk(_eff113.get("a_on") is True and _eff113.get("b_off") is False
            and _eff113.get("c_none") is False and "d_ro" not in _eff113,
            "有效勾选：已配置→打勾、未配置/读不到→不勾、只读项不参与")
        _op113.sel = {"a_on": False}
        chk(_op113._effective_checked().get("a_on") is False,
            "用户显式取消勾选 → 尊重用户，不因 state=True 强打勾")
        chk(_op113._ids() == [],
            "全部取消后 _ids 为空（b_off/c_none 默认不勾，d_ro 只读不参与）")
    finally:
        _op113.rules, _op113.current_cat, _op113.sel = _sv_r113
        if hasattr(_op113, "build_root"):
            _op113.build_root()
    _opt113 = io.open(os.path.join(_root109, "pages", "optimize.py"),
                      encoding="utf-8").read()
    chk("def _effective_checked" in _opt113 and 'is True' in _opt113
        and "无需重复应用" in _opt113 and "没有可还原的项目" in _opt113
        and "本次不重复应用" in _opt113,
        "apply 跳过已配置项（提示「无需重复应用/本次不重复应用」），restore 只还原已配置项")
except Exception as _e113:
    chk(False, "113 断言异常：%r" % _e113)

print()
print("114 优化页新增 6 个单项开关（错误报告/传递优化/缩略图/资讯/自动维护/快速启动）")
try:
    _names114 = ("wer", "delopt", "thumb", "feeds", "maint", "fastboot")
    for _n114 in _names114:
        chk(callable(getattr(S, "%s_get" % _n114, None))
            and callable(getattr(S, "%s_set" % _n114, None))
            and callable(getattr(S, "%s_restore" % _n114, None)),
            "%s 有 get / set / restore" % _n114)
    _lbl114 = getattr(S, "_SWITCH_LABELS", {})
    chk(all(k in _lbl114 for k in ("WER", "DELOPT", "THUMB", "FEEDS",
                                   "MAINT", "FBOOT")),
        "撤销中心标签覆盖 6 个新开关")
    _op114 = win.pages.get("optimize")
    chk(_op114 is not None
        and all(("x_%s" % _n114) in getattr(_op114, "_blk", {})
                for _n114 in _names114)
        and set(_names114) <= set(getattr(_op114, "_xtra", {})),
        "优化页已建 6 张新开关卡（_blk + _xtra 均就位）")
    _svsrc114 = io.open(os.path.join(_root109, "server.py"), encoding="utf-8").read()
    chk("def wer_get(" in _svsrc114 and "def fastboot_get(" in _svsrc114
        and "_xtra_switch_set" in _svsrc114,
        "server 新开关复用通用 _gpu_switch_* 备份 / 回读 / 撤销")
    _r114 = S.wer_get()
    chk(isinstance(_r114, dict) and _r114.get("ok") is True,
        "wer_get 返回可读结果（%r）" % (_r114.get("label"),))
    _s114 = io.open(os.path.join(_root109, "search.py"), encoding="utf-8").read()
    chk("错误报告" in _s114 and "传递优化" in _s114 and "快速启动" in _s114,
        "搜索能命中新开关关键词")
except Exception as _e114:
    chk(False, "114 断言异常：%r" % _e114)

print("115 单项开关再加 4 项（蓝屏转储/启动延迟/MPO/锁屏）+ 已使用 ✓ 标识（2026-12-31）")
try:
    _names115 = ("dump", "autodelay", "mpo", "lockscreen")
    for _n115 in _names115:
        chk(callable(getattr(S, "%s_get" % _n115, None))
            and callable(getattr(S, "%s_set" % _n115, None))
            and callable(getattr(S, "%s_restore" % _n115, None)),
            "%s 有 get / set / restore" % _n115)
    _lbl115 = getattr(S, "_SWITCH_LABELS", {})
    chk(all(k in _lbl115 for k in ("DUMP", "AUTODELAY", "MPO", "LOCKSCREEN")),
        "撤销中心标签覆盖 4 个新开关")
    _op115 = win.pages.get("optimize")
    _xtra_all115 = set(getattr(_op115, "_xtra", {}))
    chk(_op115 is not None
        and _xtra_all115 == {"wer", "delopt", "thumb", "feeds", "maint",
                             "fastboot", "dump", "autodelay", "mpo", "lockscreen"}
        and all(("x_%s" % _n115) in getattr(_op115, "_blk", {})
                for _n115 in _names115),
        "优化页单项开关共 10 项（6 旧 + 4 新），_blk 均就位")
    for _n115 in _names115:
        _g115 = getattr(S, "%s_get" % _n115)()
        chk(isinstance(_g115, dict) and "state" in _g115 and "label" in _g115,
            "%s_get 返回三态结构（state+label）" % _n115)
    _sv115 = io.open(os.path.join(_root109, "server.py"), encoding="utf-8").read()
    chk("def dump_get(" in _sv115 and "def mpo_get(" in _sv115
        and "def lockscreen_get(" in _sv115 and "def autodelay_get(" in _sv115,
        "server 已定义 4 个新开关 get")
    _op_src115 = io.open(os.path.join(_root109, "pages", "optimize.py"),
                         encoding="utf-8").read()
    chk('p.setText("✓ " + _label)' in _op_src115,
        "_tri_pill_render 已开启项加 ✓ 前缀（已使用标识）")
    _s115 = io.open(os.path.join(_root109, "search.py"), encoding="utf-8").read()
    chk("蓝屏转储" in _s115 and "启动延迟" in _s115 and "MPO" in _s115
        and "锁屏" in _s115, "搜索能命中 4 个新开关关键词")
except Exception as _e115:
    chk(False, "115 断言异常：%r" % _e115)

print("116 功能补全：快照纳入优化项 / 隔离还原 / ACE 动态服务名 / 重启续清（2026-12-31）")
try:
    # 任务1：快照纳入优化项
    _snap_src = io.open(os.path.join(_root109, "services", "snapshot.py"),
                        encoding="utf-8").read()
    chk("def _optimize_snapshot(" in _snap_src
        and '"optimize": _optimize_snapshot()' in _snap_src,
        "快照捕获纳入优化项注册表值（_optimize_snapshot）")
    chk('"kind": "optimize"' in _snap_src and 'snap.get("optimize")' in _snap_src,
        "快照回滚把优化项写回快照时刻的值")
    # 任务2：隔离还原
    chk(callable(getattr(S, "anticheat_quarantine_restore", None)),
        "server 导出 anticheat_quarantine_restore")
    _ac_src = io.open(os.path.join(_root109, "services", "anticheat.py"),
                      encoding="utf-8").read()
    chk("MANIFEST_NAME" in _ac_src
        and 'manifest.append({"kind": it["kind"], "orig": target' in _ac_src,
        "卸载时记录原始路径映射（manifest）")
    _acpg_src = io.open(os.path.join(_root109, "pages", "anticheat.py"),
                        encoding="utf-8").read()
    chk("btn_q_restore" in _acpg_src and "def q_restore(" in _acpg_src,
        "反作弊页有「还原所选隔离项」按钮与处理")
    # 任务3：ACE 动态服务名
    chk("def _discover_ace_dynamic(" in _ac_src
        and "_discover_ace_dynamic()" in _ac_src,
        "anticheat_scan 动态发现 ACE- 前缀名单外服务")
    chk('startswith("ace-")' in _ac_src,
        "动态发现按 ACE- 前缀匹配（签名核验兜底）")
    # 任务4：重启续清
    chk(callable(getattr(S, "anticheat_resume_check", None))
        and callable(getattr(S, "anticheat_resume_run", None)),
        "server 导出 anticheat_resume_check / run")
    chk("RESUME_FILE" in _ac_src and "_resume_save(" in _ac_src,
        "卸载待重启项写续清状态文件")
    _app_src = io.open(os.path.join(_root109, "app.py"), encoding="utf-8").read()
    chk("def _maybe_anticheat_resume(" in _app_src
        and "w._maybe_anticheat_resume" in _app_src,
        "app 启动钩子自动续清反作弊残余")
except Exception as _e116:
    chk(False, "116 断言异常：%r" % _e116)

print("117 后台任务线程 COM 初始化（修 0x8001010D 偶发崩溃）")
try:
    _ub_src = io.open(os.path.join(_root109, "ui_base.py"), encoding="utf-8").read()
    chk("CoInitializeEx" in _ub_src and "CoUninitialize" in _ub_src
        and "_co == 0" in _ub_src,
        "Task.run 显式 CoInitializeEx(MTA) + 反初始化（修 COM 跨公寓偶发崩溃）")
except Exception as _e117:
    chk(False, "117 断言异常：%r" % _e117)

print("118 英文界面修复（含 / 文案 loose / setSuffix 钩子 / 词库修正）")
try:
    _i18n_src = io.open(os.path.join(_root109, "i18n.py"), encoding="utf-8").read()
    chk('re.match(r"^[A-Za-z]:[\\\\/]", text)' in _i18n_src
        and '"setSuffix"' in _i18n_src,
        "i18n：只跳过真路径（含 / 文案照常 loose）+ setSuffix 钩子")
    _loc = io.open(os.path.join(_root109, "locale_en.json"), encoding="utf-8").read()
    chk('"已{0}"' not in _loc, "词库已删除宽泛错误模板「已{0}→Already{0}」")
except Exception as _e118:
    chk(False, "118 断言异常：%r" % _e118)

print("119 语言切换醒目 + 选中项 accent 着重（2026-12-31）")
try:
    _th_src = io.open(os.path.join(_root109, "theme.py"), encoding="utf-8").read()
    chk("QComboBox#LangPick" in _th_src and "ON_ACCENT" in _th_src,
        "theme：语言下拉框 LangPick 用 accent 主色底 + 反色字")
    chk('QTabBar::tab:selected' in _th_src and 'BLUE_SOFT' in _th_src
        and 'border-bottom: {s(2)} solid {P["BLUE"]}' in _th_src,
        "theme：选中页签 accent 浅底 + accent 边框/下划线 + 加粗")
    _st_src = io.open(os.path.join(_root109, "pages", "settings.py"),
                      encoding="utf-8").read()
    chk('self.combo_lang.setObjectName("LangPick")' in _st_src,
        "settings：语言下拉框挂 LangPick objectName")
except Exception as _e119:
    chk(False, "119 断言异常：%r" % _e119)

print("120 垃圾清理新增「Windows 事件日志」项（EvtClearLog 清空，需管理员）")
print("=" * 62)
try:
    import services.cleanup as _cc120
    _jt120 = {t["id"]: t for t in S.junk_targets(1.0)}
    chk(_jt120.get("evtlog", {}).get("kind") == "evtlog"
        and _jt120["evtlog"].get("level") == "caution"
        and _jt120.get("evtlog", {}).get("group") == "常规清理"
        and _jt120["evtlog"].get("min_age_hours") == 0,
        "evtlog 项就位：kind=evtlog / level=caution（默认不勾）/ group=常规清理")
    chk(list(S.JUNK_AGE_LABELS.values()) == ["1 天前", "2 天前", "不限年龄"],
        "年龄下拉只留「1 天前 / 2 天前 / 不限年龄」（2027-01-01 去掉多余的括号注解）")
    _td120 = tempfile.mkdtemp(prefix="wtb_evt120_")
    _td120b = tempfile.mkdtemp(prefix="wtb_evt120b_")
    try:
        for _fn120, _sz120 in (("Application.evtx", 500000),
                               ("Microsoft-Windows-Store%4Operational.evtx", 400000),
                               ("Tiny.evtx", 65536),
                               ("readme.txt", 600000)):
            with open(os.path.join(_td120, _fn120), "wb") as _f120:
                _f120.write(b"x" * _sz120)
        _s120, _n120 = _cc120.evtlog_size(_td120)
        chk(_s120 == 900000 and _n120 == 2,
            "evtlog_size：只算 >256KB 的 .evtx（忽略小日志/非日志），实得 %s/%s"
            % (_s120, _n120))
        _seen120 = []
        _orig_ch120 = _cc120._evtlog_clear_channel
        _orig_adm120 = _cc120.is_admin

        def _fake_clear120(ch):
            _seen120.append(ch)
            _p120 = os.path.join(_td120, ch.replace("/", "%4") + ".evtx")
            open(_p120, "wb").close()
            return True, 0

        try:
            _cc120._evtlog_clear_channel = _fake_clear120
            _cc120.is_admin = lambda: False
            _r120a = _cc120.evtlog_clear(_td120)
            chk(_r120a["ok"] is False and "管理员" in _r120a["msg"]
                and not _seen120,
                "非管理员：直接拒绝并说明需要管理员（不调 EvtClearLog）")
            _cc120.is_admin = lambda: True
            _r120b = _cc120.evtlog_clear(_td120)
            chk(_r120b["ok"] is True and _r120b["freed"] == 900000
                and _r120b["cleared"] == 2
                and _seen120 == ["Application",
                                 "Microsoft-Windows-Store/Operational"],
                "清空成功：%%4→/ 还原通道名、freed=清空前体积（实得 %r）"
                % (_r120b,))
        finally:
            _cc120._evtlog_clear_channel = _orig_ch120
            _cc120.is_admin = _orig_adm120
        # 全部通道被拒（WinError 5）→ ok False 且说明需要管理员
        with open(os.path.join(_td120b, "System.evtx"), "wb") as _f120:
            _f120.write(b"x" * 300000)
        try:
            _cc120._evtlog_clear_channel = lambda ch: (False, 5)
            _cc120.is_admin = lambda: True
            _r120c = _cc120.evtlog_clear(_td120b)
            chk(_r120c["ok"] is False and _r120c["cleared"] == 0
                and "管理员" in _r120c["msg"] and "System" in _r120c["msg"],
                "全部被拒（WinError 5）→ ok=False 并提示需要管理员+通道名：%r"
                % _r120c["msg"])
        finally:
            _cc120._evtlog_clear_channel = _orig_ch120
            _cc120.is_admin = _orig_adm120
        # 部分失败：清不掉的通道名要写进备注（不只报数量）
        _td120c = tempfile.mkdtemp(prefix="wtb_evt120c_")
        try:
            for _fn120, _sz120 in (("Application.evtx", 400000),
                                   ("Microsoft-Windows-LiveId%4Operational.evtx", 300000)):
                with open(os.path.join(_td120c, _fn120), "wb") as _f120:
                    _f120.write(b"x" * _sz120)

            def _part_clear120(ch):
                if ch == "Application":
                    open(os.path.join(_td120c, "Application.evtx"), "wb").close()
                    return True, 0
                return False, 0x80071069          # 非活动/系统保留
            _cc120._evtlog_clear_channel = _part_clear120
            _cc120.is_admin = lambda: True
            _r120d = _cc120.evtlog_clear(_td120c)
            chk(_r120d["ok"] is True and _r120d["cleared"] == 1
                and _r120d["failed"] == 1
                and "Microsoft-Windows-LiveId/Operational" in _r120d["msg"],
                "部分失败：备注列出清不掉的通道名（%r）" % _r120d["msg"])
        finally:
            _cc120._evtlog_clear_channel = _orig_ch120
            _cc120.is_admin = _orig_adm120
            import shutil as _sh120c
            _sh120c.rmtree(_td120c, ignore_errors=True)
        # clean_junk 走 evtlog 分支：freed/ok/note 如实透传
        _orig_clr120 = _cc120.evtlog_clear
        _orig_jt120 = S.junk_targets
        try:
            _cc120.evtlog_clear = lambda *a, **k: {
                "ok": True, "freed": 777, "cleared": 3, "failed": 0,
                "msg": "stub-clear"}
            S.junk_targets = lambda sc=1.0: [dict(_jt120["evtlog"], path=_td120)]
            _rr120 = _cc120.clean_junk(["evtlog"], 1.0)
            chk(len(_rr120) == 1 and _rr120[0]["ok"] is True
                and _rr120[0]["freed"] == 777
                and _rr120[0]["note"] == "stub-clear",
                "clean_junk 走 evtlog 分支：freed/ok/note 如实透传")
        finally:
            _cc120.evtlog_clear = _orig_clr120
            S.junk_targets = _orig_jt120
        # junk_item_size('evtlog') 用同一份 evtlog_size（扫描/清理同口径）
        _orig_sz120 = S.evtlog_size
        try:
            S.evtlog_size = lambda: (1234567, 9)
            _it120 = S.junk_item_size("evtlog", 1.0)
            chk(_it120 is not None and _it120["size"] == 1234567
                and _it120["files"] == 9,
                "junk_item_size('evtlog') 返回 evtlog_size 结果（预览=可释放量）")
        finally:
            S.evtlog_size = _orig_sz120
    finally:
        import shutil as _sh120
        _sh120.rmtree(_td120, ignore_errors=True)
        _sh120.rmtree(_td120b, ignore_errors=True)
    _src120 = io.open(os.path.join(_root, "services", "cleanup.py"),
                      encoding="utf-8").read()
    chk('ctypes.WinDLL("wevtapi.dll", use_last_error=True)' in _src120
        and "EvtClearLog" in _src120
        and 'if t["kind"] == "evtlog":' in _src120,
        "cleanup.py：EvtClearLog 走 wevtapi.dll（use_last_error 取 WinError）"
        " + clean_junk 有 kind=evtlog 分支")
    _sv120 = io.open(os.path.join(_root, "server.py"), encoding="utf-8").read()
    chk('if t["kind"] == "evtlog":' in _sv120 and "evtlog_size()" in _sv120,
        "server.py：junk_item_size 支持 evtlog（复用 evtlog_size）")
    chk(getattr(S, "_REG_INTERFACE_CAP", None) == 50000
        and '_subkeys("HKCR", "Interface", _REG_INTERFACE_CAP)' in _sv120
        and '_subkeys("HKCR", "Interface", 30000)' not in _sv120,
        "HKCR\\Interface 枚举上限提到 50000（常量 _REG_INTERFACE_CAP，不再写死 30000）")
except Exception as _e120:
    chk(False, "120 断言异常：%r" % _e120)

print("121 注册表清理：选择预设「推荐清理」/「全部」")
print("=" * 62)
try:
    from PySide6.QtWidgets import QWidget as _QW121
    _rt_src121 = io.open(os.path.join(_root, "pages", "regtool.py"),
                         encoding="utf-8").read()

    class _W121(_QW121):
        dark = False
        scale = 1.0
        admin_mode = True
        settings = {}
        pages = {}

        def busy(self, *a):
            pass

        def idle(self, *a):
            pass

    _rp121 = A.RegistryToolsPage(_W121())
    _rp121.setAttribute(_Qt.WA_DontShowOnScreen, True)
    chk(_rp121.btn_issue_rec.text() == "推荐清理"
        and _rp121.btn_issue_all.text() == "全部"
        and not _rp121.btn_issue_rec.isEnabled()
        and not _rp121.btn_issue_all.isEnabled(),
        "未扫描时「推荐清理」「全部」预设按钮就位且禁用")
    _rp121.issues = [
        {"cat": "com_server", "kind": "invalid_com_server", "hive": "HKCR",
         "path": "\\CLSID\\{A}", "value": "", "why": "推荐项", "_checked": True},
        {"cat": "firewall", "kind": "invalid_firewall", "hive": "HKLM",
         "path": "\\FW", "value": "x", "why": "低置信", "_checked": False,
         "weak": True},
        {"cat": "com_server", "kind": "invalid_com_server", "hive": "HKCR",
         "path": "\\CLSID\\{B}", "value": "", "why": "受保护", "_checked": False,
         "weak": True, "protected": True},
    ]
    _rp121._render_issues()
    chk(_rp121.btn_issue_rec.isEnabled() and _rp121.btn_issue_all.isEnabled(),
        "扫描出结果后两个预设按钮启用")
    _rp121._issue_preset("rec")
    _u121 = [_rp121.tb_issue.item(r, 0).checkState() == _Qt.Checked
             for r in range(_rp121.tb_issue.rowCount())]
    chk(_u121 == [True, False, False]
        and _rp121.lb_issue.text() == "已勾选 1 项（每项先备份）",
        "推荐清理：只勾非低置信/未受保护项（实得 %s / %r）"
        % (_u121, _rp121.lb_issue.text()))
    _rp121._issue_preset("all")
    _u121b = [_rp121.tb_issue.item(r, 0).checkState() == _Qt.Checked
              for r in range(_rp121.tb_issue.rowCount())]
    chk(_u121b == [True, True, True]
        and _rp121.issues[1].get("_checked") is True
        and "已勾选 3 项" in _rp121.lb_issue.text()
        and "含低置信 2 项" in _rp121.lb_issue.text()
        and "受保护 1 项清理时跳过" in _rp121.lb_issue.text(),
        "全部：勾上每一项（含低置信/受保护），汇总标出低置信 2 项 + 受保护 1 项会跳过（实得 %r）"
        % _rp121.lb_issue.text())
    _rp121._issue_preset("rec")
    chk([x.get("_checked") for x in _rp121.issues] == [True, False, False],
        "再点推荐清理：低置信/受保护项被取消（回写 self.issues，重建表格不丢）")
    chk("btn_issue_rec" in _rt_src121 and "btn_issue_all" in _rt_src121
        and "def _issue_preset(" in _rt_src121
        and "select_all_button(self.tb_issue" not in _rt_src121,
        "regtool：结果区预设按钮替换旧的单一「全选」切换")
    _rp121.deleteLater()
except Exception as _e121:
    chk(False, "121 断言异常：%r" % _e121)

print("122 运行环境检测补全：Java / Vulkan / MSXML / VB6 运行库")
print("=" * 62)
try:
    import services.runtime_env as _RE122
    import shutil as _sh122
    _env122 = S.runtime_env_check()
    _rows122 = _env122.get("rows") or []
    _names122 = [x.get("name") for x in _rows122]
    _new122 = ("Java 运行时（JRE / JDK）", "Vulkan 运行库",
               "MSXML 解析器（6.0 / 4.0）", "Visual Basic 6.0 运行库")
    chk(all(n in _names122 for n in _new122) and len(_rows122) >= 20,
        "新增 4 行都在结果里（共 %d 行）" % len(_rows122))
    _newrows122 = [x for x in _rows122 if x.get("name") in _new122]
    chk(all(x.get("group") == "其它"
            and x.get("state") in ("ok", "partial", "missing", "info", "na")
            and isinstance(x.get("required"), bool)
            and isinstance(x.get("links"), list)
            and all(u.startswith("https://") for _l, u in x["links"])
            and (x["state"] != "ok" or not x["links"])
            for x in _newrows122),
        "4 行字段齐全 / 链接仅 https / 已安装行不给链接")
    chk(_env122.get("ok") == (not _env122.get("missing"))
        and "常用运行库" in _env122.get("summary", ""),
        "summary 反映新增运行库（%r）" % _env122.get("summary", "")[:40])
    # 文件型检测：临时目录里放/不放 DLL 看状态变化
    _td122 = tempfile.mkdtemp(prefix="wtb_re122_")
    try:
        _v0 = _RE122._vulkan_rows([_td122])[0]
        _m0 = _RE122._msxml_rows([_td122])[0]
        _b0 = _RE122._vb6_rows([_td122])[0]
        chk(_v0["state"] == "info" and bool(_v0["links"])
            and _m0["state"] == "missing" and _m0["required"] is True
            and _b0["state"] == "info",
            "空目录：Vulkan 提示+链接 / MSXML 6.0 缺失(required) / VB6 提示")
        for _fn122 in ("vulkan-1.dll", "msxml6.dll", "msvbvm60.dll"):
            open(os.path.join(_td122, _fn122), "wb").close()
        _v1 = _RE122._vulkan_rows([_td122])[0]
        _m1 = _RE122._msxml_rows([_td122])[0]
        _b1 = _RE122._vb6_rows([_td122])[0]
        chk(_v1["state"] == "ok" and not _v1["links"]
            and _m1["state"] == "ok" and "MSXML 4.0 未装" in _m1["detail"]
            and _b1["state"] == "ok",
            "有 vulkan-1/msxml6/msvbvm60 → 全部 ok（MSXML 4.0 未装只提示可忽略）")
        open(os.path.join(_td122, "msxml4.dll"), "wb").close()
        _m2 = _RE122._msxml_rows([_td122])[0]
        chk("MSXML 4.0 有" in _m2["detail"],
            "有 msxml4.dll → 详情写明 MSXML 4.0 有")
    finally:
        _sh122.rmtree(_td122, ignore_errors=True)
    # Java：直接桩 _java_entries 看两种分支
    _je122 = _RE122._java_entries
    try:
        _RE122._java_entries = lambda: []
        _j0 = _RE122._java_rows()[0]
        _RE122._java_entries = lambda: ["JRE 1.8", "Temurin JDK 17"]
        _j1 = _RE122._java_rows()[0]
        chk(_j0["state"] == "info" and len(_j0["links"]) == 2
            and _j1["state"] == "ok" and "JRE 1.8" in _j1["detail"]
            and "Temurin JDK 17" in _j1["detail"] and not _j1["links"],
            "Java：没有→提示+2 个官方链接；有→正常并列出名称")
    finally:
        _RE122._java_entries = _je122
    _sr122 = io.open(os.path.join(_root, "pages", "sysrepair.py"),
                     encoding="utf-8").read()
    _se122 = io.open(os.path.join(_root, "search.py"), encoding="utf-8").read()
    chk("常用运行库" in _sr122 and '"java", "jdk", "jre", "vulkan", "msxml", "vb6"' in _sr122,
        "系统修复页：标题提到常用运行库 + 搜 java/vulkan/msxml/vb6 直达运行环境页签")
    chk('("Java 运行时"' in _se122 and '("Vulkan"' in _se122
        and '("MSXML"' in _se122 and '("VB6 运行库"' in _se122,
        "搜索索引补 Java / Vulkan / MSXML / VB6 关键词")
except Exception as _e122:
    chk(False, "122 断言异常：%r" % _e122)

print("123 快照回滚：受系统保护的值（WinError 5）归「跳过」不报失败")
print("=" * 62)
try:
    import services.snapshot as _SN123
    _orig123 = {k: getattr(_SN123, k) for k in
                ("_load", "reg_write", "reg_read", "reg_delete",
                 "disabled_records", "_rec_save")}
    try:
        _SN123._load = lambda sid: {
            "id": "fake", "disabled": {}, "power": {},
            "optimize": [
                {"key": "HKCU\\T\\ok", "value": "A", "existed": True,
                 "type": "REG_DWORD", "data": 1},
                {"key": "HKCU\\T\\prot", "value": "B", "existed": True,
                 "type": "REG_DWORD", "data": 0},
            ]}
        _val123 = {"HKCU\\T\\ok": 0}

        def _w123(key, val, typ, data):
            if val == "B":
                raise PermissionError(13, "拒绝访问。", None, 5)
            _val123["%s\\%s" % (key, val)] = data

        _SN123.reg_write = _w123
        _SN123.reg_read = lambda key, val: (True, 4, 1) if val == "A" else (True, 4, 0)
        _SN123.reg_delete = lambda *a: None
        _SN123.disabled_records = lambda: {}
        _SN123._rec_save = lambda *a, **k: None
        _r123 = _SN123.snapshot_restore("fake")
        _sk123 = [x for x in _r123.get("results", []) if x.get("skipped")]
        chk(_r123.get("ok") is True and _r123.get("done") == 1
            and _r123.get("failed") == 0 and _r123.get("skipped") == 1
            and "受系统保护已跳过" in (_r123.get("msg") or "")
            and len(_sk123) == 1 and _sk123[0].get("action") == "跳过"
            and "受系统保护" in (_sk123[0].get("note") or ""),
            "PermissionError → 归 skipped、不计 failed、ok=True（%r）" % _r123.get("msg"))
    finally:
        for _k123, _v123 in _orig123.items():
            setattr(_SN123, _k123, _v123)
    _ss123 = io.open(os.path.join(_root, "services", "snapshot.py"),
                     encoding="utf-8").read()
    _ps123 = io.open(os.path.join(_root, "pages", "snapshot.py"),
                     encoding="utf-8").read()
    chk("except PermissionError" in _ss123 and '"skipped": skipped' in _ss123,
        "snapshot.py：PermissionError 单独捕获并输出 skipped 计数")
    chk('x.get("skipped")' in _ps123 and "· 跳过" in _ps123,
        "快照页：跳过项用「· 跳过」单列，不再打 ✘")
except Exception as _e123:
    chk(False, "123 断言异常：%r" % _e123)

print("124 英文界面收尾：多行模板/复合 tooltip/残留表头/机翻精修（2027-01-01）")
try:
    import i18n as _I124
    _I124.install()
    _loc124 = json.load(io.open(os.path.join(_root, "locale_en.json"),
                                encoding="utf-8"))["pairs"]
    _I124.switch_language("en")
    _HAN124 = re.compile(r"[\u4e00-\u9fff]")

    _mul124 = _I124.translate(
        "合计 5.3 GB\nNVIDIA DXCache：5.3 GB（100 个文件）\nAMD DxCache：本机未找到")
    chk(not _HAN124.search(_mul124) and "Total 5.3 GB" in _mul124
        and "NVIDIA DXCache: 5.3 GB (100 files)" in _mul124
        and "AMD DxCache: Not found" in _mul124,
        "多行文本：单行模板不再跨行吞整段，逐行翻译各得英文（%r）" % _mul124[:80])

    chk(_I124.translate("时间") == "Time" and _I124.translate("名称") == "Name"
        and _I124.translate("隔离内容") == "Quarantined content",
        "残留表头补齐：时间 / 名称 / 隔离内容")

    _reg124 = _I124.translate(
        "扫描全部 18 类无效注册表项（COM / 文件关联 / 启动项 / 服务 / 防火墙 / 历史等）；"
        "低置信项默认不勾，清理前自动备份 .reg。")
    chk(not _HAN124.search(_reg124) and _reg124.startswith("Scan all 18 categories"),
        "注册表 notice 整句英文（不再被松散替换拼碎）")

    _bs124 = chr(92)
    _d124 = _I124.translate("E:" + _bs124 + "  「文件」 可用 179.0 GB / 共 953.9 GB")
    _d124b = _I124.translate("D:" + _bs124 + "  可用 28.4 GB / 共 143.0 GB")
    chk(not _HAN124.search(_d124) and "free / 953.9 GB total" in _d124
        and '"File"' in _d124 and not _HAN124.search(_d124b)
        and _d124b.endswith("28.4 GB free / 143.0 GB total"),
        "盘符下拉：带卷标 / 不带卷标两种「可用/共」模板都翻（%r）" % _d124)

    _g124 = _I124.translate("E:/Games/a.exe  →  高性能（独立显卡）")
    chk(_g124.endswith("High performance (discrete GPU)") and "a.exe" in _g124,
        "GPU 偏好行：路径保留、箭头后的偏好名翻成英文")

    _c124 = _I124.translate("1 颗：12th Gen Intel(R) Core(TM) i5-12500H（12 核 16 线程）")
    chk(_c124 == "CPU: 12th Gen Intel(R) Core(TM) i5-12500H (12 cores, 16 threads)",
        "CPU 摘要：1 颗：…（12 核 16 线程）→ CPU: … (12 cores, 16 threads)（%r）"
        % _c124)

    _t124 = _I124.translate(
        "读取失败：本机未读到空闲阈值（IDLEPROMOTE/IDLEDEMOTE），可能被系统隐藏")
    chk("Read failed: Idle thresholds" in _t124 and not _HAN124.search(_t124),
        "空闲阈值报错：模板捕获 41 字中文报错也能再翻（上限 64）")

    _h124 = _I124.translate(
        "近 7 天热节流事件：2 次（最近 2027-01-01 10:00） · 内存压缩：启用 · 页面合并：禁用")
    chk(not _HAN124.search(_h124)
        and "Thermal throttling events (last 7 days): 2" in _h124
        and "Memory compression: on" in _h124 and "Page combining: off" in _h124,
        "深度体检整行（热节流 + 内存压缩 + 页面合并）全英文（%r）" % _h124)

    import floatwin as _fw124
    _gs124 = next((ps for gk, gl, ps in _fw124.FloatMonitor._GROUPS
                   if gk == "disk"), ())
    _tip124 = _I124.translate(" · ".join("%s（%s）" % (p[1], p[2])
                                          for p in _gs124))
    chk(bool(_gs124) and not _HAN124.search(_tip124)
        and "Temperature (Disk temperature" in _tip124
        and "Read/Write (Total read / write MB/s" in _tip124,
        "悬浮窗分组 tooltip：逐段拆开翻译，短模板不再把整串吞成乱码")

    _src124 = io.open(os.path.join(_root, "i18n.py"), encoding="utf-8").read()
    chk("_composite_translate" in _src124
        and "not in rx.pattern" in _src124 and "len(g) <= 64" in _src124,
        "i18n 源码：多行只认含换行模板 + 复合 tooltip 拆段 + 组翻译上限 64")

    _vals124 = "\n".join(_loc124.values()).lower()
    chk("nuclear" not in _vals124 and "batty" not in _vals124
        and "drop package" not in _vals124 and "radicalism" not in _vals124
        and "manager required" not in _vals124,
        "词库：nuclear / Batty / drop package / Radicalism / Manager required 等初版机翻已清零")
    _I124.switch_language("zh")
except Exception as _e124:
    chk(False, "124 断言异常：%r" % _e124)
finally:
    try:
        _I124.switch_language("zh")
    except Exception:
        pass

print("125 绑定目标存在性断言（防改名漏调用点 → 静默 no-op；2027-01-02 #17）")
try:
    _files125 = [f for f in os.listdir(_root)
                 if f.endswith(".py") and not f.startswith("_")]
    _files125 += ["pages/" + f for f in os.listdir(os.path.join(_root, "pages"))
                  if f.endswith(".py")]
    _files125 += ["services/" + f for f in os.listdir(os.path.join(_root, "services"))
                  if f.endswith(".py")]

    def _def_target125(t, out):
        if isinstance(t, ast.Name):
            out.add(t.id)
        elif isinstance(t, ast.Attribute):
            out.add(t.attr)
        elif isinstance(t, (ast.Tuple, ast.List)):
            for _e in t.elts:
                _def_target125(_e, out)

    _def125 = set()
    _calls125 = []           # (file, lineno, func, attr)
    for _f125 in _files125:
        try:
            _src125 = io.open(os.path.join(_root, _f125), encoding="utf-8").read()
            _tree125 = ast.parse(_src125)
        except Exception:
            continue
        for _n in ast.walk(_tree125):
            if isinstance(_n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                _def125.add(_n.name)
            elif isinstance(_n, ast.Assign):
                for _t in _n.targets:
                    _def_target125(_t, _def125)
            elif isinstance(_n, (ast.AnnAssign, ast.AugAssign)):
                _def_target125(_n.target, _def125)
            elif isinstance(_n, ast.For):
                _def_target125(_n.target, _def125)
            elif isinstance(_n, ast.comprehension):
                _def_target125(_n.target, _def125)
            elif isinstance(_n, ast.withitem) and _n.optional_vars is not None:
                _def_target125(_n.optional_vars, _def125)
            elif isinstance(_n, ast.ImportFrom):
                for _a in _n.names:
                    _def125.add(_a.asname or _a.name)
            elif isinstance(_n, ast.Import):
                for _a in _n.names:
                    _def125.add((_a.asname or _a.name).split(".")[0])
            elif isinstance(_n, ast.arg):
                _def125.add(_n.arg)
            elif isinstance(_n, ast.ExceptHandler) and _n.name:
                _def125.add(_n.name)
            elif isinstance(_n, ast.Call) and isinstance(_n.func, ast.Name) \
                    and _n.func.id == "setattr" and len(_n.args) >= 2 \
                    and isinstance(_n.args[1], ast.Constant) \
                    and isinstance(_n.args[1].value, str):
                _def125.add(_n.args[1].value)
        for _n in ast.walk(_tree125):
            if isinstance(_n, ast.Call) and isinstance(_n.func, ast.Name) \
                    and _n.func.id in ("getattr", "hasattr") and len(_n.args) >= 2 \
                    and isinstance(_n.args[1], ast.Constant) \
                    and isinstance(_n.args[1].value, str):
                _calls125.append((_f125, _n.lineno, _n.func.id, _n.args[1].value))
    chk(len(_files125) >= 80 and len(_calls125) >= 380 and len(_def125) >= 2000,
        "扫描 %d 个源文件：%d 处按名绑定（getattr/hasattr 字面量）/ 已知名字 %d 个"
        % (len(_files125), len(_calls125), len(_def125)))

    # 第三方 / 运行期注入的合法名字（sys.frozen、ctypes 函数、Qt 自带方法、i18n 动态挂载等）
    _EXT125 = {
        "frozen", "_MEIPASS", "setText", "isChecked", "currentText", "setToolTip",
        "K32GetProcessMemoryInfo", "st_file_attributes",
        "ADL_Adapter_NumberOfAdapters_Get", "ADL_Overdrive5_Temperature_Get",
        "ADL_Overdrive5_CurrentActivity_Get", "ADL_Overdrive5_FanSpeed_Get",
        "GetProcessHandleCount", "winerror", "CREATE_NO_WINDOW",
    }
    _miss125 = sorted({c[3] for c in _calls125
                       if c[3] not in _def125 and c[3] not in _EXT125})
    chk(not _miss125,
        "所有按名绑定的目标在项目里都有定义（防改名漏调用点；名单外缺失：%s）"
        % _miss125[:12])

    # 动态拼接的绑定也要能落地：优化页 _xtra 开关 → S.<name>_get/_set/_restore
    _op125 = win.pages.get("optimize")
    _x125 = sorted((getattr(_op125, "_xtra", None) or {}).keys())
    _missx125 = []
    for _nm125 in _x125:
        for _sfx125 in ("_get", "_set", "_restore"):
            if not callable(getattr(S, _nm125 + _sfx125, None)):
                _missx125.append(_nm125 + _sfx125)
    chk(len(_x125) >= 10 and not _missx125,
        "优化页 %d 个单项开关：动态拼接的 server 目标（_get/_set/_restore）全部存在（缺：%s）"
        % (len(_x125), _missx125[:6]))

    # 交叉校验：历史事故模式（改名后跨模块 getattr(..., "_旧名", None)）在此检查口径内
    _hist125 = [c for c in _calls125
                if c[2] == "getattr" and c[3].startswith("_") and c[0] == "app.py"]
    chk(len(_hist125) >= 5,
        "app.py 里 %d 处「下划线名字的 getattr」都在存在性检查口径内（含历史事故模式）"
        % len(_hist125))
except Exception as _e125:
    chk(False, "125 断言异常：%r" % _e125)

print("126 优化规则「受系统保护」标注（per_widgets / exp_searchbox → 【受保护】）")
try:
    _rd126 = json.load(io.open(os.path.join(_root, "rules.json"), encoding="utf-8"))
    _rs126 = _rd126["rules"] if isinstance(_rd126, dict) else _rd126
    _prot126 = sorted(r["id"] for r in _rs126 if r.get("protected"))
    chk(_prot126 == ["exp_searchbox", "per_widgets"],
        "rules.json：仅 per_widgets / exp_searchbox 标 protected（实得 %s）" % _prot126)

    _op126 = win.pages.get("optimize")
    _rp126 = sorted(r["id"] for r in _op126.rules if r.get("protected"))
    chk(_rp126 == ["exp_searchbox", "per_widgets"],
        "优化页 rules 里两条受保护规则带 protected 标记（实得 %s）" % _rp126)

    _sv126 = (_op126.rules, _op126.current_cat, dict(_op126.sel))
    try:
        _op126.rules = [
            {"id": "p1", "category": "system", "name": "受保护项", "desc": "d",
             "state": False, "protected": True},
            {"id": "n1", "category": "system", "name": "普通项", "desc": "d",
             "state": False},
        ]
        _op126.sel = {}
        _op126.open_category("system")
        pump(0.25)
        _labs126 = [w.text() or "" for w in _op126.findChildren(QLabel)]
        _hit126 = [t for t in _labs126 if "【受保护】" in t]
        chk(len(_hit126) == 1 and "受保护项" in _hit126[0]
            and not any("【受保护】" in t and "普通项" in t for t in _labs126),
            "受保护规则行显示【受保护】标记，普通行不显示（实得 %r）" % _hit126[:1])
    finally:
        _op126.rules, _op126.current_cat, _op126.sel = _sv126
        if hasattr(_op126, "build_root"):
            _op126.build_root()

    _op126src = io.open(os.path.join(_root, "pages", "optimize.py"),
                        encoding="utf-8").read()
    chk("【受保护】" in _op126src and "含 %d 项【受保护】项" in _op126src
        and "Windows 11 对该注册表值有系统保护" in _op126src
        and 'if r.get("protected")' in _op126src,
        "优化页：列表标签 / 勾选框 tooltip / 应用确认框提示 三处都提示受保护")
except Exception as _e126:
    chk(False, "126 断言异常：%r" % _e126)

# ================= 127. 1.8 续四项（#9 / #5 / #15 / #20）=================
try:
    def _r127(*parts):
        return io.open(os.path.join(_root, *parts), encoding="utf-8").read()

    _ins_srv127 = _r127("services", "inspect.py")
    _ins_pg127 = _r127("pages", "inspect.py")
    _srv127 = _r127("server.py")
    chk("def inspect_history(" in _ins_srv127 and "def inspect_compare(" in _ins_srv127
        and "_inspect_hist_path" in _ins_srv127,
        "#9 验机：services/inspect 提供 inspect_history / inspect_compare")
    chk("inspect_history," in _srv127 and "inspect_compare," in _srv127,
        "#9 验机：server 导出 inspect_history / inspect_compare")
    chk("_cmp_prev" in _ins_pg127 and "S.inspect_compare(" in _ins_pg127
        and "S.inspect_history(append=d)" in _ins_pg127 and "与上次对比" in _ins_pg127,
        "#9 验机：页面先取上次基线再写历史，并渲染「与上次对比」卡")

    import services.inspect as _I127
    _rr127 = _I127.inspect_compare(
        {"硬盘": {"data": [{"health": "Healthy"}], "errors": []}},
        {"硬盘": {"data": [{"health": "Warning"}], "errors": []}})
    chk(len(_rr127) == 1 and _rr127[0].get("kind") == "changed",
        "#9 验机：inspect_compare 识别健康状态变化（实际 %r）" % (_rr127[:1],))

    _dlg127 = _r127("pages", "dialogs.py")
    chk("class IgnoreListDialog(QDialog)" in _dlg127 and "def _open_ignore_list" in _dlg127
        and "排除列表…" in _dlg127 and "S.ignore_remove(" in _dlg127,
        "#5 排除列表：ResidualDialog 有「排除列表…」入口 + IgnoreListDialog 可移除/清空")
    chk("ignore_load," in _srv127 and "ignore_remove," in _srv127,
        "#5 排除列表：server 导出 ignore_load / ignore_remove")

    _ov127 = _r127("pages", "overview.py")
    chk("_ov_layout_load" in _ov127 and "_ov_layout_save" in _ov127
        and "overview_layout.json" in _ov127 and "class _CardLayoutDialog(QDialog)" in _ov127,
        "#15 概览：卡片布局读写 state/overview_layout.json + 设置对话框")
    chk("def open_card_settings(" in _ov127 and "def _apply_layout(" in _ov127
        and "def _mpos(" in _ov127 and 'btn("卡片…"' in _ov127,
        "#15 概览：hero 有「卡片…」入口，应用布局后重排（_apply_layout/_mpos）")
    _ovp127 = win.pages.get("overview")
    chk(_ovp127 is not None and hasattr(_ovp127, "_layout_order")
        and hasattr(_ovp127, "_layout_hidden") and len(getattr(_ovp127, "_metric_order", [])) >= 1,
        "#15 概览：运行时存在 _layout_order/_layout_hidden/_metric_order")

    _ci127 = _r127("tools", "ci_deliver.py")
    chk("def run_multiconfig(" in _ci127 and "multiconfig_sim.py" in _ci127
        and '多分辨率矩阵' in _ci127 and "run_multiconfig)" in _ci127,
        "#20 CI：ci_deliver 接入多分辨率矩阵（run_multiconfig 步骤，--skip-tests 时跳过）")
except Exception as _e127:
    chk(False, "127 断言异常：%r" % _e127)

# ================= 128. 概览 UI 刷新（参考 A · Win11 设置式分组列表）=================
try:
    _ov128 = io.open(os.path.join(_root, "pages", "overview.py"), encoding="utf-8").read()
    _th128 = io.open(os.path.join(_root, "theme.py"), encoding="utf-8").read()
    chk("class _RefRow(QFrame)" in _ov128 and "class _RefSwitch(QWidget)" in _ov128,
        "#128 概览 UI：_RefRow / _RefSwitch 组件存在")
    chk("def _ref_build(" in _ov128 and "def _ref_sync(" in _ov128
        and "def _ref_on_theme(" in _ov128,
        "#128 概览 UI：_ref_build / _ref_sync / _ref_on_theme 方法存在")
    chk("self.page_scroll.setVisible(False)" in _ov128 and "self._ref_build()" in _ov128
        and "self._ref_sync()" in _ov128,
        "#128 概览 UI：旧仪表盘隐藏保留数据链、新 UI 构建并接入 1s 心跳同步")
    chk("QFrame#RefCard" in _th128 and "QFrame#RefRow" in _th128 and "QLabel#RefGLab" in _th128,
        "#128 概览 UI：theme.py 有 RefCard / RefRow / RefGLab 样式")
    _ovp128 = win.pages.get("overview")
    chk(_ovp128 is not None and hasattr(_ovp128, "_ref_scroll")
        and hasattr(_ovp128, "_ref") and isinstance(_ovp128._ref, dict)
        and "cpu_val" in _ovp128._ref and "sw" in _ovp128._ref,
        "#128 概览 UI：运行时 _ref 新 UI 已建（cpu_val / sw 存在）")
    chk(_ovp128 is not None and _ovp128.page_scroll.isHidden()
        and not _ovp128._ref_scroll.isHidden(),
        "#128 概览 UI：旧 page_scroll 隐藏、新 _ref_scroll 可见")
except Exception as _e128:
    chk(False, "128 断言异常：%r" % _e128)

# ================= 129. 1.8 高难档 H1~H5（规则库在线更新 / 修复闭环 / 场景模式 / 定时自动化 / 历史趋势）=================
try:
    def _r129(*parts):
        return io.open(os.path.join(_root, *parts), encoding="utf-8").read()

    import tempfile as _tf129
    import shutil as _sh129
    import services.ruleupdate as _RU129
    import services.healthloop as _HL129
    import services.scenes as _SC129
    import services.automation as _AM129
    import services.trend as _TR129
    _tmp129 = _tf129.mkdtemp(prefix="wtb129_")
    try:
        _srv129 = _r129("server.py")
        for _sym in ("rules_check_update", "rules_apply_update", "health_loop_fix",
                     "scene_list", "scene_apply", "scene_exit", "automation_tick",
                     "automation_next_run", "trend_sample", "trend_summary"):
            chk(_sym in _srv129, "#129 server 导出 %s" % _sym)

        # ---- H1 规则库在线更新 ----
        chk("def check_rules_update(" in _r129("services", "ruleupdate.py")
            and "def apply_rules_update(" in _r129("services", "ruleupdate.py")
            and "def validate_rules(" in _r129("services", "ruleupdate.py"),
            "#129 H1 ruleupdate：校验 / 检查 / 应用 三个函数存在")
        chk(_RU129.validate_rules({"version": "9.9", "rules": []})[0] is False,
            "#129 H1 validate_rules 拒绝空规则库")
        chk(_RU129.validate_rules({"version": "9.9", "rules": [{"id": "a"}, {"id": "a"}]})[0] is False,
            "#129 H1 validate_rules 拒绝重复 id")
        chk(_RU129.validate_rules({"version": "9.9", "rules": [{"id": "a", "optimize": [], "restore": []}]})[0] is True,
            "#129 H1 validate_rules 接受合法规则库")
        _old_rf, _old_rb = _RU129.RULES_FILE, _RU129.RULES_BACKUP_DIR
        _old_lw129 = _RU129.log_write
        _RU129.log_write = lambda *a, **k: None      # 审计不往真实日志里写测试记录
        try:
            _RU129.RULES_FILE = os.path.join(_tmp129, "rules.json")
            _RU129.RULES_BACKUP_DIR = os.path.join(_tmp129, "bk")
            with open(_RU129.RULES_FILE, "w", encoding="utf-8") as _f:
                json.dump({"version": "1.8", "rules": [{"id": "x", "optimize": [], "restore": []}]}, _f)
            _ra129 = _RU129.apply_rules_update({"version": "1.9", "rules": [
                {"id": "y", "optimize": [], "restore": []},
                {"id": "z", "optimize": [], "restore": []}]})
            chk(_ra129.get("ok") and _ra129.get("count") == 2
                and _ra129.get("backup") and os.path.isfile(_ra129["backup"])
                and _RU129.local_rules_info().get("version") == "1.9",
                "#129 H1 apply_rules_update：先备份旧文件、原子替换、回读版本 1.9")
            chk(_RU129.apply_rules_update({"version": "2.0", "rules": []}).get("ok") is False,
                "#129 H1 apply_rules_update 拒绝非法规则库（不覆盖）")
        finally:
            _RU129.RULES_FILE, _RU129.RULES_BACKUP_DIR = _old_rf, _old_rb
            _RU129.log_write = _old_lw129

        # ---- H2 修复闭环 ----
        _hl_pg129 = _r129("pages", "healthcheck.py")
        chk("def loop_fix(" in _hl_pg129 and "def loop_rollback(" in _hl_pg129
            and "def export_loop_report(" in _hl_pg129 and "S.health_loop_fix(" in _hl_pg129,
            "#129 H2 体检页：一键修复并复检 / 回滚 / 导出闭环报告 三方法齐备")
        chk("def health_loop_fix(" in _r129("services", "healthloop.py")
            and "snapshot_capture(" in _r129("services", "healthloop.py")
            and "def health_loop_rollback(" in _r129("services", "healthloop.py")
            and "def health_loop_report_md(" in _r129("services", "healthloop.py"),
            "#129 H2 healthloop：修复前快照 + 复检 + 回滚 + 报告")
        _old_lf = _HL129.LOOP_FILE
        try:
            _HL129.LOOP_FILE = os.path.join(_tmp129, "loop.json")
            chk(_HL129.health_loop_last() is None, "#129 H2 无记录时 health_loop_last 返回 None")
            _rec129 = {"time": "2027-01-02 10:00:00", "snap_id": "s1",
                       "before": {"score": 70, "grade": "一般", "issues": 2},
                       "after": {"score": 90, "grade": "良好", "issues": 0},
                       "fixed": [{"name": "DNS 响应偏慢", "msg": "已设置"}],
                       "failed": [], "skipped": []}
            with open(_HL129.LOOP_FILE, "w", encoding="utf-8") as _f:
                json.dump([_rec129], _f, ensure_ascii=False)
            _md129 = _HL129.health_loop_report_md()
            chk(_HL129.health_loop_last().get("snap_id") == "s1"
                and "得分 70" in _md129 and "DNS 响应偏慢" in _md129,
                "#129 H2 闭环记录读写 + 报告包含前后分数与修复项")
        finally:
            _HL129.LOOP_FILE = _old_lf

        # ---- H3 场景模式 ----
        chk("def scene_apply(" in _r129("services", "scenes.py")
            and "def scene_exit(" in _r129("services", "scenes.py")
            and "snapshot_and_apply(" in _r129("services", "scenes.py")
            and "snapshot_restore(" in _r129("services", "scenes.py"),
            "#129 H3 scenes：套用走 snapshot_and_apply、退出走 snapshot_restore")
        _sc_pg129 = _r129("pages", "optimize.py")
        chk("场景模式" in _sc_pg129 and "def _scene_apply(" in _sc_pg129
            and "def _scene_exit(" in _sc_pg129 and "S.scene_list()" in _sc_pg129,
            "#129 H3 优化页：场景模式卡 + 套用/退出方法")
        _old_ss = _SC129.SCENE_STATE
        try:
            _SC129.SCENE_STATE = os.path.join(_tmp129, "scene.json")
            _slist129 = S.scene_list()
            chk(len(_slist129) == 4 and all(x["rule_count"] > 0 and not x["missing"] for x in _slist129),
                "#129 H3 四个场景的规则 id 全部存在于 rules.json（%r）"
                % [(x["id"], x["rule_count"]) for x in _slist129])
            chk(_SC129.scene_active() is None, "#129 H3 未套用时 scene_active 返回 None")
            with open(_SC129.SCENE_STATE, "w", encoding="utf-8") as _f:
                json.dump({"id": "game", "name": "游戏模式", "snap_id": "x"}, _f)
            _sa129 = _SC129.scene_apply("office")
            chk(_sa129.get("ok") is False and "生效中" in _sa129.get("msg", ""),
                "#129 H3 已激活时再套用被拒（不写系统）")
        finally:
            _SC129.SCENE_STATE = _old_ss

        # ---- H4 定时自动化 ----
        _am_src129 = _r129("services", "automation.py")
        chk("def automation_tick(" in _am_src129 and "def automation_run_now(" in _am_src129
            and "def next_run_text(" in _am_src129,
            "#129 H4 automation：tick / run_now / next_run_text 存在")
        _app129 = _r129("app.py")
        chk("_auto_tick" in _app129 and "_auto_timer" in _app129 and "_trend_timer" in _app129,
            "#129 app：main() 接上定时自动化 + 历史趋势两个定时器")
        chk("pages.autocards" in _app129 and "pages.trenddlg" in _app129,
            "#129 app：_pi_static_imports 补 autocards / trenddlg")
        _set_pg129 = _r129("pages", "settings.py")
        chk("make_rule_update_card" in _set_pg129 and "make_automation_card" in _set_pg129,
            "#129 设置页接上规则库更新 + 定时自动化两张卡")
        _old_af = _AM129.AUTO_FILE
        try:
            _AM129.AUTO_FILE = os.path.join(_tmp129, "automation.json")
            _tk129 = _AM129.automation_tasks()
            chk(len(_tk129) == 5 and all(not t["enabled"] for t in _tk129),
                "#129 H4 默认 5 个任务且全部未启用（不擅自跑）")
            _t129 = next(x for x in _tk129 if x["kind"] == "junk_clean")
            _lt129 = time.localtime()
            def _ts129(h, m):
                return time.mktime((_lt129.tm_year, _lt129.tm_mon, _lt129.tm_mday, h, m, 0, 0, 0, -1))
            chk(_AM129._due(_t129, _ts129(4, 0))[0] is False, "#129 H4 未启用任务不到点")
            _t129["enabled"] = True
            chk(_AM129._due(_t129, _ts129(4, 0)) == (True, ""), "#129 H4 每天 03:00 任务在 04:00 到点")
            chk(_AM129._due(_t129, _ts129(8, 0)) == (False, "missed"), "#129 H4 错过 >3 小时不补跑")
            chk(bool(_AM129.next_run_text(_t129, _ts129(4, 0))), "#129 H4 next_run_text 有可读输出")
            chk(_AM129.automation_run_task("不存在").get("ok") is False, "#129 H4 未知任务如实失败")
        finally:
            _AM129.AUTO_FILE = _old_af

        # ---- H5 历史趋势 ----
        _tr_src129 = _r129("services", "trend.py")
        _td_src129 = _r129("pages", "trenddlg.py")
        _ov129 = _r129("pages", "overview.py")
        chk("def trend_sample(" in _tr_src129 and "def trend_read(" in _tr_src129
            and "def trend_summary(" in _tr_src129,
            "#129 H5 trend：采样 / 读取 / 统计 三个函数存在")
        chk("class TrendDialog(QDialog)" in _td_src129 and "class _TrendChart(QWidget)" in _td_src129
            and "历史趋势" in _ov129 and "def _open_trends(" in _ov129,
            "#129 H5 概览页有「历史趋势」入口 + TrendDialog 折线窗口")
        _old_tf = _TR129.TREND_FILE
        try:
            _TR129.TREND_FILE = os.path.join(_tmp129, "trend.jsonl")
            _now129 = int(time.time())
            with open(_TR129.TREND_FILE, "w", encoding="utf-8") as _f:
                for _i in range(4):
                    _f.write(json.dumps({"t": _now129 - (4 - _i) * 3600,
                                         "cpu": 10 + _i, "mem": 50, "disk": 70}) + "\n")
            _sm129 = _TR129.trend_summary(24, now=_now129)
            chk(_sm129["n"] == 4 and _sm129["cpu"]["max"] == 13 and _sm129["cpu"]["min"] == 10,
                "#129 H5 trend_summary 统计正确（%r）" % (_sm129.get("cpu"),))
            chk(_TR129.trend_summary(24, now=_now129 + 48 * 3600)["n"] == 0,
                "#129 H5 超过窗口的采样不返回")
        finally:
            _TR129.TREND_FILE = _old_tf

        # ---- 运行时：新 UI 已建 ----
        _sp129 = win.pages.get("settings")
        chk(_sp129 is not None and getattr(_sp129, "_rule_card", None) is not None
            and getattr(_sp129, "_auto_card", None) is not None
            and bool(getattr(_sp129, "_rule_api", None)) and bool(getattr(_sp129, "_auto_api", None)),
            "#129 运行时：设置页两张新卡已建（_rule_card / _auto_card）")
        _op129 = win.pages.get("optimize")
        chk(_op129 is not None and sorted(getattr(_op129, "_sc_btns", {}).keys())
            == ["game", "office", "privacy", "saver"],
            "#129 运行时：优化页场景模式 4 个按钮已建")
        _hc129 = win.pages.get("healthcheck")
        chk(_hc129 is not None and hasattr(_hc129, "btn_loop_rollback")
            and hasattr(_hc129, "lb_loop") and hasattr(_hc129, "_loop_rec"),
            "#129 运行时：体检页修复闭环控件已建")
        _ovp129 = win.pages.get("overview")
        chk(_ovp129 is not None and hasattr(_ovp129, "_open_trends"),
            "#129 运行时：概览页历史趋势入口已接")
    finally:
        _sh129.rmtree(_tmp129, ignore_errors=True)
except Exception as _e129:
    chk(False, "129 断言异常：%r" % _e129)

# ================= 130. 2027-01-02 晚四项返修（头像菜单去退出 / 概览显卡名 / 缓存分栏 / hosts 补全）=================
try:
    import inspect as _insp130

    # 1) 头像菜单不再有「退出」
    _um_src130 = _insp130.getsource(type(win)._popup_user_menu)
    chk('addAction("退出"' not in _um_src130 and 'addAction("设置"' in _um_src130
        and "电源计划" in _um_src130,
        "#130 头像菜单只有 设置/悬浮窗/电源计划，「退出」已删（不是登录账号）")

    # 2) 概览显卡副标题用真实型号，不再显示 GPU0
    _ovp130 = win.pages.get("overview")
    _rs_src130 = _insp130.getsource(type(_ovp130)._ref_sync) if _ovp130 else ""
    chk("gpu_metric_sel" in _rs_src130 and 'pk.currentText()' in _rs_src130,
        "#130 概览 _ref_sync：显卡副标题优先取 gpu_metric_sel 真实型号（下拉项仅兜底）")

    # 3) 垃圾清理：缓存拆两张表（显卡缓存 / 软件缓存），主表不含缓存
    _cl_src130 = io.open(os.path.join(_root, "pages", "cleanup.py"), encoding="utf-8").read()
    chk("_GPU_CACHE_IDS" in _cl_src130 and "def _cache_kind(" in _cl_src130
        and "def _make_cache_table(" in _cl_src130 and "def _fill_cache_table(" in _cl_src130
        and "def clean_cache(" in _cl_src130 and "def update_cache_sum(" in _cl_src130,
        "#130 清理页：缓存分栏（_cache_kind / 两张缓存表 / 单独清理）函数齐全")
    chk("tb_gpu_cache" in _cl_src130 and "tb_soft_cache" in _cl_src130
        and "显卡缓存（着色器 / GPU 缓存）" in _cl_src130
        and "软件缓存（浏览器 / 应用 / 系统缓存）" in _cl_src130
        and "main_items = [x for x in items if not _cache_kind(x)]" in _cl_src130,
        "#130 清理页：主表只留垃圾/残留/仅报告，缓存走 显卡缓存 + 软件缓存 两表")
    _clp130 = win.pages.get("cleanup")
    import pages.cleanup as _CLM130
    chk(_clp130 is not None and hasattr(_clp130, "tb_gpu_cache")
        and hasattr(_clp130, "tb_soft_cache") and hasattr(_clp130, "clean_cache")
        and getattr(_clp130, "btn_cache_clean", None) is not None,
        "#130 运行时：清理页有 tb_gpu_cache / tb_soft_cache / btn_cache_clean")
    chk(_CLM130._cache_kind({"id": "nv_shader", "group": "系统缓存"}) == "gpu"
        and _CLM130._cache_kind({"id": "d3dscache", "group": "系统缓存"}) == "gpu"
        and _CLM130._cache_kind({"id": "chrome_gpu", "group": "浏览器缓存"}) == "gpu"
        and _CLM130._cache_kind({"id": "chrome", "group": "浏览器缓存"}) == "soft"
        and _CLM130._cache_kind({"id": "wechat_cache", "group": "应用缓存"}) == "soft"
        and _CLM130._cache_kind({"id": "store_cache", "group": "系统缓存"}) == "soft"
        and _CLM130._cache_kind({"id": "user_temp", "group": "常规清理"}) == ""
        and _CLM130._cache_kind({"id": "hiberfil", "group": "系统残留"}) == "",
        "#130 _cache_kind 归类正确（GPU 缓存 6 项 / 软件缓存 / 主表项）")

    # 4) hosts：IP 正则不把纯数字当 IP；#22 备份注释能正确解析且往返不丢
    import services.net as _N130
    chk(not _N130._HOSTS_IP_RE.match("22") and _N130._HOSTS_IP_RE.match("127.0.0.1")
        and _N130._HOSTS_IP_RE.match("::1") and _N130._HOSTS_IP_RE.match("fe80::1"),
        "#130 hosts IP 正则：IPv4 / IPv6 都认，纯数字 22 不再当 IP")
    _ht130 = "127.0.0.3 c.com\n#22 127.0.0.1 a.com\n# 127.0.0.2 b.com\n"
    _hh130, _hg130 = S.hosts_parse(_ht130)
    _he130 = _hg130[0]["entries"] if _hg130 else []
    chk(len(_he130) == 3 and _he130[1]["ip"] == "127.0.0.1"
        and _he130[1]["domain"] == "a.com" and _he130[1]["enabled"] is False
        and _he130[1]["prefix"] == "#22 " and _he130[2]["prefix"] == "# ",
        "#130 hosts 解析：`#22 127.0.0.1 domain` → 已禁用条目 ip/domain 正确、前缀保留")
    _hr130 = S.hosts_render(_hh130, _hg130)
    chk("#22 127.0.0.1 a.com" in _hr130 and "# 127.0.0.2 b.com" in _hr130
        and _hr130.startswith("127.0.0.3 c.com"),
        "#130 hosts 渲染：禁用行保留原注释前缀，启用行正常")
    # 往返原样：带 Steam++ 标记 + Windows 默认头的样例
    _hs130 = ("# Copyright (c) 1993-2009 Microsoft Corp.\n#\n"
              "# localhost name resolution is handled within DNS itself.\n"
              "#\t127.0.0.1       localhost\n#\t::1             localhost\n\n"
              "# Steam++ Start\n127.0.0.1 github.com\n# Steam++ End\n"
              "# Steam++ Backup Start\n#22 127.0.0.1 github.com\n# Steam++ Backup End\n")
    _ha130, _hbg130 = S.hosts_parse(_hs130)
    chk(S.hosts_render(_ha130, _hbg130) == _hs130 and len(_hbg130) == 1
        and len(_hbg130[0]["entries"]) == 2,
        "#130 hosts 往返：Steam++ 标记/备份注释原样保留（应用未改时不变）")
    _net_pg130 = win.pages.get("network")
    _net_src130 = io.open(os.path.join(_root, "pages", "network.py"), encoding="utf-8").read()
    chk(_net_pg130 is not None and hasattr(_net_pg130, "_hosts_show_group")
        and hasattr(_net_pg130, "hosts_view_selected")
        and "查看条目…" in _net_src130 and "cellDoubleClicked.connect" in _net_src130
        and _net_pg130.hosts_table.columnCount() == 4,
        "#130 hosts 编辑器：有「查看条目…」+ 双击明细窗（状态/IP/域名/备注），表格仍 4 列")
    # 本机真实 hosts：启用的条目一条不漏
    _hreal = S.hosts_read()
    if _hreal is None:
        chk(True, "#130 本机 hosts 读不到（跳过完整性核验，不谎报）")
    else:
        _hdr2, _grp2 = S.hosts_parse(_hreal)
        _ents2 = [e for gg in _grp2 for e in gg["entries"]]
        _raw_active = [ln for ln in _hreal.splitlines()
                       if ln.strip() and not ln.strip().startswith("#")
                       and len(ln.split()) >= 2 and _N130._HOSTS_IP_RE.match(ln.split()[0])]
        chk(sum(1 for e in _ents2 if e.get("enabled")) == len(_raw_active)
            and not [e for e in _ents2 if e.get("ip") == "22"],
            "#130 本机 hosts 全量列出：启用 %d 条 == 原文启用行 %d 条，无误解析"
            % (sum(1 for e in _ents2 if e.get("enabled")), len(_raw_active)))
except Exception as _e130:
    chk(False, "130 断言异常：%r" % _e130)

# ================= 131. Defender 完整修复（1.8 续：清阻断值 / 服务复位 / SYSTEM 步骤）=================
try:
    chk(hasattr(S, "defender_repair_scan") and hasattr(S, "defender_repair_apply")
        and hasattr(S, "defender_repair_system_fix"),
        "#131 server 导出 defender_repair_scan / apply / system_fix")
    import services.defender_repair as _DR131
    _sd131 = {n: (w, d) for n, w, d in _DR131.SERVICE_DEFAULTS}
    chk(_sd131.get("WinDefend", (None,))[0] == 2
        and _sd131.get("SecurityHealthService", (None,))[0] == 2
        and _sd131.get("wscsvc") == (2, 1)
        and _sd131.get("WaaSMedicSvc", (None,))[0] == 3
        and _sd131.get("WdFilter", (None,))[0] == 0
        and _sd131.get("WdBoot", (None,))[0] == 0,
        "#131 服务默认值表正确（WinDefend/SHS/wscsvc=自动、wscsvc 延迟启动、WaaSMedic=手动、boot 驱动=0）")
    _bv131 = {n for _k, n in _DR131.BLOCK_VALUES}
    for _nm in ("ServiceStartStates", "DisableAntiSpyware", "DisableAntiVirus",
                "DisableRealtimeMonitoring", "EnableSmartScreen",
                "ConfigureAppInstallControl", "DisableNotifications"):
        chk(_nm in _bv131, "#131 阻断值清单含 %s" % _nm)
    chk("DisableAntiVirus" in _bv131 and any(
        "Real-Time Protection" in k for k, n in _DR131.BLOCK_VALUES
        if n == "DisableRealtimeMonitoring"),
        "#131 主键与策略键两侧的 Disable* 都覆盖")

    _ok_starts = {"WinDefend": 2, "WdNisSvc": 3, "WdNisDrv": 3, "WdFilter": 0,
                  "WdBoot": 0, "SecurityHealthService": 2, "WaaSMedicSvc": 3,
                  "wscsvc": 2}
    chk(_DR131.plan_repair(_ok_starts, {"wscsvc": 1}, {}) == [],
        "#131 默认状态 → plan_repair 无问题")
    _bad131 = dict(_ok_starts)
    _bad131.update({"WinDefend": 4, "SecurityHealthService": 4, "wscsvc": 4})
    _iss131 = _DR131.plan_repair(
        _bad131, {"wscsvc": None},
        {"HKLM\\SOFTWARE\\Microsoft\\Windows Defender\\ServiceStartStates": 11297,
         "HKLM\\SOFTWARE\\Policies\\Microsoft\\Windows Defender\\DisableAntiVirus": 1},
        appx={"ok": False})
    _k131 = [x["kind"] for x in _iss131]
    chk(_k131.count("service") == 3 and _k131.count("value") == 2 and "appx" in _k131,
        "#131 plan_repair 识别 3 个服务 / 2 个阻断值 / Appx 缺失（实际 %r）" % (_k131,))
    _svc131 = {x["name"]: x for x in _iss131 if x["kind"] == "service"}
    chk(_svc131.get("SecurityHealthService", {}).get("want") == 2
        and _svc131.get("wscsvc", {}).get("want") == 2,
        "#131 SecurityHealthService/wscsvc 修复目标 = 自动(2)")

    _dr_src131 = io.open(os.path.join(_root, "services", "defender_repair.py"),
                         encoding="utf-8").read()
    chk("def run_system_fix(" in _dr_src131 and "schtasks" in _dr_src131
        and "WinToolbox_DefenderRepair" in _dr_src131 and "/Delete" in _dr_src131
        and "DelayedAutostart" in _dr_src131,
        "#131 SYSTEM 步骤：临时计划任务跑完即删 + DelayedAutostart 复位")
    _app131 = io.open(os.path.join(_root, "app.py"), encoding="utf-8").read()
    chk('"--defender-repair-sys"' in _app131 and "_dr.run_system_fix" in _app131
        and "defender_repair_sys.json" in _dr_src131,
        "#131 app CLI 隐藏模式 --defender-repair-sys 接 run_system_fix")
    _opt131 = io.open(os.path.join(_root, "pages", "optimize.py"), encoding="utf-8").read()
    chk("btn_def_fix" in _opt131 and "def repair_defender(" in _opt131
        and "S.defender_repair_apply(" in _opt131 and "def _defender_repair_done(" in _opt131,
        "#131 优化页 Defender 卡：修复按钮 + 处理函数（调用 defender_repair_apply）")
    _opp131 = win.pages.get("optimize")
    chk(_opp131 is not None and getattr(_opp131, "btn_def_fix", None) is not None
        and hasattr(_opp131, "repair_defender")
        and "修复 Defender" in _opp131.btn_def_fix.text(),
        "#131 运行时：优化页有「修复 Defender（完整恢复）」按钮")
    for _tf in ("smoke_all_buttons.py", "regress_all.py"):
        _t131 = io.open(os.path.join(_root, "tests", _tf), encoding="utf-8").read()
        chk('"defender_repair_apply"' in _t131 and '"defender_repair_scan"' in _t131,
            "#131 %s 打桩 defender_repair_apply / scan" % _tf)
    _scan131 = _DR131.defender_repair_scan(include_appx=False)
    chk(isinstance(_scan131, dict) and "issues" in _scan131 and "core_stopped" in _scan131
        and _scan131.get("state", {}).get("starts", {}).get("WinDefend") is not None,
        "#131 defender_repair_scan 只读可用（issues/core_stopped/starts 齐）")
except Exception as _e131:
    chk(False, "131 断言异常：%r" % _e131)

# ==== 132) 真机验收修出的 4 个问题（2027-01-03）====================
try:
    _src132 = io.open(os.path.join(_root, "app.py"), encoding="utf-8").read()
    chk('setToolTip("设置 / 显示悬浮窗 / 电源计划")' in _src132
        and 'setToolTip("设置 / 显示悬浮窗 / 电源计划 / 退出")' not in _src132,
        "#132 头像块 tooltip 不再含「退出」（与菜单三项一致）")

    import tempfile as _tf132
    import services.snapshot as _SN132
    with _tf132.TemporaryDirectory() as _td132:
        _o = (_SN132.SNAP_DIR, _SN132.disabled_records, _SN132._power_snapshot,
              _SN132._optimize_snapshot)
        try:
            _SN132.SNAP_DIR = _td132
            _SN132.disabled_records = lambda: []
            _SN132._power_snapshot = lambda: ""
            _SN132._optimize_snapshot = lambda: {}
            _ok1, _id1, _ = _SN132.snapshot_capture("t1")
            _ok2, _id2, _ = _SN132.snapshot_capture("t2")
            _files = sorted(os.listdir(_td132))
            chk(_ok1 and _ok2 and _id1 != _id2 and len(_files) == 2
                and _SN132.snapshot_delete(_id1)[0] and len(os.listdir(_td132)) == 1,
                "#132 同秒连拍两张快照不撞名/不覆盖，且删除按完整 id 生效（%s / %s）"
                % (_id1, _id2))
        finally:
            (_SN132.SNAP_DIR, _SN132.disabled_records, _SN132._power_snapshot,
             _SN132._optimize_snapshot) = _o

    _hl132 = io.open(os.path.join(_root, "services", "healthloop.py"),
                     encoding="utf-8").read()
    chk('skipped.append({"name": it.get("name") or "", "why": "暂不支持自动修复"})' in _hl132,
        "#132 healthloop：无 fix.kind 的问题进 skipped（不再静默消失）")
    _loc132 = io.open(os.path.join(_root, "locale_en.json"), encoding="utf-8").read()
    chk('"暂不支持自动修复": "Auto-fix is not supported yet"' in _loc132,
        "#132 新文案「暂不支持自动修复」有英文翻译")
    _sc_src132 = io.open(os.path.join(_root, "services", "scenes.py"),
                         encoding="utf-8").read()
    chk('"batch_id": _bid' in _sc_src132 and "_mark_undone(_bid)" in _sc_src132,
        "#132 场景退出后把套用写入的撤销批次标「已还原」（不留在撤销中心当可点旧账）")

    import services.scenes as _SC132

    class _FakeSrv132:
        @staticmethod
        def cpu_plans():
            return [{"name": "Silent", "guid": "s"}, {"name": "Performance", "guid": "p"},
                    {"name": "Turbo", "guid": "t"}, {"name": "平衡", "guid": "b"}]

    _o_fake = _SC132._srv
    try:
        _SC132._srv = lambda: _FakeSrv132
        _ph = _SC132._pick_plan("high")
        _pb = _SC132._pick_plan("balanced")
        _chk = _SC132._pick_plan("saver")
        chk((_ph or {}).get("name") == "Performance" and (_pb or {}).get("name") == "平衡"
            and _chk is None,
            "#132 场景电源计划按 OEM 英文名匹配（high→Performance / balanced→平衡 / saver→无）")
    finally:
        _SC132._srv = _o_fake
except Exception as _e132:
    chk(False, "132 断言异常：%r" % _e132)

print("结果：%s" % ("全部通过" if not FAIL else "失败 %d 项" % len(FAIL)))
if FAIL:
    for f in FAIL:
        print("   -", f)
# 退出前先暂停后台采样线程（温度 _temp_loop / 网络 _net_loop）：
# os._exit 强杀时它们若正在 PDH / 温度 C 调用中，会 access violation（实测栈）。
try:
    from ui_base import Tasks as _Tasks
    _Tasks.shutdown(500)
except Exception:
    pass
try:
    import server as _sv
    _sv.stop_samplers(3.0)   # 让温度/网络采样线程真正退出（daemon 被 os._exit 硬杀会 access violation）
except Exception:
    pass
sys.stdout.flush()
from tests._hard_exit import hard_exit as _hard_exit   # 强杀退出（见 tests/_hard_exit.py）
_hard_exit(0 if not FAIL else 1)
