# -*- coding: utf-8 -*-
"""WinToolbox 版本号唯一真源。

全项目任何需要版本号的地方（ui_base / ui_widgets / services.inspect /
build_exe / rules.json 校验）都必须 `from version import APP_VER`，
不允许再各自硬编码一份字面量。升版本时只改这一个文件。

零依赖：本模块不 import 任何东西，谁都可以安全地 import 它。
"""
APP_VER = "1.6"
