# -*- coding: utf-8 -*-
"""共享 UI 基础设施：页面基类 / 后台任务 / 对话框 / 设置读写。
⚠️ 本模块只放「与具体页面无关」的东西。某个页面专用的小工具留在那个页面文件里。

"""
import os
import sys
import json
import time
import re
import threading
import weakref

from PySide6.QtCore import Qt, QThread, Signal, QTimer
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (QApplication, QWidget, QDialog, QVBoxLayout,
                               QHBoxLayout, QLabel, QPushButton, QCheckBox,
                               QTableWidget, QTableWidgetItem, QMessageBox, QFrame,
                               QDialogButtonBox, QListWidget, QInputDialog,
                               QLineEdit, QAbstractButton)

import theme as T
import server as S
from ui_kit import btn, card, notice, fmt_bytes, ProgressSpin

# ---- 拆分修复：补齐漏搬的依赖（tools/fix_missing.py）----
import cmd, ctypes, subprocess
from PySide6.QtCore import QFileInfo
from PySide6.QtWidgets import QFileIconProvider
from ui_kit import QMenu, style_menu
from ui_widgets import _rich_text_height
from version import APP_VER

APP_NAME = "win系统工具箱"


AUTHOR = "xixidan"


GITHUB_URL = "https://github.com/ncbsz/WinToolbox"


IS_ADMIN = S.is_admin()


SETTINGS_FILE = os.path.join(S.CFG_DIR, "settings.json")


LEGACY_SETTINGS_FILE = os.path.join(S.APP_DIR, "settings.json")


def settings_load():
    for p in (SETTINGS_FILE, LEGACY_SETTINGS_FILE):
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            continue
    return {}


def settings_save(data):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        return True
    except Exception:
        return False


def _health_weights_normalize(raw):
    """把 6 类体检权重规范化：缺字段回落到 1.0，非法值回落到 1.0，并夹在
    [0.5, 2.0]。以 server.HEALTH_WEIGHT_DEFAULTS 为准（保证 6 类齐全）。"""
    out = dict(S.HEALTH_WEIGHT_DEFAULTS)
    raw = raw or {}
    for k in out:
        try:
            v = float(raw.get(k, 1.0))
        except (TypeError, ValueError):
            v = 1.0
        out[k] = max(0.5, min(2.0, v))
    return out


def health_weights_get(settings=None):
    """读体检权重（缺失 / 非法字段统一兜底，6 类永远齐全）。"""
    return _health_weights_normalize((settings or {}).get("health_weights"))


def health_weights_save(settings, weights):
    """把体检权重写回 settings 并落盘；返回是否成功。"""
    st = settings if settings is not None else {}
    st["health_weights"] = _health_weights_normalize(weights)
    return settings_save(st)


class Task(QThread):
    done = Signal(object)
    fail = Signal(str)

    def __init__(self, fn, *a, **kw):
        super().__init__()
        self.fn, self.a, self.kw = fn, a, kw

    def run(self):
        # Windows：把本工作线程显式初始化成 MTA（多线程公寓）。
        # QThread 默认不初始化 COM；后台任务里若有 COM 调用（PowerShell / WMI 等）
        # 会隐式按 STA 初始化，与 Qt 主线程的 STA 在消息泵期间发生「跨公寓回调」，
        # 偶发抛 0x8001010D（RPC_E_CANTCALLOUT_INEXTERNALCALL，faulthandler 记为
        # Windows fatal exception）。显式 MTA 可让两个公寓互不阻塞。
        _co = -1
        if os.name == "nt":
            try:
                import ctypes as _ct
                _co = _ct.windll.ole32.CoInitializeEx(None, 0x0)
            except Exception:
                _co = -1
        try:
            try:
                self.done.emit(self.fn(*self.a, **self.kw))
            except Exception as e:
                self.fail.emit("%s: %s" % (type(e).__name__, e))
        finally:
            if _co == 0:          # S_OK = 本线程成功初始化，才允许反初始化
                try:
                    import ctypes as _ct2
                    _ct2.windll.ole32.CoUninitialize()
                except Exception:
                    pass


class ScanCtl:
    """扫描按钮的「开始 / 暂停 / 继续」三态控制器。
    """

    def __init__(self, btn, on_start, start_text="开始扫描", resumable=False):
        self.btn = btn
        self.on_start = on_start
        self.start_text = start_text
        self.resumable = resumable
        self.state = "idle"                  # idle / running / pausing / paused
        self._stop = threading.Event()
        btn.clicked.connect(self.clicked)

    def clicked(self):
        if self.state == "idle":
            self.start()
        elif self.state == "running":
            self.pause()
        elif self.state == "paused":
            self.start(resume=True)
        # pausing：等后台线程真的收工，忽略重复点击

    def start(self, resume=False):
        self._stop.clear()
        self.state = "running"
        self._paint()
        try:
            self.on_start(resume)
        except TypeError:
            self.on_start()

    def stop_flag(self):
        """给扫描器当 `should_stop` 用：**调用它**返回 True 表示该收工。

        ⚠️ 必须写成 `return self._stop.is_set()` —— 早先写成 `return
        self._stop.is_set`（漏了括号），返回的是方法对象（永远为真），
        于是扫描一启动就自己停了，结果一条都扫不出来。
        """
        return self._stop.is_set()

    def pause(self):
        if self.state != "running":
            return
        self._stop.set()
        self.state = "pausing"
        self.btn.setText("正在暂停…")
        self.btn.setEnabled(False)

    def finish(self, stopped=False):
        """扫描线程结束。`stopped=True` 表示扫描器确认是被暂停中断的。"""
        self._stop.clear()
        self.state = "paused" if stopped else "idle"
        self.btn.setEnabled(True)
        self._paint()

    def _paint(self):
        if self.state == "running":
            self.btn.setText("暂停扫描")
            self.btn.setToolTip("点一下暂停（已经扫到的结果会保留）")
        elif self.state == "paused":
            self.btn.setText("继续扫描")
            self.btn.setToolTip("接着扫（不重复累加）" if self.resumable
                                else "这个扫描不支持从断点续扫，会重新扫一遍")
        elif self.state == "pausing":
            self.btn.setToolTip("正在等后台收工…")
        else:
            self.btn.setText(self.start_text)
            self.btn.setToolTip("")


