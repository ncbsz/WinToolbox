# -*- coding: utf-8 -*-
"""把 1.6\\win系统工具箱1.6\\ 打成 1.6\\win系统工具箱1.6.zip（zip 内根目录 win系统工具箱1.6/）。

用法：
    <venv>/python.exe tools/make_zip.py       # 命令行独立跑
    # 或被 ci_deliver.py 收尾链路 import 调用 make_zip()
"""
import hashlib
import os
import sys
import zipfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))   # tools/
ROOT = os.path.dirname(HERE)                        # WinToolbox 项目根
BASE = os.path.dirname(ROOT)                        # D:\桌面\电脑调试软件

sys.path.insert(0, ROOT)
from version import APP_VER as _VER                 # noqa: E402  版本目录名唯一真源

_SLUG = "win系统工具箱%s" % _VER
SRC = os.path.join(BASE, _VER, _SLUG)
OUT = os.path.join(BASE, _VER, _SLUG + ".zip")
ROOTDIR = _SLUG
EXE = "win系统工具箱.exe"


def md5_bytes(data):
    return hashlib.md5(data).hexdigest()


def md5_file(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def make_zip():
    """打 zip 并回读校验 exe md5 一致性。返回 (zip md5, zip 大小MB)。失败抛 RuntimeError。"""
    if not os.path.isdir(SRC):
        raise RuntimeError("源目录不存在：%s" % SRC)
    if os.path.exists(OUT):
        os.remove(OUT)

    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for dirpath, dirnames, names in os.walk(SRC):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for n in sorted(names):
                p = os.path.join(dirpath, n)
                rel = os.path.relpath(p, SRC).replace(os.sep, "/")
                z.write(p, ROOTDIR + "/" + rel)

    # 回读校验：zip 内 exe 与磁盘 exe md5 必须一致
    with zipfile.ZipFile(OUT) as z:
        bad = z.testzip()
        if bad is not None:
            raise RuntimeError("zip CRC 损坏：%s" % bad)
        in_zip = md5_bytes(z.read(ROOTDIR + "/" + EXE))
        on_disk = md5_file(os.path.join(SRC, EXE))
        if in_zip != on_disk:
            raise RuntimeError("zip 内 exe md5 与磁盘不一致")

    zip_mb = os.path.getsize(OUT) / 1048576.0
    zip_md5 = md5_file(OUT)
    print("zip 已生成：%s（%.2f MB，md5 %s，exe 一致性 OK）"
          % (OUT, zip_mb, zip_md5))
    return zip_md5, zip_mb


def main():
    md5sum, mb = make_zip()
    print("zip md5：%s" % md5sum)


if __name__ == "__main__":
    main()
