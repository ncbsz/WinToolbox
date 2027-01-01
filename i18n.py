# -*- coding: utf-8 -*-
"""界面语言（简体中文 / English）运行时切换。

设计要点：
  * 源文案仍是中文；英文来自 locale_en.json（离线目录，随 exe 打包）。
  * 安装一组 Qt 显示层钩子：标签/按钮/标题/提示等 setText/setToolTip 时翻译并
    记住中文原文，切回中文时能原样恢复；表格/列表项用绘制代理翻译（不改
    item.text()，避免中文路径/进程名等参与逻辑判断的值被改掉）；下拉框单独
    维护「显示英文、currentText()/itemText() 仍返回中文原值」的映射。
  * 传给后台命令/注册表/文件路径的字符串不经过这里，只影响界面显示。
  * `switch_language(lang)` 立即重翻现有控件，无需重启。
"""
import json
import os
import re
import sys

_LANG = "zh"
_INSTALLED = False
_EXACT = {}
_TEMPLATES = []          # [(compiled_regex, en_template, indices)]
_TEMPLATE_CACHE = {}
_LOOSE_RE = None
_LOOSE_MAP = {}
_HAN = re.compile(r"[\u4e00-\u9fff]")
_PH = re.compile(r"\{(\d+)\}")
_TOKEN = re.compile(r"\[\[(\d+)\]\]")


def _base_dir():
    try:
        p = os.path.dirname(os.path.abspath(__file__))
        if os.path.isfile(os.path.join(p, "locale_en.json")):
            return p
    except Exception:
        pass
    mp = getattr(sys, "_MEIPASS", None)
    if mp and os.path.isfile(os.path.join(mp, "locale_en.json")):
        return mp
    return os.path.dirname(os.path.abspath(__file__))


def _load_catalog():
    global _EXACT, _TEMPLATES
    p = os.path.join(_base_dir(), "locale_en.json")
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {}
    pairs = data.get("pairs") or {}
    _EXACT = {}
    templates = []
    for zh, en in pairs.items():
        if not isinstance(zh, str) or not isinstance(en, str) or not en:
            continue
        if _PH.search(zh) or "{" in zh and re.search(r"\{\d+\}", zh):
            tpl = _compile_template(zh, en)
            if tpl is not None:
                templates.append(tpl)
        else:
            _EXACT[zh] = en
    # 更长的模板（字面部分更长）优先匹配
    templates.sort(key=lambda x: -x[3])
    _TEMPLATES = templates


def _compile_template(zh, en):
    """把 '已清理 {0} 项' 编译为 (regex, en_template, order, literal_len)。"""
    parts = _PH.split(zh)   # [lit, idx, lit, idx, lit...]
    lits = parts[0::2]
    idxs = [int(x) for x in parts[1::2]]
    if not idxs:
        return None
    # 英文模板里若丢失占位符则放弃该模板，避免吞掉数值
    en_ids = [int(x) for x in _PH.findall(en)]
    if not en_ids:
        return None
    # 同一编号出现多次时给每个出现一个捕获组，按出现顺序映射
    reg = ["^"]
    n_lit = 0
    for i, lit in enumerate(lits):
        reg.append(re.escape(lit))
        n_lit += len(lit)
        if i < len(idxs):
            reg.append("(.+?)")
    reg.append(r"\Z")
    try:
        rx = re.compile("".join(reg), re.S)
    except re.error:
        return None
    return (rx, en, idxs, n_lit)


def get_lang():
    return _LANG


def is_en():
    return _LANG == "en"


def _fill_template(en, idxs, groups):
    vals = {}
    for pos, ph in enumerate(idxs):
        if pos < len(groups):
            vals.setdefault(ph, groups[pos])
    def repl(m):
        ph = int(m.group(1))
        return vals.get(ph, m.group(0))
    return _PH.sub(repl, en)


def _loose_prepare():
    global _LOOSE_RE, _LOOSE_MAP
    if _LOOSE_RE is not None:
        return
    pairs = []
    for zh, en in _EXACT.items():
        if len(zh) < 2 or "\n" in zh or "<" in zh or ">" in zh:
            continue
        if not _HAN.search(zh) or zh == en:
            continue
        # 太长的整段描述不适合做子串替换，留给精确匹配
        if len(zh) > 48:
            continue
        pairs.append((zh, en))
    pairs.sort(key=lambda x: -len(x[0]))
    _LOOSE_MAP = dict(pairs)
    if pairs:
        pat = "|".join(re.escape(z) for z, _ in pairs)
        try:
            _LOOSE_RE = re.compile(pat)
        except Exception:
            _LOOSE_RE = re.compile(r"(?!x)x")  # 永不匹配
    else:
        _LOOSE_RE = re.compile(r"(?!x)x")


