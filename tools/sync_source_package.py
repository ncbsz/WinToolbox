# -*- coding: utf-8 -*-
"""把 WinToolbox 项目源码同步进 1.6 源码包目录（github上传1.6）。

形态对齐 1.5/github上传1.5/，并按 1.6 的模块拆分补上新增文件。

用法：
    <venv>/python.exe tools/sync_source_package.py      # 命令行独立跑
    # 或被 ci_deliver.py 收尾链路 import 调用 sync_source_package()

只读源项目，只写目标目录；绝不触碰 1.5/。
"""
import hashlib
import os
import shutil
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))   # tools/
ROOT = os.path.dirname(HERE)                        # WinToolbox 项目根
BASE = os.path.dirname(ROOT)                        # D:\桌面\电脑调试软件

sys.path.insert(0, ROOT)
from version import APP_VER as _VER                 # noqa: E402  版本目录名唯一真源

DST = os.path.join(BASE, _VER, "github上传%s" % _VER)
EXE_SRC = os.path.join(ROOT, "win系统工具箱.exe")

# 顶层单文件（1.5 包里的全部单文件 + 1.6 拆分新增模块）
FILES = [
    ".gitignore", "README.md", "WinToolbox.spec", "app.py", "build.bat",
    "build_exe.py", "ecoqos.py", "icon.ico", "make_icon.py", "portable.spec",
    "rules.json", "server.py", "theme.py", "ui_kit.py", "ui_widgets.py",
    "启动.bat",
    # ---- 1.6 新增（重构拆分出来的模块，缺一个都跑不起来）----
    "ui_base.py", "ui_icons.py", "search.py", "startup_probe.py", "version.py",
    # ---- 1.7 新增 ----
    "floatwin.py", "i18n.py", "locale_en.json",
]

# 整目录同步（vendor/ 已随 FPS 监测功能移除，不再同步）
DIRS = ["docs", "services", "tests", "web", "pages"]

# tools/：ci_deliver 收尾链路 import 了 sync_source_package/make_zip，
# 所以这俩必须进包；sync_release.py 负责 GitHub Release 同步，也进包。
TOOLS_FLAT = ["ci_deliver.py", "make_previews.py", "protected_strings.txt",
              "sync_source_package.py", "sync_release.py", "make_zip.py"]

SKIP_DIRS = {"__pycache__", ".workbuddy", "dist", "build", "WinToolbox_Data",
             ".git"}
SKIP_EXT = {".pyc", ".pyo"}


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def ignore(directory, names):
    out = []
    for n in names:
        if n in SKIP_DIRS or os.path.splitext(n)[1].lower() in SKIP_EXT:
            out.append(n)
    return out


def sync_source_package(exe_src=None):
    """同步源码到源码包。返回 (文件数, 总大小MB)。失败抛 RuntimeError。"""
    if exe_src is None:
        exe_src = EXE_SRC
    if "1.5" in DST:
        raise RuntimeError("目标路径含 1.5，拒绝执行")
    if not os.path.isfile(exe_src):
        raise RuntimeError("找不到新 exe：%s" % exe_src)

    os.makedirs(DST, exist_ok=True)
    copied = 0
    missing = []

    # 1) 顶层单文件
    for name in FILES:
        src = os.path.join(ROOT, name)
        if not os.path.isfile(src):
            missing.append(name)
            continue
        shutil.copy2(src, os.path.join(DST, name))
        copied += 1

    # 2) exe
    shutil.copy2(exe_src, os.path.join(DST, "win系统工具箱.exe"))
    copied += 1

    # 3) 整目录
    for d in DIRS:
        src = os.path.join(ROOT, d)
        if not os.path.isdir(src):
            missing.append(d + "/")
            continue
        shutil.copytree(src, os.path.join(DST, d), ignore=ignore,
                        dirs_exist_ok=True)
        for dirpath, _, names in os.walk(os.path.join(DST, d)):
            copied += len([n for n in names
                           if os.path.splitext(n)[1].lower() not in SKIP_EXT])

    # 4) tools/
    tools_dst = os.path.join(DST, "tools")
    os.makedirs(tools_dst, exist_ok=True)
    for name in TOOLS_FLAT:
        src = os.path.join(ROOT, "tools", name)
        if not os.path.isfile(src):
            missing.append("tools/" + name)
            continue
        shutil.copy2(src, os.path.join(tools_dst, name))
        copied += 1
    # 第二十五轮已决定：9 个旧 shot_*/def_detail/env_caps 脚本不进源码包
    # （开发目录 tools/_archive/ 有归档）。这里反向清理源码包里不在白名单的
    # 旧 .py，防止早前同步脚本把它们又复制回来。
    keep_py = {n for n in TOOLS_FLAT if n.endswith(".py")}
    for n in sorted(os.listdir(tools_dst)):
        if n.endswith(".py") and n not in keep_py:
            os.remove(os.path.join(tools_dst, n))
            print("已清理旧脚本：tools/%s" % n)

    # ---- 同步后清理：程序运行时自建的数据目录绝不该进发包 ----
    for _j in ("WinToolbox_Data", "build", "dist", "__pycache__"):
        _p = os.path.join(DST, _j)
        if os.path.isdir(_p):
            shutil.rmtree(_p, ignore_errors=True)
            print("已清理残留目录：%s" % _j)

    if missing:
        raise RuntimeError("源端缺失 %d 项：%s"
                           % (len(missing), ", ".join(missing[:8])))

    total = 0
    total_bytes = 0
    for dirpath, dirnames, names in os.walk(DST):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for n in names:
            if os.path.splitext(n)[1].lower() in SKIP_EXT:
                continue
            total += 1
            total_bytes += os.path.getsize(os.path.join(dirpath, n))

    print("源码包实际文件数：%d，总大小：%.2f MB"
          % (total, total_bytes / 1048576.0))
    return total, total_bytes / 1048576.0


def main():
    total, mb = sync_source_package()
    print("同步完成：%d 个文件，%.2f MB" % (total, mb))


if __name__ == "__main__":
    main()