class Tasks:
    _live = []

    @staticmethod
    def run(parent, fn, on_done, on_fail=None, ctl=None, *a, **kw):
        """跑一个后台任务。`ctl` 传 ScanCtl 时，任务一结束就自动复位按钮状态
        （`stopped=True` 表示扫描器确认是被暂停中断的 → 按钮留在「继续扫描」）。"""
        # 退出流程中不再起新任务：窗口马上销毁，回调只会打到已释放的控件上
        # （延迟触发的 QTimer 会在 closeEvent 之后又拉起一个，让 shutdown 白做）。
        _w = getattr(parent, "win", None)
        if _w is not None and getattr(_w, "_closing", False):
            return None
        t = Task(fn, *a, **kw)
        Tasks._live.append(t)

        def _done(r):
            try:
                on_done(r)
            except RuntimeError as e:
                # ⚠️ 不能完全静默。窗口销毁后回调打到已删控件确实是 RuntimeError，
                # 静默是对的；但**逻辑错误**（reload 重建失败、控件已删）也抛
                # RuntimeError —— 一并吞掉的话，用户看到「点完卸载什么都没发生」，
                # 而开发侧拿不到任何线索。这里至少留一行输出。
                print("[Tasks.run] on_done RuntimeError: %r" % (e,))
            except Exception as e:                          # noqa: BLE001
                print("[Tasks.run] on_done 异常: %r" % (e,))
            finally:
                if ctl is not None:
                    try:
                        ctl.finish(stopped=bool(isinstance(r, dict)
                                                and r.get("stopped")))
                    except RuntimeError:
                        pass
                Tasks._retire(t)

        def _fail(m):
            try:
                if on_fail:
                    on_fail(m)
                else:
                    warn(parent, m)
            except RuntimeError:
                pass  # 同上
            finally:
                if ctl is not None:
                    try:
                        ctl.finish()
                    except RuntimeError:
                        pass
                Tasks._retire(t)

        t.done.connect(_done)
        t.fail.connect(_fail)
        t.start()
        return t

    @staticmethod
    def shutdown(wait_ms=800):
        """退出前收尾：请求所有在跑的任务终止，最多等 `wait_ms` 毫秒。
        """
        import time as _t
        live = list(Tasks._live)
        if not live:
            return
        # ① 先打断信号：断了之后线程即使跑完也不会回调，自然不碰已销毁的控件。
        #    光靠 requestInterruption 没用 —— 扫描类任务（垃圾清理最长 51 秒）
        #    根本不可能在 800ms 内结束，跑完照样 emit。
        for t in live:
            try:
                t.requestInterruption()
            except Exception:
                pass
            for _n in ("done", "fail"):
                try:
                    getattr(t, _n).disconnect()
                except Exception:
                    pass          # 没连接过 / 已断开：正常，不用管
        end = _t.time() + max(0.0, wait_ms) / 1000.0
        for t in live:
            try:
                left = int((end - _t.time()) * 1000)
                if left <= 0:
                    break
                t.wait(left)
            except Exception:
                pass
        # ② ⚠️ **不再 `_live.clear()`**：清掉引用会让 Python GC 回收「还在跑」
        #    的 QThread，销毁 running 线程是 Qt 点名的 UB（"Destroyed while
        #    thread is still running"），退出瞬间 ~7% 的 segfault 就来自这里。
        #    留着引用，进程退出时由 OS 回收 —— 退出瞬间的内存泄漏无所谓。

    @staticmethod
    def _retire(t):
        """任务回调收尾：把「线程已结束」钉死，再让它可被销毁。

        ⚠️ `done` / `fail` 是**在 run() 内部** emit 的，此刻线程还没退出；而
        QThread 的 C++ 对象会在 Python 包装被回收时销毁 —— 若那一瞬间线程仍在
        跑，就是 Qt 点名的 UB（"QThread: Destroyed while thread is still
        running"），轻则告警、重则踩坏堆。这里 `wait()` 等它真的退出（`fn` 早已
        返回，通常毫秒级），`deleteLater()` 让对象在真实事件循环里随即释放。
        ⚠️ 测试 harness 全程 processEvents 驱动，deferred delete 不执行 —— 那只
        多留一个**已退出**的线程对象，无害。
        """
        if t in Tasks._live:
            Tasks._live.remove(t)
        try:
            ok = t.wait(3000)
        except Exception:
            ok = False
        # ③ 线程还在跑（wait 超时）就**不要** deleteLater：删一个 running 的
        #    QThread 是 UB。宁可留个僵尸对象，进程退出时回收。
        if ok:
            try:
                t.deleteLater()
            except Exception:
                pass

    @staticmethod
    def run_cached(parent, key, fn, on_done, on_fail=None, *a, **kw):
        '''会话内只读一次：同一个 key 第二次直接复用上次结果。
        '''
        box = getattr(parent, '_sess', None)
        if box is not None and key in box:
            try:
                on_done(box[key])    # 命中缓存：主线程同步回调，界面不闪加载态
            except RuntimeError:
                pass
            return None

        def _finish(r):
            if box is not None:
                box[key] = r
            on_done(r)
        return Tasks.run(parent, fn, _finish, on_fail, *a, **kw)


def batch_run(page, tasks, label="处理", on_done=None):
    """串行执行一批操作，带「正在 3/8：xxx」进度，完成后回调汇总。
    """
    state = {}
    spin = ProgressSpin(page.win, state, "正在%s…" % label)
    total = len(tasks)

    def work():
        out = []
        for i, (name, fn) in enumerate(tasks, 1):
            state["msg"] = "正在%s %d/%d：%s" % (label, i, total, name)
            try:
                res = fn()
                # ⚠️ 宽容三种返回形状：`(ok, msg)` / `dict{"ok","msg"}` / `bool`。
                # server 里这几套接口风格本来就不统一（`set_service` 返回元组、
                # `set_startup_enabled` 返回 dict），硬解包会
                # 用户批量禁用启动项时就是这么全挂的。
                if isinstance(res, dict):
                    ok, msg = bool(res.get("ok")), res.get("msg") or ""
                elif isinstance(res, tuple):
                    ok = bool(res[0]) if res else False
                    msg = (res[1] if len(res) > 1 else "") or ""
                else:
                    ok, msg = bool(res), ""
            except Exception as e:        # 单条异常也要记进汇总，别整批炸掉
                ok, msg = False, "%s: %s" % (type(e).__name__, e)
            out.append((name, ok, msg))
        return out

    def done(res):
        spin.stop()
        if on_done:
            on_done(res)

    Tasks.run(page, work, done,
              on_fail=lambda m: (spin.stop(), warn(page, "%s失败" % label, m))[1])


def _msg_pair(a, b, default_title):
    """兼容两种调用写法，返回 (标题, 正文)。
    """
    if b is None:
        return default_title, a
    return a, b


def warn(parent, a, b=None):
    title, text = _msg_pair(a, b, "操作失败")
    QMessageBox.warning(parent, str(title), str(text))


def info(parent, a, b=None):
    title, text = _msg_pair(a, b, "提示")
    QMessageBox.information(parent, str(title), str(text))