def _loose_sub(s):
    _loose_prepare()
    if not _LOOSE_RE.search(s):
        return s
    return _LOOSE_RE.sub(lambda m: _LOOSE_MAP.get(m.group(0), m.group(0)), s)


def _composite_translate(text):
    """「 · 」拼的复合提示（悬浮窗分组 tooltip：`标签（说明） · 标签（说明）`）：
    整串套不上模板/模糊匹配，按段拆开、每段的标签和说明各自翻译。
    含反斜杠（可能是"路径 · 状态"这类用户数据）或没出现「 · 」时返回 None；
    翻完仍残留中文也返回 None（交给调用方走原逻辑）。"""
    if " · " not in text or "\\" in text:
        return None
    _segs = []
    for seg in text.split(" · "):
        _i = seg.find("（")
        if _i > 0 and seg.endswith("）"):
            _segs.append("%s (%s)" % (translate(seg[:_i], loose=True),
                                      translate(seg[_i + 1:-1], loose=True)))
        else:
            _segs.append(translate(seg, loose=True))
    _joined = " · ".join(_segs)
    return _joined if not _HAN.search(_joined) else None


def translate(text, loose=True):
    """中文界面文案 → 英文（zh 模式或非中文字符串原样返回）。"""
    if not is_en() or not isinstance(text, str) or not text or not _HAN.search(text):
        return text
    if not _EXACT and not _TEMPLATES:
        _load_catalog()
    en = _EXACT.get(text)
    if en is not None:
        return en
    tpls = _TEMPLATES
    if tpls:
        hit = _TEMPLATE_CACHE.get(text)
        if hit is not None:
            return hit
        _multi = "\n" in text
        for rx, en_t, idxs, _ll in tpls:
            # 多行文本只认「模板本身含换行」的整段模板；其余交给下面逐行翻译。
            # 否则单行模板的 (.+?) 会跨行吞掉整段（曾把着色器缓存汇总整块吞成一行）。
            if _multi and "\n" not in rx.pattern:
                continue
            m = rx.match(text)
            if m:
                groups = list(m.groups())
                # 捕获到的如果是中文页面名等，尽量再精确翻一次（数字/英文/路径保持）
                # 上限放宽到 64：不少模板占位符里是一整句中文报错（如空闲阈值读不到 41 字）
                groups = [translate(g, loose=False) if (isinstance(g, str) and _HAN.search(g)
                                                        and len(g) <= 64) else g for g in groups]
                res = _fill_template(en_t, idxs, groups)
                if not _multi and _HAN.search(res):
                    # 短模板（如「读{0} 写{1}」）可能误吞整段「标签（说明） · 标签（说明）」，
                    # 这时组翻译留了一堆中文 —— 改走复合拆分，拆干净就用拆分结果。
                    _alt = _composite_translate(text)
                    if _alt is not None:
                        res = _alt
                if len(_TEMPLATE_CACHE) < 4096:
                    _TEMPLATE_CACHE[text] = res
                return res
    if "\n" in text:
        return "\n".join(translate(line, loose=loose) for line in text.split("\n"))
    if loose:
        _comp = _composite_translate(text)
        if _comp is not None:
            return _comp
        # 只跳过真正的文件路径（含反斜杠 / 盘符开头 / 以斜杠开头的绝对路径），
        # 普通文案里的 "/"（如「系统 / 商店」「局域网/ARP 冲突」）照常模糊替换。
        _is_path = ("\\" in text
                    or bool(re.match(r"^[A-Za-z]:[\\/]", text))
                    or text.startswith("/"))
        if _is_path:
            return text
        return _loose_sub(text)
    return text


def t(text):
    """界面显示用翻译（含模糊子串回退）。"""
    return translate(text, loose=True)


def t_exact(text):
    """表格/列表单元格绘制用：只精确/模板匹配，不猜路径/用户数据。"""
    return translate(text, loose=False)


def localize_text(text):
    """整段报告/HTML 等长文本：精确/模板优先，再按词表模糊替换。"""
    if not is_en() or not isinstance(text, str) or not _HAN.search(text):
        return text
    return translate(text, loose=True)


# ------------------------------------------------------------------ 钩子实现
_RAW = {}


def _orig(obj):
    try:
        d = getattr(obj, "_i18n_orig", None)
        if d is None:
            d = {}
            setattr(obj, "_i18n_orig", d)
        return d
    except Exception:
        return {}


def _remember(obj, key, source):
    d = _orig(obj)
    if d is not None:
        d[key] = source
    return source


