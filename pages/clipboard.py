# -*- coding: utf-8 -*-
"""剪贴板历史页面（独立页）。

AddClipboardFormatListener（Win32 标准窗口消息，非 hook / 非注入）+ nativeEvent
拦 WM_CLIPBOARDUPDATE。页面构造后注册监听，程序关闭 HWND 销毁即自动失效。
"""

import ctypes
import ctypes.wintypes as wt
import re
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QSpinBox,
                               QComboBox,
                               QApplication)

import theme as T
from ui_base import Page, warn, info, confirm
from ui_kit import btn, card, notice
from services.clipboard import (add_format_listener, remove_format_listener,
                                ClipboardStore, WM_CLIPBOARDUPDATE)


def _clip_kind(text):
    """剪贴板条目类型（C8 筛选口径）：url / path / long / text。"""
    t = (text or "").strip()
    if not t:
        return ""
    if re.match(r"^(https?|ftp)://", t, re.I):
        return "url"
    if re.match(r"^[A-Za-z]:[\\/]", t) or t.startswith("\\\\"):
        return "path"
    if len(t) > 160 or "\n" in t:
        return "long"
    return "text"


class ClipboardPage(Page):
    title = "剪贴板历史"

    def __init__(self, win):
        super().__init__(win)
        self.store = ClipboardStore()
        self.store.load()
        self._hwnd = None
        # 高频复制防抖：200ms 内的多次复制只刷一次列表（push 已落盘，不丢数据）
        self._fill_timer = QTimer(self)
        self._fill_timer.setSingleShot(True)
        self._fill_timer.setInterval(200)
        self._fill_timer.timeout.connect(self._fill)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        f1, v1 = card("剪贴板历史")
        bar = QHBoxLayout()
        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("搜索历史内容…")
        self.ed_search.textChanged.connect(self._fill)
        bar.addWidget(self.ed_search, 1)
        bar.addWidget(QLabel("类型"))
        self.cmb_type = QComboBox()
        for _lab, _key in (("全部", ""), ("网址", "url"), ("路径", "path"),
                           ("长文本", "long")):
            self.cmb_type.addItem(_lab, _key)
        self.cmb_type.currentIndexChanged.connect(self._fill)
        bar.addWidget(self.cmb_type)
        bar.addWidget(QLabel("条数上限"))
        self.sp_limit = QSpinBox()
        self.sp_limit.setRange(10, 1000)
        self.sp_limit.setValue(self.store.limit)
        self.sp_limit.valueChanged.connect(self._limit_changed)
        bar.addWidget(self.sp_limit)
        bar.addWidget(btn("清空全部", "Danger", on_click=self._clear_all))
        v1.addLayout(bar)

        self.listw = QListWidget()
        self.listw.itemDoubleClicked.connect(self._on_double)
        v1.addWidget(self.listw, 1)

        hint = QHBoxLayout()
        self.lb_status = QLabel("进入本页后开始记录，程序关闭即停止…")
        self.lb_status.setObjectName("Muted")
        hint.addWidget(self.lb_status)
        hint.addStretch(1)
        hint.addWidget(btn("固定/取消固定", on_click=self._toggle_pin))
        hint.addWidget(btn("删除所选", on_click=self._delete_sel))
        hint.addWidget(btn("回填到剪贴板", "Primary", on_click=self._fill_back))
        v1.addLayout(hint)
        root.addWidget(f1, 1)
        root.addWidget(notice(
            "历史仅存本机、靠手动清空；进入本页才开始记录，关闭程序即停止。", "warn"))

        self._fill()
        self._register()

    # ---------- 监听 ----------
    def _register(self):
        """强制创建原生 HWND 并注册剪贴板格式监听器。"""
        self.setAttribute(Qt.WA_NativeWindow, True)
        try:
            hwnd = int(self.winId())
        except Exception:
            hwnd = 0
        self._hwnd = hwnd
        ok = bool(hwnd) and add_format_listener(hwnd)
        if ok:
            self.lb_status.setText("监听中…（程序关闭即停止）")
            self.lb_status.setStyleSheet("")
        else:
            self.lb_status.setText("监听注册失败，仅手动回填可用")
            self.lb_status.setStyleSheet("color: %s;" % T.get_color("WARN", self.win.dark))

    def nativeEvent(self, eventType, message):
        """拦截 WM_CLIPBOARDUPDATE（0x031D）。"""
        try:
            et = bytes(eventType)
            if et not in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                return False, 0
            msg = wt.MSG.from_address(int(message))
            if msg.message == WM_CLIPBOARDUPDATE:
                self._on_clipboard_changed()
        except Exception:
            pass
        return False, 0

    def _on_clipboard_changed(self):
        try:
            text = QApplication.clipboard().text()
            if text:
                self.store.push(text)
                # 防抖：高频连续复制只刷新一次列表（数据已写进 store）
                self._fill_timer.start()
        except Exception:
            pass

    # ---------- 渲染 / 动作 ----------
    def _fill(self, *_a):
        if not hasattr(self, "listw"):
            return
        q = (self.ed_search.text() or "").strip().lower()
        entries = list(self.store.entries)
        kind = self.cmb_type.currentData() if hasattr(self, "cmb_type") else ""
        if kind:
            entries = [e for e in entries
                       if _clip_kind(e.get("text") or "") == kind]
        pinned = [e for e in entries if e.get("pin")]
        unpinned = [e for e in entries if not e.get("pin")]
        if q:
            pinned = [e for e in pinned if q in (e.get("text") or "").lower()]
            unpinned = [e for e in unpinned if q in (e.get("text") or "").lower()]
        self.listw.blockSignals(True)
        self.listw.clear()
        for e in pinned + unpinned:
            text = e.get("text") or ""
            preview = text.replace("\n", " ")[:120]
            ts = time.strftime("%H:%M:%S", time.localtime(e.get("ts") or 0))
            label = ("⭐ " if e.get("pin") else "") + "%s  %s" % (ts, preview)
            it = QListWidgetItem(label)
            it.setData(Qt.UserRole, self.store.entries.index(e))
            it.setToolTip(text)
            self.listw.addItem(it)
        self.listw.blockSignals(False)

    def _limit_changed(self, v):
        self.store.limit = max(1, int(v))
        self.store._cap()
        self.store.save()
        self._fill()

    def _clear_all(self):
        if not confirm(self, "清空全部", "确定清空全部剪贴板历史？此操作不可撤销。",
                       danger=True):
            return
        self.store.clear()
        self._fill()

    def _delete_sel(self):
        it = self.listw.currentItem()
        if it is None:
            return info(self, "请先选择一条。")
        self.store.delete(it.data(Qt.UserRole))
        self._fill()

    def _toggle_pin(self):
        it = self.listw.currentItem()
        if it is None:
            return info(self, "请先选择一条。")
        self.store.toggle_pin(it.data(Qt.UserRole))
        self._fill()

    def _fill_back(self):
        it = self.listw.currentItem()
        if it is None:
            return info(self, "请先选择一条。")
        text = self.store.entries[it.data(Qt.UserRole)].get("text", "")
        QApplication.clipboard().setText(text)
        self.lb_status.setText("已回填到系统剪贴板。")
        self.lb_status.setStyleSheet("")

    def _on_double(self, item):
        text = self.store.entries[item.data(Qt.UserRole)].get("text", "")
        QApplication.clipboard().setText(text)
        self.lb_status.setText("已回填到系统剪贴板。")
        self.lb_status.setStyleSheet("")

    def on_exit(self):
        # 停掉可能还在 pending 的防抖刷新（避免页面退出后定时器再触发）
        _ft = getattr(self, "_fill_timer", None)
        if _ft is not None:
            _ft.stop()
        if self._hwnd:
            remove_format_listener(self._hwnd)