def confirm(parent, title, text, danger=False):
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setIcon(QMessageBox.Warning if danger else QMessageBox.Question)
    box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
    box.button(QMessageBox.Yes).setText("确定")
    box.button(QMessageBox.No).setText("取消")
    _center_dialog(box)
    ok = box.exec() == QMessageBox.Yes
    # 用完即走：QMessageBox 带 parent，关掉后只是隐藏，C++ 对象会一直挂在
    # 页面子树里，之后每次 setStyleSheet 重抛光整棵树都会扫到它（实测与
    # 「累积状态 + 主题色连切」组合会崩在 setStyleSheet 里，0xC0000005）。
    box.deleteLater()
    return ok


def confirm_ex(parent, title, text, backup_label=None, backup_default=True,
               backup_note="", danger=True):
    """带「是否备份」勾选的确认框。返回 **(是否继续, 是否备份)**。
    ⚠️ 传了 `backup_label` 时**不走** `A.confirm`，会创建真实 QMessageBox ——
    无人值守的测试要么桩 `A.QMessageBox.exec`，要么直接桩 `A.confirm_ex`
    （regress_all 用后者；只桩前者会让从未显示的对话框留在控件树里）。

    """
    if backup_label is None:
        return bool(confirm(parent, title, text, danger=danger)), False
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    body = text + (("\n\n" + backup_note) if backup_note else "")
    box.setText(body)
    box.setIcon(QMessageBox.Warning if danger else QMessageBox.Question)
    box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
    box.button(QMessageBox.Yes).setText("确定")
    box.button(QMessageBox.No).setText("取消")
    cb = QCheckBox(backup_label)
    cb.setChecked(bool(backup_default))
    box.setCheckBox(cb)
    _center_dialog(box)
    ok = box.exec() == QMessageBox.Yes
    # `setCheckBox` 在某些平台/样式下可能没生成勾选框（返回 None），
    # 这时退回 backup_default，别让调用方拿到 None 当布尔用。
    try:
        checked = bool(cb.isChecked())
    except Exception:
        checked = bool(backup_default)
    # 同 confirm()：不把隐藏的模态框留在页面子树里（重抛光整棵树会扫到它）
    box.deleteLater()
    return ok, checked


def _center_dialog(dlg):
    """把对话框移到屏幕正中（多屏时用所在屏幕的可视区域）。"""
    try:
        scr = dlg.screen() or QApplication.primaryScreen()
        if scr is None:
            return
        dlg.adjustSize()
        fg = dlg.frameGeometry()
        fg.moveCenter(scr.availableGeometry().center())
        dlg.move(fg.topLeft())
    except Exception:
        pass


class SafetyConfirmDialog(QDialog):
    """修改系统设置前的安全提示（屏幕正中，列出将被改动的项）。
    """

    def __init__(self, parent, dark, title, summary, items,
                 risky=0, warn_text=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setObjectName("SafetyDialog")
        self.setModal(True)
        self.setMinimumWidth(520)
        self.setWindowFlags(Qt.Dialog | Qt.WindowCloseButtonHint)
        self._ok = False

        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 18)
        v.setSpacing(12)

        head = QHBoxLayout(); head.setSpacing(10)
        icon = QLabel("⚠")
        icon.setObjectName("SdIcon")
        icon.setAlignment(Qt.AlignTop)
        head.addWidget(icon)
        box = QVBoxLayout(); box.setSpacing(4)
        t = QLabel(title)
        t.setObjectName("SdTitle")
        t.setWordWrap(True)
        box.addWidget(t)
        s = QLabel(summary)
        s.setObjectName("SdDesc")
        s.setWordWrap(True)
        box.addWidget(s)
        head.addLayout(box, 1)
        v.addLayout(head)

        if warn_text:
            wn = QLabel(warn_text)
            wn.setObjectName("SdWarn")
            wn.setWordWrap(True)
            v.addWidget(wn)

        # 待改动项清单（限高，超出可滚动）
        if items:
            lb = QLabel("即将修改以下 %d 项：" % len(items))
            lb.setObjectName("SDLabel")
            v.addWidget(lb)
            lst = QListWidget()
            lst.setObjectName("SdList")
            lst.setSelectionMode(QListWidget.NoSelection)
            lst.setFocusPolicy(Qt.NoFocus)
            for it in items:
                lst.addItem(it)
            rows = min(len(items), 7)
            # 行高约 30px（padding 6+6 + 字体行高）：旧公式 26*rows+12 在 4 项时只给
            # 116px → 第 4 项被挤出可视区出现滚动条（2026-12-31 快照回滚确认框实测）。
            lst.setFixedHeight(min(232, 32 * rows + 8))
            v.addWidget(lst)

        if risky:
            rk = QLabel("其中 %d 项为【策略】项，改后 Windows 会显示“某些设置由你的组织管理”。"
                        % risky)
            rk.setObjectName("SdWarn")
            rk.setWordWrap(True)
            v.addWidget(rk)

        self.cb_ack = QCheckBox("我已了解以上改动，并确认继续")
        self.cb_ack.toggled.connect(self._on_ack)
        v.addWidget(self.cb_ack)

        bb = QDialogButtonBox()
        self.btn_ok = bb.addButton("确认修改", QDialogButtonBox.AcceptRole)
        self.btn_cancel = bb.addButton("取消", QDialogButtonBox.RejectRole)
        self.btn_ok.setObjectName("Primary")
        self.btn_ok.setEnabled(False)          # 必须先勾选「我已了解」
        self.btn_ok.clicked.connect(self._accept)
        self.btn_cancel.clicked.connect(self.reject)
        v.addWidget(bb)

        # 屏幕正中显示
        self._center_on_screen()

    def _on_ack(self, on):
        self.btn_ok.setEnabled(bool(on))

    def _accept(self):
        self._ok = True
        self.accept()

    def _center_on_screen(self):
        """在**屏幕正中**弹出（而不是跟随父窗口偏移）。"""
        _center_dialog(self)

    def ok(self):
        return self._ok


def safety_confirm(parent, dark, title, summary, items, risky=0, warn_text=None):
    """在屏幕正中弹出安全提示；返回 True 表示用户已确认。"""
    dlg = SafetyConfirmDialog(parent, dark, title, summary, items,
                              risky=risky, warn_text=warn_text)
    dlg.exec()
    ok = dlg.ok()
    dlg.deleteLater()      # 同 confirm()：不把隐藏的模态框留在控件树里
    return ok