def _raw_set(obj, setter_name, value):
    """调用未打补丁的原生 setter。"""
    fn = _RAW.get((type(obj), setter_name))
    if fn is None:
        # 向上找基类
        for cls in type(obj).__mro__:
            if (cls, setter_name) in _RAW:
                fn = _RAW[(cls, setter_name)]
                break
    if fn is None:
        getattr(obj, setter_name)(value)
    else:
        fn(obj, value)


def _set_text_hook(cls, method_name, orig_text_key="text"):
    """包装某类的 setText / setTitle / setPlaceholderText 等。"""
    orig = getattr(cls, method_name)
    _RAW[(cls, method_name)] = orig

    def wrapper(self, *args, **kwargs):
        if args and isinstance(args[0], str):
            src = args[0]
            _remember(self, orig_text_key, src)
            args = (translate(src, loose=True),) + args[1:]
        return orig(self, *args, **kwargs)
    setattr(cls, method_name, wrapper)


def _install_setters():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import (
        QLabel, QAbstractButton, QPushButton, QCheckBox, QRadioButton,
        QToolButton, QGroupBox, QWidget, QLineEdit, QTextEdit,
        QPlainTextEdit, QComboBox, QTableWidgetItem, QListWidgetItem,
        QTreeWidgetItem, QTableWidget, QListWidget, QTreeWidget,
        QMenu, QMessageBox, QInputDialog, QFileDialog,
        QTabWidget, QApplication, QStyledItemDelegate, QTextBrowser,
    )

    # --- 构造器（首屏文案）---
    def wrap_ctor(cls, setter, key="text"):
        orig_init = cls.__init__
        _RAW[(cls, "__init__")] = orig_init

        def __init__(self, *args, **kwargs):
            hit_src = None
            hit_idx = None
            if args and isinstance(args[0], str):
                hit_idx, hit_src = 0, args[0]
            elif "text" in kwargs and isinstance(kwargs.get("text"), str):
                hit_src = kwargs["text"]
            orig_init(self, *args, **kwargs)
            if hit_src is not None:
                _remember(self, key, hit_src)
                if is_en():
                    _raw_set(self, setter, translate(hit_src, loose=True))
        cls.__init__ = __init__

    wrap_ctor(QLabel, "setText")
    wrap_ctor(QPushButton, "setText")
    wrap_ctor(QCheckBox, "setText")
    wrap_ctor(QRadioButton, "setText")
    wrap_ctor(QToolButton, "setText")
    wrap_ctor(QGroupBox, "setTitle", "title")

    # --- 常用 setter ---
    _set_text_hook(QLabel, "setText")
    _set_text_hook(QAbstractButton, "setText")
    _set_text_hook(QGroupBox, "setTitle", "title")
    _set_text_hook(QWidget, "setWindowTitle", "windowTitle")
    _set_text_hook(QWidget, "setToolTip", "toolTip")
    _set_text_hook(QWidget, "setStatusTip", "statusTip")
    _set_text_hook(QLineEdit, "setPlaceholderText", "placeholder")
    _set_text_hook(QTextEdit, "setPlaceholderText", "placeholder")
    _set_text_hook(QPlainTextEdit, "setPlaceholderText", "placeholder")
    try:
        from PySide6.QtWidgets import QSpinBox, QDoubleSpinBox
        _set_text_hook(QSpinBox, "setSuffix", "suffix")
        _set_text_hook(QSpinBox, "setPrefix", "prefix")
        _set_text_hook(QDoubleSpinBox, "setSuffix", "suffix")
        _set_text_hook(QDoubleSpinBox, "setPrefix", "prefix")
    except Exception:
        pass
    try:
        _set_text_hook(QTextBrowser, "setHtml", "html")
        _set_text_hook(QTextEdit, "setHtml", "html")
    except Exception:
        pass

    # --- QTextEdit / QPlainTextEdit 纯文本内容（日志/说明展示）---
    _te_orig = QTextEdit.setPlainText
    _RAW[(QTextEdit, "setPlainText")] = _te_orig
    def _te_set(self, text):
        if isinstance(text, str):
            _remember(self, "plain", text)
            text = translate(text, loose=True)
        return _te_orig(self, text)
    QTextEdit.setPlainText = _te_set

    _pte_orig = QPlainTextEdit.setPlainText
    _RAW[(QPlainTextEdit, "setPlainText")] = _pte_orig
    def _pte_set(self, text):
        if isinstance(text, str):
            _remember(self, "plain", text)
            text = translate(text, loose=True)
        return _pte_orig(self, text)
    QPlainTextEdit.setPlainText = _pte_set

    # --- QMessageBox 实例 setter ---
    for m, key in (("setText", "text"), ("setInformativeText", "info"),
                   ("setDetailedText", "detail")):
        if hasattr(QMessageBox, m):
            _set_text_hook(QMessageBox, m, key)
    if hasattr(QMessageBox, "setButtonText"):
        _bm = QMessageBox.setButtonText
        _RAW[(QMessageBox, "setButtonText")] = _bm
        def _mb_set(self, *args, **kw):
            a = list(args)
            if len(a) >= 2 and isinstance(a[1], str):
                a[1] = translate(a[1], loose=True)
            return _bm(self, *a, **kw)
        QMessageBox.setButtonText = _mb_set

    # --- 静态对话框：标题/正文/过滤器中文化 → 英文 ---
    def _wrap_static(cls, names):
        for name in names:
            orig = getattr(cls, name, None)
            if orig is None:
                continue
            _RAW[(cls, name)] = orig

            def mk(orig):
                def _f(*args, **kwargs):
                    a = list(args)
                    for i, v in enumerate(a):
                        if isinstance(v, str):
                            a[i] = translate(v, loose=True)
                    for k in ("title", "text", "label", "filter", "caption"):
                        if k in kwargs and isinstance(kwargs[k], str):
                            kwargs[k] = translate(kwargs[k], loose=True)
                    return orig(*a, **kwargs)
                return _f
            try:
                setattr(cls, name, staticmethod(mk(orig)))
            except Exception:
                pass
    _wrap_static(QMessageBox, ("warning", "information", "critical", "question",
                              "about"))
    _wrap_static(QInputDialog, ("getText", "getItem", "getMultiLineText",
                                "getInt", "getDouble"))

    # --- QFileDialog 静态调用（标题/过滤器）---
    for fn in ("getOpenFileName", "getSaveFileName", "getExistingDirectory",
               "getOpenFileNames", "getOpenFileUrl", "getSaveFileUrl"):
        orig = getattr(QFileDialog, fn, None)
        if orig is None:
            continue
        _RAW[(QFileDialog, fn)] = orig
        def mk(orig):
            def _f(*args, **kwargs):
                a = list(args)
                if len(a) >= 2 and isinstance(a[1], str):
                    a[1] = translate(a[1], loose=True)
                if len(a) >= 3 and isinstance(a[2], str):
                    a[2] = translate(a[2], loose=True)
                return orig(*a, **kwargs)
            return _f
        setattr(QFileDialog, fn, staticmethod(mk(orig)))

    # --- QComboBox：显示英文，但 currentText()/itemText()/findText() 仍返回中文原值 ---
    _cb_add = QComboBox.addItem; _RAW[(QComboBox, "addItem")] = _cb_add
    _cb_adds = QComboBox.addItems; _RAW[(QComboBox, "addItems")] = _cb_adds
    _cb_ins = QComboBox.insertItem; _RAW[(QComboBox, "insertItem")] = _cb_ins
    _cb_set = QComboBox.setItemText; _RAW[(QComboBox, "setItemText")] = _cb_set
    _cb_clear = QComboBox.clear; _RAW[(QComboBox, "clear")] = _cb_clear
    _cb_rem = QComboBox.removeItem; _RAW[(QComboBox, "removeItem")] = _cb_rem
    _cb_ct = QComboBox.currentText; _RAW[(QComboBox, "currentText")] = _cb_ct
    _cb_it = QComboBox.itemText; _RAW[(QComboBox, "itemText")] = _cb_it
    _cb_find = QComboBox.findText; _RAW[(QComboBox, "findText")] = _cb_find
    _cb_sct = QComboBox.setCurrentText; _RAW[(QComboBox, "setCurrentText")] = _cb_sct

    def _cb_src_list(w):
        lst = getattr(w, "_i18n_cb_src", None)
        if lst is None:
            lst = []
            try:
                setattr(w, "_i18n_cb_src", lst)
            except Exception:
                pass
        return lst

    def _cb_text_args(args):
        """在 addItem/insertItem 参数中定位文案字符串。"""
        for i, v in enumerate(args):
            if isinstance(v, str):
                return i, v
        return None, None

    def cb_add(self, *args, **kwargs):
        idx, src = _cb_text_args(args)
        if src is not None:
            a = list(args); a[idx] = translate(src, loose=True)
            _cb_src_list(self).append(src)
            return _cb_add(self, *a, **kwargs)
        _cb_src_list(self).append("")
        return _cb_add(self, *args, **kwargs)
    QComboBox.addItem = cb_add

    def cb_adds(self, texts):
        srcs = [t if isinstance(t, str) else "" for t in texts]
        trs = [translate(t, loose=True) if isinstance(t, str) else t for t in texts]
        _cb_src_list(self).extend(srcs)
        return _cb_adds(self, trs)
    QComboBox.addItems = cb_adds

    def cb_ins(self, index, *args, **kwargs):
        idx, src = _cb_text_args(args)
        lst = _cb_src_list(self)
        if src is not None:
            a = list(args); a[idx] = translate(src, loose=True)
            n = self.count()
            pos = index if index >= 0 else max(0, n + index + 1)
            lst.insert(min(pos, len(lst)), src)
            return _cb_ins(self, index, *a, **kwargs)
        return _cb_ins(self, index, *args, **kwargs)
    QComboBox.insertItem = cb_ins

    def cb_set(self, index, text):
        lst = _cb_src_list(self)
        while len(lst) <= index:
            lst.append("")
        if 0 <= index < len(lst):
            lst[index] = text
        return _cb_set(self, index, translate(text, loose=True) if isinstance(text, str) else text)
    QComboBox.setItemText = cb_set

    def cb_clear(self):
        lst = _cb_src_list(self)
        del lst[:]
        return _cb_clear(self)
    QComboBox.clear = cb_clear

    def cb_rem(self, index):
        lst = _cb_src_list(self)
        if 0 <= index < len(lst):
            lst.pop(index)
        return _cb_rem(self, index)
    QComboBox.removeItem = cb_rem

    def cb_ct(self):
        if is_en():
            i = self.currentIndex()
            lst = _cb_src_list(self)
            if 0 <= i < len(lst) and lst[i]:
                return lst[i]
        return _cb_ct(self)
    QComboBox.currentText = cb_ct

    def cb_it(self, index):
        if is_en():
            lst = _cb_src_list(self)
            if 0 <= index < len(lst):
                return lst[index]
        return _cb_it(self, index)
    QComboBox.itemText = cb_it

    def cb_find(self, text, flags=None):
        if is_en() and isinstance(text, str):
            lst = _cb_src_list(self)
            cs = False
            if flags is not None:
                try:
                    from PySide6.QtCore import Qt as _Qt
                    cs = bool(flags & _Qt.MatchCaseSensitive)
                except Exception:
                    cs = False
            for i, s in enumerate(lst):
                if (s == text) if cs else (s.lower() == text.lower()):
                    return i
            return -1
        if flags is None:
            return _cb_find(self, text)
        return _cb_find(self, text, flags)
    QComboBox.findText = cb_find

    def cb_sct(self, text):
        if is_en() and isinstance(text, str):
            i = self.findText(text)
            if i >= 0:
                self.setCurrentIndex(i)
                return
        return _cb_sct(self, text)
    QComboBox.setCurrentText = cb_sct

    def refresh_combo(combo):
        lst = getattr(combo, "_i18n_cb_src", None)
        if lst is None:
            # 安装钩子前就建好的老下拉框：把当前（中文）项文本收进源列表
            n = combo.count()
            if n:
                lst = [_cb_it(combo, i) for i in range(n)]
                try:
                    setattr(combo, "_i18n_cb_src", lst)
                except Exception:
                    pass
            else:
                lst = []
        for i, s in enumerate(lst):
            if i < combo.count():
                _cb_set(combo, i, translate(s, loose=True) if isinstance(s, str) else s)

    # --- 表格/列表/树：绘制代理翻译显示（不改 item.text()，保逻辑值原样）---
    class _I18nDelegate(QStyledItemDelegate):
        def initStyleOption(self, option, index):
            super().initStyleOption(option, index)
            try:
                if is_en():
                    txt = option.text
                    if isinstance(txt, str) and txt and _HAN.search(txt):
                        option.text = translate(txt, loose=False)
            except Exception:
                pass

    def _install_delegate(view):
        try:
            d = _I18nDelegate(view)
            view.setItemDelegate(d)
            view._i18n_delegate = d
        except Exception:
            pass

    for vcls in (QTableWidget, QListWidget, QTreeWidget):
        orig = vcls.__init__
        _RAW[(vcls, "__init__")] = orig

        def mk_init(orig, vcls=vcls):
            def __init__(self, *args, **kwargs):
                orig(self, *args, **kwargs)
                _install_delegate(self)
                try:
                    if vcls is QTableWidget:
                        self.horizontalHeader().setItemDelegate(_I18nDelegate(self.horizontalHeader()))
                        self.verticalHeader().setItemDelegate(_I18nDelegate(self.verticalHeader()))
                    elif vcls is QTreeWidget:
                        self.header().setItemDelegate(_I18nDelegate(self.header()))
                except Exception:
                    pass
            return __init__
        vcls.__init__ = mk_init(orig)

    # 表格/列表项 tooltip
    for icls in (QTableWidgetItem, QListWidgetItem, QTreeWidgetItem):
        orig = getattr(icls, "setToolTip", None)
        if orig is None:
            continue
        _RAW[(icls, "setToolTip")] = orig

        def mk_tip(orig):
            def _f(self, text):
                if isinstance(text, str):
                    _remember(self, "toolTip", text)
                    text = translate(text, loose=True)
                return orig(self, text)
            return _f
        icls.setToolTip = mk_tip(orig)

    # --- QMenu / QAction / 托盘 ---
    _qa_init = QAction.__init__
    _RAW[(QAction, "__init__")] = _qa_init

    def qa_init(self, *args, **kwargs):
        # 构造重载：(parent) / (text, parent) / (icon, text, parent)
        ti, src = None, None
        for i, v in enumerate(args):
            if isinstance(v, str):
                ti, src = i, v
                break
        _qa_init(self, *args, **kwargs)
        if src is not None:
            _remember(self, "text", src)
            if is_en():
                _RAW[(QAction, "setText")](self, translate(src, loose=True))
    QAction.__init__ = qa_init
    _set_text_hook(QAction, "setText")

    for mname in ("addAction", "addMenu"):
        orig = getattr(QMenu, mname)
        _RAW[(QMenu, mname)] = orig

        def mk(orig, mname):
            def _f(self, *args, **kwargs):
                a = list(args)
                if mname == "addAction":
                    for i, v in enumerate(a):
                        if isinstance(v, str):
                            a[i] = translate(v, loose=True)
                            break
                    act = orig(self, *a, **kwargs)
                    if isinstance(args[0] if args else None, str):
                        _remember(act, "text", args[0])
                    return act
                # addMenu(title)
                if args and isinstance(args[0], str):
                    _remember(self, "_m", "")
                    a[0] = translate(args[0], loose=True)
                    m = orig(self, *a, **kwargs)
                    _remember(m, "title", args[0])
                    return m
                return orig(self, *a, **kwargs)
            return _f
        setattr(QMenu, mname, mk(orig, mname))

    _menu_title = QMenu.setTitle
    _RAW[(QMenu, "setTitle")] = _menu_title
    def menu_set_title(self, title):
        if isinstance(title, str):
            _remember(self, "title", title)
            title = translate(title, loose=True)
        return _menu_title(self, title)
    QMenu.setTitle = menu_set_title

    # 托盘图标
    try:
        from PySide6.QtWidgets import QSystemTrayIcon
        o = QSystemTrayIcon.setToolTip
        _RAW[(QSystemTrayIcon, "setToolTip")] = o
        def _tray_tip(self, text):
            if isinstance(text, str):
                _remember(self, "toolTip", text)
                text = translate(text, loose=True)
            return o(self, text)
        QSystemTrayIcon.setToolTip = _tray_tip
        o2 = QSystemTrayIcon.showMessage
        _RAW[(QSystemTrayIcon, "showMessage")] = o2
        def _tray_msg(self, *args, **kwargs):
            a = list(args)
            for i in range(min(2, len(a))):
                if isinstance(a[i], str):
                    a[i] = translate(a[i], loose=True)
            return o2(self, *a, **kwargs)
        QSystemTrayIcon.showMessage = _tray_msg
    except Exception:
        pass

    # --- QTabWidget 标签页标题 ---
    for mname, role in (("addTab", "add"), ("insertTab", "insert")):
        orig = getattr(QTabWidget, mname)
        _RAW[(QTabWidget, mname)] = orig
        def mk(orig, role):
            def _f(self, *args, **kwargs):
                a = list(args)
                if role == "add" and len(a) >= 2 and isinstance(a[1], str):
                    src = a[1]; a[1] = translate(src, loose=True)
                    r = orig(self, *a, **kwargs)
                    lst = getattr(self, "_i18n_tab_src", None)
                    if lst is None:
                        lst = []
                        setattr(self, "_i18n_tab_src", lst)
                    lst.append(src)
                    return r
                if role == "insert" and len(a) >= 3 and isinstance(a[2], str):
                    src = a[2]; a[2] = translate(src, loose=True)
                    r = orig(self, *a, **kwargs)
                    lst = getattr(self, "_i18n_tab_src", None)
                    if lst is None:
                        lst = []
                        setattr(self, "_i18n_tab_src", lst)
                    pos = a[0] if isinstance(a[0], int) and a[0] >= 0 else len(lst)
                    lst.insert(min(pos, len(lst)), src)
                    return r
                return orig(self, *a, **kwargs)
            return _f
        setattr(QTabWidget, mname, mk(orig, role))

    _tab_txt = QTabWidget.tabText
    _RAW[(QTabWidget, "tabText")] = _tab_txt
    def tab_text(self, index):
        if is_en():
            lst = getattr(self, "_i18n_tab_src", None)
            if lst is not None and 0 <= index < len(lst):
                return lst[index]
        return _tab_txt(self, index)
    QTabWidget.tabText = tab_text

    _tab_set = QTabWidget.setTabText
    _RAW[(QTabWidget, "setTabText")] = _tab_set
    def tab_set(self, index, text):
        if isinstance(text, str):
            lst = getattr(self, "_i18n_tab_src", None)
            if lst is None:
                lst = [""] * self.count()
                try:
                    setattr(self, "_i18n_tab_src", lst)
                except Exception:
                    pass
            while len(lst) <= index:
                lst.append("")
            if 0 <= index < len(lst):
                lst[index] = text
            text = translate(text, loose=True)
        return _tab_set(self, index, text)
    QTabWidget.setTabText = tab_set


