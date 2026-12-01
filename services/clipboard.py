# -*- coding: utf-8 -*-
"""剪贴板历史：AddClipboardFormatListener 原语 + ClipboardStore。

反作弊红线：只在 WinToolbox 打开期间、ClipboardPage 构造后监听；程序关闭 HWND
销毁即由系统自动停止通知（不注入、不 hook、不驱动、不常驻后台）。默认只记文本，
JSON 明文落 `WinToolbox_Data\\state\\clipboard.json`，条数上限默认 100。
"""

import ctypes
import ctypes.wintypes as wt
import json
import os
import time

from services._win import DATA

WM_CLIPBOARDUPDATE = 0x031D

CLIP_PATH = os.path.join(DATA, "clipboard.json")


def add_format_listener(hwnd):
    """user32.AddClipboardFormatListener(int(hwnd))。返回 bool。"""
    try:
        u = ctypes.windll.user32
        u.AddClipboardFormatListener.argtypes = [ctypes.c_void_p]
        u.AddClipboardFormatListener.restype = wt.BOOL
        return bool(u.AddClipboardFormatListener(int(hwnd)))
    except Exception:
        return False


def remove_format_listener(hwnd):
    """user32.RemoveClipboardFormatListener(int(hwnd))。返回 bool。"""
    try:
        u = ctypes.windll.user32
        u.RemoveClipboardFormatListener.argtypes = [ctypes.c_void_p]
        u.RemoveClipboardFormatListener.restype = wt.BOOL
        return bool(u.RemoveClipboardFormatListener(int(hwnd)))
    except Exception:
        return False


class ClipboardStore:
    """剪贴板历史存取（JSON 明文，仅存本机）。"""

    def __init__(self, path=None, limit=100):
        self.path = path or CLIP_PATH
        self.limit = max(1, int(limit))
        self.entries = []

    def load(self):
        """读历史文件，返回 list[dict]（内部同时更新 self.entries）。"""
        try:
            if os.path.isfile(self.path):
                with open(self.path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, list):
                    self.entries = [e for e in d if isinstance(e, dict)
                                    and e.get("text") is not None]
                elif isinstance(d, dict) and isinstance(d.get("entries"), list):
                    self.entries = [e for e in d["entries"] if isinstance(e, dict)]
        except (OSError, ValueError):
            self.entries = []
        self._cap()
        return list(self.entries)

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.entries, f, ensure_ascii=False, indent=2)
            return True
        except OSError:
            return False

    def push(self, text):
        """入历史：连续相同去重 + 上限裁剪。返回 bool（是否新增条目）。"""
        text = str(text or "")
        if not text:
            return False
        if self.entries and self.entries[0].get("text") == text:
            self.entries[0]["ts"] = time.time()
            self.save()
            return False
        # 去重时保留 pin 状态：同文本的旧条目若是 pin，重新复制后新条目继承 pin，
        # 否则用户 pin 过的内容会被「去重」悄悄解 pin（pin 失效）。
        was_pinned = any(e.get("pin") and e.get("text") == text
                         for e in self.entries)
        self.entries = [e for e in self.entries if e.get("text") != text]
        self.entries.insert(0, {"text": text, "ts": time.time(),
                                "pin": bool(was_pinned)})
        self._cap()
        self.save()
        return True

    def delete(self, index):
        if 0 <= index < len(self.entries):
            self.entries.pop(index)
            self.save()

    def clear(self):
        self.entries = []
        self.save()

    def toggle_pin(self, index):
        if 0 <= index < len(self.entries):
            self.entries[index]["pin"] = not bool(self.entries[index].get("pin"))
            self.save()

    def _cap(self):
        """裁剪到上限：pin（固定）条目永不裁；非 pin 名额 = limit - pin 数。

        保持「最新在前」顺序不变（**不把 pinned 提到最前**）——否则会破坏
        :meth:`push` 里 `entries[0]` 判「最新是否重复」的去重语义（把旧 pin 顶到
        前面会让去重拿错对象）。
        """
        if len(self.entries) <= self.limit:
            return
        pinned_cnt = sum(1 for e in self.entries if e.get("pin"))
        quota = max(0, self.limit - pinned_cnt)   # 非 pin 能占的名额
        keep = []
        kept_unpinned = 0
        for e in self.entries:
            if e.get("pin"):
                keep.append(e)                    # pin 永不裁
            elif kept_unpinned < quota:
                keep.append(e)
                kept_unpinned += 1
        self.entries = keep