class Page(QWidget):
    title = "页面"

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.loaded = False
        # 会话缓存：一次运行内每份数据只真正读一次。
        # 切页 / 切分类 / 排序 / 搜索一律复用，不再去碰系统；
        # 只有「手动点刷新」和「刚刚做过写操作」才会清掉它（见 reload）。
        self._sess = {}
        # 页面自身承载「纯色底」：QScrollArea 的 viewport 会取容器的背景，
        # 不给这里显式背景就会露出 Qt 默认 palette 的浅灰。
        self.setObjectName("Page")
        self.setAttribute(Qt.WA_StyledBackground, True)

    def sess_invalidate(self, *keys):
        '''让会话缓存失效：不带参数 = 全部失效。'''
        if keys:
            for k in keys:
                self._sess.pop(k, None)
        else:
            self._sess.clear()
    
    def reload(self):
        '''手动刷新 / 写操作之后：丢掉会话缓存，真的重读一遍。
        '''
        self.sess_invalidate()
        self.refresh()
    
    def refresh(self):
        pass

    def load_fail(self, label, what="数据", msg=""):
        """在 `label` 上显示「读取失败：…」并标警示色。

        ⚠️ 项目铁律「**失败 ≠ 没有 / 读不到 ≠ 正常**」。后台读取失败时若静默
        留空，用户看到的是「—」或一张空表，**分不清是「确实没有」还是
        「读不出来」** —— 这个坑犯过好几次（备份列表、计划任务、服务状态）。

        例外只有 **1 秒级轮询**：那里弹提示会变成每秒一次骚扰。那几处已在
        代码里用 `# 刻意静默` 显式标注，审计断言要求「所有静默点都必须有标记」。
        """
        if label is None:
            return
        label.setText("读取失败：%s%s" % (what, ("（%s）" % msg) if msg else ""))
        label.setStyleSheet("color: %s;" % T.get_color("WARN", self.win.dark))

    def first_show(self):
        if not self.loaded:
            self.loaded = True
            self.refresh()

    def on_exit(self):
        """窗口关闭前回调（保存状态用）。"""
        pass




# ---- 行操作 / 文件工具（2026-10-25 拆分第二批）----

def _table_tsv(table, rows=None, header=False):
    """把表格内容转成 TSV（制表符分隔）—— 直接粘进 Excel / 记事本都对得上列。
    """
    cols = table.columnCount()
    lines = []
    if header:
        lines.append("\t".join(
            (table.horizontalHeaderItem(c).text()
             if table.horizontalHeaderItem(c) else "")
            for c in range(cols)))
    for r in (range(table.rowCount()) if rows is None else rows):
        cells = []
        for c in range(cols):
            it = table.item(r, c)
            cells.append((it.text() if it is not None else "").replace("\t", " "))
        lines.append("\t".join(cells))
    return "\n".join(lines)


def export_table_csv(table, default_name="table.csv"):
    """通用「导出 CSV」：表头 + 全部行 → CSV（utf-8-sig，Excel 双击直开）。

    挂在右键菜单上，所有 make_table 的表格都自动获得导出能力（B6）。
    """
    from PySide6.QtWidgets import QFileDialog
    if table.rowCount() == 0:
        info(table.window(), "表格还没有数据，先扫描 / 刷新再导出。")
        return
    path, _ = QFileDialog.getSaveFileName(
        table.window(), "导出 CSV", default_name, "CSV 文件 (*.csv)")
    if not path:
        return
    import csv as _csv
    try:
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = _csv.writer(f)
            w.writerow([table.horizontalHeaderItem(c).text()
                        if table.horizontalHeaderItem(c) else ""
                        for c in range(table.columnCount())])
            for r in range(table.rowCount()):
                w.writerow([(table.item(r, c).text() if table.item(r, c) else "")
                            .replace("\n", " ")
                            for c in range(table.columnCount())])
        info(table.window(), "已导出 %d 行到：\n%s" % (table.rowCount(), path))
    except OSError as e:
        warn(table.window(), "导出失败：%s" % e)


def _show_row_detail(table, row):
    """通用「本行全部字段」窗口：列名 → 文本，外加 UserRole 里藏的原始数据。

    这样 34 个表格（进程 / 服务 / 启动项 / 驱动 / 网络连接 …）都自动获得
    「右键看这一行到底是什么」的能力，各页不用各写一套详情窗。
    """
    from PySide6.QtWidgets import (QDialog, QVBoxLayout, QFormLayout, QLabel,
                                   QHBoxLayout, QPushButton, QScrollArea, QWidget)
    try:
        n = table.columnCount()
    except RuntimeError:
        return
    rows = []
    hdr = table.horizontalHeader()
    for c in range(n):
        hid = table.isColumnHidden(c)
        try:
            title = (table.horizontalHeaderItem(c).text()
                     if table.horizontalHeaderItem(c) else "第 %d 列" % (c + 1))
        except Exception:                                    # noqa: BLE001
            title = "第 %d 列" % (c + 1)
        it = table.item(row, c)
        val = it.text() if it is not None else ""
        if it is not None:
            raw = it.data(Qt.UserRole)
            if isinstance(raw, dict) and raw:
                extra = "  ".join("%s=%s" % (k, raw.get(k))
                                  for k in list(raw)[:8]
                                  if raw.get(k) not in (None, ""))
                if extra:
                    val = ("%s\n%s" % (val, extra)).strip()
        rows.append((title + ("（已隐藏）" if hid else ""), val or "\u2014"))

    dlg = QDialog(table.window())
    dlg.setWindowTitle("本行全部字段")
    dlg.resize(680, 520)
    outer = QVBoxLayout(dlg)
    outer.setContentsMargins(16, 14, 16, 12)
    outer.setSpacing(8)
    scroll = QScrollArea(dlg)
    scroll.setWidgetResizable(True)
    inner = QWidget()
    form = QFormLayout(inner)
    form.setLabelAlignment(Qt.AlignRight | Qt.AlignTop)
    form.setHorizontalSpacing(14)
    form.setVerticalSpacing(7)
    for k, v in rows:
        lk = QLabel(k)
        lk.setStyleSheet("color:gray;")
        lv = QLabel(str(v))
        lv.setWordWrap(True)
        lv.setTextInteractionFlags(Qt.TextSelectableByMouse)
        form.addRow(lk, lv)
    scroll.setWidget(inner)
    outer.addWidget(scroll, 1)
    bb = QHBoxLayout()
    bb.addStretch(1)
    b_copy = QPushButton("复制全部")
    _txt = chr(10).join("%s: %s" % (k, v) for k, v in rows)

    def _cp():
        QApplication.clipboard().setText(_txt)
    b_copy.clicked.connect(_cp)
    bb.addWidget(b_copy)
    b_close = QPushButton("关闭")
    b_close.clicked.connect(dlg.accept)
    bb.addWidget(b_close)
    outer.addLayout(bb)
    dlg.exec()
    dlg.deleteLater()


def _row_reveal_path(table, pos):
    """当前右键行的可定位路径（没有注册器 / 行无效时返回 ""）。

    ⚠️ 这个函数原来只在 app.py 里有定义，而 `_row_menu` 是搬到 ui_base 的 ——
    拆分时漏搬这一个，结果 `_row_menu` 一进来就 NameError，
    **全站 34 个表格的右键菜单都弹不出来**（软件页最明显，因为它的菜单项最多）。
    """
    try:
        getter = _REVEAL_GETTERS.get(table)
        if getter is None:
            return ""
        row = table.rowAt(pos.y())
        if row < 0:
            return ""
        return getter(table, row) or ""
    except Exception:                                        # noqa: BLE001
        return ""