def install():
    """安装显示层翻译钩子（重复调用安全）。"""
    global _INSTALLED
    if _INSTALLED:
        return
    _load_catalog()
    try:
        _install_setters()
    except Exception as e:
        # 钩子安装失败不能让软件起不来
        try:
            sys.stderr.write("[i18n] install failed: %r\n" % (e,))
        except Exception:
            pass
    _INSTALLED = True


def _retranslate_widgets():
    """把已存在的全部控件文案按当前语言重刷（不重建控件、不重启）。"""
    try:
        from PySide6.QtWidgets import (
            QApplication, QLabel, QAbstractButton, QGroupBox, QWidget,
            QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QTableWidget,
            QListWidget, QTreeWidget, QMenu, QTabWidget, QMessageBox,
        )
        from PySide6.QtGui import QAction
    except Exception:
        return
    app = QApplication.instance()
    if app is None:
        return
    seen = set()

    def apply_text(obj, setter, key, translate_model=True):
        d = getattr(obj, "_i18n_orig", None)
        if not d:
            return
        src = d.get(key)
        if src is None:
            return
        try:
            _raw_set(obj, setter, translate(src, loose=True))
        except Exception:
            pass

    for w in list(app.allWidgets()):
        try:
            if isinstance(w, (QLabel, QAbstractButton)):
                if "text" in getattr(w, "_i18n_orig", {}) or (isinstance(w, QLabel) and w.text() and _HAN.search(w.text())):
                    if "text" not in getattr(w, "_i18n_orig", {}) and isinstance(w, QLabel):
                        _remember(w, "text", w.text())
                    apply_text(w, "setText", "text")
            if isinstance(w, QGroupBox):
                if "title" not in getattr(w, "_i18n_orig", {}) and w.title():
                    _remember(w, "title", w.title())
                apply_text(w, "setTitle", "title")
            # 窗口标题/tooltip/placeholder（捕获原文后重刷）
            for key, getter, setter, cand in (
                ("windowTitle", "windowTitle", "setWindowTitle", True),
                ("toolTip", "toolTip", "setToolTip", False),
                ("statusTip", "statusTip", "setStatusTip", False),
            ):
                try:
                    cur = getattr(w, getter)()
                except Exception:
                    cur = ""
                d = getattr(w, "_i18n_orig", None)
                if d is not None and key in d:
                    apply_text(w, setter, key)
                elif cand and cur and _HAN.search(cur):
                    _remember(w, key, cur)
                    apply_text(w, setter, key)

            if isinstance(w, QLineEdit):
                d = getattr(w, "_i18n_orig", None)
                if d is not None and "placeholder" in d:
                    apply_text(w, "setPlaceholderText", "placeholder")
                else:
                    cur = w.placeholderText()
                    if cur and _HAN.search(cur):
                        _remember(w, "placeholder", cur)
                        apply_text(w, "setPlaceholderText", "placeholder")
            if isinstance(w, (QTextEdit, QPlainTextEdit)):
                d = getattr(w, "_i18n_orig", None)
                if d is not None and "html" in d:
                    try:
                        _raw_set(w, "setHtml", translate(d["html"], loose=True))
                    except Exception:
                        pass
                if d is not None and "plain" in d:
                    try:
                        _raw_set(w, "setPlainText", translate(d["plain"], loose=True))
                    except Exception:
                        pass

            if isinstance(w, QComboBox):
                _refresh_combo_pub(w)

            if isinstance(w, QMenu):
                d = getattr(w, "_i18n_orig", None)
                if d is not None and "title" in d:
                    try:
                        _RAW[(QMenu, "setTitle")](w, translate(d["title"], loose=True))
                    except Exception:
                        pass

            if isinstance(w, QTabWidget):
                lst = getattr(w, "_i18n_tab_src", None)
                if lst:
                    for i, s in enumerate(lst):
                        if i < w.count():
                            try:
                                _RAW[(QTabWidget, "setTabText")](w, i, translate(s, loose=True))
                            except Exception:
                                pass

            # 表格/列表/树的代理会按当前语言自动重绘，无需改 item 文本
        except Exception:
            continue

    # QAction（菜单项/托盘菜单/工具按钮 action）
    try:
        seen_act = set()
        for w in list(app.allWidgets()):
            acts = []
            try:
                acts.extend(w.actions())
                acts.extend(w.findChildren(QAction))
            except Exception:
                pass
            for a in acts:
                if id(a) in seen_act:
                    continue
                seen_act.add(id(a))
                d = getattr(a, "_i18n_orig", None)
                if d is not None and "text" in d:
                    try:
                        _RAW[(QAction, "setText")](a, translate(d["text"], loose=True))
                    except Exception:
                        pass
    except Exception:
        pass


