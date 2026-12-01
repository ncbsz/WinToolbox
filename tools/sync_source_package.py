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
DST = os.path.join(BASE, r"1.6\github上传1.6")
EXE_SRC = os.path.join(ROOT, "win系统工具箱.exe")

# 顶层单文件（1.5 包里的全部单文件 + 1.6 拆分新增模块）
# 注意：WinToolbox.spec 是废弃的旧构建入口（现行入口是 portable.spec），
#       2026-12-01 起不再进源码包；web/ 是废弃的 Web 版原型（v1.0，已被
#       PySide6 桌面版取代，无任何引用），也不再进源码包。
FILES = [
    ".gitignore", "README.md", "app.py", "build.bat",
    "build_exe.py", "ecoqos.py", "icon.ico", "make_icon.py", "portable.spec",
    "rules.json", "server.py", "theme.py", "ui_kit.py", "ui_widgets.py",
    "启动.bat",
    # ---- 1.6 新增（重构拆分出来的模块，缺一个都跑不起来）----
    "ui_base.py", "ui_icons.py", "search.py", "startup_probe.py", "version.py",
]

# 整目录同步
DIRS = ["docs", "services", "tests", "pages"]

# tools/：1.6 可用的工具。ci_deliver 收尾链路 import 了 sync_source_package/make_zip，
# 所以这俩必须进包，否则源码包里的 ci_deliver.py 跑不起来。
TOOLS_FLAT = ["ci_deliver.py", "make_previews.py", "protected_strings.txt",
              "sync_source_package.py", "make_zip.py"]

SKIP_DIRS = {"__pycache__", ".workbuddy", "dist", "build", "WinToolbox_Data",
             ".git", "_archive"}
SKIP_EXT = {".pyc", ".pyo"}
# 测试运行产物（probe_* 脚本每次跑完会重新生成，不进源码包）
SKIP_SUFFIX = ("_result.json", "_result.txt")
# docs/ 里的「开发过程稿」不进源码包：PRD/DESIGN 增量、UI 方案稿、mermaid 图
# 都是内部迭代过程产物，对 GitHub 开源用户价值低。正式文档（功能覆盖清单 /
# 更新日志 / 开发构建指南 / 跨机型差异）保留。
DOCS_EXCLUDE = {
    "PRD-增量-1.6.md", "PRD-增量-2026-10-25.md", "PRD-增量-新功能7项.md",
    "DESIGN-增量-1.6.md", "DESIGN-增量-2026-10-25.md", "DESIGN-增量-新功能7项.md",
    "class-diagram.mermaid", "sequence-diagram.mermaid",
    "ui大改方案-整体.html", "ui方案-电源管理.html",
}


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def ignore(directory, names):
    out = []
    is_docs = os.path.basename(directory.rstrip("\\/")).lower() == "docs"
    for n in names:
        if n in SKIP_DIRS or os.path.splitext(n)[1].lower() in SKIP_EXT:
            out.append(n)
        elif n.endswith(SKIP_SUFFIX):
            out.append(n)
        elif is_docs and n in DOCS_EXCLUDE:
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

    # 2) exe 不再由 sync 复制：ci_deliver 的分发阶段（TARGETS 六处）已负责把 exe
    #    放进 github上传1.6。sync 只管「源码」，这里只保留上面的存在性预检
    #    （确认打包成功），不重复复制 exe —— 源码包目录应保持纯源码。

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

    # 反向清理 docs/ 里的过程稿（PRD/DESIGN 增量、UI 方案、mermaid）——
    # copytree 的 dirs_exist_ok=True 不会删目标里「已存在但现在该排除」的文件，
    # 这里显式清掉，防止早前同步残留。
    docs_dst = os.path.join(DST, "docs")
    if os.path.isdir(docs_dst):
        for n in sorted(os.listdir(docs_dst)):
            if n in DOCS_EXCLUDE:
                os.remove(os.path.join(docs_dst, n))
                print("已清理过程文档：docs/%s" % n)

    # 反向清理 tests/_archive/（copytree 不会删已存在的被排除目录）
    arch_dst = os.path.join(DST, "tests", "_archive")
    if os.path.isdir(arch_dst):
        shutil.rmtree(arch_dst, ignore_errors=True)
        print("已清理归档目录：tests/_archive/")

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