def _row_menu(table, pos):
    """内容区右键：只放「对这一行做什么」。
    """
    reveal = _row_reveal_path(table, pos)
    dark = bool(getattr(table.window(), "dark", False))
    m = QMenu(table)
    style_menu(m, dark)

    builder = _ROW_MENUS.get(table)
    row = table.rowAt(pos.y())
    if builder is not None and row >= 0:
        try:
            builder(m, table, row)
        except Exception:
            pass
    a_rev = a_copy = None
    if table not in _ROW_MENUS_FULL:              # 页面自己给全了菜单就不追加通用项
        reveal = _row_reveal_path(table, pos)
        if m.actions():
            m.addSeparator()
        a_rev = m.addAction("定位文件夹")
        a_rev.setEnabled(bool(reveal))
        a_copy = m.addAction("复制路径")
        a_copy.setEnabled(bool(reveal))
    # 复制表格内容：与路径无关，**任何表格都有**（34 个表全受益）
    if m.actions():
        m.addSeparator()
    a_row = m.addAction("复制选中行")
    _sel = table.selectionModel()
    a_row.setEnabled(bool(_sel and _sel.selectedRows()))
    a_all = m.addAction("复制整表（含表头）")
    a_all.setEnabled(table.rowCount() > 0)
    a_export = m.addAction("导出 CSV…")
    a_export.setEnabled(table.rowCount() > 0)
    # 通用「本行全部字段」：任何表格都能看这一行到底有哪些值（含隐藏的 UserRole 数据）。
    # 一次覆盖全部 34 个表 —— 各页不必再自己写详情窗。
    a_det = m.addAction("查看本行全部字段…")
    a_det.setEnabled(row >= 0)
    if not m.actions():
        return                                   # 没有可做的动作就不弹空菜单

    act = m.exec(table.viewport().mapToGlobal(pos))
    if act is None:
        return
    if act is a_det:
        _show_row_detail(table, row)
        return
    if act is a_row:
        copy_text(_table_tsv(table, sorted({i.row() for i in _sel.selectedRows()})))
    elif act is a_all:
        copy_text(_table_tsv(table, header=True))
    elif act is a_export:
        export_table_csv(table)
    elif act is a_rev:
        reveal = _row_reveal_path(table, pos)
        if not reveal_in_explorer(reveal):
            info(table.window(), "找不到该路径（可能已被删除）：\n%s" % reveal)
    elif act is a_copy:
        copy_text(_row_reveal_path(table, pos))


def attach_reveal(table, getter):
    """给表格注册「行 → 路径」解析器（getter(table, row) -> str | None）。"""
    _REVEAL_GETTERS[table] = getter


def attach_row_menu(table, builder, standalone=False):
    """给表格注册内容区右键的动作：builder(menu, table, row)。
    """
    _ROW_MENUS[table] = builder
    if standalone:
        _ROW_MENUS_FULL.add(table)
    else:
        _ROW_MENUS_FULL.discard(table)


def _shell_select(path):
    """用 Shell API `SHOpenFolderAndSelectItems` 在资源管理器里选中目标。
    """
    try:
        import ctypes
        # SHParseDisplayName 不认正斜杠（返回 E_INVALIDARG），统一成反斜杠
        path = os.path.normpath(path)
        shell32 = ctypes.windll.shell32
        ole32 = ctypes.windll.ole32
        try:
            ole32.CoInitialize(None)        # 主线程通常已初始化，重复调用无害
        except Exception:
            pass
        pidl = ctypes.c_void_p()
        if shell32.SHParseDisplayName(ctypes.c_wchar_p(path), None,
                                      ctypes.byref(pidl), 0, None) != 0:
            return False
        try:
            return shell32.SHOpenFolderAndSelectItems(pidl, 0, None, 0) == 0
        finally:
            shell32.ILFree(pidl)
    except Exception:
        return False


def _explorer_select(path):
    """定位文件/目录（单独成函数：测试可安全打桩）。
    """
    if _shell_select(path):
        return
    try:
        subprocess.Popen('explorer /select,"%s"' % path)
    except Exception:
        pass


def reveal_in_explorer(path):
    """在资源管理器里定位文件/目录（目录 → 打开其父目录并高亮它）。
    """
    try:
        p = os.path.abspath(os.path.expandvars((path or "").strip().strip('"')))
    except Exception:
        p = ""
    if p and os.path.exists(p):
        _explorer_select(p)
        return True
    parent = os.path.dirname(p) if p else ""
    if parent and os.path.isdir(parent):
        _explorer_select(parent)
        return True
    return False


def copy_text(text):
    QApplication.clipboard().setText(text or "")


def open_with_default(target):
    """用系统默认程序打开（.msc / .exe / 文件夹都能），失败返回 False。"""
    try:
        os.startfile(target)                 # noqa: S606  Windows 专有
        return True
    except Exception:
        return False


def _shell_exec(verb, path):
    """`ShellExecuteW` 的薄封装。
    """
    import ctypes
    r = ctypes.windll.shell32.ShellExecuteW(None, verb, path, None, None, 1)
    return int(r) > 32


def exe_path_for_startup():
    """Path used for startup entry. PyInstaller onefile -> sys.executable."""
    if getattr(sys, "frozen", False):
        return sys.executable
    return os.path.abspath(sys.argv[0])




def shell_verb(path, verb):
    """用 Shell 的原生谓词做事（copy / cut / delete / properties …）。
    """
    if not path or not os.path.exists(path):
        return False
    try:
        return _shell_exec(verb, path)
    except Exception:
        return False


def open_terminal(path, kind="cmd"):
    """在 path 所在目录打开**系统自带**的终端（cmd / PowerShell）。

    ⚠️ 不能带 CREATE_NO_WINDOW —— 那样会起一个没有窗口的 cmd，
    等于什么都没发生（用户看不到任何东西）。
    """
    d = path if os.path.isdir(path) else os.path.dirname(path)
    if not d or not os.path.isdir(d):
        return False
    try:
        if kind == "ps":
            subprocess.Popen(["powershell", "-NoExit", "-Command",
                              "Set-Location -LiteralPath '%s'"
                              % d.replace("'", "''")])
        else:
            subprocess.Popen(["cmd", "/k", "cd", "/d", d])
        return True
    except Exception:
        return False