def switch_language(lang):
    """切换语言并立即重翻现有界面。返回是否发生变化。"""
    global _LANG, _TEMPLATE_CACHE
    lang = "en" if lang == "en" else "zh"
    changed = lang != _LANG
    _LANG = lang
    _TEMPLATE_CACHE = {}
    if changed:
        try:
            _retranslate_widgets()
        except Exception as e:
            try:
                sys.stderr.write("[i18n] retranslate failed: %r\n" % (e,))
            except Exception:
                pass
    return changed


def refresh_widget_pub(w):
    """供 app 在切换后刷新单个下拉框等特殊控件。"""
    try:
        from PySide6.QtWidgets import QComboBox
        if isinstance(w, QComboBox):
            _refresh_combo_pub(w)
    except Exception:
        pass


def _refresh_combo_pub(combo):
    try:
        # ⚠️ 必须函数内导入：QComboBox 只在 install() 的局部作用域里 import 过，
        # 这里不导入会 NameError → 被外层 except 吞掉 → 切回中文时下拉框文案
        # 停在英文（显示层没刷新），而控件 text/currentText 映射还正常，很难发现。
        from PySide6.QtWidgets import QComboBox
        lst = getattr(combo, "_i18n_cb_src", None)
        if lst is None:
            n = combo.count()
            if not n:
                return
            lst = [_RAW[(QComboBox, "itemText")](combo, i) for i in range(n)]
            try:
                setattr(combo, "_i18n_cb_src", lst)
            except Exception:
                pass
        for i, s in enumerate(lst):
            if i < combo.count():
                _RAW[(QComboBox, "setItemText")](combo, i, translate(s, loose=True) if isinstance(s, str) else s)
    except Exception:
        pass


