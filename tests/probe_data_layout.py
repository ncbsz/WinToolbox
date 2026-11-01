"""验证两件事：
① `migrate_legacy_layout()` —— 旧布局搬到 WinToolbox_Data 并正确分类；
② `net_diagnose()` —— 「网卡状态」真读到适配器名字（不再是字面 PowerShell 表达式）。

迁移测试在临时目录里做：monkeypatch 掉 server 的目录常量与 APP_DIR，
**绝不碰真实数据目录**。
"""
import io
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ.setdefault("WTB_NO_BROWSER", "1")

import server as S  # noqa: E402

BAD = []


def chk(cond, label):
    print(("  OK  " if cond else "  !!! ") + label)
    if not cond:
        BAD.append(label)


# ---------------------------------------------------------------- ① 迁移
print("[①] migrate_legacy_layout —— 旧布局 → WinToolbox_Data 分类")
root = tempfile.mkdtemp(prefix="wtb_mig_")
app_dir = os.path.join(root, "app")
os.makedirs(os.path.join(app_dir, "backup", "uninstall"))
os.makedirs(os.path.join(app_dir, "data"))

LEGACY_FILES = {
    os.path.join(app_dir, "settings.json"): "{}",
    os.path.join(app_dir, "gpu_alias_backup.json"): '{"gpus": []}',
    os.path.join(app_dir, "backup", "uninstall", "20251001_HKLM_foo.reg"): "REG",
    os.path.join(app_dir, "backup", "policy_HKCU_x_20251001.reg"): "REG",
    os.path.join(app_dir, "backup", "context_menu.json"): "[]",
    os.path.join(app_dir, "backup", "profile_before_import_20251001.json"): "{}",
    os.path.join(app_dir, "backup", "unknown_note.txt"): "hi",   # 未知类型别丢
    os.path.join(app_dir, "data", "journal.json"): "{}",
    os.path.join(app_dir, "data", "defender_orig.json"): "{}",
    os.path.join(app_dir, "data", "update_check.log"): "log",
}
for p, body in LEGACY_FILES.items():
    with io.open(p, "w", encoding="utf-8") as f:
        f.write(body)

# 目标位置预置一个同名文件：测「绝不覆盖」
new_root = os.path.join(root, "WinToolbox_Data")
pre_reg = os.path.join(new_root, "backup", "registry", "policy_HKCU_x_20251001.reg")
os.makedirs(os.path.dirname(pre_reg))
with io.open(pre_reg, "w", encoding="utf-8") as f:
    f.write("KEEP")            # 已存在 → 必须原样保留

# monkeypatch 目录常量（函数在调用时读全局，可直接替换）
_old = {n: getattr(S, n) for n in
        ("APP_DIR", "DATA_ROOT", "CFG_DIR", "BACKUP", "DATA", "LOG_DIR",
         "BK_REGISTRY", "BK_PROFILE", "BK_CONTEXT", "BK_GPU")}
S.APP_DIR = app_dir
S.DATA_ROOT = new_root
S.CFG_DIR = os.path.join(new_root, "config")
S.BACKUP = os.path.join(new_root, "backup")
S.DATA = os.path.join(new_root, "state")
S.LOG_DIR = os.path.join(new_root, "log")
S.BK_REGISTRY = os.path.join(S.BACKUP, "registry")
S.BK_PROFILE = os.path.join(S.BACKUP, "profile")
S.BK_CONTEXT = os.path.join(S.BACKUP, "context_menu")
S.BK_GPU = os.path.join(S.BACKUP, "gpu")
for d in (S.CFG_DIR, S.BACKUP, S.DATA, S.LOG_DIR,
          S.BK_REGISTRY, S.BK_PROFILE, S.BK_CONTEXT, S.BK_GPU):
    os.makedirs(d, exist_ok=True)

try:
    moved, errs = S.migrate_legacy_layout()
    print("     搬了 %d 项，错误 %d 条 %s" % (moved, len(errs), errs[:2]))

    def has(d, nm):
        return os.path.isfile(os.path.join(d, nm))

    chk(has(S.CFG_DIR, "settings.json"), "settings.json → config\\")
    chk(has(S.BK_GPU, "gpu_alias_backup.json"), "gpu_alias_backup.json → backup\\gpu\\")
    chk(has(S.BK_REGISTRY, "20251001_HKLM_foo.reg"), "backup\\uninstall\\*.reg → backup\\registry\\")
    chk(has(S.BK_REGISTRY, "policy_HKCU_x_20251001.reg"), "policy_*.reg → backup\\registry\\")
    chk(has(S.BK_CONTEXT, "context_menu.json"), "context_menu.json → backup\\context_menu\\")
    chk(has(S.BK_PROFILE, "profile_before_import_20251001.json"),
        "profile_before_import_*.json → backup\\profile\\")
    chk(has(S.BK_PROFILE, "unknown_note.txt"), "不认识的备份文件也收进 profile\\（不丢）")
    chk(has(S.DATA, "journal.json") and has(S.DATA, "defender_orig.json"),
        "journal.json / defender_orig.json → state\\")
    chk(has(S.LOG_DIR, "update_check.log"), "update_check.log → log\\（按后缀归类）")

    with io.open(pre_reg, encoding="utf-8") as f:
        chk(f.read() == "KEEP", "目标已存在时**不覆盖**（保留用户现有的更新数据）")

    # 幂等：第二次跑什么都不做
    n2, e2 = S.migrate_legacy_layout()
    chk(n2 == 0, "幂等：第二次运行搬 0 项（实际 %d）" % n2)

    # 旧位置不该再留同名文件（空壳目录删不掉不算失败——沙箱限制）
    chk(not os.path.isfile(os.path.join(app_dir, "settings.json")),
        "旧 settings.json 已移走")
    chk(not os.path.isfile(os.path.join(app_dir, "data", "journal.json")),
        "旧 data\\journal.json 已移走")
    leftover = []
    for d in (os.path.join(app_dir, "backup"), os.path.join(app_dir, "data")):
        if os.path.isdir(d):
            leftover += [os.path.join(d, x) for x in os.listdir(d)]
    print("     旧目录残留（空目录删不掉属正常）：%s" % (leftover or "无"))
finally:
    for k, v in _old.items():
        setattr(S, k, v)
    shutil.rmtree(root, ignore_errors=True)

# ---------------------------------------------------------------- ② 网卡状态
print()
print("[②] net_diagnose —— 网卡状态读到真实名字")
try:
    r = S.net_diagnose()
    step = [s for s in r["steps"] if s["name"] == "网卡状态"][0]
    det = step["detail"]
    print("     detail = %s" % det[:160])
    chk("$(" not in det and "$_" not in det,
        "详情里没有未展开的 PowerShell 表达式（$($_.Name) 这类）")
    chk(bool(step["ok"]), "网卡状态判定为正常（本机有 Up 的网卡）")
    chk("|" not in det, "管道分隔符已被解析成可读文本")
    chk(len(r["steps"]) >= 9, "诊断项数正常（%d 项）" % len(r["steps"]))
except Exception as e:
    chk(False, "net_diagnose 抛异常：%r" % e)

print()
print("结果：%s" % ("全过" if not BAD else "失败 %d 项 -> %s" % (len(BAD), BAD)))
sys.exit(1 if BAD else 0)