def create_shortcut_on_desktop(path):
    """在桌面建一个快捷方式（.lnk，走系统的 WScript.Shell）。返回 (ok, 说明)。"""
    if not path or not os.path.exists(path):
        return False, "路径不存在（可能已被移动或删除）"
    desktop = S.known_folder("desktop") or os.path.join(os.path.expanduser("~"),
                                                        "Desktop")
    if not os.path.isdir(desktop):
        return False, "找不到桌面目录：%s" % desktop
    base = os.path.basename(path.rstrip("\\/")) or "快捷方式"
    lnk = os.path.join(desktop, base + " - 快捷方式.lnk")
    if os.path.exists(lnk):
        return False, "桌面上已有同名快捷方式：%s" % os.path.basename(lnk)
    script = ("$w = New-Object -ComObject WScript.Shell;"
              "$s = $w.CreateShortcut('%s');"
              "$s.TargetPath = '%s';$s.Save()"
              % (lnk.replace("'", "''"), path.replace("'", "''")))
    rc, out = S.ps("$ErrorActionPreference='Stop';" + script, timeout=40)
    if rc == 0 and os.path.exists(lnk):
        return True, lnk
    return False, (out or "").strip().splitlines()[0][:120] if out else "创建失败"


def rename_path(win, path):
    """重命名（等同资源管理器按 F2）。

    ⚠️ 同名已存在时**直接拒绝**，不弹「要不要覆盖」—— 覆盖别人的文件是不可逆的，
    而这个入口不值得冒那个险。
    """
    if not os.path.exists(path):
        return warn(win, "找不到该路径", path)
    old = os.path.basename(path.rstrip("\\/"))
    new, ok = QInputDialog.getText(win, "重命名", "新名称：",
                                   QLineEdit.Normal, old)
    new = (new or "").strip()
    if not ok or not new or new == old:
        return
    if any(c in new for c in '\\/:*?"<>|'):
        return warn(win, "名称里有非法字符", '不能包含 \\ / : * ? " < > |')
    tgt = os.path.join(os.path.dirname(path.rstrip("\\/")), new)
    if os.path.exists(tgt):
        return warn(win, "同名已存在，未改动",
                    "目标位置已经有叫「%s」的东西了。换个名字，或先处理掉那个。"
                    % new)
    try:
        os.rename(path, tgt)
    except OSError as e:
        return warn(win, "重命名失败", str(e)[:160])
    info(win, "已重命名为「%s」" % new,
         "列表里还是**上次扫描时**的数据，重新扫描后才会反映这次改名。")


def _shell_guard(win, ok, what):
    """给「复制 / 剪切」这类由系统接管的动作补一句失败提示。
    所以失败必须自己喊出来。

    """
    if not ok:
        warn(win, "%s 失败" % what,
             "系统没有接受这个操作（可能是文件已被占用或权限不足）。")


def _shortcut_ui(win, path):
    ok, note = create_shortcut_on_desktop(path)
    if ok:
        info(win, "已在桌面创建快捷方式", note)
    else:
        warn(win, "创建快捷方式失败", note)


def _delete_ui(win, path, name, is_dir):
    """删除到回收站。**必须二次确认**（本项目铁律：不可逆操作先确认再动手）。
    """
    if not confirm(win, "删除到回收站",
                   "即将把%s「%s」移到回收站。\n\n"
                   "系统随后还会再确认一次。回收站清空后就真的没了，"
                   "确认要删除吗？" % ("文件夹" if is_dir else "文件", name),
                   danger=True):
        return
    if not shell_verb(path, "delete"):
        warn(win, "删除失败", "系统没有接受这个操作（可能已只读或权限不足）。")


def open_folder_of(path):
    """打开 path 所在的文件夹（路径不存在时退回它的父目录）。"""
    return reveal_in_explorer(path)


def file_icon(path):
    """按可执行文件路径取系统图标（带缓存）。路径无效时返回 None。"""
    key = (path or "").strip().lower()
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    icon = None
    if key and os.path.exists(path):
        try:
            from PySide6.QtWidgets import QFileIconProvider
            icon = QFileIconProvider().icon(QFileInfo(path))
        except Exception:
            icon = None
    _ICON_CACHE[key] = icon
    return icon


def exe_from_cmd(cmd):
    """从命令行里提取可执行文件路径（取不到返回 ''）。"""
    c = (cmd or "").strip()
    if not c:
        return ""
    if c.startswith('"'):
        end = c.find('"', 1)
        p = c[1:end] if end > 0 else c.strip('"')
    else:
        p = c.split(" ")[0]
    p = os.path.expandvars(p).strip().strip('"')
    return p if os.path.isfile(p) else ""





_REVEAL_GETTERS = weakref.WeakKeyDictionary()
_ROW_MENUS = weakref.WeakKeyDictionary()
_ROW_MENUS_FULL = weakref.WeakSet()


_KV_FONT_STEPS = (13, 12, 11, 10)


# ---- 字体/命名工具（2026-10-25 拆分恢复）----

_KV_FONT_STEPS = (13, 12, 11, 10)
_KV_KEEP_WORDS = ("laptop", "super", "ti", "xt", "max-q", "studio", "duo")


def fit_labels(root):
    """递归修正 root 下所有 QLabel 的最小高度（wordWrap 用富文本精确测量）。"""
    if root is None:
        return
    for lb in root.findChildren(QLabel):
        try:
            txt = lb.text()
            if not txt:
                continue
            fm = lb.fontMetrics()
            if lb.wordWrap():
                w = lb.width() if lb.width() > 0 else lb.sizeHint().width()
                w = max(40, w)
                need = _rich_text_height(lb, w)
                if need <= 0:
                    need = fm.height() * (txt.count("\n") + 1) + 2
                # 上限保护：避免极端宽度下高度估算过大
                max_h = fm.height() * (txt.count("\n") + 14) + 6
                need = min(need, max_h)
            else:
                need = fm.height() * (txt.count("\n") + 1) + 2
            if lb.minimumHeight() < need:
                lb.setMinimumHeight(need)
            # 单行不换行文本还需保证最小宽度，避免被压扁省略。
            # 用 sizeHint（含 QSS padding，如 Pill 的左右 11px 内边距）而不是裸字宽：
            # 之前按字宽算，Pill 会被压到比文字还窄 → 显示「良…」或被裁。
            if not lb.wordWrap() and "\n" not in txt:
                need_w = fm.horizontalAdvance(txt) + 2
                try:
                    need_w = max(need_w, lb.sizeHint().width())
                except Exception:
                    pass
                if lb.minimumWidth() < need_w:
                    lb.setMinimumWidth(need_w)
            lb.updateGeometry()
        except Exception:
            pass
    # 按钮：文字不能被压得比 sizeHint 还窄（否则「应用到该计划」这类按钮文字被裁）。
    # 复选框 / 单选框文字一般较长，跳过（它们在窄屏应允许被压缩或换行）。
    for b in root.findChildren(QAbstractButton):
        try:
            if isinstance(b, QCheckBox):
                continue
            t = b.text() if hasattr(b, "text") else ""
            if not t:
                continue
            need_w = b.sizeHint().width()
            if b.minimumWidth() < need_w:
                b.setMinimumWidth(need_w)
            b.updateGeometry()
        except Exception:
            pass