# 导入 QtWidgets 中需要的类型别名给内部使用（延迟导入，避免没有 Qt 时导入本模块失败）
def _refresh_combo_alias(combo):
    _refresh_combo_pub(combo)


def refresh_widget(w):
    """刷新单个控件的已保存文案（按钮文本 / tooltip / 标题）。"""
    if w is None:
        return
    d = getattr(w, "_i18n_orig", None)
    if not d:
        return
    try:
        if "text" in d and hasattr(w, "setText"):
            _raw_set(w, "setText", translate(d["text"], loose=True))
        if "toolTip" in d:
            _raw_set(w, "setToolTip", translate(d["toolTip"], loose=True))
        if "windowTitle" in d:
            _raw_set(w, "setWindowTitle", translate(d["windowTitle"], loose=True))
    except Exception:
        pass


def refresh_menu(menu, _depth=0):
    """刷新菜单树全部 QAction 文本（托盘菜单等不一定是主窗口子控件）。"""
    if menu is None or _depth > 6:
        return
    try:
        from PySide6.QtGui import QAction
        from PySide6.QtWidgets import QMenu
    except Exception:
        return
    try:
        d = getattr(menu, "_i18n_orig", None)
        if d and "title" in d:
            _RAW[(QMenu, "setTitle")](menu, translate(d["title"], loose=True))
        for a in menu.actions():
            try:
                sub = a.menu()
                if sub is not None:
                    refresh_menu(sub, _depth + 1)
                    continue
                ad = getattr(a, "_i18n_orig", None)
                if ad and "text" in ad:
                    _RAW[(QAction, "setText")](a, translate(ad["text"], loose=True))
            except Exception:
                continue
    except Exception:
        pass


# 让 install 后外部可以通过 set_lang 风格调用
set_lang = switch_language