def fit_wrap_height(lb):
    """动态改过文字的自动换行 QLabel：按当前宽度重算最小高度，防文字被裁。

    fit_labels() 只在页面首次构建 / 换肤时跑；概览页的「内存占用 …」「Top3 进程」
    每秒改文字，文字从 1 行变 2 行时最小高度仍是 1 行 → 第二行被切掉。
    """
    if lb is None:
        return
    try:
        lb.setMinimumHeight(0)
        w = lb.width()
        if w > 1:
            need = lb.heightForWidth(w)
            if need > 0:
                lb.setMinimumHeight(need)
        lb.updateGeometry()
    except Exception:
        pass


def elide_keep_words(text, fm, avail, keep=_KV_KEEP_WORDS):
    """按**整词**省略，绝不砍掉 Laptop / Super / Ti 这类版本词。
    """
    s = " ".join((text or "").split())
    if not s or fm.horizontalAdvance(s) <= avail:
        return s
    words = s.split(" ")
    while len(words) > 1:
        if words[-1].lower() in keep:            # 版本词：不许丢
            break
        words.pop()
        cand = " ".join(words)
        if fm.horizontalAdvance(cand) <= avail:
            return cand
    cand = " ".join(words)
    if fm.horizontalAdvance(cand) <= avail:
        return cand
    # 兜底：中部省略，保住结尾的版本词（ElideRight 会把 "Laptop" 砍成 "Lap…"）
    return fm.elidedText(cand, Qt.ElideMiddle, max(24, avail))


def fit_kv_text(lb, text, steps=_KV_FONT_STEPS):
    """把长硬件名塞进窄值列：完整显示 → 逐级缩字号 → 按整词省略。

    根因（用户反馈「名称必须显示完整，不要缩写」）：右栏的值标签原来只分到一半
    剩余宽度（构造时 `addStretch(1)` 与标签同权重），1080 窗口下只有 ~87px，
    「RTX 3050 Laptop GPU」必然被裁；上一版干脆在 ui_kit 里把 Laptop 缩成 L。
    现在：值列拿满整行剩余宽度 → 放不下先缩字号（13 → 12 → 11 → 10px，仍可读）
    → 最后才按整词省略。全名始终在 tooltip 里。
    """
    if lb is None:
        return
    full = text or ""
    if not full:                          # 空值：保持现状（别清掉已有文本 / tooltip）
        return
    lb.setToolTip(full)
    # 放开 fit_labels() 写的最小宽度：那是按「上一次的文本」算的，不放开的话右栏
    # 就被钉在最宽那一档，窄窗口压不下来。宽度由本函数自己控（超宽先缩字号）。
    if lb.minimumWidth() > 0:
        lb.setMinimumWidth(0)
    if lb.width() <= 1:
        # 还没走过一次布局（宽度为 0）：先按原字号显示全名，
        # OverviewPage.resizeEvent → _refit_si_rows 会按真实宽度再校一次。
        lb.setStyleSheet("")
        lb.setText(full)
        return
    avail = max(60, lb.width() - 4)      # 去掉两侧余量（对齐后右边缘要留一点）
    try:
        base = QFont(lb.font())
    except (RuntimeError, TypeError):
        lb.setText(full)
        return
    last = steps[-1]
    for px in steps:
        fnt = QFont(base)
        fnt.setPixelSize(int(px))
        fm = QFontMetrics(fnt)
        if fm.horizontalAdvance(full) <= avail or px == last:
            lb.setStyleSheet("font-size: %dpx;" % int(px))
            lb.setText(elide_keep_words(full, fm, avail))
            return


def plain_name(text):
    """把用户可能粘进来的富文本标记去掉，只留纯文本名字。

    ⚠️ 输入框旁边的预览是 `lb_preview`，那里用 `<b>…</b>` 做加粗。如果用户
    （或复制粘贴）把预览里的文本原样填回输入框，尖括号会**原样写进注册表**，
    设备管理器 / 任务管理器就会显示 `<b>NVIDIA …</b>` 这种带符号的字面。
    这里统一清洗一次，HTML 实体（&amp; 等）也还原。
    """
    t = _GPU_TAG_RE.sub("", text or "")
    if "&" in t:
        for a, b in (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'),
                     ("&#39;", "'"), ("&nbsp;", " "), ("&amp;", "&")):
            t = t.replace(a, b)
    return " ".join(t.split()).strip()


_GPU_TAG_RE = re.compile(r"<[^>]+>")
_ICON_CACHE = {}


HELP_CPU = (
    "① CPU 实时状态 —— 每颗核心的占用率与频率，每秒刷新，只读不改。\n"
    "② 大小核调度 —— 先在下面的进程表里选中一个进程（可先搜索名字），再点「绑到 P 核 / "
    "E 核 / 全核」：绑定后该进程只跑在指定核心上，适合把游戏钉在 P 核、把后台压在 E 核。\n"
    "③ 调度增强 —— 勾选任意核心组合后点「应用到选中进程」；勾上「强亲和」会同时作用于该进程"
    "的所有线程；再往下还能单独调内存 / IO 优先级、释放工作集。\n"
    "④ 电源计划（高性能 / 节能 / 处理器最小最大状态 / EPP）已移到左侧「电源管理」页。"
)


def _friendly_net_err(m):
    """把底层异常翻译成一句人话（打包版少东西时尤其需要）。"""
    s = str(m)
    if "DLL load failed" in s or "_ssl" in s:
        return ("程序缺少 HTTPS 组件（%s）。\n\n"
                "打包版出现这条，通常是构建时误删了 OpenSSL 动态库；"
                "请换用最新版 exe，或直接用源码运行。" % s)
    return s

def notice_html(text, kind="info", on_link=None):
    """像 `notice()` 一样，但支持**可点击的 `<a href>`**。
    """
    lb = notice(text, kind)
    lb.setTextInteractionFlags(Qt.TextBrowserInteraction)
    lb.setCursor(Qt.PointingHandCursor)
    if on_link is not None:
        lb.linkActivated.connect(on_link)
    return lb

DETAIL_ROWS = (("cpu", "处理器"), ("board", "主板"), ("mem", "内存"),
               ("gpu", "显卡"), ("mon", "显示器"), ("disk", "磁盘"),
               ("sound", "声卡"), ("net", "网卡"))



CAT_NAME = {"system": "系统", "personal": "个性化", "privacy": "隐私和安全性",
            "security": "安全防护", "network": "网络和 Internet",
            "update": "Windows 更新", "gaming": "游戏", "apps": "应用",
            "explorer": "资源管理器", "input": "输入与键盘",
            "performance": "性能优化", "edge": "Edge 浏览器",
            "appperm": "应用权限", "cortana": "Cortana 与搜索"}

CAT_ICON = {"system": "⚙", "personal": "🎨", "privacy": "🛡", "security": "🔒",
            "network": "🌍", "update": "🔄", "gaming": "🎮", "apps": "📦",
            "explorer": "📁", "input": "⌨", "performance": "⚡", "edge": "🌐",
            "appperm": "🔐", "cortana": "🔍"}



def _profile_reg_count(tree):
    """配置文件案里「注册表状态」有多少个键（含根）。用于给用户报个数。"""
    if not isinstance(tree, dict) or not tree:
        return 0
    n, stack = 0, [tree]
    while stack and n < 100000:
        node = stack.pop()
        n += 1
        stack += [v for v in ((node or {}).get("k") or {}).values()
                  if isinstance(v, dict)]
    return n



# ---- 一次性上提（tools/hoist_all.py）----

def native_file_menu(menu, path, win):
    """把「纯原生」的文件 / 文件夹动作加进 `menu`（就地连好处理函数）。
    """
    exists = bool(path) and os.path.exists(path)
    is_dir = exists and os.path.isdir(path)
    name = os.path.basename(path.rstrip("\\/")) or path

    def add(label, fn, enabled=True):
        a = menu.addAction(label)
        a.setEnabled(bool(enabled))
        a.triggered.connect(fn)
        return a

    add("打开", lambda: open_with_default(path), exists)
    add("在资源管理器中定位", lambda: reveal_in_explorer(path) or
        info(win, "找不到该路径（可能已被删除）", path), exists)
    menu.addSeparator()
    add("复制完整路径", lambda: copy_text(path), exists)
    add("复制名称", lambda: copy_text(name), exists)
    menu.addSeparator()
    add("复制", lambda: _shell_guard(win, shell_verb(path, "copy"), "复制"), exists)
    add("剪切", lambda: _shell_guard(win, shell_verb(path, "cut"), "剪切"), exists)
    add("创建快捷方式到桌面", lambda: _shortcut_ui(win, path), exists)
    menu.addSeparator()
    add("重命名…", lambda: rename_path(win, path), exists)
    add("删除（移到回收站）…", lambda: _delete_ui(win, path, name, is_dir), exists)
    menu.addSeparator()
    add("在此打开命令提示符", lambda: open_terminal(path, "cmd"), is_dir)
    add("在此打开 PowerShell", lambda: open_terminal(path, "ps"), is_dir)
    menu.addSeparator()
    add("属性", lambda: show_file_properties(path), exists)

def open_power_control(plan_settings_page=True):
    """打开控制面板的电源计划界面。
    """
    arg = "powercfg.cpl,,1" if plan_settings_page else "powercfg.cpl"
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "control.exe")
    for cmd in ([exe, arg], ["control", arg]):
        try:
            subprocess.Popen(cmd)
            return True
        except Exception:
            continue
    return False

def set_startup(enable):
    """Add/remove HKCU Run key for this executable."""
    try:
        import winreg
        key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
            if enable:
                winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ,
                                  '"%s"' % exe_path_for_startup())
            else:
                try:
                    winreg.DeleteValue(k, APP_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception as e:
        return False

def show_file_properties(path):
    """弹出文件的「属性」对话框（ShellExecute 的 properties 谓词）。"""
    if not path or not os.path.exists(path):
        return False
    return _shell_exec("properties", path)


# 系统信息探测：分辨率 / DPI 缩放 / 系统字号
def probe_system_info(app=None):
    """读取系统缩放相关信息，供启动窗口展示并决定窗口尺寸与字号。
    """
    import ctypes
    dpi = 96
    # 首选 GetDpiForSystem（与系统「缩放」设置一致）
    try:
        _u32 = ctypes.windll.user32
        _u32.GetDpiForSystem.restype = ctypes.c_uint
        dpi = int(_u32.GetDpiForSystem())
    except Exception:
        try:
            # ⚠️ HDC 是 64 位句柄，必须显式 argtypes/restype（c_void_p），
            # 否则被按 c_int 截断：GetDeviceCaps 拿截断句柄读 DC → 可能访问冲突。
            _u32 = ctypes.windll.user32
            _g32 = ctypes.windll.gdi32
            _u32.GetDC.argtypes = [ctypes.c_void_p]
            _u32.GetDC.restype = ctypes.c_void_p
            _u32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            _u32.ReleaseDC.restype = ctypes.c_int
            _g32.GetDeviceCaps.argtypes = [ctypes.c_void_p, ctypes.c_int]
            _g32.GetDeviceCaps.restype = ctypes.c_int
            hdc = _u32.GetDC(0)
            dpi = int(_g32.GetDeviceCaps(hdc, 88))  # LOGPIXELSX
            _u32.ReleaseDC(0, hdc)
        except Exception:
            dpi = 96
    if dpi <= 0:
        dpi = 96

    scale = dpi / 96.0

    # 分辨率（优先用 Qt，逻辑像素 × dpr 得到物理像素）
    sw = sh = aw = ah = 0
    try:
        scr = QApplication.primaryScreen()
        if scr is not None:
            dpr = scr.devicePixelRatio() or scale
            g, a = scr.geometry(), scr.availableGeometry()
            sw, sh = int(g.width() * dpr), int(g.height() * dpr)
            aw, ah = int(a.width() * dpr), int(a.height() * dpr)
    except Exception:
        pass
    if sw <= 0 or sh <= 0:
        try:
            sw = ctypes.windll.user32.GetSystemMetrics(0)
            sh = ctypes.windll.user32.GetSystemMetrics(1)
            aw, ah = sw, sh
        except Exception:
            sw, sh, aw, ah = 1920, 1080, 1920, 1040

    # 系统 UI 字体磅值（展示用）
    sys_font_pt = 9.0
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Control Panel\Desktop\WindowMetrics", 0,
                            winreg.KEY_READ) as k:
            v, _ = winreg.QueryValueEx(k, "CaptionFont")
            sys_font_pt = abs(int(v[0])) / 20.0
    except Exception:
        pass

    # 基准字号：13px。QSS px 是逻辑像素，Qt 渲染时已按系统缩放(dpr)自动放大物理尺寸，
    # 这里**不能**再乘 scale —— 否则高缩放屏上字号双重放大（画面整体偏大的根因之一）
    font_base = 13.0

    return {"screen_w": sw, "screen_h": sh, "avail_w": aw or sw, "avail_h": ah or sh,
            "dpi": dpi, "scale": round(scale, 2),
            "font_base": round(font_base, 2), "sys_font_pt": round(sys_font_pt, 2)}


# 启动加载窗口（与主窗口同尺寸，避免出现后跳变）
